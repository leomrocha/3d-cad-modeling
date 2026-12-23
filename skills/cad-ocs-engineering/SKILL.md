---
name: cad-ocs-engineering
description: Create, inspect and revise native engineering geometry in OpenCADStudio with explicit parts, units, frames, source-bound measurements, incremental saves and guarded request recovery. Use for CAD modeling and automation, component reuse checks, assembly placements and saved native views.
---

# CAD OCS Engineering

Use the [operation selection procedure](references/modeling-operation-selection.md) for component reuse, provider capability checks and job evidence. Apply it to the requested operation. Open the local operation catalogue on first use and after a request to refresh available skills.

Use the bundled native-control, geometry and verification helpers. Supply component inputs and output locations through the caller's job. Keep detailed solids, reconstructed shapes and clearance envelopes explicitly labeled.

## First response for a modeling job

Use [component job planning](references/job-planning.md) to reconcile inventory and check sources before choosing the next modeling operation.

Before creating job files, tell the user:

> During this job I’ll save modeling files, scripts and check results in your local project. You can reuse the scripts and procedures on future jobs. These files stay local. If the job produces a reusable improvement, I’ll ask whether you want to contribute it. You’ll see the exact changes before choosing whether to open a GitHub pull request.

Proceed with the authorized modeling work. Ask about participation at completion when there is a specific improvement to share.

## Package setup

Use Python 3.12 on Linux or macOS, the [uv project dependencies](pyproject.toml) and an already-running OpenCADStudio native-control session. SKILL_ROOT identifies this installed directory. All helper and procedure links resolve within this package.

```sh
"$SELECTED_PYTHON" "$SKILL_ROOT/scripts/package_check.py"
```

Select the existing session explicitly with --session SESSION or --descriptor DESCRIPTOR_JSON where supported. Read [runtime and recovery](references/ocs-runtime.md), [native control](references/ocs-control.md) and [caller paths](references/paths.md) before connection. Keep session credentials private.

## Establish the modeling contract

1. Read the task and owning-project instructions. Identify the authorized inspection, construction, revision, saving, conversion or simulation scope. Preserve existing authorization and source originals.
2. Bind source identities, hashes, representation, units, origin, right-handed axes, datums, named parts and interface requirements. Source dimensions, assumptions, proposals and measured geometry retain their own evidence labels.
3. Use [component records](references/component-procedure.md) for required features and readiness. Resolve a named required input before dependent construction. Match drawing extension-line endpoints and measurement kind using [drawing-feature checks](references/drawing-feature-checks.md).
4. Keep materials separate from display colors. Use explicit source/job values for physical properties, loads, limits, tolerances and reference geometry.

For freehand designs, use the [concept sketch handoff](references/source-view-evidence.md#use-a-hand-drawn-concept-for-cad) to select catalogue parts and distinguish layout intent from feature dimensions.

For ruler photographs or parts dimensioned across several views, follow the [photo and multi-view drawing procedure](references/source-view-evidence.md#ruler-photographs-and-multi-view-blueprints) before using the affected coordinates in a sketch. For mating parts, record the intended interface and its dimensional limits using [assembly evidence](references/assembly-evidence.md#judge-a-mating-interface).

### Check existing component implementations

Inspect actual matching models and all manifest, work-record, input-sheet and CAD-index references, including NOT_STARTED entries. Mark matching completed components DONE with their readable names, actual model paths and recorded checks. Reuse that geometry and those checks, then select an unfinished item. Construction starts only after reconciliation establishes that the required matching model is absent. Follow [model inventory](references/existing-model-start-check.md).

### Compare models, drawings and assembly operations

Use the [CAD review procedure](references/cad-review.md) before repeating manual projection, section, access, contact or feature checks. Select the model purpose and domain. Read the applicable feature tolerance record and existing assessor output. Preserve in-range dimensions. Separate drawing uncertainty and numerical precision from physical requirements.

#### Recheck an assembly scene revision

The project caller that owns the current scene and observation procedure passes both to `assembly_verification.revision_checks`. Save the returned result with the scene revision. For a later revision, pass that saved result as `previous`:

```python
from assembly_verification import revision_checks

current_result = revision_checks(current_scene, observe)
next_result = revision_checks(next_scene, observe, previous=current_result)
```

`current_scene` and `next_scene` are scene inputs defined by `revision_checks`; `observe(kind, data)` performs the named local check and returns its observation. Keep the prior result intact. The helper validates units, method revision and input pins, reuses only matching checks, and returns `counts.observed` and `counts.reused` with the checks. A planning result from `assembly_plan.plan` is not a scene verification result and cannot be passed as `previous`.

### Deliver a batch using local methods

Use the [batch delivery procedure](references/batch-delivery.md) to select qualified placement, creation, modification and replacement methods, recover an interrupted move and measure the reopened row.

### Generate a Sculta IFC model

Use the [Sculta IFC procedure](references/sculta-ifc.md) when a reviewed size recipe, an existing Sculta-Pipe model or a Sculta-Pipe model with a local mesh can deliver the requested IFC body. Select an existing Sculta IFC executable and an IfcOpenShell environment. The standalone job checks reopened geometry without an OpenCADStudio session.

### Prepare a batch of CAD operations

1. Identify the source drawing or model, its revision and model length unit. Specify one action (`create`, `modify`, `replace`, or `place`), entity type and requested output. Use one request per action, entity and output combination. List targets in execution order. Give each element or pattern position its ID, reference (including its host or frame), and current value or placement for existing elements.
2. Run `python scripts/batch_request.py REQUEST.json --catalogue OPERATIONS.json` from the installed skill. The following example shows the request fields for two bar dimensions. Use measured starting values and the real model revision in a job.

   ```json
   {
     "model": "frame", "revision": 7, "model_unit": "mm",
     "action": "modify", "entity": "driving sketch dimension", "output": "bar length",
     "targets": [
       {"id": "left", "reference": "left bar, fixed lower end", "current": {"value": 100, "unit": "mm"}},
       {"id": "right", "reference": "right bar, fixed lower end", "current": {"value": 120, "unit": "mm"}}
     ],
     "values": {"left": {"value": 15, "unit": "cm"}, "right": {"value": 0.18, "unit": "m"}}
   }
   ```

3. For a shared result use `value` in place of `values`. Use quantities with explicit units for lengths and angles, including coordinates inside placements. The helper converts lengths to model units and rotations to right-hand-positive degrees. Give each rotation its axis and frame and convert a clockwise source angle to the indicated right-hand convention before entry. Record replacement definitions and references as named properties. Review the emitted rows before geometry writes. Resolve ambiguity when alternative interpretations produce different geometry.
4. Save the preview JSON in the owning job. Review each target, reference, current state, requested result and action. Record its SHA-256 after review. When applying the request, use the same file and digest. In Python, `prepare` returns an immutable `Preview`. Pass that object, the current catalogue path, the selected resource and method, and the backend revision reader to `execution_rows`. It checks the current qualification evidence and model revision and returns the reviewed rows. Use those rows directly.
5. Catalogue assembly insert placement, driving sketch dimension modification, an existing solid cut and occurrence replacement separately, using the exact action, input entity and output for each. For each qualification sample use an owned output and an identified backend and version. Set `action` on the method and `backend` on the resource. A method becomes available for batch execution after a completed sample edit and independent readback. Keep the source, changed sample, operation receipt and readback receipt with the owning job.
6. Set the method’s `readback_file` to the qualification evidence JSON. Resolve a relative path from the imported resource list. The evidence names the two receipt files in `operation` and `readback`, with their SHA-256 values in `operation_sha256` and `readback_sha256`. Each receipt identifies the resource, method (`name`), backend, action, input, output, completion status, operation ID, resulting sample file and its SHA-256. The operation receipt records the source file and SHA-256 and its expected properties by target ID. The readback receipt records its own readback ID and observed properties by target ID. Preserve direct backend measurements when recording receipts. Refresh the catalogue before preparing the execution preview.
7. For the installed [DXF LINE length operation](scripts/batch_dxf_lines.py), select `action=modify`, `entity=DXF LINE`, `output=line length from fixed start` and method `resize-line`. Use the drawing path as the model, its SHA-256 as the revision and modelspace LINE handles as target IDs. Set each reference to the exact token `fixed LINE start`. Supply the drawing unit explicitly for a unitless source. On an owned sample, run `python scripts/batch_dxf_lines.py sample PREVIEW.json NEW_JOB_DIR --preview-sha256 DIGEST --resource RESOURCE`. Register the resulting `evidence.json` and backend `ezdxf/VERSION` on that resource, refresh, prepare and review the execution preview. Run the same command with `execute` and `--catalogue OPERATIONS.json`. The writer preserves each LINE start and direction, saves a new DXF, reopens it and measures each selected LINE. A qualification sample must demonstrate a length change. Normal execution accepts a length already present. Qualification currently verifies saved DXF LINE geometry.
8. When a route fails, record the failure with `operation_catalogue.py failed` and inspect any uncertain write using its request ID. Proceed through the remaining applicable scripts and guided native operations in reuse order after resolving the failed operation’s effect. Record a new candidate’s actual sample edit and readback before batch execution.

### Assign a reviewed material in OpenCADStudio

1. Select the running session descriptor, active drawing ID and one observed native entity handle in Model Space. Confirm the handle identifies the intended local object. Use the installed `material-catalogue` skill to select the exact reviewed source ID, resource ID, release, entry ID and revision.
2. Run the [native assignment tool](scripts/ocs_material_assignment.py) with the selected descriptor and a job journal. Use a request prefix unique to this assignment.

   ```sh
   PYTHONPATH="$CATALOGUE_SKILL_ROOT/scripts" \
     python3 -B "$CAD_SKILL_ROOT/scripts/ocs_material_assignment.py" assign \
       --descriptor "$DESCRIPTOR" --document-id "$DOCUMENT_ID" --handle "$HANDLE" \
       --catalogue-directory "$CATALOGUE_DIRECTORY" --source-id "$SOURCE_ID" \
       --resource-id "$RESOURCE_ID" --release "$RELEASE" --entry-id "$ENTRY_ID" \
       --revision "$REVISION" --journal "$JOURNAL" --request-prefix "$REQUEST_PREFIX" --allow-write
   ```

3. The tool writes `CADTOOLS_MATERIAL_V1` entity XDATA and returns the reviewed identity and request ID. The reference is separate from the object's appearance and layer.
4. When a save is authorized, add `--save-as "$OUTPUT"` with a new DWG or DXF path in an existing directory. Select the current drawing's format for a drawing that has a path, or a supported native format for an unsaved drawing. OpenCADStudio performs an ordinary save and chooses the output version. The original drawing file stays at its original path.
5. To read the reference explicitly, run `python3 -B "$CAD_SKILL_ROOT/scripts/ocs_material_assignment.py" inspect --descriptor "$DESCRIPTOR" --document-id "$DOCUMENT_ID" --handle "$HANDLE"`.
6. If the assignment or save completion is unknown, run `python3 -B "$CAD_SKILL_ROOT/scripts/ocs_material_assignment.py" recover --descriptor "$DESCRIPTOR" --document-id "$DOCUMENT_ID" --journal "$JOURNAL" --request-id "$REQUEST_ID"` using the original request ID. Check the returned operation status before issuing any follow-up edit or save.

### Assign a reviewed material to a DXF object

1. Select the source DXF, one modelspace `3DSOLID` or `MESH` handle and a new output DXF path. Use the installed `material-catalogue` skill to select a reviewed entry by source ID, resource ID, release, entry ID and revision.
2. Run the [DXF assignment tool](scripts/dxf_material_assignment.py) with the pinned ezdxf environment. Set `CATALOGUE_SKILL_ROOT` to the installed catalogue skill directory and `CAD_SKILL_ROOT` to this installed skill directory. Use the same `CATALOGUE_DIRECTORY` that contains the reviewed record index.

   ```sh
   PYTHONPATH="$CATALOGUE_SKILL_ROOT/scripts${PYTHONPATH:+:$PYTHONPATH}" \
     python3 -B "$CAD_SKILL_ROOT/scripts/dxf_material_assignment.py" assign "$SOURCE" "$OUTPUT" \
       --handle "$HANDLE" --catalogue-directory "$CATALOGUE_DIRECTORY" \
       --source-id "$SOURCE_ID" --release "$RELEASE" --resource-id "$RESOURCE_ID" \
       --entry-id "$ENTRY_ID" --revision "$REVISION"
   ```

3. The tool saves the selected catalogue identity as entity XDATA under `CADTOOLS_MATERIAL_V1` and prints the object handle and assignment. It keeps the source DXF version and ASCII or binary encoding when ezdxf supports saving the selected object in that version. The object retains its layer and drawing appearance material. To replace an assignment, use the assigned drawing as the source and give a new output path.
4. To read the assignment in a saved drawing, run `python3 -B "$CAD_SKILL_ROOT/scripts/dxf_material_assignment.py" inspect "$DRAWING" --handle "$HANDLE"` with the pinned ezdxf environment. Development tests cover save and reopen, layer changes and representative DXF versions.

### Generate positions on a planar reference

Use [planar positions](references/planar-positions.md) and `python scripts/planar_positions.py REQUEST.json` to calculate ordered coordinates and optional tangents on an identified drawing edge, curve, polygon or circle, or in a bounded region with cutouts. Transfer the resulting position IDs, coordinates, unit and frame to the batch action.

### Resolve row spacing and measure surface gaps

Use the [row spacing procedure](references/row-spacing.md) and `python scripts/row_spacing.py REQUEST.json` to calculate row stations from specified pitches or face gaps and border margins. Review the resolved stations and margins before applying placement. For clearance checks, supply the measured outlines or sphere geometry in a common frame and specify a shortest or directed gap.

### Position and orient occurrences in 3D

Use the [3D placement procedure](references/spatial-positions.md) and `python scripts/spatial_positions.py REQUEST.json` to calculate occurrence transforms in the parent and world frames from a measured prism, cylinder or sphere. Check the requested distances between positions. Apply the reviewed parent transform to each assigned occurrence and compare its reopened placement with the expected world transform.

### Create a group of elements

Use the [batch creation procedure](references/batch-creation.md) for drawing entities, cuts in a selected host, or shared part occurrences. Select native patterns when the requested dimensions and relationships are editable in the available provider.

### Modify dimensions and occurrence properties

Use the [batch modification procedure](references/batch-modification.md) to identify the driving field and its dependents. Apply shared or per-target values, isolate selected children of repeated assemblies and read the fixed anchor and an unselected occurrence after reopening.

### Replace selected occurrences or features

Use the [batch replacement procedure](references/batch-replacement.md) to select the existing occurrence and catalogue solid, measure both keyed seats and review the replacement placement. After reopening, compare the saved seat coordinates and orientation with the recorded measurements.

### Place existing occurrences at reviewed destinations

Use the [existing occurrence placement procedure](references/existing-batch-placement.md) to assign measured positions to existing DXF INSERT entities and review each requested world block-base frame. Move the selected occurrences in the job copy, then verify the reopened frames and retained geometry. Use the original request IDs when resuming an interrupted job.

### Resolve batch targets against measured geometry

Use `selection` in place of `targets` in the batch request. Set `scope` to the native occurrence path of the owning drawing, part, face or assembly. An empty path selects the root. Select by `paths` (ordered lists of native IDs), by `named` (a saved selection name), or by `condition` (entity kind and inclusive distance range in model units). Values keyed by occurrence use slash-separated native IDs. `operation_reference` is the reference required by the selected write operation. For example, this selection measures circle centres from a directed edge within one inserted block.

```json
{
  "scope": ["7A"],
  "operation_reference": "hole radius",
  "condition": {"kind": "CIRCLE", "range": [0, 10]},
  "measurement": {
    "reference_path": ["7A", "BC"], "reference_kind": "edge",
    "reference_anchor": "start", "direction": "left", "side": "positive",
    "target_anchor": "centre", "measure_to": "anchor"
  }
}
```

1. For DXF, give the saved file path and its SHA-256. The batch reader measures reachable LINE, CIRCLE, POINT, LWPOLYLINE and single rigid INSERT geometry and resolves modelspace groups. LINE starts and ends, circle centres, POINT vertices and numbered polyline vertices supply anchors. Use a LINE's `along` or `left` direction, or a measured reference's `frame-x`, `frame-y` or `frame-z`. The measurement endpoints are the projected point on the reference plane and the selected target anchor or nearest circular wall. The preview records both original anchors separately. For circular wall clearance in the circle plane use `measure_to: "wall"`. A DXF circle supplies circle geometry. Through-hole classification requires a solid feature reader.
2. For other readers, supply a measured `inventory` for the request's model, revision and model unit. Its `root` names a definition. `definitions` maps each owning definition to its ordered children. Each child has a native `id`, readable `name`, `kind`, measured local `geometry`, named local `anchors`, named local `directions` and supported `reference_kinds`. Supply measured `current` properties for existing targets, a rigid 4 × 4 local `matrix` for placed children, and a child `definition` for assemblies. `named` maps saved selection names to ordered native paths. Supply the observed vertex, edge, outside border, inside border, centreline, axis, plane, face or existing feature classification on its reference record. Select one measured anchor and direction on that geometry. Use the nearest-wall calculation only with a circular centre, radius and measured normal. For a finite edge, the reported projection measures distance to the plane through its named anchor perpendicular to the specified direction.
3. Review the native path, owning definitions, local geometry, composed transform, both measurement endpoints, side and requested value in each preview row. In `execution_rows`, pass `read_inventory(model, model_unit)` to read the current backend inventory. After reopening a saved model at the reviewed revision, use `batch_selection.verify_reopened(preview, fresh_inventory)`. A reassigned ID needs one matching child under the same resolved parent with matching geometry and placement. The reader checks a changed or reassigned ID against sibling geometry, then rechecks the named group or measured condition against the live inventory. Ambiguous matches, incorrect sides and changed membership stop the operation. A measured condition covering unsupported scaled or array INSERTs requires a reader for those placements.

## Construct and check bounded changes

1. Inspect installed command/entity/record schemas and native state before unfamiliar requests. Select one existing session and one owned document. Bind each mutation to its document, expected revision and stable request ID. Use one writer and a coordinated exclusive interval for interactive native sequences.
2. Bind NEW and OPEN to their exact completed response document IDs using [owned document helpers](scripts/cadtools/runtime.py). An active state read verifies that ID. Stop on external activation, changed geometry or an unexpected command/prompt; preserve the existing request and checkpoint.
3. accepted/running and response_timeout require bounded same-ID polling. waiting_input requires inspected prompt handling. Recover a lost response using the original intent's session/document context. A completed mutation is never replayed under a new ID.
4. Use [stable records](scripts/cadtools/records.py), supported [native geometry](scripts/native_geometry.py) and [feature comparisons](references/shared-feature-checks.md). Keep expected source dimensions independent of measurements. Record actual handles and document/geometry revisions.
5. Use [insertion, resume and assembly verification](references/insertion-resume-verification.md), [reversible source workflows](references/reversible-source-workflows.md), [exact source checks](references/exact-source-checks.md) and [reusable geometry and assembly methods](references/generic-integration.md) for plates, bounded profiles, rounded sections, sidewall cuts, placement matrices, insertion and quantities. Supply all component constants through the job.

   For a job-owned DXF, use [batch block insertion recovery](references/insertion-resume-verification.md#recover-a-batch-of-dxf-block-insertions) to match saved occurrences to their original requests, resume pending insertions at verified empty positions and hold writes with unresolved dependencies.
6. Inspect corresponding native model views. [Boundary rendering](scripts/native_views.py) uses native SAT and SAB solid records, native lines, straight polylines and actual nested placements. Record unsupported trim endpoints as displayed points. A displayed sample extent has its own measurement scope.
7. Use [surface and mesh recovery](references/surface-mesh-recovery.md) for precision-controlled rational evaluation, open-triangle validity, DXF layer derivatives and recorded cancellation checks. Respect the caller's authorized save-only or save/reopen persistence method and label its evidence explicitly.

### Save work in progress

1. **Save files and native models incrementally while their status is IN_PROGRESS.** Save the created owned document immediately, then after each meaningful modeling step, and before a long or failure-prone operation, pause or handoff. Set a maximum interval between saves for the job, using elapsed time or completed operations, and split long runs into batches that reach saveable boundaries within that interval. Completion requires another save of the final revision.
2. Use caller-owned output paths and the authorized native format/version. Pass the absolute checkpoint path, DWG format and version 2018 to the pre-save audit for a native DWG checkpoint. Keep source originals unchanged. Retain the previous verified checkpoint while writing a new versioned checkpoint; for supporting files, use a verified temporary-file replacement when supported. Keep checkpoints in persistent job storage through restart and handoff.
3. Save at an idle command boundary on the exact owned document, using its current revision and a stable request ID. Resolve a pending command or uncertain operation through its recorded identity before saving. An active command that prevents saving requires a shorter batch or a supported resumable boundary before more construction proceeds.
4. Verify each save's actual completion, expected path, persisted file and SHA-256; inspect the save audit and dropped-data report where supported. Persist the document ID, geometry revision, checkpoint path/hash, completed operation and resume information with the job. Preserve the previous verified checkpoint if saving or verification fails, and resolve that failure before further model changes. Recover an uncertain save by its original request ID.
5. Resume from the latest verified checkpoint together with the operation journal, checking document identity and already committed effects before further edits. Keep IN_PROGRESS and completed states explicit. Final geometry, metadata and save/reopen checks apply to the completed revision before document cleanup.

### Execute and improve component jobs

1. Record readable action/component identities, source inputs, prerequisites, outputs, representations, units/frames, actual checks and completed/failed operation evidence in caller-owned persistent job storage.
2. Reuse supported shared helpers before writing replacements. Preserve existing function contracts and source attribution. Keep component recipes and dimensions in job inputs.
3. Check geometry and metadata before/after saving; verify actual source/model/image/table hash relationships through [retained artifacts](references/retained-artifact-checks.md).
4. Close completed owned documents only after saved-model persistence and final checks, using [document cleanup](references/document-cleanup.md). Preserve ongoing and unrelated documents, failed attempts and source originals.
5. Require an applied, verified reusable improvement and run the [component completion gate](references/component-completion.md) before recording DONE. Preserve partial models when a later stage fails.
6. Validate the installed package through [package completion](references/package-completion.md). Report actual executing model identity when exposed; otherwise record unavailable. Keep code checks, native execution, inspected pixels and acceptance separate.

## Procedure selection

1. **Source interpretation:** [dimension limits and datums](references/dimension-limits-and-datums.md), [source-view evidence](references/source-view-evidence.md), [exact variants](references/source-variant-tables.md), [calibrated tracing](references/calibrated-trace.md), [vector perimeter chains](references/source-perimeter-chains.md).
2. **Native solids:** [rounded tubes](references/source-first-and-tube.md), [axial shapes](references/axial-motor.md), [traced profiles](references/profile-reference.md), [rectangular references](references/envelope-reference.md), [annular references](references/annular-reference.md), [hexagonal references](references/hexagonal-reference.md), [hex heads and shafts](references/hex-screw-reference.md), [toroidal references](references/toroidal-reference.md), [spherical seats](references/spherical-seat-profile.md), [conical washers](references/conical-washer-profile.md).
3. **Reusable jobs:** [envelope runner](references/envelope-job-runner.md), [annular runner](references/annular-job-runner.md), [mounting-envelope references](references/pixhawk.md), [non-geometric requirements](references/non-geometric-requirements.md).
4. **Inspection:** [bearing assemblies](references/existing-bearing.md), [battery shell interfaces](references/existing-battery.md), [named tabbed solids](references/tabbed-battery.md), [saved body comparisons](references/small-bms.md), [circular boundaries](references/circular-boundary-checks.md), [native metadata](references/source-metadata.md).
5. **Assemblies:** [source placements](references/manufacturer-assembly.md), [unit conversion and mirrors](references/scaled-assemblies.md), [unit planning](references/assembly-units.md), [STEP solid inventory](references/step-solid-inventory.md).

For straight removal and installation paths, use the [service clearance procedure](references/service-clearance.md) with saved occurrence identities and caller-declared motion. It covers continuous axial bore checks, seated lifts and source attribution at saved endpoints.

## Save and computational handoff

Save IN_PROGRESS files and models incrementally and save the completed revision again. Use the authorized path, native format and version; preserve source originals. Audit saved data, inspect dropped information and verify file hashes and geometry through the caller's authorized persistence method. Label current and reopened checks explicitly. Keep a previous verified checkpoint throughout long jobs.

For calculations and solver work, use [computational engineering](references/computational-engineering.md) and the [model contract](references/model-contract.md). Supply actual material, load, boundary and convergence inputs. Format conversion records its source, target, tool and preserved/changed information.

For a builder-to-verifier handoff, identify the saved path and hash, requested representation, expected bodies and occurrences, completed checks and checks assigned to the verifier. Compare the saved geometry with that inventory using the authorized persistence method. Check that alternate views of one assembly preserve its occurrence count. Record each verification result against its own requirement.

## Report and preserve evidence

Report actual actions, paths, units, frames, measurements, errors and checks. Keep original source bytes, native models, operation journals, verified checkpoints and output receipts in caller-owned persistent storage. Use [evidence labels and capability checks](references/sources-and-capabilities.md) and report the representation actually constructed.

After reporting the completed job, name its reusable improvement and ask, “Would you like a local preview of a contribution with this change?” Follow the [optional contribution procedure](references/contributing.md) on opt-in or a later contribution request. Only explicit approval of the final diff and destination authorizes a push and pull request.

For recovered source assemblies, use [assembly evidence](references/assembly-evidence.md) to bind occurrences, photo constraints, mounting patterns, finite interference and source trims to their measured representations.

Archive raw CAD JSON, JSONL and debug history for every job revision using the [job history archive procedure](references/job-history-archive.md).

## Private parts and image-derived profiles

Use [private_catalogue.py](scripts/private_catalogue.py) SOURCE DESTINATION CAD_MODELS_BUILD_PY with an external --python that can run the trusted CAD Models builder. Supply --metadata JSON keyed by relative filename for confirmed id, designation, role, units, aliases, standards or dimensions. Query the returned directory as a named source with catalogue_candidates.py. Check source-relative path, content hash, model role, thread or seal suffix and mating geometry. For an exact field check, supply variant and evidence in the private metadata, then pass --variant REQUIREMENTS_JSON to catalogue_candidates.py. Inspect mating geometry after a field match. Pin the snapshot with the occurrence.

For an image-only part, use cad-source-intake and cad-drawing-inspection, optionally cad-opencv-setup. Receive the original hash, oriented planar loops, controls and residuals. Confirm nominal features, datum, inner loops and depth before passing them into plate_reference.build_plate. Reopen and inspect independent vertices and cylindrical surfaces. Keep the nominal parameter and original pixel estimates separate. For multiview or RGB-D input require camera intrinsics, pose, metric scale, visibility and independent checks for the affected features.

For a second occurrence of an imported DWG, pass the checked first occurrence as the previous argument to insert_component. This uses its native block name. Verify one source definition and two transforms after reopen. Set INSUNITS to 4 for an explicitly millimetre fixture and read it again in the receiving file.

Use [installed modeling operations](references/modeling-input-operations.md) for a missing standard fastener, partial surface or mating-interface search, mesh feature recovery, text or multi-view editable sequences, solver feedback, camera alignment, or RGB-D surface generation. Select the first operation that supplies the requested downstream decision.
