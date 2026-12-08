# Assign object names and floor layers

1. Use the existing source floor identity and occurrence identity. Prepare one entry per floor and one assignment per occurrence from the source model or confirmed instructions. Include floors that currently contain no objects. Resolve duplicate display names through the application's stable identifiers.
2. Keep the existing authored object name unless the requested edit changes it. Read the name and floor membership for the target and a sibling before and after the edit. Save and reopen the model in the same application to check persistence.

## FreeCAD Draft layers

1. Use the active FreeCAD document and resolve each occurrence from its internal `Name` with `doc.getObject`. Use the editable `Label` for the display name. Supply a readable label for each new occurrence during creation. For an existing blank label, use the internal name as the fallback.
2. Resolve existing floor layers by their internal `Name` and retain their association with the source floor identity. Create each missing layer once with `Draft.make_layer`. The Draft layer's `Group` contains the member objects. FreeCAD Draft keeps one Draft layer per object. Adding an object to another Draft layer removes it from its previous Draft layer and applies the destination layer's display properties in the GUI. Confirm such a move before applying it.
3. For an authorized initial assignment, run the following in FreeCAD's Python console or a macro. Prepare `levels` as a mapping from source floor identity to a pair of display name and existing Draft layer object or `None`. Prepare `assignments` as a mapping from internal occurrence name to source floor identity. On repeat runs supply the previously created layers by internal name. Resolve every named occurrence and every floor before starting the transaction.

```python
import FreeCAD as App
import Draft
from draftobjects.layer import get_layer

doc = App.activeDocument()
objects = {name: doc.getObject(name) for name in assignments}
if any(obj is None or assignments[name] not in levels for name, obj in objects.items()):
    raise ValueError("Check the internal object names and source floor identities")
existing_layers = [layer for _, layer in levels.values() if layer is not None]
if (len({layer.Name for layer in existing_layers}) != len(existing_layers)
        or any(layer.Document != doc or getattr(getattr(layer, "Proxy", None), "Type", None) != "Layer"
               for layer in existing_layers)):
    raise ValueError("Supply distinct Draft layers from the active document")

doc.openTransaction("Assign floor layers")
try:
    floor_layers = {}
    for floor, (label, existing) in levels.items():
        floor_layers[floor] = existing if existing is not None else Draft.make_layer(name=label)
        if floor_layers[floor] is None:
            raise RuntimeError(f"Could not create Draft layer for {floor}")
    for name, obj in objects.items():
        if not obj.Label.strip():
            obj.Label = obj.Name
        if get_layer(obj) is None:
            layer = floor_layers[assignments[name]]
            layer.Proxy.addObject(layer, obj)
    doc.recompute()
except Exception:
    doc.abortTransaction()
    raise
else:
    doc.commitTransaction()
```

4. Read `get_layer(obj)` for each occurrence. Report existing membership that differs from the proposed floor. For an authorized reassignment, select the exact `doc.getObject(internal_name)` and confirm its current layer. In a separate transaction call `destination.Proxy.addObject(destination, obj)`, recompute, and read the selected occurrence in the destination and its absence from the former layer. Rename only the selected object with `obj.Label = confirmed_name` when requested.
5. The installed FreeCAD 1.1.4 Draft API supplies `draftmake.make_layer.make_layer` and `draftobjects.layer.Layer.addObject` and `get_layer`. Read native names, membership and placement after reopening the FCStd revision.

## OpenCADStudio DWG and DXF

1. Use the entity handle in the intended drawing and space. Read `record_schema` and `records` for that entity type. For an `Insert` with an existing occurrence name attribute, find its exact index by the authored attribute tag and read the value. The OpenCADStudio record API exposes that value through `/attributes/{index}/value`. A block reference's definition name identifies the shared definition. For a bare solid, the verified native record supplies a handle and layer. A readable name for that solid requires a deployment field or a decision to use an existing metadata field intended to hold the name.
2. Read the layer table with `layers` and resolve each source floor to one layer. Where the installed release exposes `LAYER NEW <name>`, issue it once per missing floor with the agreed single-token layer name. The Layers panel provides **New** and editable layer names. Read the resulting layer names before assigning objects. When already creating required entities through `entities_create`, the command can create missing layers from the requested entity layer names.
3. Use `set_properties` for the selected entity handle. Pass an update for `/common/layer` with `expected` set to the current layer and `value` set to the confirmed destination. For a confirmed `Insert` rename, include a second update in the same call for the exact `/attributes/{index}/value`, using the expected old value and the confirmed new name. Read `records` for the selected handles, then save and reopen the owned revision. Compare the selected occurrence's layer and naming attribute, and the complete sibling record. The retained native solid check covers layer reassignment and the OpenCADStudio record API source test covers `Insert` attribute editing.

## OpenSCAD source

1. Edit the existing named module or named source entry for the selected object. Use the existing floor modules or level argument if the source defines membership that way. Place only the intended module invocation or update only its existing level binding. Keep its explicit placement unless the layout change also requests a geometric move.
2. Render the edited source with the existing invocation and check the selected and sibling geometry. A module identifier names a definition, and the source's named invocation or value can identify an occurrence. OpenSCAD's rendered solids have no editable native per-occurrence name or display layer. Source-level organization uses the model's existing code. Creating editable floor membership in a CAD model requires a route whose authored model has a layer and occurrence operation.

## Blender and Bonsai

1. In a native Blender scene resolve the object by its existing unique object name or retained occurrence identity. Read the object in the intended scene and verify the identity before editing. Set the selected occurrence's `Object.name` when requested.
2. Use one Blender Collection per source floor within the confirmed floor parent collection. Reuse an existing collection by its identity. For a missing floor, create a collection with `bpy.data.collections.new` and link it with `floor_parent.children.link`. Link an unassigned occurrence with `destination.objects.link(obj)`. During a confirmed reassignment, link the destination if needed and call `former.objects.unlink(obj)` for the confirmed former floor only. Keep other collections and compare the object's world matrix. Save and reopen the native blend file, then check `obj.users_collection` and the sibling's membership.
3. When authoring an IFC model in Bonsai, use the confirmed IFC storey and object GlobalIds. Use the open IFC authoring operations on the authorized model revision and read the result in that IFC model. Confirm how the installed Bonsai deployment refreshes the display before editing a model that it has open.

## Connected applications

1. For Archicad confirm the occurrence naming field, native story association and editable layer operation for the exact element type. The retained Archicad procedure supplies story and layer filtering for readback. For Revit confirm an editable instance naming field for the selected category and the applicable Level or host parameter. A Level parameter represents spatial assignment. If a distinct display layer is required, identify a supported layer operation for that model before equating any view or level to a layer.
2. For AutoCAD confirm the installed edition and object class. Use an existing name field or occurrence attribute supported by that object, and the native layer table and entity Layer property. For SketchUp confirm the occurrence type, then discover its instance name field and tag assignment operations. Use one editable tag per confirmed floor and keep the selected occurrence's identity distinct from names on its shared definition.
3. For Fusion use the occurrence path and stable identifier to resolve the selected body, then read or update `BRepBody.name` where the deployment permits the write. Confirm a floor assignment operation before treating a component occurrence or component folder as a floor layer. For CadQuery resolve the full assembly occurrence path. If the authored assembly already groups occurrences by floor, keep the existing named assembly structure and compare composed locations after editing. CadQuery assembly hierarchy represents grouping. A display layer requires an evidenced native layer operation.
4. When a named operation or its schema is missing, use the CAD MCP translator's **Bootstrap** procedure on the selected first connection. Ask the deployment for exact occurrence lookup, writable naming, layer creation, assignment and readback. Record the advertised tool names and parameter schema, then verify the operation on an owned model before applying it to the authored revision.
