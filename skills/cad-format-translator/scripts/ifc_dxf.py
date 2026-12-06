"""Export one DXF solid and its reviewed catalogue material directly to IFC."""

import argparse
from collections import Counter
from fractions import Fraction
import math
import os
from pathlib import Path
import struct
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time


_SI_PREFIXES = {
    "Meters": None, "Millimeters": "MILLI", "Centimeters": "CENTI",
    "Kilometers": "KILO", "Decimeters": "DECI", "Microns": "MICRO",
    "Nanometers": "NANO", "Gigameters": "GIGA",
}
_CATALOGUE_PROPERTIES = "CADToolsMaterialCatalogue"
_MATERIAL_BASE_UNITS = (
    ("MASSUNIT", "KILO", "GRAM"),
    ("LENGTHUNIT", None, "METRE"),
    ("TIMEUNIT", None, "SECOND"),
    ("THERMODYNAMICTEMPERATUREUNIT", None, "KELVIN"),
)
_PHYSICAL_PROPERTIES = {
    "thermal_conductivity": (
        "Pset_MaterialThermal", "IfcThermalMaterialProperties", "ThermalConductivity",
        "IfcThermalConductivityMeasure", "THERMALCONDUCTANCEUNIT",
        {"W/(m.K)": 1, "W/(m·K)": 1}, (1, 1, -3, -1),
    ),
    "specific_heat_capacity": (
        "Pset_MaterialThermal", "IfcThermalMaterialProperties", "SpecificHeatCapacity",
        "IfcSpecificHeatCapacityMeasure", "SPECIFICHEATCAPACITYUNIT",
        {"J/(kg.K)": 1, "J/(kg·K)": 1, "kJ/(kg.K)": 1000, "kJ/(kg·K)": 1000},
        (0, 2, -2, -1),
    ),
    "density": (
        "Pset_MaterialCommon", "IfcGeneralMaterialProperties", "MassDensity",
        "IfcMassDensityMeasure", "MASSDENSITYUNIT",
        {"kg/m3": 1, "kg/m³": 1}, (1, -3, 0, 0),
    ),
}


class ExportError(ValueError):
    """The selected DXF solid could not be exported."""


class _CurvedBoundary(ExportError):
    """The planar reader encountered a boundary with analytic curves."""


def _linear_determinant(matrix):
    """Use exact arithmetic on the reader's three linear rows."""
    coefficients = [value for row in list(matrix.rows())[:3] for value in row[:3]]
    if not all(map(math.isfinite, coefficients)):
        raise ExportError("The ACIS body transform contains non-finite coefficients")
    a, b, c, d, e, f, g, h, i = map(Fraction, coefficients)
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def _boundary_vertices(loop):
    first = coedge = loop.coedge
    seen = set()
    vertices, ends = [], []
    try:
        while not coedge.is_none and coedge not in seen:
            seen.add(coedge)
            edge = coedge.edge
            if edge.curve.type != "straight-curve":
                raise _CurvedBoundary("The ACIS reader needs straight edges on every face boundary")
            start = edge.start_vertex.point.location
            end = edge.end_vertex.point.location
            if coedge.sense:
                start, end = end, start
            vertices.append(start)
            ends.append(end)
            coedge = coedge.next_coedge
    except AttributeError as error:
        raise ExportError("The ACIS reader returned an incomplete face boundary") from error
    if not seen or coedge is not first:
        raise ExportError("The ACIS reader needs each face to have a closed planar boundary")
    if (len(vertices) < 3 or len(set(vertices)) != len(vertices)
            or vertices[1:] + vertices[:1] != ends
            or not all(math.isfinite(number) for point in vertices for number in point)):
        raise ExportError("The ACIS reader returned an invalid face boundary")
    return vertices


def _face_boundaries(face):
    from ezdxf.math import Vec2, is_point_in_polygon_2d
    from ezdxf.math.construct3d import PLANE_EPSILON

    if face.surface.type in ("cone-surface", "unsupported-entity"):
        raise _CurvedBoundary("The ACIS reader needs each face to have a closed planar boundary")
    loops = face.loops()
    if face.surface.type != "plane-surface" or face.double_sided or not face.subshell.is_none or not loops:
        raise ExportError("The ACIS reader needs each face to have a closed planar boundary")
    rings = [_boundary_vertices(loop) for loop in loops]
    if len(rings) == 1:
        return rings

    # Project onto the most stable coordinate plane. A planar face's enclosing
    # loop has the largest absolute area, with the opposite winding to its holes.
    normal = face.surface.normal
    if normal.is_null or not all(map(math.isfinite, normal)):
        raise ExportError("The ACIS reader returned an invalid face plane")
    axis = max(range(3), key=lambda index: abs(normal[index]))
    x, y = (axis + 1) % 3, (axis + 2) % 3
    origin = rings[0][0]
    normal = normal.normalize()
    offsets = [[point - origin for point in ring] for ring in rings]
    if any(abs(point.dot(normal)) > PLANE_EPSILON for ring in offsets for point in ring):
        raise ExportError("The ACIS face boundaries do not lie on one plane")
    projections = [[Vec2(point[x], point[y]) for point in ring] for ring in offsets]
    areas = [
        math.fsum((start - ring[0]).det(end - ring[0]) for start, end in zip(ring, ring[1:] + ring[:1]))
        for ring in projections
    ]
    outer = max(range(len(rings)), key=lambda index: abs(areas[index]))
    # Give ezdxf an exact closing point so it retains a nearby final vertex.
    enclosing = [*projections[outer], projections[outer][0]]
    holes = [index for index in range(len(rings)) if index != outer]
    if any(
        not area or not math.isfinite(area) for area in areas
    ) or any(
        (areas[index] > 0) == (areas[outer] > 0)
        or is_point_in_polygon_2d(projections[index][0], enclosing, abs_tol=0.0) != 1
        for index in holes
    ):
        raise ExportError("The ACIS reader needs one enclosing boundary and oppositely wound face openings")
    return [rings[index] for index in (outer, *holes)]


def _bodies(entity):
    from ezdxf.acis.dxf import load_dxf

    try:
        bodies = load_dxf(entity)
    except (IndexError, struct.error) as error:
        # The reader uses indexed fields in SAT and binary unpacking in SAB.
        raise ExportError(f"Cannot read ACIS body: {error}") from error
    if not bodies:
        raise ExportError("The selected DXF solid has no readable ACIS body")
    for body in bodies:
        matrix = None if body.transform.is_none else body.transform.matrix
        determinant = 1 if matrix is None else _linear_determinant(matrix)
        if determinant == 0:
            raise ExportError("The ACIS body transform collapses the solid")
        lumps = body.lumps()
        if not lumps or not body.wire.is_none:
            raise ExportError("The ACIS body needs closed planar shells without wire geometry")
        for lump in lumps:
            shells = lump.shells()
            if len(shells) != 1 or not shells[0].subshell.is_none or not shells[0].wire.is_none:
                raise ExportError("The ACIS reader needs one complete shell per component")
            faces = shells[0].faces()
            if not faces:
                raise ExportError("The ACIS reader needs each face to have a closed planar boundary")
            boundaries = []
            edges = Counter()
            for face in faces:
                rings = []
                for vertices in _face_boundaries(face):
                    ring = tuple(tuple(point) for point in (
                        vertices if matrix is None else matrix.transform_vertices(vertices)
                    ))
                    if len(set(ring)) != len(ring) or not all(
                        math.isfinite(number) for point in ring for number in point
                    ):
                        raise ExportError("The ACIS reader returned an invalid face boundary")
                    # The reader returns oriented loops. A reflected body transform flips each loop.
                    if determinant < 0:
                        ring = ring[::-1]
                    edges.update(zip(ring, ring[1:] + ring[:1]))
                    rings.append(ring)
                boundaries.append(rings)
            if any(count != 1 or edges[end, start] != 1 for (start, end), count in edges.items()):
                raise ExportError("The ACIS reader did not return a closed, consistently oriented shell")
            yield boundaries


def _length_unit(model, drawing_unit, metres_per_unit):
    from ezdxf import units
    from ezdxf.enums import InsertUnits

    metre = model.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Name="METRE")
    if metres_per_unit is None:
        try:
            source_unit = InsertUnits(drawing_unit)
            metres_per_unit = units.conversion_factor(source_unit, InsertUnits.Meters)
        except (ValueError, TypeError) as error:
            raise ExportError("Supply metres per drawing unit for this DXF") from error
        name = source_unit.name
        if name == "Meters":
            return metre
        if name in _SI_PREFIXES:
            return model.create_entity(
                "IfcSIUnit", UnitType="LENGTHUNIT", Prefix=_SI_PREFIXES[name], Name="METRE"
            )
    else:
        name = "DXF drawing unit"
    if not math.isfinite(metres_per_unit) or metres_per_unit <= 0:
        raise ExportError("Metres per drawing unit must be positive and finite")
    return model.create_entity(
        "IfcConversionBasedUnit", Dimensions=model.create_entity("IfcDimensionalExponents", 1, 0, 0, 0, 0, 0, 0),
        UnitType="LENGTHUNIT", Name=name, ConversionFactor=model.create_entity(
            "IfcMeasureWithUnit", model.create_entity("IfcLengthMeasure", metres_per_unit), metre
        ),
    )


def _local_record(directory, reference):
    from dxf_material_assignment import IDENTITY_FIELDS
    from material_catalogue import IndexState, RecordIdentity
    from material_catalogue_store import read_record_index

    fields = {key: reference[key] for key in IDENTITY_FIELDS}
    identity = RecordIdentity(**fields)
    index = read_record_index(directory, source_id=identity.source_id, release=identity.release,
                              resource_id=identity.resource_id, record_id=identity.source_record_id,
                              revision=identity.revision)
    if index.state != IndexState.AVAILABLE:
        raise ExportError(f"Local catalogue index is {index.state}")
    if index.diagnostics:
        raise ExportError(index.diagnostics[0])
    if len(index.records) != 1 or index.records[0].identity != identity:
        raise ExportError("The selected solid does not resolve to one exact reviewed catalogue record")
    return index.records[0]


def _material_properties(model, material, name, properties):
    if model.schema == "IFC2X3":
        model.create_entity("IfcExtendedMaterialProperties", Material=material, Name=name,
                            ExtendedProperties=properties)
    else:
        model.create_entity("IfcMaterialProperties", Name=name, Material=material, Properties=properties)


def _property(model, name, kind, value, *, unit=None):
    return model.create_entity("IfcPropertySingleValue", Name=name,
                               NominalValue=model.create_entity(kind, value), Unit=unit)


def _catalogue_property_data(reference, record):
    from material_catalogue_store import _SCALAR

    evidence = {
        key: ("IfcInteger" if key == "revision" else "IfcText", value)
        for key, value in reference.items()
    }
    if record.grade:
        evidence["grade"] = ("IfcText", record.grade)
    values = {}
    for index, value in enumerate(record.values, start=1):
        locator = value.source_locator
        # Preserve evidence independently from the scalar a standard property can carry.
        original = " ".join(part for part in (value.original_value, value.original_unit) if part)
        normalized = (f"{value.normalized_value} {value.normalized_unit}"
                      if value.normalized_value is not None else None)
        parts = [value.property_id, value.evidence_status, original, normalized,
                 locator.publication_title, locator.filename, locator.location, locator.url,
                 locator.artifact_sha256, *(f"{key}={item}" for key, item in value.conditions)]
        evidence[f"SourceEvidence{index}"] = ("IfcText", " | ".join(part for part in parts if part))
        if value.property_id not in _PHYSICAL_PROPERTIES or value.evidence_status == "unavailable":
            continue
        factors = _PHYSICAL_PROPERTIES[value.property_id][5]
        if value.normalized_value is not None:
            scalar, unit = value.normalized_value, value.normalized_unit
        else:
            scalar, unit = value.original_value, value.original_unit
        if unit not in factors or scalar is None:
            continue
        if value.normalized_value is None:
            literal = scalar.strip()
            if not _SCALAR.fullmatch(literal):
                # Preserve the importer's existing support for space-grouped digits.
                literal = literal.replace(" ", "")
                if not _SCALAR.fullmatch(literal):
                    continue
            scalar = literal.replace(" ", "").replace("\t", "")
        try:
            number = float(scalar) * factors[unit]
        except ValueError:
            continue
        if math.isfinite(number):
            values.setdefault(value.property_id, set()).add(number)
    return evidence, values


def _matches_material_unit(unit, unit_type, exponents):
    if unit is None or not unit.is_a("IfcDerivedUnit") or unit.UnitType != unit_type:
        return False
    expected = Counter((*base, exponent)
                       for base, exponent in zip(_MATERIAL_BASE_UNITS, exponents, strict=True) if exponent)
    elements = unit.Elements or ()
    actual = Counter((part.Unit.UnitType, part.Unit.Prefix, part.Unit.Name, part.Exponent)
                     for part in elements if part.Unit is not None and part.Unit.is_a("IfcSIUnit"))
    return actual == expected and sum(actual.values()) == len(elements)


def _matches_material_property(prop, data, schema):
    import ifcopenshell

    if not prop.is_a("IfcPropertySingleValue"):
        return False
    kind, expected, unit_type, exponents = data
    value = prop.NominalValue
    if value is None or not value.is_a(kind):
        return False
    if unit_type is None:
        return prop.Unit is None and value.wrappedValue == expected
    if not _matches_material_unit(prop.Unit, unit_type, exponents):
        return False
    if value.wrappedValue == expected:
        return True
    # Compare STEP forms at the real measure precision of the native writer.
    written = ifcopenshell.create_entity(kind, schema, expected)
    return value.to_string() == written.to_string()


def _matches_catalogue_material(material, reference, record):
    if material is None or not material.is_a("IfcMaterial") or material.Name != record.material:
        return False
    schema = material.file.schema_identifier
    evidence, values = _catalogue_property_data(reference, record)
    expected = {_CATALOGUE_PROPERTIES: {name: (kind, value, None, ())
                                       for name, (kind, value) in evidence.items()}}
    physical_names = {}
    for key, (group, _, name, kind, unit_type, _, exponents) in _PHYSICAL_PROPERTIES.items():
        physical_names.setdefault(group, set()).add(name)
        numbers = values.get(key, ())
        if len(numbers) == 1:
            number, = numbers
            expected.setdefault(group, {})[name] = (kind, number, unit_type, exponents)
    matched = set()
    for group in material.HasProperties:
        if group.Name == _CATALOGUE_PROPERTIES:
            properties = group.Properties or ()
        elif group.Name in physical_names:
            properties = [prop for prop in group.Properties or () if prop.Name in physical_names[group.Name]]
            if not properties:
                continue
        else:
            continue
        data = expected.get(group.Name, {})
        if group.Name in matched or len(properties) != len(data):
            return False
        seen = set()
        for prop in properties:
            if (prop.Name not in data or prop.Name in seen
                    or not _matches_material_property(prop, data[prop.Name], schema)):
                return False
            seen.add(prop.Name)
        matched.add(group.Name)
    return matched == expected.keys()


def _catalogue_material(model, reference, record, log=None):
    material = model.create_entity("IfcMaterial", Name=record.material)
    evidence, values = _catalogue_property_data(reference, record)
    _material_properties(model, material, _CATALOGUE_PROPERTIES, [
        _property(model, name, kind, value) for name, (kind, value) in evidence.items()
    ])
    groups, legacy, derived = {}, {}, []
    if not values:
        return material, derived
    basis = [
        model.create_entity("IfcSIUnit", UnitType=unit_type, Prefix=prefix, Name=name)
        for unit_type, prefix, name in _MATERIAL_BASE_UNITS
    ]
    for key, numbers in values.items():
        group, old_type, name, measure, unit_type, _, exponents = _PHYSICAL_PROPERTIES[key]
        if len(numbers) != 1:
            if log is not None:
                print(f"{name}: distinct reviewed values retained as source evidence", file=log)
            continue
        number, = numbers
        unit = model.create_entity("IfcDerivedUnit", UnitType=unit_type, Elements=[
            model.create_entity("IfcDerivedUnitElement", Unit=base, Exponent=exponent)
            for base, exponent in zip(basis, exponents, strict=True) if exponent
        ])
        derived.append(unit)
        if model.schema == "IFC2X3":
            legacy.setdefault(old_type, {})[name] = number
        else:
            groups.setdefault(group, []).append(_property(model, name, measure, number, unit=unit))
    for group, properties in groups.items():
        _material_properties(model, material, group, properties)
    for kind, properties in legacy.items():
        model.create_entity(kind, Material=material, **properties)
    return material, derived


def _owner_history(model):
    # IFC2X3 requires application and owner entities for each IfcRoot.
    organisation = model.create_entity("IfcOrganization", Name="3dmodeling")
    user = model.create_entity("IfcPersonAndOrganization", TheOrganization=organisation,
                               ThePerson=model.create_entity("IfcPerson", FamilyName="Unspecified"))
    application = model.create_entity("IfcApplication", ApplicationDeveloper=organisation,
                                      Version="unspecified", ApplicationFullName="3dmodeling DXF export",
                                      ApplicationIdentifier="CADTOOLS_DXF_IFC")
    return model.create_entity("IfcOwnerHistory", OwningUser=user, OwningApplication=application,
                               ChangeAction="ADDED", CreationDate=int(time.time()))


def _swept_solid(model, solid):
    from ifc_dxf_sweep import Circle, recognize

    def profile_curve(ring):
        if isinstance(ring, Circle):
            placement = model.create_entity("IfcAxis2Placement2D",
                                            Location=model.create_entity("IfcCartesianPoint", ring.centre))
            return model.create_entity("IfcCircle", Position=placement, Radius=ring.radius)
        vertices = [model.create_entity("IfcCartesianPoint", point) for point in ring]
        return model.create_entity("IfcPolyline", Points=[*vertices, vertices[0]])

    try:
        sweep = recognize(solid.sab)
    except (ArithmeticError, AssertionError, AttributeError, IndexError, struct.error) as error:
        raise ExportError(f"Incomplete native ACIS sweep: {error}") from error
    fields = {"ProfileType": "AREA", "OuterCurve": profile_curve(sweep.outer)}
    if sweep.holes:
        fields["InnerCurves"] = [profile_curve(ring) for ring in sweep.holes]
    profile_type = "IfcArbitraryProfileDefWithVoids" if sweep.holes else "IfcArbitraryClosedProfileDef"
    position = model.create_entity(
        "IfcAxis2Placement3D", Location=model.create_entity("IfcCartesianPoint", sweep.origin),
        Axis=model.create_entity("IfcDirection", sweep.direction),
        RefDirection=model.create_entity("IfcDirection", sweep.reference_direction),
    )
    return model.create_entity("IfcExtrudedAreaSolid", SweptArea=model.create_entity(profile_type, **fields),
                               Position=position, Depth=sweep.depth,
                               ExtrudedDirection=model.create_entity("IfcDirection", (0.0, 0.0, 1.0)))


def _model(schema, doc, solid, reference, record, metres_per_unit, log):
    import ifcopenshell
    from ifcopenshell.guid import new
    from ezdxf.acis.const import ParsingError

    model = ifcopenshell.file(schema=schema)
    roots = {"OwnerHistory": _owner_history(model)} if model.schema == "IFC2X3" else {}
    length = _length_unit(model, doc.units, metres_per_unit)
    material, derived = _catalogue_material(model, reference, record, log)
    origin = model.create_entity("IfcAxis2Placement3D", Location=model.create_entity(
        "IfcCartesianPoint", (0.0, 0.0, 0.0)
    ))
    context = model.create_entity("IfcGeometricRepresentationContext", ContextType="Model",
                                  CoordinateSpaceDimension=3, WorldCoordinateSystem=origin)
    model.create_entity("IfcProject", GlobalId=new(), Name="DXF solid export", **roots,
                        RepresentationContexts=[context], UnitsInContext=model.create_entity(
                            "IfcUnitAssignment", Units=[length, *derived]
                        ))
    solids = []
    representation_type = "Brep"
    try:
        for boundaries in _bodies(solid):
            points = {point: model.create_entity("IfcCartesianPoint", point)
                      for point in dict.fromkeys(point for rings in boundaries for ring in rings for point in ring)}
            faces = []
            for rings in boundaries:
                bounds = [model.create_entity(
                    "IfcFaceOuterBound" if index == 0 else "IfcFaceBound",
                    Orientation=True, Bound=model.create_entity(
                        "IfcPolyLoop", Polygon=[points[point] for point in ring]
                    ),
                ) for index, ring in enumerate(rings)]
                faces.append(model.create_entity("IfcFace", Bounds=bounds))
            solids.append(model.create_entity("IfcFacetedBrep", Outer=model.create_entity("IfcClosedShell", CfsFaces=faces)))
    except (_CurvedBoundary, ParsingError):
        # Older SAB records can also be rejected by the typed reader before
        # it identifies the curved supports. Reuse the selected in-memory body.
        if solids or not solid.has_binary_data:
            raise
        solids = [_swept_solid(model, solid)]
        representation_type = "SweptSolid"
    representation = model.create_entity(
        "IfcShapeRepresentation", ContextOfItems=context, RepresentationIdentifier="Body",
        RepresentationType=representation_type, Items=solids,
    )
    # DXF modelspace supplies world coordinates and an object handle, not a building classification.
    handle = solid.dxf.handle
    product = model.create_entity("IfcBuildingElementProxy", GlobalId=new(), Name=f"DXF solid {handle}",
                                  Tag=handle, **roots, ObjectPlacement=model.create_entity(
                                      "IfcLocalPlacement", RelativePlacement=origin
                                  ), Representation=model.create_entity(
                                      "IfcProductDefinitionShape", Representations=[representation]
                                  ))
    model.create_entity("IfcRelAssociatesMaterial", GlobalId=new(), **roots,
                        RelatedObjects=[product], RelatingMaterial=material)
    return model


def export(source, target, handle, *, catalogue_directory, schema, metres_per_unit=None):
    """Write a new IFC from one assigned DXF solid and return its export log path."""
    source, target = Path(source), Path(target)
    with NamedTemporaryFile(mode="w", prefix="dxf-ifc-", suffix=".log", delete=False, encoding="utf-8") as log:
        print(f"DXF {source.name}, handle {handle} → {target.name} ({schema})", file=log)
        try:
            from ezdxf.acis.const import AcisException
            from ezdxf.lldxf.const import DXFError
            from dxf_material_assignment import _drawing, _reference, _solid
        except ModuleNotFoundError as error:
            print(f"Export failed: {error}", file=log)
            raise ExportError(f"{error}\nExport log: {log.name}") from error
        try:
            if target.suffix.lower() != ".ifc" or not target.parent.is_dir():
                raise ExportError("Provide an IFC output path in an existing directory")
            if target.exists() or target.is_symlink() or source.resolve() == target.resolve():
                raise ExportError("Provide a new, distinct IFC output path")
            doc = _drawing(source)
            solid = _solid(doc, handle)
            reference = _reference(doc, solid)
            if reference is None:
                raise ExportError(f"DXF solid {solid.dxf.handle} has no catalogue assignment")
            record = _local_record(catalogue_directory, reference)
            model = _model(schema, doc, solid, reference, record, metres_per_unit, log)
            with TemporaryDirectory(prefix=".dxf-ifc-", dir=target.parent) as stage:
                temporary = Path(stage) / "export.ifc"
                model.write(str(temporary))
                os.link(temporary, target)
        except (OSError, DXFError, AcisException, ValueError, RuntimeError, ModuleNotFoundError) as error:
            print(f"Export failed: {error}", file=log)
            raise ExportError(f"{error}\nExport log: {log.name}") from error
        print(f"Export complete: {solid.dxf.handle} → {target.name}", file=log)
        return Path(log.name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--handle", required=True, help="Modelspace solid handle")
    parser.add_argument("--catalogue-directory", required=True, type=Path)
    parser.add_argument("--schema", required=True, help="IFC schema in the selected IfcOpenShell runtime")
    parser.add_argument("--metres-per-unit", type=float, help="Caller-supplied source scale")
    options = vars(parser.parse_args(argv))
    try:
        log = export(**options)
    except ExportError as error:
        parser.exit(2, f"{error}\n")
    print(f"Export log: {log}")


if __name__ == "__main__":
    main()
