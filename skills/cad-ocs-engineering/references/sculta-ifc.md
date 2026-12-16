# Generate and verify Sculta IFC models

## Choose the source and representation

1. Check the component inventory and its actual model paths before generating a variant. Bind the drawing or source model revision, requested size, length unit, axes, datum, named bodies and required features. Keep the reviewed size table, its source references and the regeneration command in the owning job.
2. Use a Sculta-Pipe template for a family defined by repeatable operations. Prefer a revolved axial profile for a turned part and an extruded outline for a constant section. Use named parts for separate physical members. Give booleans enough cutter travel to clear the host. For sampled curves and lofts, choose sampling from the required chord error and corner correspondence. Check corners, runouts, end faces, openings and mating dimensions independently of mesh closure.
3. Use a local mesh input when a reviewed profile sweep, helix or other surface needs explicit vertices and faces. Keep the mesh generator, controlled source parameters and intermediates. Check winding, degeneracy and topology before using the mesh in Sculta. Use a file-based Sculta source with a relative `load("profile.obj")`. Record the representation and modeled simplifications, for example nominal thread envelope, explicit helix or clearance envelope.
4. Sculta IFC evaluates the whole script and writes IFC4X3_ADD2. Declare the unit with `units("mm")` or the selected source unit and verify the project assignment. Use the exporter `schema` command for supported IFC annotation fields. Author the IFC identity, class, spatial relationships or physical materials when the job requires them. Use a stable authored GlobalId when another job depends on the identifier. Visual materials and physical material data have separate inputs. Keep the editable Sculta-Pipe source and treat the IFC Body as the exchange representation. [Sculta language and formats](https://github.com/wrong-nebula/sculta/blob/main/docs/reference/language-and-formats.md). [Sculta IFC export and model data](https://github.com/leomrocha/sculta-ifc).

## Run a reviewed size recipe

Select an existing Sculta IFC executable and a Python 3.12 environment with IfcOpenShell. The runner was exercised with IfcOpenShell 0.9.0. Use the installed skill directory for `SKILL_ROOT`. Use a new directory per run. The two example sizes describe synthetic geometry.

```sh
"$SELECTED_PYTHON" "$SKILL_ROOT/scripts/sculta_ifc_job.py" \
  --exporter "$SCULTA_IFC" generate \
  "$SKILL_ROOT/examples/sculta-plate.sculta" \
  "$SKILL_ROOT/examples/sculta-plate.json" A "$JOB_DIR"
```

1. The [recipe example](../examples/sculta-plate.json) uses `sizes` keyed by variant identifier. Each row supplies a `source` reference, finite numeric `parameters` and independent `checks`. For a standards table, include the edition, figure or table, and the locator for the row. Put units in parameter names. Define explicit rows for supported combinations and include end-of-range or threshold cases in the check set.
2. The [Sculta-Pipe template](../examples/sculta-plate.sculta) substitutes `${name}` from the exact selected parameter names. Keep the model unit, construction logic, part names and datum in the template. The runner writes the rendered script to `model.sculta`. Use this template route for source that can run from the new job directory without external mesh assets.
3. The `checks` object gives `length_unit_m` in metres per project unit and `tolerance_mm` for coordinate comparisons. List the exact set of IFC Body products by distinct IFC name. Each product supplies `closed` and `bounds_mm`, with world-space minimum and maximum XYZ coordinates in millimetres. A product can also require the exact `ifc_class` and `global_id`. For a closed Body, `shell_euler` checks the list of shell Euler characteristics. `signed_volume_mm3` and `volume_tolerance_mm3` check total signed volume across shells.
4. Review the saved checks and IFC observations for each requested size. Run variants one at a time. Include source-based feature checks where function depends on geometry outside the runner's coverage. For example, measure a bore at both faces and at a section through its working depth. Review class, containment, placement, construction, quantities and properties with the downstream reader when these facts matter to the job.

## Export an existing source and local assets

Use the recipe's `checks` object as a standalone JSON file. The runner opens the original Sculta script by path and the exporter resolves relative asset references beside it. Pass each dependency with `--asset` relative to the script directory.

```sh
"$SELECTED_PYTHON" "$SKILL_ROOT/scripts/sculta_ifc_job.py" \
  --exporter "$SCULTA_IFC" export "$SOURCE_SCULTA" "$CHECKS_JSON" "$JOB_DIR" \
  --asset profile.obj
```

Omit `--asset` for a script without local asset dependencies. Add a flag for each dependency. The receipt binds the named asset bytes, the original script, the checks and the exact exporter executable by SHA-256. For a generated mesh, retain the script and the mesh in the same source bundle so the regeneration command keeps its relative paths.

## Verify the job

1. The runner stages export in the job directory with a per-file size limit, a timeout and a free-space reserve. Set `--max-mib`, `--timeout-seconds` and `--reserve-mib` before the subcommand when the model needs a different resource budget.
2. IfcOpenShell reopens the staged IFC and composes object placements in world coordinates. The runner checks the project length unit, exact Body names, requested class and GlobalId, world bounds and triangular surface or shell topology. Closed Body checks include oriented edges and one incident triangle cycle per vertex. The receipt records representation, Euler characteristic and signed volume. Feature sections, positional clearances, self-intersections and non-Body IFC metadata require their own checks. The workflow qualifies named surface and solid Bodies.
3. A passed check publishes `model.ifc` and saves `receipt.json` with the measurements and hashes. The job directory also holds `checks.json` and `export.log`. A failed export or geometry check retains the log and inputs for diagnosis. Select a new job directory for a corrected run. For degenerate triangles, inspect the failing operation, cutter overlap, short edges, sampling and mesh indices. Qualify an alternate construction against the same source features and expected geometry before using it across the size range.
