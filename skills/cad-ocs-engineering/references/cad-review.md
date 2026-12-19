# Compare geometry and assembly evidence

Run `python -B scripts/cad_review.py REQUEST.json` from the installed CAD engineering skill. Supply an object with `operation` and `inputs`. The [reader](../scripts/cad_review.py) returns the operation, request SHA-256 and result. Keep the request and response with the source revision. Exit code 2 reports invalid inputs or missing software. Inspect the result fields for each operation even when the process exits successfully. Use approved local input files only.

## Purpose and tolerances

Use `purpose` from [component records](../scripts/component_records.py) with `occurrence`, `domain`, `placement`, `representation` (`envelope`, `partial` or `detailed`), `requirements`, `revisions` and `checks`. For each requested purpose (`spatial` or `exact`), map each feature to a source locator and dependency names. Map those names to current geometry, measurement and interface revisions. First supply empty checks. Each feature result gives its input digest. Attach the check under the same purpose and feature with `input_sha256`, `evidence` and `result` (`PASS`, `FAIL` or `OPEN`). A stale digest reopens that check.

For spatial fit include the boundaries and poses that control the requested clearance. For exact mechanical reconstruction include internal bores and mating datums. For architectural reconstruction verify the opening through the full wall thickness, layers and junctions. For structural reconstruction include concealed restraints and bearing faces. Record each source-supported feature separately. A verified envelope can complete spatial work while exact reconstruction remains open.

For scalar checks supply the complete `tolerance_record` in the feature requirement. Run the existing Feature Tolerances assessor on that same record. Attach its JSON response as `assessor` in the check. Retain the applicable project rule selection, revision, material, axis and datum. A specified interval governs the feature. Retain every in-range dimension, including intentional interference where the joint permits it. Use the project's discipline procedure for dimensional chains, variable motion, geometric zones and measurement decisions. Preserve an undefined physical limit and independent nominal results. Numerical precision and pixel picking uncertainty govern only their respective computations.

For an inline comparison, the assessor needs a sourced `SPECIFIED` interval and a measured observation in the same unit. For an external rule, put the entire selected `--rules` JSON array in the feature requirement as `tolerance_rules` before obtaining the input digest. Attach the assessor output from that run. The review checks the rule ID, source, revision, applicable size, selection fields and signed range. A rule change reopens only the affected feature. Use the original assessor for a new comparison.

## Reopen two STEP outputs and compare the same property

Use `step-comparison` after both routes export the same feature. Give `baseline` and `candidate` the same occurrence names. For each name supply a `path` and `sha256` for one valid STEP solid in a common placement. The [STEP reader](../scripts/batch_creation.py) converts coordinates to millimetres. [Joint review](../scripts/joint_review.py) checks file identity before and after readback and reports issues separately for each side. An unavailable readback leaves the comparison open.

| `property_name` | Input scope | Evidence |
|---|---|---|
| `bores` | One housing with straight cylindrical bores and complete circular rims | Compare the entry point, direction, diameter, depth and bottom or exit of each matching bore. The [bore reader](../scripts/batch_modification.py) recognizes planar openings and flat blind ends. Check the expected feature inventory even when the count stays unchanged. |
| `opening` | One or more wall layers in the XY elevation plane. Give `window_xy_mm` as left, bottom, width and height in millimetres. | Check the inner loops around the center at both Z boundaries, layer placement and thickness, then compare obstruction volume across the requested rectangle through every layer. Retain the front face observation when a backing layer blocks the opening. |
| `contact` | Two structural members at the same assembly stage | Compare shared face patches, common area, gap and overlap volume. Check bearing location separately from contact area. Preserve the project's installation gap. |

Use the applicable observation with the Feature Tolerances checker. A `WITHIN` comparison returns `geometry_action: RETAIN` for that feature. An open or outside result requires review of the affected measurement and requirement. The reader never rewrites either model.

## Drawing registration and section comparison

The [drawing reader](../scripts/drawing_review.py) uses NumPy for registration and sections. The following example compares a synthetic view in source pixels.

```json
{
  "operation": "projection",
  "inputs": {
    "source": "fixture, view 1", "model": "fixture revision 1", "unit": "mm",
    "pixel_origin": [100, 50], "direction": [0, 0, 1], "distance": null,
    "controls": {"origin":[[0,0,0],[100,50]], "x":[[10,0,0],[120,50]], "y":[[0,10,0],[100,30]]},
    "withheld": {"corner":[[10,10,0],[120,30]]},
    "features": {"rim":[[2,2,6],[104,49]]},
    "occluders": {"post":{"points":[[0,0,1],[6,0,1],[0,6,1]],"faces":[[0,1,2]]}}
  }
}
```

The example projects the rim to (104, 46) px. The post obscures that point. Repeat with no occluders to inspect the underlying projection. Use the original sheet digest, view, model digest and occurrence identities for real work. The view direction points away from the viewer. Keep original pixel coordinates for every observation. Choose null distance for parallel rays or supply camera-to-origin depth in model units for perspective. Use `oblique: true` only for an affine numerator with independent depth terms and at least four independent control points. Report the withheld residuals. An optional `local_shift_px` records a comparison relative to a moved datum and retains the absolute residuals.

For `section`, provide `meshes` keyed by occurrence with indexed triangle `faces` and `points` in the same world frame. Supply `unit`, `origin`, `normal`, `x_direction` and `plane_precision` in the length unit. The reader forms a right-handed basis from the normal and projected x direction. Optional `pixels` supplies two affine rows with three coefficients each. For `ifc-section`, replace meshes and unit with a local `ifc` path, file `sha256` and `global_ids`. IfcOpenShell returns world geometry and the reader reports millimetres. Check the returned basis and source orientation. An empty loop list identifies a plane outside the occurrence. Review each reported vertex crossing or coplanar edge independently.

Use `dimensions` for one view and axis (`x` or `y`). Supply `view`, `axis`, `picks`, `baseline`, `candidate`, `spans` and `pick_uncertainty_px` (null if unknown). Each of the three coordinate maps gives pixel positions by edge. Each span names a start and end edge. Include both adjacent bands and both opening rims in the section where visible. The reader preserves missing spans and reports changes in absolute error.

## Joint and assembly operations

Use [joint review](../scripts/joint_review.py) with CadQuery. Define a prism using `origin_mm`, `axis`, `x_direction`, a simple local `profile_mm` polygon and positive `length_mm`. The axis sets the extrusion direction. Supply a `receiver` and the following operation inputs.

| Operation | Inputs and output |
|---|---|
| `cuts` | Map `cutters` to prisms and supply world-Z `stations_mm`. Read pair intersections inside the receiver, cutter-to-face distances, remaining volumes and section areas. |
| `fit` | Map `members` to prisms. For each optional `separation_planes` entry give `origin_mm`, `normal` and a point `keep_mm` on the retained side. Inspect bearing patches, gaps and overlaps. The Python function `fit_solids` returns the closed solids. |

Use [assembly review](../scripts/assembly_review.py) for the following checks.

- `pairs` takes `baseline` and `candidate` directories containing `assembly.ifc` and `static.json`, plus `area_resolution_mm2` and an optional `occurrence_map` from former to current GlobalIds. Each report supplies the IFC digest under `input_sha256`, a `bom` of occurrence names and GlobalIds, counts, issues, outcome and every pair exactly once. Each pair identifies left and right names, IDs, overlap in cubic millimetres and face areas in square millimetres. Inspect both report outcomes, lost and new pairs, contacts and overlaps.
- `sequence` takes a length `unit`, `occurrences` keyed by ID with `kind` (permanent, aid or tool) and starting `bounds` (minimum and maximum XYZ), `initial` active IDs, ordered `tasks` and `joints`. Each task names an `id`, `action` and direct predecessors in `after`. For place, move and withdraw specify `part`, `translation` and optional `allow_boundary` IDs. Supply end-pose `contacts` as pair and dimension (0 point, 1 edge or 2 face). Check work, release and withdrawal separately. A release names the part and required task IDs in `requires`. Check swept candidates against actual parts when the boxes represent envelopes.
- For each tool, name the tool as `part` on its work tasks. Link work to the movement that establishes its pose. Each move must follow the previous movement and all work at that pose, including work at the initial pose. Link release and withdrawal to all required work on that tool. Withdrawal must also follow release and the last movement. Use direct or transitive predecessors.
- For each joint supply `participants`, `engage` and `lock` task IDs, `locking_part` or `integral_evidence`, `closures` and applicable tool `withdrawals`. Both engagement and lock tasks name the joint and participants. A separate lock task also names the part. Access closure uses action `close`. Review missing prerequisites, unresolved locks, remaining aids and missing permanent components independently. Supply `stop_after` to save a checkpoint. To resume, replace that field with the returned `checkpoint` from the same trusted job.
