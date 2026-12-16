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


if __package__:
    from .ifc_materials import (
        _material_relations,
        read_model_construction,
        assign_catalogue_material,
        _reference_material_library,
        _missing_model_material_publications,
        _reference_material_publications,
        _has_model_material_source,
        _observation_interval,
        _spectral_observation_properties,
        _model_observation_properties,
        _reviewed_observation_source,
        _ifc_observation_source,
        _existing_observation_source,
        _observation_source_references,
        _observation_data,
        _existing_model_material_observations,
        _material_unit_dimensions_and_scale,
        _project_material_unit,
        read_model_material_scalars,
        _model_scalar_record,
        _matches_model_catalogue_material,
        assign_model_catalogue_material,
    )
else:
    from ifc_materials import (
        _material_relations,
        read_model_construction,
        assign_catalogue_material,
        _reference_material_library,
        _missing_model_material_publications,
        _reference_material_publications,
        _has_model_material_source,
        _observation_interval,
        _spectral_observation_properties,
        _model_observation_properties,
        _reviewed_observation_source,
        _ifc_observation_source,
        _existing_observation_source,
        _observation_source_references,
        _observation_data,
        _existing_model_material_observations,
        _material_unit_dimensions_and_scale,
        _project_material_unit,
        read_model_material_scalars,
        _model_scalar_record,
        _matches_model_catalogue_material,
        assign_model_catalogue_material,
    )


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


if __package__:
    from .ifc_zones import (
        _enclosing_room_zones,
        room_zone_memberships,
        _spatial_feature_links,
        related_room_features,
        create_default_room_zones,
        _model_thermal_rooms,
        _model_room_thermal_zones,
        assign_model_element_thermal_zone,
        assign_model_room_zones,
        regroup_model_rooms,
        read_model_zone_assignment,
        _group_relationship_inverse,
        _set_group_members,
        edit_object_group,
        regroup_rooms,
    )
else:
    from ifc_zones import (
        _enclosing_room_zones,
        room_zone_memberships,
        _spatial_feature_links,
        related_room_features,
        create_default_room_zones,
        _model_thermal_rooms,
        _model_room_thermal_zones,
        assign_model_element_thermal_zone,
        assign_model_room_zones,
        regroup_model_rooms,
        read_model_zone_assignment,
        _group_relationship_inverse,
        _set_group_members,
        edit_object_group,
        regroup_rooms,
    )


def _add_model_zone_reference(model, zone, members):
    from ifcopenshell.api.owner import create_owner_history
    from ifcopenshell.guid import new

    return model.create_entity("IfcRelReferencedInSpatialStructure", GlobalId=new(),
                               OwnerHistory=create_owner_history(model),
                               RelatingStructure=zone, RelatedElements=members)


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
