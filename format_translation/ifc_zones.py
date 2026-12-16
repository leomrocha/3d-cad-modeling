"""Ifc zones operations."""
from __future__ import annotations
from collections import defaultdict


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
    if __package__:
        from .ifc_architecture import _identity, _ifc_objects_by_id, _room_zones, _thermal_references
    else:
        from ifc_architecture import _identity, _ifc_objects_by_id, _room_zones, _thermal_references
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
    if __package__:
        from .ifc_architecture import _identity, _ifc_objects_by_id
    else:
        from ifc_architecture import _identity, _ifc_objects_by_id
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
    if __package__:
        from .ifc_architecture import _ifc_objects_by_id, _is_thermal_zone
    else:
        from ifc_architecture import _ifc_objects_by_id, _is_thermal_zone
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
    if __package__:
        from .ifc_architecture import _ifc_objects_by_id
    else:
        from ifc_architecture import _ifc_objects_by_id
    if model.schema not in ("IFC4", "IFC4X3"):
        raise ValueError("Thermal room assignment requires an IFC4 or IFC4X3 model")
    rooms = tuple(_ifc_objects_by_id(model, room_ids, "IfcSpace"))
    for room in rooms:
        if room.PredefinedType in ("GFA", "EXTERNAL"):
            raise ValueError(f"{room.GlobalId} is an {room.PredefinedType} space, expected a room")
    return rooms


def _model_room_thermal_zones(model, room, excluded=()):
    if __package__:
        from .ifc_architecture import _is_thermal_zone
    else:
        from ifc_architecture import _is_thermal_zone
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


def assign_model_element_thermal_zone(model, global_id, zone_global_id):
    """Set one element's direct reference to an existing native thermal zone."""
    if __package__:
        from .ifc_architecture import _add_model_zone_reference, _ifc_objects_by_id, _is_thermal_zone
    else:
        from ifc_architecture import _add_model_zone_reference, _ifc_objects_by_id, _is_thermal_zone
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
    if __package__:
        from .ifc_architecture import _add_model_zone_reference, _identity
    else:
        from ifc_architecture import _add_model_zone_reference, _identity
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
    if __package__:
        from .ifc_architecture import _add_model_zone_reference, _ifc_objects_by_id, _is_thermal_zone, _validate_ifc_name
    else:
        from ifc_architecture import _add_model_zone_reference, _ifc_objects_by_id, _is_thermal_zone, _validate_ifc_name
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
    if __package__:
        from .ifc_architecture import _identity, _ifc_objects_by_id, _model_floor_storeys, read_object_classification
    else:
        from ifc_architecture import _identity, _ifc_objects_by_id, _model_floor_storeys, read_object_classification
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
    if __package__:
        from .ifc_architecture import _PRODUCT_GROUP_QUALIFIERS, _ifc_objects_by_id
    else:
        from ifc_architecture import _PRODUCT_GROUP_QUALIFIERS, _ifc_objects_by_id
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
    if __package__:
        from .ifc_architecture import _PRODUCT_GROUP_QUALIFIERS, _ifc_objects_by_id, _validate_ifc_name
    else:
        from ifc_architecture import _PRODUCT_GROUP_QUALIFIERS, _ifc_objects_by_id, _validate_ifc_name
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
