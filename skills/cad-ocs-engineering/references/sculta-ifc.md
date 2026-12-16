# Generate and verify Sculta IFC models

## Choose the source and representation

1. Check the component inventory and its actual model paths before generating a variant. Bind the drawing or source model revision, requested size, length unit, axes, datum, named bodies and required features. Keep the reviewed size table, its source references and the regeneration command in the owning job.
2. Use a Sculta-Pipe template for a family defined by repeatable operations. Prefer a revolved axial profile for a turned part and an extruded outline for a constant section. Use named parts for separate physical members. Give booleans enough cutter travel to clear the host. For sampled curves and lofts, choose sampling from the required chord error and corner correspondence. Check corners, runouts, end faces, openings and mating dimensions independently of mesh closure.
3. Use a local mesh input when a reviewed profile sweep, helix or other surface needs explicit vertices and faces. Keep the mesh generator, controlled source parameters and intermediates. Check winding, degeneracy and topology before using the mesh in Sculta. Use a file-based Sculta source with a relative `load("profile.obj")`. Record the representation and modeled simplifications, for example nominal thread envelope, explicit helix or clearance envelope.
4. Sculta IFC evaluates the whole script and writes IFC4X3_ADD2. Declare the unit with `units("mm")` or the selected source unit and verify the project assignment. Use the exporter `schema` command for supported IFC annotation fields. Author the IFC identity, class, spatial relationships or physical materials when the job requires them. Use a stable authored GlobalId when another job depends on the identifier. Visual materials and physical material data have separate inputs. Keep the editable Sculta-Pipe source and treat the IFC Body as the exchange representation.

## Run a reviewed size recipe

Select an existing Sculta IFC executable and a Python 3.12 environment with IfcOpenShell. The runner was exercised with IfcOpenShell 0.9.0. Use the installed skill directory for `SKILL_ROOT` and a new output directory per run. The plate and circular tube examples describe synthetic geometry.

```sh
"$SELECTED_PYTHON" "$SKILL_ROOT/scripts/sculta_ifc_job.py" \
  --exporter "$SCULTA_IFC" generate \
  "$SKILL_ROOT/examples/sculta-plate.sculta" \
  "$SKILL_ROOT/examples/sculta-plate.json" A "$JOB_DIR"
```

1. The [circular tube recipe](../examples/sculta-tube.json) uses `schema_version: 1`, a readable `family` and `sizes` keyed by variant identifier. Each row supplies a `source` reference, finite numeric `parameters` and independent `checks`. The runner also reads the original [unversioned plate recipe](../examples/sculta-plate.json). The validator rejects duplicate JSON keys, unknown fields and invalid check values. For a standards table, include the edition, figure or table, and the locator for the row. Put units in parameter names. Define explicit rows for supported combinations and include end-of-range or threshold cases in the check set.
2. The [Sculta-Pipe template](../examples/sculta-plate.sculta) substitutes `${name}` from the exact selected parameter names. Keep the model unit, construction logic, part names and datum in the template. The runner writes the rendered script to `model.sculta`. Use this template route for source that can run from the new job directory without external mesh assets.
3. The `checks` object gives `length_unit_m` in metres per project unit and `tolerance_mm` for coordinate comparisons. List the exact set of IFC Body products by distinct IFC name. Each product supplies `closed` and `bounds_mm`, with world-space minimum and maximum XYZ coordinates in millimetres. A product can also require the exact `ifc_class` and `global_id`. For a closed Body, `shell_euler` checks the list of shell Euler characteristics. `signed_volume_mm3` and `volume_tolerance_mm3` check total signed volume across shells.
4. Review the saved checks and IFC observations for each requested size. Run variants one at a time. Review class, containment, placement, construction, quantities and properties with the downstream reader when these facts matter to the job.

### List and preview a family

```sh
runner="$SKILL_ROOT/scripts/sculta_ifc_job.py"
template="$SKILL_ROOT/examples/sculta-tube.sculta"
recipe="$SKILL_ROOT/examples/sculta-tube.json"
"$SELECTED_PYTHON" "$runner" list "$recipe"
"$SELECTED_PYTHON" "$runner" preview "$template" "$recipe" D20-L40
```

`list` reports the permitted combinations. `preview` reports the selected dimensions, source, check expectations, rendered Sculta-Pipe and `preview_sha256`. Both commands read inputs without creating geometry. Pass the reviewed digest as `--preview-sha256 DIGEST` after the arguments to `generate` to require the same recipe, template and size.

### Measure a concentric tube section

The [tube template](../examples/sculta-tube.sculta) builds a closed circular tube on the Z axis. For each recipe section, set `type` to `concentric_tube`, `axis` to `x`, `y` or `z`, and `station_mm` to a plane coordinate inside the Body bounds. Give the two `center_mm` coordinates in ascending transverse axis order. Add `outside_diameter_mm`, `bore_diameter_mm` and a positive `tolerance_mm`. Select interior stations clear of mesh vertices. The example uses planes 0.25 mm inside each end and at mid-length.

The readback intersects the world-space mesh with each plane and requires two closed loops around the supplied centre. It measures the full polygon edges and reports ranges for outside and bore diameters and conservative radial wall bounds. The stated tolerance covers the tessellation error of the example. Positional clearances, self-intersections and other section shapes require their own checks.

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
2. IfcOpenShell reopens the staged IFC and composes object placements in world coordinates. The runner checks the project length unit, exact Body names, requested class and GlobalId, world bounds and triangular surface or shell topology. Closed Body checks include oriented edges and one incident triangle cycle per vertex. The receipt records representation, Euler characteristic, signed volume and requested tube section measurements.
3. A passed check publishes `model.ifc` and saves `receipt.json` with the measurements and hashes. The job directory also holds `checks.json` and `export.log`. A failed export or geometry check retains the log and inputs for diagnosis. Select a new job directory for a corrected run. For degenerate triangles, inspect the failing operation, cutter overlap, short edges, sampling and mesh indices. Qualify an alternate construction against the same source features and expected geometry before using it across the size range.
4. Run `"$SELECTED_PYTHON" "$SKILL_ROOT/scripts/sculta_ifc_job.py" verify "$IFC" "$CHECKS_JSON"` to repeat the same checks against a saved IFC. This command reports the IFC and check file hashes and measurements without invoking Sculta or writing a model.

## Qualify reviewed family variants

Copy the [qualification manifest](../examples/sculta-tube-qualification.json) with its recipe and template. List the reviewed sizes that exercise limits or a construction change. Give each case a reason. The manifest uses `schema_version: 1` and paths relative to the manifest. The runner validates the full selection before export and gives each case its own numbered job directory.

```sh
"$SELECTED_PYTHON" "$runner" --exporter "$SCULTA_IFC" qualify "$MANIFEST" "$QUALIFICATION_DIR"
```

The runner continues with independent variants after a failure. It writes one row per case to `qualification.json` with the preview hash, output hash on generation success, and failed stage and diagnostic if applicable. It exits with status 2 when a case fails. Keep generated case directories for diagnosis and reuse. Use a new qualification directory for a changed selection.

### Check IFC geometry regression

Use `compare BASELINE.ifc CANDIDATE.ifc CHECKS.json` to read both files against the same source-bound checks for named Bodies. This covers the requested dimensions, topology and section properties even when the triangulation changes. Add `--match-vertices` when the saved tessellation should retain the same world vertex observations and face counts for each closed Body. The receipt gives both IFC hashes, the checks hash and the observed results. Vertex matching covers point sets and face counts.

To run comparison as part of qualification, give the case a `baseline` object with relative IFC path `ifc` and `sha256`. Use `match_vertices: true` for the additional vertex gate. Choose a baseline of the same variant and retain its original file.

## Generate a model companion from the receipt

Run `"$SELECTED_PYTHON" "$runner" companion "$JOB_DIR" > "$JOB_DIR/model.md"`. The command verifies the IFC, checks, source and recorded assets before producing Markdown. It reads regeneration arguments from the receipt. Run the recorded command from the original job directory after setting the local runner and exporter paths. Keep the rendered Sculta source or the original relative source and asset paths beside the job.

To include an existing preview, pass `--preview-record VIEW.json`. Supply `image` relative to the job directory, `image_sha256`, the pictured IFC revision as `model_sha256`, and the readable `view` and `renderer` with version. The companion checks both hashes and links the recorded view.

## Construct formed strips and planar hollow sweeps

1. Use [formed strip profiles](../scripts/formed_profiles.py) when the source gives a planar centreline of straight runs, wall thickness and an inside radius for each bend. Call `formed_strip_profile(centerline, thickness, inside_radii, max_chord_error=...)` with one length unit throughout. Centreline vertices are intersections of the straight mid-thickness runs. The helper computes the inner and outer bend centres and radii, checks the tangent setbacks and returns a sampled simple outline. For Sculta use that `outline` with `extrude2d(outline, z0, z1)`. Confirm wall thickness and bend geometry against source dimensions and measure the reopened section. The synthetic channel and return-lip track exercise two and three bends respectively.
2. Use [planar hollow sweeps](../scripts/hollow_sweeps.py) with ordered stations that give the centre, forward tangent, inside radius and outside radius. Call `planar_hollow_sweep(stations, plane_normal=..., sides=...)`. The helper joins all rings, adds annular end faces and checks the oriented material shell and its through-bore topology. Use `mesh_obj` to serialize the result for a relative Sculta `load` path. Select ring and station spacing for the source tolerance. Check sweep clearance and self-intersection separately. The synthetic 90 degree elbow and 180 degree return exercise endpoint planes, circular bore rings and reopened IFC closure.

## Qualify generated bend meshes and record parameter sources

Use the [bend manifest](../examples/sculta-bends-qualification.json), [recipe](../examples/sculta-bends.json), [source dimensions](../examples/sculta-bends-source.json) and [template](../examples/sculta-bends.sculta) together with the existing `qualify` command. The registered `circular_sweep_v1` helper generates a circular centreline in XY from the origin with initial tangent +X. It takes the angle in degrees, bend and ring radii in millimetres, ring side count and centreline interval count. Preview computes the OBJ hash and helper hashes. Generate creates `profile.obj` beside the script. The receipt binds that file to the export and the companion command includes it for replay.

A size row may specify a readable `representation` and `provenance` groups. Each group identifies its parameter names, unit, evidence status, recipe-relative source path, SHA-256 and source location. Group parameters that share all these facts. Cover each parameter exactly once when supplying groups. Keep the source files with the recipe. A hash check verifies the revision. Review the transcribed values against the named location.

## Measure stepped bores and panel layers

Add these optional fields to a closed product in the check file. The examples use synthetic dimensions in millimetres.

```json
{"bore_pattern":{"axis":"z","centers_mm":[[-10,0],[10,0]],"entry_mm":10,"end_mm":0,
"diameter_mm":4,"counterbore_mm":8,"depth_mm":3,"tolerance_mm":0.005,"blind":false}}
```

The [interface reader](../scripts/ifc_interfaces.py) extracts coplanar boundary loops at the opening, shoulder and end. Use circular rims with at least eight samples and opposite extrema. The reader estimates centres from transverse extrema, checks rim vertex diameters and shoulder depth, tests the centreline for a blind floor or through exit, and reports consecutive centre distances. The checks cover the listed locations.

```json
{"layer_stack":{"axis":"z","layers":[{"material":"Face","thickness_mm":4},
{"material":"Core","thickness_mm":6}]}}
```

Use a flat panel with its thickness along the declared world axis. The reader compares the IFC material layer set in stored order, converts layer thicknesses to mm and compares their sum to the measured Body extent. Use JSON null for a layer without a material. A zero-thickness membrane retains its layer position. This check covers layer metadata and overall geometry.

## Compare two posed IFC sections

Run `"$SELECTED_PYTHON" "$runner" gap REQUEST.json`. Supply `first` and `second` objects. Each has an `ifc` path and `checks` path relative to the request, IFC `sha256`, named `body`, a rigid 4 by 4 `matrix` from IFC world mm to the common frame (translation in the last column), and `side` equal to `min` or `max`. Optional `loop` selects a zero-based loop by increasing absolute section area. A coaxial sleeve bore normally uses loop 0. Omit the index to use the outer envelope of all loops.

At the request root give `axis` and `station_mm` for the section plane, a different Cartesian `direction` for the gap and increasing `span_mm` endpoints along the remaining axis. Choose a section clear of mesh vertices. For example, use Z normal, positive Y measurement and an X span for a transverse groove. Use lowercase axis names. The reader computes second minus first along the measurement axis over the common span at the combined polygon breakpoints. It reports minimum and maximum signed gaps and their stations. These measurements cover the selected section and pose.

## Technical sources

[Sculta language and formats](https://github.com/wrong-nebula/sculta/blob/main/docs/reference/language-and-formats.md). [Sculta IFC export and model data](https://github.com/leomrocha/sculta-ifc).

## Resume qualification

Supply `qualify --resume MANIFEST JOB` to retain the earlier report and verify prior case files. The runner rechecks any specified baseline and writes a new attempt directory for each failed or changed case. Use one writer per job. Each optional panel layer `identity` contains `source_id`, `resource_id`, `release`, `source_record_id` and a positive integer `revision`. The report repeats that requested identity alongside observed names and thicknesses. Resolve the revision in the material catalogue before assignment.
