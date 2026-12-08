---
name: cad-model-repair
description: Search objects in an open Blender view layer. Repair model labels, layers and assembly navigation. Assign reviewed catalogue materials to Blender mesh objects. Correct a source-linked hole diameter or image outline, save a separate revision and remeasure dependent and independent features after reopening.
---

# Repair an existing CAD model

Use [Search an open Blender view layer](#search-an-open-blender-view-layer) for a read-only object search. Use [Select a Blender search result](#select-a-blender-search-result) to apply a chosen result in the current editor.

## Repair workflow

Use the [operation selection procedure](references/modeling-operation-selection.md) for component reuse, provider capability checks and job evidence. Apply it to the requested operation. Open the local operation catalogue on first use and after a request to refresh available skills.

1. Tell the user that scripts, native derivatives, receipts and before/after views stay in the owning project. Contributions are optional. Hash the original and its dependencies. Record the specific failing user action and capture its starting view. Obtain an unused output path in that same project.
2. Inspect the actual document, bodies, instances, transforms and native hierarchy. Build a mapping with one row per target occurrence, original native locator, proposed stable identity, parent, readable name, role, layer/group, source and fields to change. Include untouched objects in the baseline. If two equal bodies have no distinguishable source binding, return the two candidates and ask which occurrence gets which assignment. Keep both unchanged until resolved.
3. Use native setters on a separately saved derivative. On OCS use the selected document/revision, validate the target handles, record the native operation, reread the entity and layer table, and save an incremental checkpoint. Preserve existing application XDATA, source identifiers, unrelated layer membership and material assignments. An override for one instance belongs to that occurrence. A display colour has no authority to set physical material.
4. For native Blender mesh objects, the [Blender repair helper](scripts/repair_blend.py) implements the bounded name, navigation-property and additional collection operations below. Use the native API of the selected application for another format. Inspect how that application displays and queries each assignment before applying it to the project file.
5. Independently reopen the output. Compare part and occurrence counts, geometry and topology, units, per-object world placement and assembly relations with the baseline. Inspect sourced material, appearance, untouched objects and links. Query by readable identity, select the intended occurrence, isolate the group, check its sibling and restore visibility. Record native tree/property evidence and matched-camera views. Repeat the repair on another derivative with the same desired assignments and verify no duplicate memberships or identities.
6. Record the original and derivative hashes, mapping evidence, reader version and checks. Report unresolved mappings per object. Keep the source original and prior evidence. Offer a local contribution preview for a reusable improvement.

## Name or classify a selected model object

1. Select the occurrence by its native identity in the currently open model. Use the IFC GlobalId for an IFC product. Use the Blender Object reference in the intended ViewLayer. Similar names can identify several occurrences.
2. Keep the authored name and use the application’s existing class information. When the user requests a class change, confirm the destination class from the source facts and keep the assigned type, representation, openings and material relationships with their owners. Use the CAD format translator procedure **Name or classify a selected object in an open IFC model** for an IFC4 or IFC4X3 model. Tell the user the resulting name and class and report unresolved relationships.
3. Check the same target and an unaffected sibling after editing. Use the same model history for undo and redo. Reacquire an IFC occurrence by GlobalId after class replacement or history operations. When redirecting the edit, confirm the new target’s identity before applying it.

## Search an open Blender view layer

Import `search_objects` from the [Blender repair helper](scripts/repair_blend.py) in a Blender Python session. Supply the intended `ViewLayer`, using `bpy.context.view_layer` for the current one. The function returns native Object references from that view layer. It leaves the document, selection, visibility and active object in place.

**Supported search clues**

1. `name` matches the exact stored `Object.name`.
2. `object_type` matches the native `Object.type` value.
3. `collection` accepts a native Collection reference. It includes objects in descendant collections within the supplied view layer.
4. `properties` accepts a mapping of existing Object custom property names to scalar values. Each key must exist and match the stored value and type.
5. `object_color` matches the four stored `Object.color` values in red, green, blue and alpha order. Use values read from the model for exact matching. This field is the object colour used by Blender's Object colour mode.
6. `within` limits the search to Object references from earlier results in the same view layer. Pass an empty list to keep the result empty.

Each result satisfies all supplied clues. If local and linked objects share a matching name, return both. When displaying results, identify each object by its name and either its source library path or its local status.

**Properties that require interpretation**

Visible features, shape and rendered colour require separate model interpretation. Search uses the stored fields above.

## Select a Blender search result

Use `select_search_objects(bpy.context, chosen)` from the same helper to replace selection in the current view layer in Object Mode. Pass a nonempty sequence of exact native Object references from the search. The first chosen Object becomes active. The helper validates that each target is selectable before applying the selection and returns the Object references read back from Blender after verifying the selected set and active object. Local and linked Objects can share a name.

For the editor's single-object Select Pattern procedure, use the following steps.

1. In Object Mode, refine the search in `bpy.context.view_layer` and use the exact Object reference chosen for selection.
2. Use Blender's Select Pattern operator when that object is selectable and is the only visible object with that name. If visible local and linked objects share the name, identify the chosen occurrence by its library and collection in Blender's Outliner.
3. Use a case-sensitive literal pattern with `extend=False` to replace the current selection. The Python example assumes `chosen` is the Object reference from step 1.

```python
import re
import bpy

visible_matches = [obj for obj in bpy.context.visible_objects if obj.name == chosen.name]
if visible_matches != [chosen] or chosen not in bpy.context.selectable_objects:
    raise ValueError("Selection requires one visible, selectable object with that name")
pattern = re.sub(r"[\[\*\?]", lambda match: f"[{match[0]}]", chosen.name)
bpy.ops.object.select_pattern(pattern=pattern, case_sensitive=True, extend=False)
```

4. Check the selected Object reference in the same view layer. Check the active object separately before an edit that uses it.
5. To redirect the selection, refine the search and select the new result. In the editor, use Blender's Undo and Redo and check the selected and active objects at each step.

The Blender 5.0.1 background check exercised selection and redirection with unchanged visibility and geometry. Native Undo and Redo restored the selection when the background test added explicit undo entries. Check the editor's automatic history in the editor session.

## Blender mesh repair

Supply a JSON mapping with source_sha256 and an objects array. Each row gives source_name, id, label, role and layer. Use source_name from the actual object list, id from the verified identity mapping and layer as the name of a collection to add. For a repeat run, pin the new input hash and retain the desired assignments. The helper resolves a renamed object by its stable ID and checks for conflicting source-name matches. Keep the original mapping evidence in the job. Run Blender with factory startup, disabled auto-execution and a nonzero Python error exit code. Supply the helper path followed by the three job paths:

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python "$SKILL_ROOT/scripts/repair_blend.py" -- original.blend mapping.json repaired.blend
```

This operation checks mesh connectivity, local vertex positions, object transforms and parent relationships across save/reopen. After reopening, the helper selects each mapped object by its persisted identity. It isolates each requested collection by temporarily hiding nonmembers in the active view layer, verifies the visible set, then restores selection and visibility. This works for objects that also belong to another collection. Keep separate evidence for modifiers, physical materials and other required properties. Use self-contained native inputs for this helper.

For a native drawing repair, compare retained solid properties and feature history as well as occurrence handles and poses. Reapply the mapping to the repaired copy and reopen the second derivative. Compare the resulting entity properties. If several occurrences share a definition, resolve their locations in the parent frame before assigning names.

## Assign a reviewed material to a Blender mesh object

Use the local material catalogue to select the source ID, resource ID, release, entry ID and reviewed revision. Supply the installed material-catalogue scripts directory, the local reviewed catalogue directory, the source `.blend` file, a new output `.blend` path and one local mesh object's exact name in the active scene. Use `--navigation-id` to also match the object's stored navigation ID when available.

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python "$SKILL_ROOT/scripts/repair_blend.py" -- assign-material "$SOURCE" "$OUTPUT" \
  --object "$OBJECT" --catalogue-scripts "$CATALOGUE_SKILL_ROOT/scripts" \
  --catalogue-directory "$CATALOGUE_DIRECTORY" --source-id "$SOURCE_ID" \
  --resource-id "$RESOURCE_ID" --release "$RELEASE" --entry-id "$ENTRY_ID" --revision "$REVISION"

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python "$SKILL_ROOT/scripts/repair_blend.py" -- inspect-material "$OUTPUT" --object "$OBJECT"
```

The assignment opens the source once and saves one native derivative. It stores the catalogue name, source ID, release, resource ID, entry ID and integer revision as the `CADTOOLS_MATERIAL_V1` custom property on the Blender Object. The property belongs to that object independently of its mesh, appearance slots and collections. To replace a reference, use the assigned file as the source and supply the new reviewed identity and a new output path. The inspect operation opens the chosen file and reports the stored reference or `null` for an unassigned object.

## Source-linked correction

Identify the affected occurrence from its source revision, parent and role. Resolve ambiguity before applying a correction. A revised image mask returns to source intake and invalidates its dependent profile. A changed part number returns to indexed lookup. Save a separate model revision for a role correction. Reopen, repeat the failing selection, compare sibling identity and transform, then reapply the mapping to check idempotence.

For a diameter correction, bind the original and revised source field (with units) to the owning model revision, native feature identifier and entry centre. For imported STEP bind the revision-specific cylindrical face and its two rims to the source field using centre, axis, diameter, depth and end condition. Resolve the feature again after export because STEP entity numbers can change. Identify the mating feature, its diameter and the clearance convention. Record the signed diametral clearance as the measured bore diameter minus the mating diameter. Distinguish the represented cylinder from a nominal thread envelope when the imported screw uses a simplified thread.

In a native feature model, edit the identified driving diameter and retain its centre and axis constraints. For a complete imported cylindrical bore, apply an axis-preserving direct edit to its wall. The engineering skill’s batch modification procedure supports this operation for enlargement of one selected STEP bore. Save a separate revision. Measure both revisions at the same entry centre. Compare the hole diameter, centre, depth, mating clearance and one identified independent hole after reopening. Retain the request, source and derivative hashes, and actual write calls. Count read-only Boolean comparisons separately from geometry edits. A native editor can recompute the host and its dependencies internally. Keep existing independent source analysis, catalogue results and placements.

For an outline correction, identify the source revision and instance mask, the extraction inputs (including calibration and frame), the resulting profile, the CAD feature that consumes that profile and the measurement that reads the feature. Rerun that extraction, revise that feature and remeasure it after reopening. Compare a separate feature with its prior result. If multiple profiles or features match the source, record their identifiers and request the intended binding before editing.

For additive mesh patches, use the engineering skill's mesh repair evidence operation to relate original triangles and boundary edges to the saved derivative. Use source vertices for fitted dimensions. Identify added triangles explicitly when measuring repaired surfaces.
