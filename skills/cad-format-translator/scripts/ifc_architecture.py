"""Classify IFC objects by storey or search their existing model data."""

import argparse
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from importlib import import_module
import json
import math
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from weakref import WeakKeyDictionary


_STOREY_LAYER_PREFIX = "3dmodeling:ifc-storey:"
_PRODUCT_GROUP_QUALIFIERS = (None, "NOTDEFINED", "PRODUCT")
_OBJECT_TAG_SET = "CADToolsObjectTags"
_AUTOMATIC_TAGS = ("type", "level", "thermal-zone")
_MATERIAL_OBSERVATIONS = "Catalogue source observations"
_INTERVAL_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_MATERIAL_INTERVAL = re.compile(
    rf"\s*({_INTERVAL_NUMBER})\s*(?:to|–)\s*({_INTERVAL_NUMBER})\s*", re.IGNORECASE,
)


def _feature_hosts(product):
    for relation in getattr(product, "VoidsElements", ()):
        yield relation.RelatingBuildingElement
    for relation in getattr(product, "FillsVoids", ()):
        yield relation.RelatingOpeningElement


def _containment_path(products, *, follow_hosts=False):
    """Follow the explicit containment and decomposition paths up to a storey."""
    pending = list(products)
    visited = set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        if current.is_a("IfcBuildingStorey"):
            continue
        pending.extend(rel.RelatingStructure for rel in getattr(current, "ContainedInStructure", ()))
        for attribute in ("Decomposes", "Nests"):
            pending.extend(rel.RelatingObject for rel in getattr(current, attribute, ()))
        if follow_hosts:
            pending.extend(_feature_hosts(current))
    return visited


def _owning_storeys(product, *, path=None):
    if path is None:
        path = _containment_path((product,), follow_hosts=True)
    else:
        hosts = (host for item in path for host in _feature_hosts(item))
        path = path | _containment_path(hosts, follow_hosts=True)
    return {item for item in path if item.is_a("IfcBuildingStorey")}


def _individual_representations(model, product):
    """Yield each representation wrapper and whether it is occurrence-owned."""
    shape = product.Representation
    if shape is None:
        return
    owners = {entity for entity in model.get_inverse(shape) if entity.is_a("IfcProduct")}
    for representation in shape.Representations:
        representations_owners = {
            entity for entity in model.get_inverse(representation)
            if entity.is_a("IfcProductRepresentation") or entity.is_a("IfcRepresentationMap")
        }
        # A wrapper can be local to this object even when it uses a shared mapped item.
        yield representation, owners == {product} and representations_owners == {shape}


def _identity(entity):
    return entity.GlobalId or f"#{entity.id()}"


def _fill_name(product):
    if product.Name and product.Name.strip():
        return
    native_type = product.is_a()[3:]
    readable_type = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", native_type)
    product.Name = f"{readable_type} {_identity(product)}"


def _is_thermal_zone(zone):
    if zone.is_a("IfcZone"):
        return (zone.ObjectType or "").strip().casefold() in {"thermal", "thermal zone"}
    return zone.is_a("IfcSpatialZone") and zone.PredefinedType == "THERMAL"


def _thermal_references(model):
    references = defaultdict(set)
    for relation in model.by_type("IfcRelReferencedInSpatialStructure"):
        zone = relation.RelatingStructure
        if _is_thermal_zone(zone):
            for product in relation.RelatedElements:
                references[product].add(zone)
    return references


def _room_zones(room, references):
    return _enclosing_room_zones(room) | references.get(room, set())


def _product_thermal_zone(product, path, references, room_zones):
    explicit = references.get(product, set())
    rooms = {item for item in path if item.is_a("IfcSpace")}
    rooms.update(
        relation.RelatingSpace for relation in getattr(product, "ProvidesBoundaries", ())
        if relation.PhysicalOrVirtualBoundary == "PHYSICAL" and relation.RelatingSpace.is_a("IfcSpace")
    )
    memberships = [room_zones[room] for room in rooms]
    if explicit and product.is_a("IfcElement"):
        zones = explicit
    else:
        zones = explicit.union(*memberships)
    missing_room_zone = any(not membership for membership in memberships)
    if len(zones) > 1:
        return None, "multiple native thermal zones: " + ", ".join(sorted(map(_identity, zones)))
    if not explicit and missing_room_zone:
        return None, "a related room has no identified native thermal zone"
    if not zones:
        return None, "no native thermal zone association"
    zone, = zones
    return zone.GlobalId, None if zone.GlobalId else "native thermal zone has no GlobalId"


def _thermal_context(model):
    references = _thermal_references(model)
    room_zones = {
        room: {zone for zone in _room_zones(room, references) if _is_thermal_zone(zone)}
        for room in model.by_type("IfcSpace")
    }
    return references, room_zones


def read_object_classification(model, global_id):
    """Read an occurrence's IFC class, storey and thermal zone from the model."""
    product, = _ifc_objects_by_id(model, (global_id,), "IfcProduct")
    path = _containment_path((product,))
    storeys = _model_floor_storeys(product)
    storey = next(iter(storeys)) if len(storeys) == 1 else None
    storey_id = storey.GlobalId if storey is not None else None
    references, room_zones = _thermal_context(model)
    zone_id, zone_issue = _product_thermal_zone(product, path, references, room_zones)
    unresolved = []
    if not storey_id:
        unresolved.append(
            "owning storey has no GlobalId" if storey is not None else
            "multiple native owning storeys" if storeys else "no owning storey"
        )
    if zone_issue:
        unresolved.append(zone_issue)
    return {
        "ifc_class": product.is_a(),
        "storey_global_id": storey_id,
        "thermal_zone_global_id": zone_id,
        "unresolved": tuple(unresolved),
    }


def _property_definitions(relation):
    definition = relation.RelatingPropertyDefinition
    if definition is None:
        return ()
    if definition.is_a("IfcPropertySetDefinitionSet"):
        return definition.wrappedValue
    return (definition,)


def _tag_set(product):
    matching = []
    for relation in product.IsDefinedBy:
        if not relation.is_a("IfcRelDefinesByProperties"):
            continue
        matching.extend(item for item in _property_definitions(relation)
                        if item.is_a("IfcPropertySet") and item.Name == _OBJECT_TAG_SET)
    if len(matching) > 1:
        raise ValueError(f"{_identity(product)} has multiple {_OBJECT_TAG_SET} assignments")
    return matching[0] if matching else None


def _tag_properties(pset):
    properties = {}
    if pset is not None:
        for prop in pset.HasProperties:
            if prop.Name in properties:
                raise ValueError(f"{_OBJECT_TAG_SET} contains multiple {prop.Name!r} properties")
            properties[prop.Name] = prop
    return properties


def _tag_value(prop):
    value = prop.NominalValue
    if value is not None:
        return value.wrappedValue
    return None


def read_object_tags(model, global_id):
    """Read the selected IFC product's occurrence tags without changing the model."""
    product, = _ifc_objects_by_id(model, (global_id,), "IfcProduct")
    return {
        name: _tag_value(prop)
        for name, prop in _tag_properties(_tag_set(product)).items()
        if prop.is_a("IfcPropertySingleValue")
    }


def _localize_tag_set(model, product, pset):
    """Keep edits on the selected occurrence when an authored tag set is shared."""
    from ifcopenshell.api.pset import assign_pset
    from ifcopenshell.api.root import create_entity
    from ifcopenshell.util.element import copy

    if pset is None:
        pset = create_entity(model, ifc_class="IfcPropertySet", name=_OBJECT_TAG_SET)
        assign_pset(model, [product], pset)
        return pset

    attached = {relation for relation in product.IsDefinedBy if relation.is_a("IfcRelDefinesByProperties")
                and pset in _property_definitions(relation)}
    if model.get_inverse(pset) == attached and all(rel.RelatedObjects == (product,) for rel in attached):
        return pset

    localized = copy(model, pset)
    for relation in attached:
        definitions = _property_definitions(relation)
        if relation.RelatedObjects == (product,):
            target = relation
        else:
            target = copy(model, relation)
            target.RelatedObjects = (product,)
            relation.RelatedObjects = tuple(obj for obj in relation.RelatedObjects if obj != product)
        replacements = tuple(localized if entry == pset else entry for entry in definitions)
        target.RelatingPropertyDefinition = (
            replacements[0] if len(replacements) == 1
            else model.create_entity("IfcPropertySetDefinitionSet", replacements)
        )
    return localized


def _is_text_tag_property(prop, nominal_types):
    return prop.is_a("IfcPropertySingleValue") and prop.Unit is None and (
        prop.NominalValue is None or prop.NominalValue.is_a() in nominal_types
    )


def _write_object_tags(model, product, pset, properties, values):
    from ifcopenshell.util.element import copy

    pset = _localize_tag_set(model, product, pset)
    for name, value in values.items():
        prop = properties.get(name)
        nominal_type = prop.NominalValue.is_a() if prop is not None and prop.NominalValue is not None else "IfcLabel"
        nominal = None if value is None else model.create_entity(nominal_type, value)
        if prop is None:
            properties[name] = model.create_entity("IfcPropertySingleValue", Name=name, NominalValue=nominal)
        elif len(model.get_inverse(prop)) > 1:
            prop = properties[name] = copy(model, prop)
            prop.NominalValue = nominal
        else:
            prop.NominalValue = nominal
    if pset.HasProperties != tuple(properties.values()):
        pset.HasProperties = tuple(properties.values())


def edit_object_tags(model, global_id, tags):
    """Keep the supplied tag fields used by existing single-object exporters."""
    return _edit_occurrence_tags(model, global_id, tags, exporter_fields=True)


def edit_model_user_tags(model, global_id, tags):
    """Edit free-form occurrence properties without generating classification fields."""
    if model.schema not in ("IFC4", "IFC4X3"):
        raise ValueError("Occurrence tag authoring requires an IFC4 or IFC4X3 model")
    return _edit_occurrence_tags(model, global_id, tags)


def _edit_occurrence_tags(model, global_id, tags, *, exporter_fields=False):
    """Change named occurrence tags on one open-model product as one native edit."""
    if not isinstance(tags, Mapping):
        raise TypeError("Provide IFC object tags as a mapping of names to text values")
    product, = _ifc_objects_by_id(model, (global_id,), "IfcProduct")
    pset = _tag_set(product)
    properties = _tag_properties(pset)
    nominal_types = ("IfcLabel",) if exporter_fields else ("IfcLabel", "IfcText", "IfcIdentifier")
    values = {}
    for name, value in tags.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Provide a nonblank IFC object tag name")
        if not exporter_fields and name.strip().casefold() in _AUTOMATIC_TAGS:
            raise ValueError(f"{name!r} is edited through its native IFC class or relationship")
        if not isinstance(value, str):
            raise TypeError("Provide each IFC object tag value as text")
        _validate_ifc_name(name, "IFC object tag")
        _validate_ifc_name(value, "IFC object tag value")
        prop = properties.get(name)
        if prop is not None:
            if not _is_text_tag_property(prop, nominal_types):
                expected = "an IFC label property" if exporter_fields else "a unitless IFC text property"
                raise ValueError(f"{name} tag is not {expected}")
            if _tag_value(prop) == value:
                continue
        values[name] = value

    if not values:
        return product
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")
    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        if exporter_fields:
            for name in _AUTOMATIC_TAGS:
                if name not in properties:
                    values.setdefault(name, None)
        _write_object_tags(model, product, pset, properties, values)
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return product


def classify(model):
    """Classify an open IFC model as one edit when native history is enabled."""
    if model.transaction is not None or not model.history_size:
        return _classify(model)

    model.begin_transaction()
    try:
        unresolved = _classify(model)
    except BaseException:
        model.discard_transaction()
        raise
    if model.transaction.operations:
        model.end_transaction()
    else:
        # Ending an empty transaction would clear the existing redo history.
        model.discard_transaction()
    return unresolved


def _classify(model):
    """Assign storey layers and names and report unresolved native relationships."""
    from ifcopenshell.api.layer import add_layer, assign_layer

    products = model.by_type("IfcProduct")
    references, room_zones = _thermal_context(model)
    layers = defaultdict(list)
    for layer in model.by_type("IfcPresentationLayerAssignment"):
        if layer.Identifier and layer.Identifier.startswith(_STOREY_LAYER_PREFIX):
            layers[layer.Identifier].append(layer)

    by_storey = defaultdict(list)
    unresolved = []
    for product in products:
        _fill_name(product)
        identity = _identity(product)
        path = _containment_path((product,))
        storeys = _model_floor_storeys(product)
        if product.is_a("IfcElement") or product.is_a("IfcSpace"):
            _, issue = _product_thermal_zone(product, path, references, room_zones)
            if issue:
                unresolved.append((identity, issue))
        if len(storeys) != 1:
            if not storeys and product.is_a("IfcSpatialStructureElement") and not product.is_a("IfcSpace"):
                continue
            choices = ", ".join(sorted(map(_identity, storeys)))
            reason = f"ambiguous owning storeys: {choices}" if choices else "no owning storey"
            unresolved.append((identity, reason))
            continue
        storey, = storeys
        identifier = _STOREY_LAYER_PREFIX + _identity(storey)
        if len(layers[identifier]) > 1:
            unresolved.append((identity, f"multiple layers already identify storey {_identity(storey)}"))
            continue
        if product.Representation is None or not product.Representation.Representations:
            if not product.is_a("IfcBuildingStorey"):
                unresolved.append((identity, "no representation to assign to a presentation layer"))
            continue
        for representation, individual in _individual_representations(model, product):
            if not representation.Items:
                unresolved.append((identity, f"representation #{representation.id()} has no items"))
                continue
            if not individual:
                unresolved.append((identity, f"representation #{representation.id()} is shared"))
                continue
            conflicting = any(
                layer.Identifier and layer.Identifier.startswith(_STOREY_LAYER_PREFIX)
                and layer.Identifier != identifier
                for layer in representation.LayerAssignments
            )
            if conflicting:
                unresolved.append((identity, f"representation #{representation.id()} already uses another storey layer"))
                continue
            by_storey[storey].append(representation)

    for storey, representations in by_storey.items():
        identifier = _STOREY_LAYER_PREFIX + _identity(storey)
        if layers[identifier]:
            layer, = layers[identifier]
        else:
            layer = add_layer(model, name=f"{storey.Name} ({_identity(storey)})")
            layer.Identifier = identifier
        assign_layer(model, representations, layer)
    for storey in model.by_type("IfcBuildingStorey"):
        if not by_storey.get(storey):
            unresolved.append((_identity(storey), "storey has no assignable representation for a floor layer"))
    return unresolved


def _read_model(source):
    import ifcopenshell

    try:
        return ifcopenshell.open(str(source))
    except ifcopenshell.Error as error:
        read_error = str(error)
    raise ValueError(f"Cannot read IFC: {read_error}")


def classify_file(source, target):
    """Read an IFC and write its classified derivative without replacing a file."""
    source, target = Path(source), Path(target)
    if target.suffix.lower() != ".ifc" or not target.parent.is_dir():
        raise ValueError("Provide an IFC output path in an existing directory")
    if target.exists() or target.is_symlink() or source.resolve() == target.resolve():
        raise ValueError("Provide a new, distinct IFC output path")
    model = _read_model(source)
    unresolved = _classify(model)
    with TemporaryDirectory(prefix=".ifc-storeys-", dir=target.parent) as stage:
        derivative = Path(stage) / "classified.ifc"
        model.write(str(derivative))
        os.link(derivative, target)
    return unresolved


def _layer_products(model, assignment):
    """Resolve layer items through their enclosing shape representations."""
    from ifcopenshell.util.element import get_elements_by_representation

    pending = list(assignment.AssignedItems or ())
    visited = set()
    products = set()
    while pending:
        item = pending.pop()
        if item in visited:
            continue
        visited.add(item)
        if item.is_a("IfcShapeRepresentation"):
            products.update(get_elements_by_representation(model, item))
        elif item.is_a("IfcRepresentationItem"):
            # A layer may mark a nested item such as an operand of a clipped solid.
            pending.extend(
                parent for parent in model.get_inverse(item)
                if parent.is_a("IfcRepresentationItem") or parent.is_a("IfcShapeRepresentation")
            )
    return products


def search(model, *, query=None, storey=None, layer=None, representation_type=None, within=None):
    """Find IFC products, groups or room zones and refine earlier results by GlobalId."""
    if within is None and not any(
        clue and clue.strip() for clue in (query, storey, layer, representation_type)
    ):
        raise ValueError("Provide an IFC selector, storey, layer, representation type or result GlobalIds")

    candidates = None if within is None else set(
        _ifc_objects_by_id(model, within, ("IfcProduct", "IfcGroup", "IfcZone"))
    )
    matches = candidates
    if layer is not None:
        layer_matches = set()
        for assignment in model.by_type("IfcPresentationLayerAssignment"):
            if layer in (assignment.Name, assignment.Identifier):
                layer_matches.update(_layer_products(model, assignment))
        matches = layer_matches if matches is None else matches & layer_matches

    if query and query.strip():
        from ifcopenshell.util.selector import filter_elements
        from lark.exceptions import LarkError

        # A single selector list over products can use a nonempty product base.
        # Keep the full-model base for unions and group or room-zone candidates.
        scope = matches if (
            candidates is not None and matches and "+" not in query
            and all(item.is_a("IfcProduct") for item in matches)
        ) else None
        try:
            selected = filter_elements(model, query, elements=scope)
        except LarkError as error:
            raise ValueError(f"Invalid IFC selector: {error}") from None
        matches = selected if matches is None else selected & matches

    include_groups = (
        matches is not None and storey is None and layer is None and representation_type is None
    )
    if matches is None:
        matches = model.by_type("IfcProduct")
    objects = (
        item for item in matches
        if item.is_a("IfcProduct") or (
            include_groups and (item.is_a() == "IfcGroup" or item.is_a("IfcZone"))
        )
    )
    if storey is not None:
        def matches_storey(item):
            owners = _owning_storeys(item)
            if len(owners) != 1:
                return False
            owner, = owners
            return storey in (owner.Name, owner.GlobalId)

        objects = filter(matches_storey, objects)
    if representation_type is not None:
        objects = (
            item for item in objects
            if item.Representation and any(
                rep.RepresentationType == representation_type
                for rep in item.Representation.Representations
            )
        )
    return sorted(objects, key=_identity)


class SelectedEditSession:
    """Edit one open IFC model using its native transaction and redo stacks."""

    def __init__(self, model):
        self.model = model
        self._selections = WeakKeyDictionary()

    @property
    def selection(self):
        # The host may move its native cursor between user and agent operations.
        for transaction in reversed(self.model.history):
            if transaction in self._selections:
                return self._selections[transaction][1]
        for transaction in reversed(self.model.future):
            if transaction in self._selections:
                return self._selections[transaction][0]
        return ()

    def _check_history(self):
        if not self.model.history_size or self.model.transaction is not None:
            raise ValueError("Selected editing requires enabled history and no open transaction")

    def _apply(self, selected, operation=None):
        self._check_history()
        before = self.selection
        if operation is None and selected == before:
            return self.selection
        self.model.begin_transaction()
        transaction = self.model.transaction
        try:
            if operation is not None:
                operation()
            if selected == before and not transaction.operations:
                self.model.discard_transaction()
                return self.selection
        except BaseException:
            self.model.discard_transaction()
            raise
        self.model.end_transaction()
        self._selections[transaction] = before, selected
        return selected

    def select(self, global_ids):
        objects = _ifc_objects_by_id(self.model, global_ids, ("IfcProduct", "IfcGroup"))
        return self._apply(tuple(obj.GlobalId for obj in objects))

    def refine(self, **clues):
        objects = search(self.model, within=self.selection, **clues)
        return self.select(obj.GlobalId for obj in objects)

    def edit(self, operation, *args, **kwargs):
        """Apply an architecture operation taking (model, global_id, ...) to each target."""
        if not self.selection:
            raise ValueError("Select IFC objects before editing")

        def edit_targets():
            for global_id in self.selection:
                operation(self.model, global_id, *args, **kwargs)

        return self._apply(self.selection, edit_targets)

    def group(self, group_id, relationship_id, *, remove=False):
        if not self.selection:
            raise ValueError("Select IFC products before editing group membership")
        members = {"remove_product_ids" if remove else "add_product_ids": self.selection}
        return self._apply(self.selection, lambda: edit_object_group(
            self.model, group_id, relationship_id, **members))

    def regroup_rooms(self, memberships, *, destination_zone_id=None, name=None):
        """Regroup or split exactly the selected rooms and membership relationships."""
        memberships = tuple(memberships)
        selected = self.selection
        if not selected or {room for room, relation in memberships} != set(selected):
            raise ValueError("Provide thermal membership references for exactly the selected rooms")
        return self._apply(selected, lambda: regroup_model_rooms(
            self.model, memberships, destination_zone_id=destination_zone_id, name=name))

    def undo(self):
        self._check_history()
        history = self.model.history
        if not history or history[-1] not in self._selections:
            raise ValueError("No current transaction belonging to this edit session")
        before, _ = self._selections[history[-1]]
        self.model.undo()
        return before

    def redo(self):
        self._check_history()
        future = self.model.future
        if not future or future[-1] not in self._selections:
            raise ValueError("No next transaction belonging to this edit session")
        _, after = self._selections[future[-1]]
        self.model.redo()
        return after


def _validate_ifc_name(name, label):
    if name is None:
        return
    if not isinstance(name, str):
        raise TypeError(f"Provide the {label} name as text or None to clear it")
    if "\x00" in name:
        raise ValueError(f"The {label} name contains a NUL character")
    try:
        name.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError(f"The {label} name cannot be encoded as UTF-8") from error


def rename_object(model, global_id, name):
    """Set an IFC product or room zone name using native undo and redo."""
    if not isinstance(global_id, str):
        raise TypeError("Provide the IFC product or room zone GlobalId as text")
    try:
        obj = model.by_guid(global_id)
    except RuntimeError as error:
        raise ValueError(f"No IFC product or room zone with GlobalId {global_id!r}") from error
    if obj.is_a("IfcZone"):
        label = "IFC room zone"
    elif obj.is_a("IfcProduct"):
        label = "IFC product"
    else:
        raise ValueError(f"GlobalId {global_id!r} belongs to {obj.is_a()}, "
                         "expected an IFC product or room zone")
    _validate_ifc_name(name, label)
    if obj.Name == name:
        return obj
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")
    if model.transaction is not None:
        obj.Name = name
        return obj

    model.begin_transaction()
    try:
        obj.Name = name
    except BaseException:
        model.discard_transaction()
        raise
    model.end_transaction()
    return obj


def _prepare_model_reclassification(model, product, ifc_class):
    """Validate a replacement and its references before editing the open model."""
    import ifcopenshell
    from ifcopenshell import ifcopenshell_wrapper
    from ifcopenshell.util.type import get_applicable_types
    from ifcopenshell.validate import ValidationError, assert_valid

    schema = ifcopenshell_wrapper.schema_by_name(model.schema_identifier)
    try:
        target = schema.declaration_by_name(ifc_class).as_entity()
    except RuntimeError as error:
        raise ValueError(f"{ifc_class!r} is unavailable in {model.schema_identifier}") from error
    if target is None or target.is_abstract() or not target._is("IfcElement") or not product.is_a("IfcElement"):
        raise ValueError("Reclassification requires a concrete IFC element class and an existing IFC element")

    ifc_class = target.name()
    assigned_types = {relation.RelatingType.is_a() for relation in product.IsTypedBy}
    if assigned_types.difference(get_applicable_types(ifc_class, model.schema)):
        raise ValueError(f"{ifc_class} cannot retain the selected object's assigned type")
    if ifc_class == "IfcWallStandardCase":
        # IFC4 and IFC4X3 HasMaterialLayerSetUsage count direct occurrence associations.
        layer_usages = sum(
            relation.RelatingMaterial is not None and relation.RelatingMaterial.is_a("IfcMaterialLayerSetUsage")
            for relation in _material_relations(product)
        )
        if layer_usages != 1:
            raise ValueError(f"{ifc_class} requires exactly one direct IfcMaterialLayerSetUsage")

    attributes = {attribute.name(): attribute for attribute in target.all_attributes()}
    values = {key: value for key, value in product.get_info().items()
              if key not in {"id", "type"} and value is not None}
    missing = values.keys() - attributes.keys()
    if missing:
        raise ValueError(f"{ifc_class} cannot retain IFC attributes: {', '.join(sorted(missing))}")
    prototype = ifcopenshell.create_entity(ifc_class, schema=model.schema_identifier)
    references = []
    try:
        for attribute in attributes.values():
            name = attribute.name()
            if name in values:
                assert_valid(attribute.type_of_attribute(), values[name], schema, attr=attribute)
            elif not attribute.optional():
                raise ValueError(f"{ifc_class} requires {name}; the selected object supplies no value")
        for inverse, index in dict.fromkeys(model.get_inverse(
            product, allow_duplicate=True, with_attribute_indices=True
        )):
            attribute = schema.declaration_by_name(inverse.is_a()).all_attributes()[index]
            value = inverse.walk(lambda item: item == product, lambda item: prototype, inverse[index])
            assert_valid(attribute.type_of_attribute(), value, schema, attr=attribute)
            references.append((inverse, index, value))
    except ValidationError as error:
        raise ValueError(f"{ifc_class} cannot retain the selected object's IFC data: {error}") from error
    return ifc_class, values, prototype, references


def classify_model_object(model, global_id, *, ifc_class=None, name=None):
    """Name or reclassify one occurrence in an open IFC4 or IFC4X3 model."""
    if model.schema not in ("IFC4", "IFC4X3"):
        raise ValueError("Selected-object classification requires an IFC4 or IFC4X3 model")
    if ifc_class is not None and (not isinstance(ifc_class, str) or not ifc_class.strip()):
        raise ValueError("Provide the confirmed IFC element class as text")
    _validate_ifc_name(name, "IFC product")
    if name is not None and not name.strip():
        raise ValueError("Provide a nonblank IFC product name")

    product, = _ifc_objects_by_id(model, (global_id,), "IfcProduct")
    result = read_object_classification(model, global_id)
    replacement = None
    if ifc_class is not None and product.is_a().casefold() != ifc_class.casefold():
        replacement = _prepare_model_reclassification(model, product, ifc_class)
    if replacement is None and product.Name and product.Name.strip() and name in (None, product.Name):
        return {**result, "global_id": global_id, "name": product.Name}
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        if replacement is not None:
            target, values, prototype, references = replacement
            step_id = product.id()
            model.remove(product)
            product = model.create_entity(target, id=step_id, **values)
            for inverse, index, value in references:
                inverse[index] = inverse.walk(lambda item: item == prototype, lambda item: product, value)
        if name is None:
            _fill_name(product)
        elif product.Name != name:
            product.Name = name
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return {**result, "global_id": global_id, "name": product.Name, "ifc_class": product.is_a()}


def _ifc_objects_by_id(model, global_ids, ifc_class):
    classes = (ifc_class,) if isinstance(ifc_class, str) else ifc_class
    expected = " or ".join(classes)
    objects = {}
    for global_id in global_ids:
        try:
            entity = model.by_guid(global_id)
        except RuntimeError as error:
            raise ValueError(f"No {expected} with GlobalId {global_id!r}") from error
        if not any(entity.is_a(candidate) for candidate in classes):
            raise ValueError(f"GlobalId {global_id!r} belongs to {entity.is_a()}, expected {expected}")
        objects[global_id] = entity
    return objects.values()


def _check_storey_placement(product, storey):
    placement = product.ObjectPlacement
    if placement is None:
        return
    if not placement.is_a("IfcLocalPlacement"):
        raise ValueError(f"IFC object {_identity(product)} requires a local placement for reassignment")
    if placement.ReferencedByPlacements and any(owner != product for owner in placement.PlacesObject):
        raise ValueError(f"IFC object {_identity(product)} shares a placement with dependent objects")
    for start in (placement, storey.ObjectPlacement):
        visited = set()
        relative = start
        while relative is not None:
            if not relative.is_a("IfcLocalPlacement"):
                raise ValueError(f"IFC object {_identity(product)} has a non-local placement chain")
            if relative in visited or (start != placement and relative == placement):
                raise ValueError(f"IFC object {_identity(product)} cannot use a cyclic storey placement")
            visited.add(relative)
            relative = relative.PlacementRelTo
    if storey.ObjectPlacement == placement:
        raise ValueError(f"IFC object {_identity(product)} shares the destination storey placement")


def _prepare_floor_layer(model, product, storey, previous_storeys):
    identifier = _STOREY_LAYER_PREFIX + _identity(storey)
    former = {_STOREY_LAYER_PREFIX + _identity(item) for item in previous_storeys if item != storey}
    additions, removals, unresolved = [], defaultdict(list), []
    layers = [layer for layer in model.by_type("IfcPresentationLayerAssignment") if layer.Identifier == identifier]
    if len(layers) > 1:
        raise ValueError(f"Multiple presentation layers identify storey {_identity(storey)}")
    layer = next(iter(layers), None)
    for representation, individual in _individual_representations(model, product):
        if not individual or not representation.Items:
            unresolved.append(f"representation #{representation.id()} is shared or empty")
            continue
        floor_layers = [item for item in representation.LayerAssignments
                        if (item.Identifier or "").startswith(_STOREY_LAYER_PREFIX)]
        previous = [item for item in floor_layers if item != layer]
        if len(previous) > 1 or any(item.Identifier not in former for item in previous):
            unresolved.append(f"representation #{representation.id()} has an independent floor layer assignment")
            continue
        if layer not in floor_layers:
            additions.append(representation)
        for item in previous:
            if item.is_a() != "IfcPresentationLayerAssignment" or model.get_inverse(item):
                raise ValueError(f"Presentation layer #{item.id()} must be preserved")
            removals[item].append(representation)
    if additions and layer is not None and layer.is_a() != "IfcPresentationLayerAssignment":
        raise ValueError(f"Floor layer #{layer.id()} cannot receive a representation wrapper")
    if not additions and not unresolved and not any(
        layer is not None and layer in rep.LayerAssignments
        for rep, _ in _individual_representations(model, product)
    ):
        unresolved.append("no occurrence representation for a floor display layer")
    return identifier, layer, additions, removals, unresolved


def _floor_hosts(product):
    yield from _feature_hosts(product)
    for attribute in ("ProjectsElements", "AdheresToElement"):
        for relation in getattr(product, attribute, ()):
            yield relation.RelatingElement


def _model_floor_storeys(product):
    pending = [product]
    visited = set()
    while pending:
        path = _containment_path((pending.pop(),)) - visited
        visited.update(path)
        pending.extend(host for item in path for host in _floor_hosts(item) if host not in visited)
    return {item for item in visited if item.is_a("IfcBuildingStorey")}


def _floor_dependents(product):
    pending = [product]
    seen = {product}
    while pending:
        parent = pending.pop()
        children = [child for link in getattr(parent, "ContainsElements", ()) for child in link.RelatedElements]
        children.extend(child for link in parent.IsDecomposedBy for child in link.RelatedObjects)
        children.extend(child for link in parent.IsNestedBy for child in link.RelatedObjects)
        children.extend(link.RelatedOpeningElement for link in getattr(parent, "HasOpenings", ()))
        children.extend(link.RelatedBuildingElement for link in getattr(parent, "HasFillings", ()))
        children.extend(link.RelatedFeatureElement for link in getattr(parent, "HasProjections", ()))
        children.extend(child for link in getattr(parent, "HasSurfaceFeatures", ())
                        for child in link.RelatedSurfaceFeatures)
        for child in children:
            if child in seen or not child.is_a("IfcProduct"):
                continue
            seen.add(child)
            owners = [link.RelatingStructure for link in getattr(child, "ContainedInStructure", ())]
            owners.extend(link.RelatingObject for link in (*child.Decomposes, *child.Nests))
            owners.extend(_floor_hosts(child))
            if set(owners) == {parent}:
                pending.append(child)
                yield child


def assign_model_storey(model, global_id, storey_global_id):
    """Assign the selected model occurrence and report its native storey and display layer."""
    from ifcopenshell.api.aggregate import assign_object
    from ifcopenshell.api.layer import add_layer, assign_layer, unassign_layer
    from ifcopenshell.api.spatial import assign_container

    if model.schema == "IFC2X3":
        raise ValueError("IFC model storey assignment requires IFC4 or newer")
    product, = _ifc_objects_by_id(model, (global_id,), "IfcProduct")
    storey, = _ifc_objects_by_id(model, (storey_global_id,), "IfcBuildingStorey")
    space = product.is_a("IfcSpace")
    if not space and (product.is_a("IfcSpatialElement") or not hasattr(product, "ContainedInStructure")):
        raise ValueError(f"IFC product {global_id} is not eligible for storey containment")

    parents = getattr(product, "Decomposes", ())
    containers = getattr(product, "ContainedInStructure", ())
    owning = _model_floor_storeys(product)
    if len(parents) + len(containers) > 1 or len(owning) > 1:
        raise ValueError(f"IFC product {global_id} has ambiguous primary spatial assignment")
    change_storey = owning != {storey}
    if change_storey:
        if getattr(product, "Nests", ()) or any(_floor_hosts(product)) or (parents and not space):
            raise ValueError(f"IFC product {global_id} follows its existing host or decomposition")
        destination = ([rel for rel in storey.IsDecomposedBy if rel.is_a("IfcRelAggregates")]
                       if space else storey.ContainsElements)
        if len(destination) > 1:
            raise ValueError(f"IFC storey {storey_global_id} has multiple eligible assignment relationships")
        _check_storey_placement(product, storey)

    identifier, layer, additions, removals, unresolved = _prepare_floor_layer(model, product, storey, owning)
    if change_storey and owning:
        previous, = owning
        former_id = _STOREY_LAYER_PREFIX + _identity(previous)
        for child in _floor_dependents(product):
            if not any((item.Identifier or "") == former_id
                       for rep, _ in _individual_representations(model, child) for item in rep.LayerAssignments):
                continue
            _, _, child_additions, child_removals, child_issues = _prepare_floor_layer(model, child, storey, owning)
            additions.extend(child_additions)
            for former, representations in child_removals.items():
                removals[former].extend(representations)
            unresolved.extend(f"{_identity(child)}: {issue}" for issue in child_issues)
    if change_storey or additions or removals:
        if not model.history_size:
            raise ValueError("The open IFC model has undo history disabled")
        owns_transaction = model.transaction is None
        if owns_transaction:
            model.begin_transaction()
        try:
            if change_storey:
                if space:
                    assign_object(model, products=[product], relating_object=storey)
                else:
                    assign_container(model, products=[product], relating_structure=storey)
            if additions:
                if layer is None:
                    layer = add_layer(model, name=f"{storey.Name} ({_identity(storey)})")
                    layer.Identifier = identifier
                assign_layer(model, items=additions, layer=layer)
            for former, representations in removals.items():
                unassign_layer(model, items=representations, layer=former)
        except BaseException:
            if owns_transaction:
                model.discard_transaction()
            raise
        if owns_transaction:
            model.end_transaction()

    has_layer = layer is not None and any(
        layer in rep.LayerAssignments for rep, _ in _individual_representations(model, product)
    )
    return {
        "global_id": global_id,
        "storey_global_id": storey.GlobalId,
        "storey_name": storey.Name,
        "floor_layer_id": layer.id() if has_layer else None,
        "unresolved": tuple(unresolved),
    }


def _material_relations(obj):
    return [relation for relation in obj.HasAssociations if relation.is_a("IfcRelAssociatesMaterial")]


def read_model_construction(model, global_id):
    """Return the native material-assignment owner and relationship, without editing the model."""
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
    from ifcopenshell.guid import new
    from dxf_material_assignment import _resolve_reviewed_material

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
    reference, record = _resolve_reviewed_material(catalogue_directory, {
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

    return order_properties(entity.get_info_2(recursive=True, include_identifier=False))


def _existing_model_material_observations(material, record):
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
    from ifcopenshell.guid import new
    from dxf_material_assignment import _resolve_reviewed_material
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
    reference, record = _resolve_reviewed_material(catalogue_directory, {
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


def move_object_layer(model, global_id, source_layer_id, destination_layer_id):
    """Move one product's directly assigned occurrence representations between authored layers."""
    from ifcopenshell.api.layer import assign_layer, unassign_layer

    product, = _ifc_objects_by_id(model, (global_id,), "IfcProduct")
    layers = []
    for layer_id in (source_layer_id, destination_layer_id):
        if type(layer_id) is not int or layer_id <= 0:
            raise ValueError("Provide the native STEP ID of each presentation layer")
        try:
            layer = model.by_id(layer_id)
        except RuntimeError as error:
            raise ValueError(f"No presentation layer with STEP ID #{layer_id}") from error
        if not layer.is_a("IfcPresentationLayerAssignment"):
            raise ValueError(f"STEP ID #{layer_id} belongs to {layer.is_a()}, expected a presentation layer")
        if (layer.Identifier or "").startswith(_STOREY_LAYER_PREFIX):
            raise ValueError(f"Presentation layer #{layer_id} is generated from a storey")
        layers.append(layer)
    source, destination = layers
    if source == destination:
        return ()

    source_items = set(source.AssignedItems)
    moving = tuple(item for item, owned in _individual_representations(model, product)
                   if owned and item in source_items)
    if not moving:
        raise ValueError(f"IFC product {global_id} has no occurrence-owned representation "
                         f"directly assigned to layer #{source_layer_id}")
    if not source_items.difference(moving):
        raise ValueError(f"Presentation layer #{source_layer_id} requires at least one assigned item")
    if destination.is_a("IfcPresentationLayerWithStyle"):
        schema_id = model.schema_identifier
        try:
            rules = import_module(f"ifcopenshell.express.rules.{schema_id}")
        except ImportError as error:
            raise ValueError(f"IfcOpenShell could not load {schema_id} rules for "
                             f"styled presentation layer #{destination_layer_id}") from error
        # Every moving member is an IfcRepresentation. ApplicableOnlyToItems
        # permits geometric representation items and mapped items only. Check
        # whether this rule exists without invoking its generated assertion.
        if hasattr(rules, "IfcPresentationLayerWithStyle_ApplicableOnlyToItems"):
            raise ValueError(f"Styled presentation layer #{destination_layer_id} accepts only "
                             "geometric representation items and mapped items")
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        assign_layer(model, items=list(moving), layer=destination)
        unassign_layer(model, items=list(moving), layer=source)
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return moving


def _enclosing_room_zones(room):
    from ifcopenshell.util.system import get_element_zones

    pending = get_element_zones(room)
    zones = set()
    while pending:
        zone = pending.pop()
        if zone not in zones:
            zones.add(zone)
            pending.extend(get_element_zones(zone))
    return zones


def room_zone_memberships(model, room_ids):
    """Return existing grouped zones and explicit thermal spatial references for selected rooms."""
    rooms = tuple(_ifc_objects_by_id(model, room_ids, "IfcSpace"))
    if not rooms:
        return {}
    references = _thermal_references(model)
    return {
        room: tuple(sorted(_room_zones(room, references), key=_identity))
        for room in rooms
    }


def _spatial_feature_links(spatial):
    for attribute in ("ContainsElements", "ReferencesElements"):
        for relation in getattr(spatial, attribute, ()):
            yield from ((item, relation) for item in relation.RelatedElements if item.is_a("IfcProduct"))


def related_room_features(model, *, room_ids=(), zone_ids=()):
    """Return explicit (feature, relationship) pairs by room or spatial zone."""
    rooms = set(_ifc_objects_by_id(model, room_ids, "IfcSpace"))
    zone_classes = ("IfcZone", "IfcSpatialZone")
    pending = list(_ifc_objects_by_id(model, zone_ids, zone_classes))
    visited = set()
    results = {}
    while pending:
        zone = pending.pop()
        if zone in visited:
            continue
        visited.add(zone)
        if zone.is_a("IfcSpatialZone"):
            links = list(_spatial_feature_links(zone))
            results[zone] = links
            rooms.update(item for item, _ in links if item.is_a("IfcSpace"))
            continue
        for relation in zone.IsGroupedBy:
            for member in relation.RelatedObjects:
                if member.is_a("IfcSpace"):
                    rooms.add(member)
                elif any(member.is_a(candidate) for candidate in zone_classes):
                    pending.append(member)

    for room in rooms:
        features = [
            (boundary.RelatedBuildingElement, boundary)
            for boundary in room.BoundedBy if boundary.RelatedBuildingElement is not None
        ]
        features.extend(_spatial_feature_links(room))
        results[room] = features
    return {
        source: tuple(sorted(results[source], key=lambda pair: (_identity(pair[0]), _identity(pair[1]))))
        for source in sorted(results, key=_identity)
    }


def create_default_room_zones(model, room_ids, *, thermal_zone_ids=()):
    """Create one provisional IFC thermal zone for each selected room lacking one."""
    from ifcopenshell.api.group import assign_group
    from ifcopenshell.api.root import create_entity

    identified_zones = set(_ifc_objects_by_id(model, thermal_zone_ids, "IfcZone"))
    rooms = [
        room for room, zones in room_zone_memberships(model, room_ids).items()
        if not any(zone in identified_zones or _is_thermal_zone(zone) for zone in zones)
    ]
    if not rooms:
        return {}
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    created = {}
    try:
        for room in rooms:
            name = room.Name or room.LongName
            zone = create_entity(model, ifc_class="IfcZone", name=name, predefined_type="Thermal zone")
            assign_group(model, products=[room], group=zone)
            created[room] = zone
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return created


def _model_thermal_rooms(model, room_ids):
    if model.schema not in ("IFC4", "IFC4X3"):
        raise ValueError("Thermal room assignment requires an IFC4 or IFC4X3 model")
    rooms = tuple(_ifc_objects_by_id(model, room_ids, "IfcSpace"))
    for room in rooms:
        if room.PredefinedType in ("GFA", "EXTERNAL"):
            raise ValueError(f"{room.GlobalId} is an {room.PredefinedType} space, expected a room")
    return rooms


def _model_room_thermal_zones(model, room, excluded=()):
    zones = {
        relation.RelatingStructure for relation in model.get_inverse(room)
        if relation.is_a("IfcRelReferencedInSpatialStructure") and room in relation.RelatedElements
        and relation not in excluded and _is_thermal_zone(relation.RelatingStructure)
    }
    # An authored legacy group may still describe a room's thermal assignment.
    pending = [room]
    visited = set()
    while pending:
        member = pending.pop()
        if member in visited:
            continue
        visited.add(member)
        for relation in member.HasAssignments:
            if relation in excluded or not relation.is_a("IfcRelAssignsToGroup"):
                continue
            group = relation.RelatingGroup
            if group.is_a("IfcZone"):
                pending.append(group)
                if _is_thermal_zone(group):
                    zones.add(group)
    return zones


def _add_model_zone_reference(model, zone, members):
    from ifcopenshell.api.owner import create_owner_history
    from ifcopenshell.guid import new

    return model.create_entity("IfcRelReferencedInSpatialStructure", GlobalId=new(),
                               OwnerHistory=create_owner_history(model),
                               RelatingStructure=zone, RelatedElements=members)


def assign_model_element_thermal_zone(model, global_id, zone_global_id):
    """Set one element's direct reference to an existing native thermal zone."""
    if model.schema not in ("IFC4", "IFC4X3"):
        raise ValueError("Element thermal assignment requires an IFC4 or IFC4X3 model")
    element, = _ifc_objects_by_id(model, (global_id,), "IfcElement")
    zone, = _ifc_objects_by_id(model, (zone_global_id,), "IfcSpatialZone")
    if zone.PredefinedType != "THERMAL":
        raise ValueError("Select an existing IfcSpatialZone with PredefinedType THERMAL")
    current = [rel for rel in model.get_inverse(element)
               if rel.is_a("IfcRelReferencedInSpatialStructure")
               and element in rel.RelatedElements and _is_thermal_zone(rel.RelatingStructure)]
    if len(current) == 1 and current[0].RelatingStructure == zone:
        return zone
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")
    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        destination = next((rel for rel in current if rel.RelatingStructure == zone), None)
        for relation in current:
            if relation == destination:
                continue
            remaining = tuple(item for item in relation.RelatedElements if item != element)
            if remaining:
                relation.RelatedElements = remaining
            else:
                model.remove(relation)
        if destination is None:
            _add_model_zone_reference(model, zone, (element,))
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return zone


def assign_model_room_zones(model, room_ids):
    """Create default thermal spatial zones for selected rooms without a thermal assignment."""
    from ifcopenshell.api.root import create_entity

    rooms = _model_thermal_rooms(model, room_ids)
    report = {}
    unassigned = []
    for room in rooms:
        zones = tuple(sorted(map(_identity, _model_room_thermal_zones(model, room))))
        if not zones:
            unassigned.append(room)
        report[room.GlobalId] = {
            "thermal_zone_global_ids": zones,
            "created": False,
            "issue": "multiple native thermal zones" if len(zones) > 1 else None,
        }
    if not unassigned:
        return report
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        for room in unassigned:
            zone = create_entity(model, ifc_class="IfcSpatialZone", predefined_type="THERMAL",
                                 name=room.Name or room.LongName)
            _add_model_zone_reference(model, zone, [room])
            report[room.GlobalId].update(thermal_zone_global_ids=(zone.GlobalId,), created=True)
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return report


def regroup_model_rooms(model, memberships, *, destination_zone_id=None, name=None):
    """Move explicitly selected thermal memberships to a native thermal spatial zone."""
    from ifcopenshell.api.root import create_entity

    memberships = tuple(memberships)
    rooms = {room.GlobalId: room for room in _model_thermal_rooms(model, (item[0] for item in memberships))}
    destination = None
    if destination_zone_id is not None:
        destination, = _ifc_objects_by_id(model, (destination_zone_id,), "IfcSpatialZone")
        if destination.PredefinedType != "THERMAL" or name is not None:
            raise ValueError("Select an existing thermal spatial zone or supply a name for a new one")
    else:
        _validate_ifc_name(name, "IFC thermal zone")

    selected = defaultdict(set)
    removals = defaultdict(set)
    for room_id, relation_id in memberships:
        if relation_id is None:
            continue
        room = rooms[room_id]
        relation, = _ifc_objects_by_id(model, (relation_id,),
                                        ("IfcRelReferencedInSpatialStructure", "IfcRelAssignsToGroup"))
        if relation.is_a("IfcRelReferencedInSpatialStructure"):
            zone, members = relation.RelatingStructure, relation.RelatedElements
        elif relation.is_a() == "IfcRelAssignsToGroup":
            zone, members = relation.RelatingGroup, relation.RelatedObjects
        else:
            raise ValueError(f"Thermal edit preserves the factored relationship {relation_id!r}")
        if room not in members or not _is_thermal_zone(zone):
            raise ValueError(f"Room {room_id!r} has no editable thermal membership in {relation_id!r}")
        if zone != destination:
            selected[room].add(relation)
            removals[relation].add(room)

    additions = []
    for room in rooms.values():
        remaining = _model_room_thermal_zones(model, room, selected[room])
        if remaining - {destination}:
            raise ValueError(f"Room {room.GlobalId!r} has another thermal membership; select its relationship")
        if destination not in remaining:
            additions.append(room)
    if not removals and not additions:
        return destination
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        for relation, removed in removals.items():
            if relation.is_a("IfcRelReferencedInSpatialStructure"):
                remaining = [member for member in relation.RelatedElements if member not in removed]
                if remaining:
                    relation.RelatedElements = remaining
                else:
                    model.remove(relation)
            else:
                _set_group_members(model, relation, [member for member in relation.RelatedObjects
                                                     if member not in removed])
        if destination is None:
            destination = create_entity(model, ifc_class="IfcSpatialZone", predefined_type="THERMAL", name=name)
        if additions:
            _add_model_zone_reference(model, destination, additions)
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return destination


def read_model_zone_assignment(model, global_id):
    """Report a model occurrence and its native thermal assignment by room boundary."""
    if model.schema not in ("IFC4", "IFC4X3"):
        raise ValueError("Thermal assignment reporting requires an IFC4 or IFC4X3 model")
    product, = _ifc_objects_by_id(model, (global_id,), "IfcProduct")
    report = read_object_classification(model, global_id)
    storeys = _model_floor_storeys(product)
    storey_id = next(iter(storeys)).GlobalId if len(storeys) == 1 else None
    sides = []
    for boundary in getattr(product, "ProvidesBoundaries", ()):
        space = boundary.RelatingSpace
        room = space if space.is_a("IfcSpace") else None
        zone_ids = tuple(sorted(map(_identity, _model_room_thermal_zones(model, room)))) if room else ()
        placement = space.ObjectPlacement
        connection = boundary.ConnectionGeometry
        side = {
            "boundary_global_id": boundary.GlobalId,
            "room_global_id": room.GlobalId if room else None,
            "thermal_zone_global_ids": zone_ids,
            "connection_geometry_id": connection.id() if connection is not None else None,
            "room_placement_id": placement.id() if room and placement is not None else None,
            "object_placement_id": product.ObjectPlacement.id() if product.ObjectPlacement is not None else None,
            "physical_or_virtual": boundary.PhysicalOrVirtualBoundary,
            "internal_or_external": boundary.InternalOrExternalBoundary,
            "opposite_boundary_global_id": _identity(boundary.CorrespondingBoundary)
            if getattr(boundary, "CorrespondingBoundary", None) is not None else None,
            "parent_boundary_global_id": _identity(boundary.ParentBoundary)
            if getattr(boundary, "ParentBoundary", None) is not None else None,
        }
        if space.is_a("IfcExternalSpatialElement"):
            side.update(
                exterior_spatial_element_global_id=space.GlobalId,
                exterior_placement_id=placement.id() if placement is not None else None,
            )
        sides.append(side)
    # Keep one result per authored boundary, even when both rooms share a zone.
    unresolved = [issue for issue in report["unresolved"]
                  if not issue.startswith(("owning storey ", "no owning storey", "multiple native owning storeys"))]
    if not storey_id:
        unresolved.append("no unique owning storey")
    return {**report, "global_id": global_id, "name": product.Name, "storey_global_id": storey_id,
            "unresolved": tuple(unresolved),
            "sides": tuple(sorted(sides, key=lambda side: side["boundary_global_id"]))}


def _group_relationship_inverse(model, group_class):
    from ifcopenshell import schema_by_name

    declaration = schema_by_name(model.schema_identifier).declaration_by_name(group_class)
    return next(attr for attr in declaration.all_inverse_attributes() if attr.name() == "IsGroupedBy")


def _set_group_members(model, relation, members):
    from ifcopenshell.api.owner import update_owner_history

    if members:
        relation.RelatedObjects = members
        update_owner_history(model, element=relation)
    else:
        model.remove(relation)


def edit_object_group(model, group_id, relationship_id, *, add_product_ids=(), remove_product_ids=()):
    """Edit a selected IfcGroup relationship and return the group."""
    group, = _ifc_objects_by_id(model, (group_id,), "IfcGroup")
    if group.is_a() != "IfcGroup":
        raise ValueError(f"GlobalId {group_id!r} belongs to {group.is_a()}, expected IfcGroup")
    relation, = _ifc_objects_by_id(model, (relationship_id,), "IfcRelAssignsToGroup")
    if relation.RelatingGroup != group:
        raise ValueError(f"Relationship {relationship_id!r} does not belong to group {group_id!r}")

    additions = _ifc_objects_by_id(model, add_product_ids, "IfcProduct")
    removals = set(_ifc_objects_by_id(model, remove_product_ids, "IfcProduct"))
    if any(product in removals for product in additions):
        raise ValueError("A product cannot be added and removed in the same group edit")

    current = relation.RelatedObjects
    current_set = set(current)
    appended = [product for product in additions if product not in current_set]
    edited = tuple(member for member in current if member not in removals) + tuple(appended)
    if edited == current:
        return group
    if appended and getattr(relation, "RelatedObjectsType", None) not in _PRODUCT_GROUP_QUALIFIERS:
        raise ValueError(f"Relationship {relationship_id!r} has a member type that excludes IFC products")
    if not edited:
        inverse = _group_relationship_inverse(model, group.is_a())
        minimum = max(1, inverse.bound1()) if inverse.bound1() != 0 else 0
        if len(group.IsGroupedBy) - 1 < minimum:
            raise ValueError(f"{model.schema} requires a membership relationship for group {group_id}")
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        _set_group_members(model, relation, edited)
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return group


def regroup_rooms(model, memberships, *, destination_zone_id=None, name=None):
    """Move selected room memberships into an existing or newly defined IFC zone."""
    from ifcopenshell.api.group import assign_group
    from ifcopenshell.api.owner import create_owner_history, update_owner_history
    from ifcopenshell.api.root import create_entity
    from ifcopenshell.guid import new

    destination = None
    if destination_zone_id is not None:
        destination, = _ifc_objects_by_id(model, (destination_zone_id,), "IfcZone")
        if name is not None:
            raise ValueError("A zone name applies only when defining a new destination zone")
    else:
        _validate_ifc_name(name, "IFC zone")

    destination_relations = destination.IsGroupedBy if destination is not None else ()
    destination_members = {member for relation in destination_relations for member in relation.RelatedObjects}
    additions = {}
    removals = {}
    for room_id, relation_id in memberships:
        room, = _ifc_objects_by_id(model, (room_id,), "IfcSpace")
        if relation_id is not None:
            relation, = _ifc_objects_by_id(model, (relation_id,), "IfcRelAssignsToGroup")
            if not relation.RelatingGroup.is_a("IfcZone") or room not in relation.RelatedObjects:
                raise ValueError(f"Room {room_id!r} is not a member of zone relationship {relation_id!r}")
            if relation.RelatingGroup != destination:
                removals.setdefault(relation, set()).add(room)
        if room not in destination_members:
            additions[room] = None

    if not additions and not removals:
        return destination
    if not model.history_size:
        raise ValueError("The open IFC model has undo history disabled")
    remaining_members = {
        relation: [member for member in relation.RelatedObjects if member not in rooms]
        for relation, rooms in removals.items()
    }
    empty_relations = {relation for relation, members in remaining_members.items() if not members}
    compatible = next((
        rel for rel in destination_relations
        if rel.is_a() == "IfcRelAssignsToGroup"
        and getattr(rel, "RelatedObjectsType", None) in _PRODUCT_GROUP_QUALIFIERS
    ), None)
    mixed_membership = None
    if empty_relations or (additions and destination_relations and compatible is None):
        inverse = _group_relationship_inverse(model, "IfcZone")
        if inverse.bound1() != 0:
            for zone in {relation.RelatingGroup for relation in empty_relations}:
                # The IFC2X3 inverse is a single required relationship, not a set.
                minimum = max(1, inverse.bound1())
                if sum(rel not in empty_relations for rel in zone.IsGroupedBy) < minimum:
                    raise ValueError(f"{model.schema} requires a membership relationship for zone {zone.GlobalId}")
        if additions and destination_relations and compatible is None and (inverse.bound1(), inverse.bound2()) == (-1, -1):
            # The required single relationship can hold both rooms and nested zones.
            mixed_membership, = destination_relations

    owns_transaction = model.transaction is None
    if owns_transaction:
        model.begin_transaction()
    try:
        if destination is None:
            destination = create_entity(model, ifc_class="IfcZone", name=name, predefined_type="Thermal zone")
            if name == "":
                destination.Name = name
        if additions:
            if not destination_relations or compatible == destination_relations[0]:
                assign_group(model, products=list(additions), group=destination)
            else:
                # Preserve group-only and factored relationships where another relationship is allowed.
                recipient = compatible or mixed_membership
                if recipient is None:
                    model.create_entity(
                        "IfcRelAssignsToGroup", GlobalId=new(), OwnerHistory=create_owner_history(model),
                        RelatedObjects=list(additions), RelatingGroup=destination,
                    )
                else:
                    if mixed_membership is not None:
                        recipient.RelatedObjectsType = "NOTDEFINED"
                    recipient.RelatedObjects = [*recipient.RelatedObjects, *additions]
                    update_owner_history(model, element=recipient)
        for relation, remaining in remaining_members.items():
            _set_group_members(model, relation, remaining)
    except BaseException:
        if owns_transaction:
            model.discard_transaction()
        raise
    if owns_transaction:
        model.end_transaction()
    return destination


def _search_main(argv):
    parser = argparse.ArgumentParser(prog="ifc_architecture.py search", description=search.__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--query", help="native IfcOpenShell selector")
    parser.add_argument("--storey", help="exact owning storey name or GlobalId")
    parser.add_argument("--layer", help="exact presentation layer name or identifier")
    parser.add_argument("--representation-type", help="exact stored IFC shape representation type")
    parser.add_argument("--within", action="append", metavar="GLOBAL_ID",
                        help="restrict to earlier result GlobalIds (repeat for multiple)")
    options = parser.parse_args(argv)
    try:
        model = _read_model(options.source)
        matches = search(model, query=options.query, storey=options.storey, layer=options.layer,
                         representation_type=options.representation_type, within=options.within)
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        parser.exit(2, f"{error}\n")
    for obj in matches:
        print(f"{_identity(obj)}\t{obj.is_a()}\t{obj.Name or ''!r}")


def _related_main(argv):
    parser = argparse.ArgumentParser(prog="ifc_architecture.py related", description=related_room_features.__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--room", action="append", default=[], help="exact room GlobalId")
    parser.add_argument("--zone", action="append", default=[], help="exact zone GlobalId")
    options = parser.parse_args(argv)
    if not (options.room or options.zone):
        parser.error("Provide an IFC room or zone GlobalId")
    try:
        model = _read_model(options.source)
        matches = related_room_features(model, room_ids=options.room, zone_ids=options.zone)
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        parser.exit(2, f"{error}\n")
    for source, features in matches.items():
        for feature, relation in features:
            print(f"{_identity(source)}\t{_identity(feature)}\t{feature.is_a()}\t{feature.Name or ''!r}"
                  f"\t{relation.is_a()}\t{_identity(relation)}")


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "search":
        return _search_main(argv[1:])
    if argv and argv[0] == "related":
        return _related_main(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    options = parser.parse_args(argv)
    try:
        unresolved = classify_file(options.source, options.target)
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        parser.exit(2, f"{error}\n")
    print(f"Classified IFC: {options.target}")
    for identity, reason in unresolved:
        print(f"{identity}: {reason}")


if __name__ == "__main__":
    main()
