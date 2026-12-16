"""Ifc materials operations."""
from __future__ import annotations
from datetime import date
from collections import defaultdict
import json
import math
import re
from dataclasses import replace


def _material_relations(obj):
    return [relation for relation in obj.HasAssociations if relation.is_a("IfcRelAssociatesMaterial")]


def read_model_construction(model, global_id):
    """Return the native material-assignment owner and relationship, without editing the model."""
    if __package__:
        from .ifc_architecture import _ifc_objects_by_id
    else:
        from ifc_architecture import _ifc_objects_by_id
    if model.schema == "IFC2X3":
        raise ValueError("IFC construction inspection requires IFC4 or IFC4X3")
    element, = _ifc_objects_by_id(model, (global_id,), ("IfcElement", "IfcElementType"))
    assignments = [(element, relation) for relation in _material_relations(element)]
    if not assignments:
        assignments = [(link.RelatingType, relation) for link in getattr(element, "IsTypedBy", ())
                       for relation in _material_relations(link.RelatingType)]
    if len(assignments) > 1:
        raise ValueError(f"IFC object {global_id} has multiple material assignments")
    return assignments[0] if assignments else (None, None)


def assign_catalogue_material(model, global_id, *, catalogue_directory,
                              source_id, release, resource_id, source_record_id, revision):
    """Assign the first reviewed catalogue material to an existing IFC product."""
    if __package__:
        from .ifc_architecture import _ifc_objects_by_id
    else:
        from ifc_architecture import _ifc_objects_by_id
    from ifcopenshell.guid import new
    from material_catalogue_store import resolve_reviewed_material

    if __package__:
        from .ifc_dxf import _catalogue_material, _matches_catalogue_material
    else:
        from ifc_dxf import _catalogue_material, _matches_catalogue_material

    if model.schema == "IFC2X3":
        raise ValueError("IFC2X3 assignment requires existing project material units and an authoring owner")
    product, = _ifc_objects_by_id(model, (global_id,), ("IfcElement", "IfcStructuralMember", "IfcPort"))
    if product.is_a("IfcFeatureElementSubtraction") or product.is_a("IfcVirtualElement"):
        raise ValueError(f"{product.is_a()} cannot have an IFC material association")
    if any(_material_relations(relation.RelatingType) for relation in product.IsTypedBy):
        raise ValueError(f"IFC product {global_id} inherits a material from its type")
    reference, record = resolve_reviewed_material(catalogue_directory, {
        "source_id": source_id, "release": release, "resource_id": resource_id,
        "source_record_id": source_record_id, "revision": revision,
    })
    relations = _material_relations(product)
    if relations:
        if len(relations) == 1 and _matches_catalogue_material(relations[0].RelatingMaterial, reference, record):
            return relations[0].RelatingMaterial
        raise ValueError(f"IFC product {global_id} already has a material assignment "
                         "and its data differ from the reviewed catalogue material")
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        material, _ = _catalogue_material(model, reference, record)
        model.create_entity("IfcRelAssociatesMaterial", GlobalId=new(),
                            RelatedObjects=[product], RelatingMaterial=material)
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return material


def _reference_material_library(model, material, reference, record, source, resource, entry=None):
    if entry is None:
        publisher = (model.create_entity("IfcOrganization", Name=source.publisher)
                     if source.publisher else None)
        library = model.create_entity("IfcLibraryInformation", Name=source.title,
                                      Version=reference["release"], Publisher=publisher)
        entry = model.create_entity("IfcLibraryReference", Identification=reference["source_record_id"],
                                    Name=record.material, Location=resource.url, ReferencedLibrary=library)
    model.create_entity("IfcExternalReferenceRelationship", RelatingReference=entry,
                        RelatedResourceObjects=[material])


def _missing_model_material_publications(material, record):
    expected = {}
    for value in record.values:
        locator = value.source_locator
        title, url, filename = locator.publication_title, locator.url, locator.filename
        identification = url or filename or title
        if identification:
            fields = (identification, title or filename or url, url)
            expected.setdefault(fields, {})[locator.location] = None

    links = material.HasExternalReferences if material is not None else ()
    citations = [link.RelatingReference for link in links if link.RelatingReference.is_a("IfcDocumentReference")]
    missing = []
    for fields, locations in expected.items():
        identification, _, url = fields
        documents = set()
        present = defaultdict(set)
        for citation in citations:
            document = citation.ReferencedDocument
            if document is None:
                if url and citation.Location == url and citation.Identification in locations:
                    raise ValueError(f"IFC material has a conflicting publication reference for {identification!r}")
                continue
            current = (document.Identification, document.Name, document.Location)
            if current == fields:
                documents.add(document)
                location = citation.Identification
                if location in locations:
                    present[location].add(citation)
                    if len(present[location]) > 1:
                        raise ValueError(f"IFC material has ambiguous publication references at {location!r}")
            elif (document.Identification == identification or (url and document.Location == url)) and (
                citation.Identification in locations and citation.Identification not in expected.get(current, ())
            ):
                raise ValueError(f"IFC material has a conflicting publication reference for {identification!r}")
        unlinked = [location for location in locations if location not in present]
        if unlinked:
            if len(documents) > 1:
                raise ValueError(f"IFC material has ambiguous publication documents for {identification!r}")
            missing.append((fields, next(iter(documents), None), unlinked))
    return missing


def _reference_material_publications(model, material, missing, observations):
    observation_links = {link.RelatingReference for observation in observations
                         for link in observation.HasExternalReferences
                         if link.RelatingReference.is_a("IfcDocumentReference")}
    for fields, document, locations in missing:
        matching = defaultdict(set)
        for citation in observation_links:
            source = citation.ReferencedDocument
            if source is not None and (source.Identification, source.Name, source.Location) == fields:
                matching[citation.Identification].add(citation)
        for location in locations:
            references = matching[location]
            if len(references) > 1:
                raise ValueError(f"IFC material has ambiguous publication references at {location!r}")
            if references:
                citation, = references
            else:
                if document is None:
                    identification, name, url = fields
                    document = model.create_entity("IfcDocumentInformation", Identification=identification,
                                                   Name=name, Location=url)
                citation = model.create_entity("IfcDocumentReference", Identification=location,
                                               ReferencedDocument=document)
            model.create_entity("IfcExternalReferenceRelationship", RelatingReference=citation,
                                RelatedResourceObjects=[material])


def _has_model_material_source(material, reference, source, resource):
    matches = []
    for link in material.HasExternalReferences:
        entry = link.RelatingReference
        if not entry.is_a("IfcLibraryReference"):
            continue
        library = entry.ReferencedLibrary
        same_library = library is not None and library.Name == source.title
        same_resource = entry.Location == resource.url
        if same_library or same_resource:
            matches.append(same_library and same_resource and library.Version == reference["release"]
                           and entry.Identification == reference["source_record_id"])
    if matches and matches != [True]:
        raise ValueError("IFC material has a conflicting catalogue source reference")
    return bool(matches)


def _observation_interval(model, value):
    if __package__:
        from .ifc_architecture import _MATERIAL_INTERVAL
    else:
        from ifc_architecture import _MATERIAL_INTERVAL
    literal = value.original_value
    match = _MATERIAL_INTERVAL.fullmatch(literal) if literal is not None else None
    if match is None:
        return None
    lower, upper = map(float, match.groups())
    if not math.isfinite(lower) or not math.isfinite(upper) or lower > upper:
        return None
    kind, unit = "IfcReal", None
    temperature_unit = {"K": "KELVIN", "°C": "DEGREE_CELSIUS"}.get(value.original_unit)
    if temperature_unit:
        kind = "IfcThermodynamicTemperatureMeasure"
        unit = model.create_entity("IfcSIUnit", UnitType="THERMODYNAMICTEMPERATUREUNIT", Name=temperature_unit)
    return model.create_entity("IfcPropertyBoundedValue", Name="Original value bounds", Unit=unit,
                               LowerBoundValue=model.create_entity(kind, lower),
                               UpperBoundValue=model.create_entity(kind, upper))


def _spectral_observation_properties(model, value):
    if value.original_value is None:
        return []
    axes = [literal for name, literal in value.conditions if name == "Wavelength axis (nm)"]
    if len(axes) != 1:
        return []
    try:
        wavelengths, samples = json.loads(axes[0]), json.loads(value.original_value)
        if (not isinstance(wavelengths, list) or not isinstance(samples, list)
                or any(type(wavelength) not in (int, float) for wavelength in wavelengths)
                or any(sample is not None and not isinstance(sample, str) for sample in samples)):
            return []
        rows = list(zip(wavelengths, samples, strict=True))
        wavelengths = [float(wavelength) for wavelength, _ in rows]
        numbers = [None if sample is None else float(sample) for _, sample in rows]
    except (ValueError, TypeError, OverflowError):
        return []  # Preserve other or malformed source data as exact literals.
    if (not all(math.isfinite(wavelength) and wavelength > 0 for wavelength in wavelengths)
            or len(set(wavelengths)) != len(wavelengths)
            or not all(sample is None or math.isfinite(sample) for sample in numbers)):
        return []
    available = [(wavelength, number) for wavelength, number in zip(wavelengths, numbers, strict=True)
                 if number is not None]
    absent = [wavelength for wavelength, number in zip(wavelengths, numbers, strict=True) if number is None]
    if not available and not absent:
        return []
    nanometre = model.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Prefix="NANO", Name="METRE")
    properties = []
    if available:
        units = {}
        if value.original_unit == "sr⁻¹":
            steradian = model.create_entity("IfcSIUnit", UnitType="SOLIDANGLEUNIT", Name="STERADIAN")
            reciprocal = model.create_entity("IfcDerivedUnitElement", Unit=steradian, Exponent=-1)
            units["DefinedUnit"] = model.create_entity("IfcDerivedUnit", Elements=[reciprocal],
                                                      UnitType="USERDEFINED", UserDefinedType="inverse solid angle")
        properties.append(model.create_entity(
            "IfcPropertyTableValue", Name="Measured wavelength pairs", DefiningUnit=nanometre,
            DefiningValues=[model.create_entity("IfcLengthMeasure", wavelength) for wavelength, _ in available],
            DefinedValues=[model.create_entity("IfcReal", number) for _, number in available], **units,
        ))
    if absent:
        properties.append(model.create_entity(
            "IfcPropertyListValue", Name="Unavailable wavelengths", Unit=nanometre,
            ListValues=[model.create_entity("IfcLengthMeasure", wavelength) for wavelength in absent],
        ))
    return properties


def _model_observation_properties(model, record):
    def single(name, literal, kind="IfcText"):
        return model.create_entity("IfcPropertySingleValue", Name=name,
                                   NominalValue=model.create_entity(kind, literal))

    observations = []
    for index, value in enumerate(record.values, start=1):
        locator = value.source_locator
        literals = (
            ("Property identifier", value.property_id), ("Property name", value.property_name),
            ("Evidence status", value.evidence_status), ("Original value", value.original_value),
            ("Original unit", value.original_unit), ("Normalized unit", value.normalized_unit),
            ("Source location", locator.location), ("Source filename", locator.filename),
            ("Source SHA-256", locator.artifact_sha256), ("Publication title", locator.publication_title),
            ("Source URL", locator.url),
        )
        properties = [single(name, literal) for name, literal in literals if literal is not None]
        if value.normalized_value is not None:
            properties.append(single("Normalized value", value.normalized_value, "IfcReal"))
        for number, (name, literal) in enumerate(value.conditions, start=1):
            fields = [single("Name", name), single("Value", literal)]
            if name.casefold() in {"date", "measurement date"} and re.fullmatch(r"\d{4}-\d{2}-\d{2}", literal):
                try:
                    parsed = date.fromisoformat(literal)
                except ValueError:
                    pass
                else:
                    fields.append(single("Date", parsed.isoformat(), "IfcDate"))
            properties.append(model.create_entity("IfcComplexProperty", Name=f"Condition {number}",
                                                  UsageName="Source condition", HasProperties=fields))
        spectral = _spectral_observation_properties(model, value)
        if spectral:
            properties.extend(spectral)
        elif not any(name == "Wavelength axis (nm)" for name, _ in value.conditions):
            interval = _observation_interval(model, value)
            if interval is not None:
                properties.append(interval)
        observations.append(model.create_entity("IfcComplexProperty", Name=f"Observation {index}",
                                                UsageName="Catalogue observation", HasProperties=properties))
    return observations


def _reviewed_observation_source(value, reference, source, resource):
    locator = value.source_locator
    identification = locator.url or locator.filename or locator.publication_title
    if identification:
        name = locator.publication_title or locator.filename or locator.url
        return "publication", identification, locator.url, name, locator.location
    return "catalogue", source.title, resource.url, reference["release"], reference["source_record_id"]


def _ifc_observation_source(reference):
    if reference.is_a("IfcDocumentReference"):
        document = reference.ReferencedDocument
        if document is None:
            return "publication", None, reference.Location, None, reference.Identification
        return "publication", document.Identification, document.Location, document.Name, reference.Identification
    if reference.is_a("IfcLibraryReference"):
        library = reference.ReferencedLibrary
        return ("catalogue", library.Name if library is not None else None, reference.Location,
                library.Version if library is not None else None, reference.Identification)
    return None


def _existing_observation_source(observation, expected):
    exact = []
    for link in observation.HasExternalReferences:
        reference = link.RelatingReference
        actual = _ifc_observation_source(reference)
        if actual == expected:
            exact.append(reference)
        elif actual is not None and actual[0] == expected[0] and any(
            recorded is not None and recorded == wanted for recorded, wanted in zip(actual[1:3], expected[1:3])
        ):
            raise ValueError(f"IFC {observation.Name} has a competing source reference")
    if len(exact) > 1:
        raise ValueError(f"IFC {observation.Name} has duplicate exact source references")
    return exact[0] if exact else None


def _observation_source_references(material, expected_sources):
    indexed = defaultdict(set)
    for relation in material.HasExternalReferences:
        reference = relation.RelatingReference
        identity = _ifc_observation_source(reference)
        if identity is not None:
            indexed[identity].add(reference)
    for expected in expected_sources:
        candidates = indexed[expected]
        if len(candidates) != 1:
            raise ValueError(f"IFC material source reference is ambiguous for record or location {expected[-1]!r}")
        yield next(iter(candidates))


def _observation_data(entity):
    def order_properties(info):
        if isinstance(info, dict) and "HasProperties" in info:
            info["HasProperties"] = tuple(sorted(
                (order_properties(item) for item in info["HasProperties"]), key=lambda item: item["Name"],
            ))
        return info

    return order_properties(entity.get_info(recursive=True, include_identifier=False))


def _existing_model_material_observations(material, record):
    if __package__:
        from .ifc_architecture import _MATERIAL_OBSERVATIONS
    else:
        from ifc_architecture import _MATERIAL_OBSERVATIONS
    import ifcopenshell

    if material is None:
        return ()
    groups = [group for group in material.HasProperties if group.Name == _MATERIAL_OBSERVATIONS]
    if not groups:
        return ()
    expected_model = ifcopenshell.file(schema=material.file.schema_identifier)
    expected = {observation.Name: _observation_data(observation)
                for observation in _model_observation_properties(expected_model, record)}
    if len(groups) != 1:
        raise ValueError("IFC material has competing catalogue observation groups")
    properties = groups[0].Properties
    actual = {prop.Name: prop for prop in properties}
    if len(actual) != len(properties) or {name: _observation_data(prop) for name, prop in actual.items()} != expected:
        raise ValueError("IFC material has conflicting catalogue observations")
    return tuple(actual[name] for name in expected)


def _material_unit_dimensions_and_scale(unit, ancestors=()):
    """Resolve an IFC physical unit to SI dimensions and a multiplicative factor."""
    from ifcopenshell.util.unit import get_prefix_multiplier, get_si_dimensions

    if unit in ancestors or unit is None:
        raise ValueError("Incomplete or circular IFC material unit")
    ancestors = (*ancestors, unit)
    if unit.is_a("IfcDerivedUnit"):
        dimensions = [0] * 7
        scale = 1.0
        for element in unit.Elements:
            base, factor = _material_unit_dimensions_and_scale(element.Unit, ancestors)
            dimensions = [total + value * element.Exponent for total, value in zip(dimensions, base, strict=True)]
            scale *= factor ** element.Exponent
        return tuple(dimensions), scale
    if unit.is_a("IfcSIUnit"):
        name = unit.Name
        exponent = 2 if name.startswith("SQUARE_") else 3 if name.startswith("CUBIC_") else 1
        scale = get_prefix_multiplier(unit.Prefix) ** exponent
        if name == "GRAM":
            scale /= 1000  # IFC gram prefixes are interpreted relative to SI kilograms.
        return get_si_dimensions(name), scale
    if unit.is_a("IfcConversionBasedUnit"):
        if getattr(unit, "ConversionOffset", 0):
            raise ValueError("IFC material units require a multiplicative conversion")
        dimensions, scale = _material_unit_dimensions_and_scale(unit.ConversionFactor.UnitComponent, ancestors)
        if tuple(unit.Dimensions) != dimensions:
            raise ValueError("IFC material unit has inconsistent conversion dimensions")
        factor = unit.ConversionFactor.ValueComponent.wrappedValue
        if not math.isfinite(factor) or factor <= 0:
            raise ValueError("IFC material unit has an invalid conversion factor")
        return dimensions, scale * factor
    raise ValueError("Unsupported IFC material unit")


def _project_material_unit(model, unit_type):
    projects = model.by_type("IfcProject")
    units = [unit for project in projects if project.UnitsInContext for unit in project.UnitsInContext.Units
             if getattr(unit, "UnitType", None) == unit_type]
    if len(units) != 1:
        raise ValueError(f"Expected one applicable IFC project {unit_type}")
    return units[0]


def read_model_material_scalars(material):
    """Return standard material properties by catalogue property ID in SI units."""
    if __package__:
        from .ifc_dxf import _PHYSICAL_PROPERTIES
    else:
        from ifc_dxf import _PHYSICAL_PROPERTIES

    definitions = {(group, name): (key, measure, unit_type, (length, mass, time, 0, temperature, 0, 0))
                   for key, (group, _, name, measure, unit_type, _, (mass, length, time, temperature))
                   in _PHYSICAL_PROPERTIES.items()}
    result = {}
    for group in material.HasProperties:
        for prop in group.Properties:
            defined = definitions.get((group.Name, prop.Name))
            if defined is None:
                continue
            key, measure, unit_type, expected_dimensions = defined
            if key in result:
                raise ValueError(f"IFC material has competing {prop.Name} properties")
            value = prop.NominalValue if prop.is_a("IfcPropertySingleValue") else None
            if value is None or not value.is_a(measure):
                raise ValueError(f"IFC material {prop.Name} must use {measure}")
            try:
                unit = prop.Unit or _project_material_unit(material.file, unit_type)
                dimensions, factor = _material_unit_dimensions_and_scale(unit)
            except (TypeError, ValueError, ArithmeticError) as exc:
                raise ValueError(f"Cannot resolve the unit of IFC material {prop.Name}: {exc}") from exc
            if dimensions != expected_dimensions or not math.isfinite(factor) or factor <= 0:
                raise ValueError(f"IFC material {prop.Name} has an invalid unit dimension or scale")
            number = value.wrappedValue * factor
            if not math.isfinite(number):
                raise ValueError(f"IFC material {prop.Name} has a non-finite scalar")
            result[key] = number
    return result


def _model_scalar_record(record):
    # Keep every observation on the model. Exclude a source-marked conflict from scalar promotion.
    conflicts = {
        value.property_id for value in record.values
        if "conflict" in value.evidence_status.casefold()
        or any(name == "Modelica source conflict" for name, _ in value.conditions)
    }
    if not conflicts:
        return record
    return replace(record, values=tuple(value for value in record.values if value.property_id not in conflicts))


def _matches_model_catalogue_material(material, reference, record, has_observations):
    if __package__:
        from . import ifc_dxf
    else:
        import ifc_dxf

    if material.Name != record.material:
        return False
    schema = material.file.schema_identifier
    evidence, _ = ifc_dxf._catalogue_property_data(reference, record)
    identity = {name: (kind, literal, None, ()) for name, (kind, literal) in evidence.items()
                if not has_observations or name in reference or name == "grade"}
    actual = {}
    for group in material.HasProperties:
        if group.Name != ifc_dxf._CATALOGUE_PROPERTIES:
            continue
        for prop in group.Properties:
            if prop.Name not in identity:
                continue
            if prop.Name in actual:
                return False
            actual[prop.Name] = prop
    if actual.keys() != identity.keys() or any(
        not ifc_dxf._matches_material_property(actual[name], typed, schema) for name, typed in identity.items()
    ):
        return False

    _, values = ifc_dxf._catalogue_property_data(reference, _model_scalar_record(record))
    expected = {key: next(iter(numbers)) for key, numbers in values.items() if len(numbers) == 1}
    scalars = read_model_material_scalars(material)
    return scalars.keys() == expected.keys() and all(
        math.isclose(scalars[key], number, rel_tol=1e-14) for key, number in expected.items()
    )


def assign_model_catalogue_material(model, global_id, *, catalogue_directory,
                                    source_id, release, resource_id, source_record_id, revision=None):
    """Assign a reviewed material to an authored occurrence or element type."""
    if __package__:
        from .ifc_architecture import _MATERIAL_OBSERVATIONS, _ifc_objects_by_id
    else:
        from ifc_architecture import _MATERIAL_OBSERVATIONS, _ifc_objects_by_id
    from ifcopenshell.guid import new
    from material_catalogue_store import resolve_reviewed_material
    from material_catalogue import load_catalogue

    if __package__:
        from .ifc_dxf import _CATALOGUE_PROPERTIES, _catalogue_material
    else:
        from ifc_dxf import _CATALOGUE_PROPERTIES, _catalogue_material

    if model.schema == "IFC2X3":
        raise ValueError("IFC model material authoring requires IFC4 or IFC4X3")
    if revision is None:
        raise ValueError("Specify the exact reviewed catalogue revision")
    product, = _ifc_objects_by_id(model, (global_id,), (
        "IfcElement", "IfcStructuralMember", "IfcPort", "IfcElementType",
    ))
    if product.is_a("IfcFeatureElementSubtraction") or product.is_a("IfcVirtualElement"):
        raise ValueError(f"{product.is_a()} cannot have an IFC material association")
    relations = _material_relations(product)
    if not relations and any(_material_relations(link.RelatingType) for link in getattr(product, "IsTypedBy", ())):
        raise ValueError(f"IFC product {global_id} inherits a material from its type")
    reference, record = resolve_reviewed_material(catalogue_directory, {
        "source_id": source_id, "release": release, "resource_id": resource_id,
        "source_record_id": source_record_id, "revision": revision,
    })
    catalogue = load_catalogue()
    source = catalogue.get_source(source_id)
    resource = catalogue.get_resource(source_id, resource_id)
    material = None
    has_library = False
    observations = ()
    if relations:
        selected = relations[0].RelatingMaterial if len(relations) == 1 else None
        if selected is not None and selected.is_a("IfcMaterial"):
            material = selected
        has_observations = material is not None and any(group.Name == _MATERIAL_OBSERVATIONS
                                                        for group in material.HasProperties)
        if material is None or not _matches_model_catalogue_material(material, reference, record, has_observations):
            raise ValueError(f"IFC object {global_id} already has a material assignment "
                             "that differs from the reviewed catalogue material")
        observations = _existing_model_material_observations(material, record)
        has_library = _has_model_material_source(material, reference, source, resource)
    missing_publications = _missing_model_material_publications(material, record)
    missing_observations = bool(record.values and not observations)
    sources = [_reviewed_observation_source(value, reference, source, resource) for value in record.values]
    linked = ([_existing_observation_source(observation, expected)
               for observation, expected in zip(observations, sources, strict=True)]
              if observations else [None] * len(sources))
    reusable_entries = {entry for entry in linked if entry is not None and entry.is_a("IfcLibraryReference")}
    if not has_library and len(reusable_entries) > 1:
        raise ValueError("IFC material observations have ambiguous catalogue references")
    if has_library and not missing_publications and not missing_observations and all(linked):
        return material
    if relations and (len(relations[0].RelatedObjects) != 1 or any(
        link != relations[0] and not link.is_a("IfcMaterialProperties")
        and not link.is_a("IfcExternalReferenceRelationship") for link in model.get_inverse(material)
    )):
        raise ValueError(f"IFC object {global_id} shares a material with missing source references")
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        if material is None:
            material, _ = _catalogue_material(model, reference, _model_scalar_record(record))
            evidence, = (group for group in material.HasProperties if group.Name == _CATALOGUE_PROPERTIES)
            flattened = [prop for prop in evidence.Properties if prop.Name not in reference and prop.Name != "grade"]
            evidence.Properties = [prop for prop in evidence.Properties if prop not in flattened]
            for prop in flattened:
                model.remove(prop)
            model.create_entity("IfcRelAssociatesMaterial", GlobalId=new(),
                                RelatedObjects=[product], RelatingMaterial=material)
        if not has_library:
            _reference_material_library(model, material, reference, record, source, resource,
                                        next(iter(reusable_entries), None))
        _reference_material_publications(model, material, missing_publications, observations)
        if missing_observations:
            observations = _model_observation_properties(model, record)
            model.create_entity("IfcMaterialProperties", Name=_MATERIAL_OBSERVATIONS,
                                Material=material, Properties=observations)
        references = _observation_source_references(material, sources)
        for observation, existing, expected in zip(observations, linked, references, strict=True):
            if existing is None:
                model.create_entity("IfcExternalReferenceRelationship", RelatingReference=expected,
                                    RelatedResourceObjects=[observation])
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return material
