# Review and edit thermal zones

## IFC room and zone selection

1. Open the authored IFC4 or IFC4X3 building model. Resolve the requested `IfcSpace` occurrences by GlobalId and check their room purpose. Use `room_zone_memberships(model, room_ids)` for direct and enclosing `IfcZone` groups and explicit thermal spatial references. For a review of every spatial-zone purpose, also inspect `model.get_inverse(room)`. Keep each `IfcRelReferencedInSpatialStructure` whose `RelatedElements` contains the room and whose `RelatingStructure` is an `IfcSpatialZone`. Report the room, relationship and zone GlobalIds, zone name and `PredefinedType`, including types such as `LIGHTING`. Report `ObjectType` for a grouped `IfcZone`. Preserve all nonthermal references during thermal edits.
2. For default assignment, pass the confirmed rooms to the translator's **Create provisional thermal zones from IFC rooms** operation. Read the zone IDs, creation flag and conflict for each room. Repeat assignment preserves existing memberships, including a user's grouped or split zone.
3. To define a named zone for selected rooms, group rooms into an existing zone, or split selected rooms into another zone, use **Group and split IFC room zones**. Supply the selected room and source membership relationship IDs and the destination zone ID or requested new name. Re-read all affected rooms after editing. A room in a legacy nested thermal group needs review of its inherited memberships before moving it.
4. Select a zone by GlobalId in the open model. Call `related_room_features(model, zone_ids=[zone_id])`. Each result contains the source room or spatial zone and the `(feature, relationship)` pairs. Select the zone itself and the distinct feature occurrences by GlobalId in the authoring application. Retain every room and relationship ID for inspection even when the same feature occurs on both sides. Include authored walls, floor slabs, ceiling coverings, roofs and overhangs when the source relationships identify them. Read the occurrence class, predefined type and name for its role. A feature shown near a room requires an authored association before this operation can select it by zone.
5. For an `IfcElement` that requires one direct thermal zone, read `read_model_zone_assignment(model, element_id)` and retain its `sides` records. Inspect `model.get_inverse(element)` for `IfcRelReferencedInSpatialStructure` relationships that include the element in `RelatedElements`. A direct thermal target must be an `IfcSpatialZone` with `PredefinedType=THERMAL`.
   1. Retain one existing direct assignment unless the author explicitly requests a change. If several direct thermal assignments exist, report their zone and relationship IDs and obtain the intended destination before replacing them.
   2. With no existing direct assignment, gather distinct eligible zone IDs from the confirmed room relationships, including each boundary side. With one eligible candidate, call `assign_model_element_thermal_zone(model, element_id, zone_id)`. With several, present the element ID and each candidate's room, zone and available boundary IDs for the author to select. With none, identify the affected element and ask for an eligible destination. A legacy `IfcZone` can supply room-side evidence but is ineligible as a direct target. Leave its memberships intact.
   3. For an explicit revision, use the same writer with the selected eligible destination. It replaces the element's other direct thermal references. Read the direct references again and verify exactly one reference to the chosen zone. Check `read_model_zone_assignment(model, element_id)["thermal_zone_global_id"]` and compare every `sides` record with the pre-edit result. Preserve both sides of a shared element.
6. Use the existing **Rename an object in an open IFC model**, **Edit membership in an IFC object group**, **Move an IFC object between presentation layers**, and **Assign an IFC object to a storey** operations on the selected identities. Edit user properties with the [object tags procedure](object-tags.md). Re-read the selected occurrences and their zone relationships and check an unaffected room or feature. Save the authored model when requested.

Use the translator package's `ifc_architecture` module in the session that holds the open model. This example returns the distinct model objects for the selected zone and retains the source relationship for each occurrence. Pass the resulting objects or GlobalIds to the active editor's selection operation.

```python
from ifc_architecture import related_room_features

zone = model.by_guid(zone_id)
links_by_source = related_room_features(model, zone_ids=[zone.GlobalId])
selection = {zone.GlobalId: zone}
for source, links in links_by_source.items():
    selection[source.GlobalId] = source
    for feature, relationship in links:
        selection[feature.GlobalId] = feature
```

## Native application routes

1. For a Bonsai IFC project, use the open native IFC model and its GlobalIds. Select linked Blender occurrences through the deployed Bonsai selection operations. Verify the selected IFC IDs in the active project.
2. In FreeCAD, inspect the existing BIM space and zone objects, membership properties and document object names. A FreeCAD BIM Space exposes `Boundaries` as an `App::PropertyLinkSubList`. Each entry identifies a boundary object and its subelements. Preserve these entries on each room and use the object’s internal `Name` for selection. In Blender, inspect the identified room objects and any authored zone collections and feature links. Use the model's existing zone membership carrier. A floor layer, object type or material alone supplies no room boundary. For user-defined zone collections, keep floor collections independent when moving room memberships.
3. In OpenSCAD or CadQuery use the existing named source occurrences and explicit room-to-zone and room-to-feature mappings where supplied. Reuse an authored zone value on repeat classification. Change the selected source entries for an explicit group or split. Select the matched occurrence IDs through the available source or host operation. Record a source-only result when the host has no native zone selection.
4. For OpenCADStudio, Archicad, Revit, AutoCAD, SketchUp or Fusion, inspect the selected deployment for a room identity, thermal-zone membership, separate room-side feature links, exact occurrence selection and editable group, layer and tag operations. Use each evidenced operation with its native identifier. If the model or deployment lacks a required relationship, identify the affected room and feature before requesting its assignment.

## Select Blender objects and read back the selection

1. On first connection identify the active document, available identity mapping, object selector, selection readback and active view layer. In a Bonsai deployment, resolve the selected IFC occurrences to their existing host objects with the operations advertised by that deployment. Confirm each reverse mapping to the same IFC GlobalId. In a Blender scene with an existing occurrence map, use its confirmed `(GlobalId, bpy.types.Object)` pairs. Object names or geometric proximity alone cannot establish that mapping.
2. Reconcile the exact IFC selection above with the host object map. Report any ID without a selectable object, including a zone represented only by a collection. Retain that zone in the IFC selection. Apply a partial viewport selection only when that subset is requested. For the requested host selection pass the mapped IDs as `requested_ids` and the confirmed object map as `host_by_id`. Run in Blender Object mode on the active view layer.

```python
import bpy

view_layer = bpy.context.view_layer
wanted = {key: host_by_id[key] for key in requested_ids}
selectable = set(bpy.context.selectable_objects)
if bpy.context.mode != 'OBJECT' or not wanted or len(set(wanted.values())) != len(wanted):
    raise ValueError('Check Object mode and distinct host occurrence mappings')
if any(obj not in selectable for obj in wanted.values()):
    raise ValueError('Check visibility and selection access on the active view layer')
for obj in bpy.context.selected_objects:
    obj.select_set(False, view_layer=view_layer)
for obj in wanted.values():
    obj.select_set(True, view_layer=view_layer)
selected = set(bpy.context.selected_objects)
if selected != set(wanted.values()):
    raise RuntimeError('Blender selection differs from the requested occurrences')
selected_ids = sorted(key for key, obj in wanted.items() if obj in selected)
```

3. Report the zone ID, selected host occurrence IDs and any IFC-only IDs separately. For another CAD host, inspect its selector schema for native identity, selection replacement and readback. Resolve each occurrence on the active document, run the advertised operation and compare the returned selection with those exact identities. Report a host-specific limitation if the deployment provides no selectable zone object or no readback operation.
