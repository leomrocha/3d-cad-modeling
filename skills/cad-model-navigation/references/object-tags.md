# Edit architectural occurrence tags

1. Confirm the occurrence identity and the source of each classification value before editing. Use the actual class, floor and existing thermal assignment where the application exposes them. For a source with text metadata, supply only values confirmed by the authoring operation. Omit a value when the source provides no evidence.
2. On creation and when classifying existing occurrences, fill missing values. Preserve existing keys and values, including an authored empty value. Use a separate edit on the selected occurrence to replace a value. Keep additional user tags as independent named properties.
3. Before moving a display layer or floor, read the exact object's assigned catalogue material. Read it again on that object after the move and after reopen. Check the target's tags and a sibling's unchanged values.

## IFC4 and IFC4X3

1. Use [the native class editor](../../cad-format-translator/references/conversion.md#name-or-classify-a-selected-object-in-an-open-ifc-model) and [the storey editor](../../cad-format-translator/references/conversion.md#assign-an-ifc-object-to-a-storey) with the selected GlobalId. Use [the presentation layer editor](../../cad-format-translator/references/conversion.md#move-an-ifc-object-between-presentation-layers) for a display-only move.
2. Read `read_object_classification(model, occurrence_id)`. A direct reference to a thermal spatial zone gives the selected element's explicit assignment. When no direct assignment exists, the query follows authored room relationships and reports ambiguity. Use `read_model_zone_assignment` to see each wall boundary, room and zone separately.
3. When an element needs an explicit assignment, choose the GlobalId of an existing `IfcSpatialZone` with `PredefinedType=THERMAL`. Apply `assign_model_element_thermal_zone` in the open model. The operation edits `IfcRelReferencedInSpatialStructure` for the element and retains room boundaries and other members. Use the separate room membership procedure when the room itself needs a zone assignment.
4. Use `edit_model_user_tags` with user-supplied names and text values. The operation writes occurrence-level `IfcPropertySingleValue` entries and isolates a shared tag property set on edit. Existing historical property values remain in the model. `type`, `level` and `thermal-zone` use the native editors above.
5. Read the tags and classification in the same model. Keep the model open for native undo and redo. Save the IFC under the requested path and reopen to verify.

```python
from ifc_architecture import (
    assign_model_element_thermal_zone, edit_model_user_tags,
    read_object_classification, read_object_tags,
)

assign_model_element_thermal_zone(model, occurrence_id, existing_thermal_zone_id)
edit_model_user_tags(model, occurrence_id, user_tags)
print(read_object_classification(model, occurrence_id))
print(read_object_tags(model, occurrence_id))
```

## FreeCAD Draft and Blender

1. Resolve FreeCAD's occurrence by its internal `Name`. Use the existing Draft layer object for a level and confirmed BIM class or author-supplied type and zone values. Where deployed BIM properties express an assignment, use those properties and read them back. For an ordinary Draft object, use text properties in the `Architectural tags` group. FreeCAD property identifiers use `TypeTag`, `LevelTag` and `ThermalZoneTag` in this procedure. Select a unique valid FreeCAD identifier for each extra user tag and keep the readable tag name in its property description when it differs.
2. In Blender, resolve the local occurrence by its object identity. Use the confirmed floor collection, source type and existing thermal assignment as inputs. Use the existing object custom property names `type`, `level` and `thermal-zone`. Enter additional user tag names as separate object custom property keys. Keep the mesh datablock and linked source object outside this edit.
3. For automatic assignment pass `fill_only=True` and the confirmed property values. For an explicit edit pass `fill_only=False` and only the selected keys. The examples take one object and a mapping of text property names to text values. Apply the FreeCAD example inside the document transaction for the requested edit and recompute before saving.

```python
def set_freecad_tags(obj, values, *, fill_only):
    for name in values:
        if name in obj.PropertiesList and (
            obj.getGroupOfProperty(name) != "Architectural tags"
            or obj.getTypeIdOfProperty(name) != "App::PropertyString"
        ):
            raise ValueError(f"{name} already belongs to another object property")
    for name, value in values.items():
        if name not in obj.PropertiesList:
            obj.addProperty("App::PropertyString", name, "Architectural tags")
        elif fill_only:
            continue
        setattr(obj, name, value)
```

```python
def set_blender_tags(obj, values, *, fill_only):
    reserved = {"CADTOOLS_MATERIAL_V1", "navigation_id"}
    for name in values:
        if name in reserved or (name in obj and not isinstance(obj[name], str)):
            raise ValueError(f"{name} already belongs to another object property")
    for name, value in values.items():
        if not fill_only or name not in obj:
            obj[name] = value
```

4. Move the floor with the [native floor procedure](floor-assignment.md). Confirm the existing reviewed material reference still belongs to the target occurrence and the source file hash is unchanged when saving a derivative.

## OpenCADStudio and connected applications

1. For OpenCADStudio, read the selected handle's `record_schema`, `records` and existing XDATA applications before writing. Use `xdata_get` for the confirmed architectural tag application. Fill missing entries during classification and update requested keys during an edit. Send the complete merged DXF code/value list as `data` with the existing `app` and one target in `handles` through the guarded `xdata_set` operation. Read the updated application again with `xdata_get`. The architectural tag application and entry layout require deployment evidence. The verified material application `CADTOOLS_MATERIAL_V1` belongs to the occurrence. Read it again after the tag edit and after using the guarded layer procedure from [floor assignment](floor-assignment.md#opencadstudio-dwg-and-dxf).
2. For Archicad, resolve the element GUID and inspect classification, home story and the assigned native Building Material. Discover writable occurrence properties for additional tags and how the host represents the thermal assignment. Check the selected element's Building Material after changing its layer.
3. For Revit, resolve the selected element and inspect category/type, its level parameter or host, and material assignment. Determine which element instance parameter is writable for each proposed user tag. Discover whether the selected element can carry an editable thermal assignment or derives it from a room or space. Apply the selected native floor operation and read the material again.
4. For AutoCAD, identify the edition and the selected entity handle. For Architecture or MEP, inspect existing native classification, project level and editable property sets on that occurrence. For base AutoCAD, inspect existing occurrence properties and entity XDATA before choosing an edit carrier. A floor-layer edit uses the actual layer table. Exact custom property and thermal assignment schemas require deployment evidence.
5. For SketchUp, resolve the selected group or component instance. Use its authored IFC classification and the confirmed native floor tag. Inspect the occurrence's active attribute schema, thermal assignment and material before editing. Verify that changes target the instance, including when its definition has multiple instances.
6. For Fusion, select the exact BRep body or direct occurrence. Read the existing chosen attribute using `attributes.itemByName`. Decode its JSON mapping, fill missing confirmed keys and keep all other entries including `CADTOOLS_MATERIAL_V1`. Change explicitly named keys for an edit and write the merged JSON through `attributes.add` with the same group and name. Read back the selected attribute. The source route uses occurrence hierarchy for floors. A native display-layer operation requires evidence from the connected host.
7. For Bonsai, select the IFC occurrence and use the native IFC class, storey and thermal relationships. Use the IFC authoring procedure above with the selected deployment's model access and transaction operations. Confirm native model readback and save/reopen before recording live coverage.
8. For each connected host, use [first-connection capability discovery](../../cad-mcp-translator/references/operations.md#bootstrap) when the selected operation or schema is absent from the saved inventory. Record the advertised write and read operations for occurrence classification, floor, thermal assignment, material and user properties before editing. Observe the actual field's owner and scope. Stop that route's write when a required carrier or edit control remains unknown.

## OpenSCAD and CadQuery source

1. For OpenSCAD, select the invocation using its existing placement ID. Where the source keeps name/value pairs for that invocation, use the function below to fill missing confirmed values in the source. Keep a single pair per name. For an explicit edit, revise the selected pair or append a new user tag to that invocation's authored list. Compare the resulting values by occurrence ID and render the same invocation to check its geometry. A CAD occurrence property editor and a catalogue material carrier require separate deployment evidence.
2. For CadQuery, locate the exact occurrence path in `model`. Store the selected node's initial values in `Assembly.metadata` using missing-key assignment, for example `node.metadata.setdefault("level", confirmed_level)`. Edit a selected key by direct assignment and place extra user tags in the same occurrence mapping. Validate the rebuilt tree from the edited source. The tested route has a single-occurrence metadata reader with an API double. A native floor-layer and catalogue material operation require deployment evidence.

```openscad
function fill_occurrence_tags(authored, confirmed) =
    concat(authored, [
        for (pair = confirmed)
            if (len([for (existing = authored) if (existing[0] == pair[0]) 1]) == 0)
                pair
    ]);
```
