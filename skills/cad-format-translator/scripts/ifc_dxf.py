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


def _linear_determinant(matrix):
    """Use exact arithmetic on the reader's three linear rows."""
    coefficients = [value for row in list(matrix.rows())[:3] for value in row[:3]]
    if not all(map(math.isfinite, coefficients)):
        raise ExportError("The ACIS body transform contains non-finite coefficients")
    a, b, c, d, e, f, g, h, i = map(Fraction, coefficients)
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def _bodies(entity):
    from ezdxf.acis.dxf import load_dxf
    from ezdxf.acis.mesh import flat_polygon_faces_from_body

    try:
        bodies = load_dxf(entity)
    except (IndexError, struct.error) as error:
        # The reader uses indexed fields in SAT and binary unpacking in SAB.
        raise ExportError(f"Cannot read ACIS body: {error}") from error
    if not bodies:
        raise ExportError("The selected DXF solid has no readable ACIS body")
    for body in bodies:
        determinant = 1 if body.transform.is_none else _linear_determinant(body.transform.matrix)
        if determinant == 0:
            raise ExportError("The ACIS body transform collapses the solid")
        lumps = body.lumps()
        if not lumps or not body.wire.is_none:
            raise ExportError("The ACIS body needs closed planar shells without wire geometry")
        for lump, polygons in zip(lumps, flat_polygon_faces_from_body(body), strict=True):
            shells = lump.shells()
            if len(shells) != 1 or not shells[0].subshell.is_none or not shells[0].wire.is_none:
                raise ExportError("The ACIS reader needs one complete shell per component")
            faces = shells[0].faces()
            if not faces or len(faces) != len(polygons) or any(
                face.double_sided or not face.subshell.is_none or len(face.loops()) != 1
                for face in faces
            ):
                raise ExportError("The ACIS reader needs every face to have one closed planar boundary")
            rings = [tuple(tuple(point) for point in polygon) for polygon in polygons]
            edges = Counter()
            for ring in rings:
                if len(ring) < 3 or len(set(ring)) != len(ring) or not all(
                    math.isfinite(number) for point in ring for number in point
                ):
                    raise ExportError("The ACIS reader returned an invalid face boundary")
                edges.update(zip(ring, ring[1:] + ring[:1]))
            if any(count != 1 or edges[end, start] != 1 for (start, end), count in edges.items()):
                raise ExportError("The ACIS reader did not return a closed, consistently oriented shell")
            # The reader returns oriented loops. A reflected body transform flips them.
            if determinant < 0:
                rings = [ring[::-1] for ring in rings]
            yield rings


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


def _catalogue_material(model, reference, record, log):
    from material_catalogue_store import _SCALAR

    material = model.create_entity("IfcMaterial", Name=record.material)
    evidence = [
        _property(model, key, "IfcInteger" if key == "revision" else "IfcText", value)
        for key, value in reference.items()
    ]
    if record.grade:
        evidence.append(_property(model, "grade", "IfcText", record.grade))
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
        evidence.append(_property(model, f"SourceEvidence{index}", "IfcText",
                                  " | ".join(part for part in parts if part)))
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
    _material_properties(model, material, "CADToolsMaterialCatalogue", evidence)
    groups, legacy, derived = {}, {}, []
    if not values:
        return material, derived
    basis = [
        model.create_entity("IfcSIUnit", UnitType="MASSUNIT", Prefix="KILO", Name="GRAM"),
        model.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Name="METRE"),
        model.create_entity("IfcSIUnit", UnitType="TIMEUNIT", Name="SECOND"),
        model.create_entity("IfcSIUnit", UnitType="THERMODYNAMICTEMPERATUREUNIT", Name="KELVIN"),
    ]
    for key, numbers in values.items():
        group, old_type, name, measure, unit_type, _, exponents = _PHYSICAL_PROPERTIES[key]
        if len(numbers) != 1:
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


def _model(schema, doc, solid, reference, record, metres_per_unit, log):
    import ifcopenshell
    from ifcopenshell.guid import new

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
    for rings in _bodies(solid):
        points = {point: model.create_entity("IfcCartesianPoint", point)
                  for point in dict.fromkeys(point for ring in rings for point in ring)}
        faces = [model.create_entity("IfcFace", Bounds=[model.create_entity(
            "IfcFaceOuterBound", Orientation=True, Bound=model.create_entity(
                "IfcPolyLoop", Polygon=[points[point] for point in ring]
            )
        )]) for ring in rings]
        solids.append(model.create_entity("IfcFacetedBrep", Outer=model.create_entity("IfcClosedShell", CfsFaces=faces)))
    representation = model.create_entity(
        "IfcShapeRepresentation", ContextOfItems=context, RepresentationIdentifier="Body",
        RepresentationType="Brep", Items=solids,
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
