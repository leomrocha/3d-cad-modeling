# Review and edit thermal zones

## IFC room and zone selection

1. Open the authored IFC4 or IFC4X3 building model. Resolve the requested `IfcSpace` occurrences by GlobalId and check their room purpose. Inspect `room_zone_memberships(model, room_ids)` to review rooms and their existing zones without changing the model. Include each zone's GlobalId, name and native class. A zone may serve a purpose other than thermal zoning.
2. For default assignment, pass the confirmed rooms to the translator's **Create provisional thermal zones from IFC rooms** operation. Read the zone IDs, creation flag and conflict for each room. Repeat assignment preserves existing memberships, including a user's grouped or split zone.
3. To define a named zone for selected rooms, group rooms into an existing zone, or split selected rooms into another zone, use **Group and split IFC room zones**. Supply the selected room and source membership relationship IDs and the destination zone ID or requested new name. Re-read all affected rooms after editing. A room in a legacy nested thermal group needs review of its inherited memberships before moving it.
4. Select a zone by GlobalId in the open model. Call `related_room_features(model, zone_ids=[zone_id])`. Each result contains the source room or spatial zone and the `(feature, relationship)` pairs. Select the zone itself and the distinct feature occurrences by GlobalId in the authoring application. Retain every room and relationship ID for inspection even when the same feature occurs on both sides. Include authored walls, floor slabs, ceiling coverings, roofs and overhangs when the source relationships identify them. Read the occurrence class, predefined type and name for its role. A feature shown near a room requires an authored association before this operation can select it by zone.
5. For a shared element, use **Read thermal assignments on each side of an IFC wall**. If the operation requires one direct element assignment and more than one room zone is possible, present the element ID and each boundary, room and zone ID for selection. Apply `assign_model_element_thermal_zone` to the chosen existing thermal spatial zone. Preserve both room boundaries.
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
