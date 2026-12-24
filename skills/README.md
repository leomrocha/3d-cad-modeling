# Project skill catalogue

[Drawing, fit and assembly review](cad-ocs-engineering/references/cad-review.md) covers projection, section comparison, joint fitting, temporary aids, tool access and model purpose.

## Skills supplied by this repository

1. [cad-ocs-engineering](cad-ocs-engineering/SKILL.md) — OCS modeling contracts, guarded session control, component iteration, geometry checks, saved results and computational handoffs.
2. [cad-drawing-inspection](cad-drawing-inspection/SKILL.md) — inventories DXF entities, units, layers, spaces and nested transforms.
3. [cad-source-intake](cad-source-intake/SKILL.md) — preserves source files, hashes, request scope and corrected input revisions.

4. [CAD MCP translator](cad-mcp-translator/SKILL.md) — adapt an operation to a selected endpoint and qualify it independently. [Save and reuse a job-local tool snapshot](cad-mcp-translator/references/operations.md#bootstrap).

5. [CAD format translator](cad-format-translator/SKILL.md) — convert model files, generate geometry or translate editable source. [Blender exchange, conversion routes and verification](cad-format-translator/references/conversion.md). [Export an assigned DXF solid to IFC](cad-format-translator/references/conversion.md#export-an-assigned-dxf-solid-to-ifc). [Classify an IFC model by storey](cad-format-translator/references/conversion.md#classify-an-ifc-model-by-storey). [Assign an IFC object to a storey](cad-format-translator/references/conversion.md#assign-an-ifc-object-to-a-storey). [Find objects in an IFC model](cad-format-translator/references/conversion.md#find-objects-in-an-ifc-model). [Read IFC classification and preserve user properties](cad-format-translator/references/conversion.md#read-ifc-classification-and-preserve-user-properties). [Edit selected IFC objects and restore selection](cad-format-translator/references/conversion.md#edit-the-selected-ifc-objects-and-restore-selection). [Rename an object in an open IFC model](cad-format-translator/references/conversion.md#rename-an-object-in-an-open-ifc-model). [Assign a catalogue material to an open IFC object](cad-format-translator/references/conversion.md#assign-a-catalogue-material-to-an-open-ifc-object). [Create provisional thermal zones from IFC rooms](cad-format-translator/references/conversion.md#create-provisional-thermal-zones-from-ifc-rooms). [Find features related to IFC rooms or zones](cad-format-translator/references/conversion.md#find-features-related-to-ifc-rooms-or-zones). [Read thermal assignments on each side of an IFC wall](cad-format-translator/references/conversion.md#read-thermal-assignments-on-each-side-of-an-ifc-wall).
   1. [Edit membership in an IFC object group](cad-format-translator/references/conversion.md#edit-membership-in-an-ifc-object-group).
   2. [Export IFC from a CAD application](cad-format-translator/references/conversion.md#export-ifc-from-a-cad-application).
   3. [Export a selected Blender mesh to IFC4](cad-format-translator/references/conversion.md#export-a-selected-blender-mesh-to-ifc4).
   4. [Export one placed OpenSCAD object to IFC4](cad-format-translator/references/conversion.md#export-one-placed-openscad-object-to-ifc4).
   5. [Export one CadQuery assembly occurrence to IFC4](cad-format-translator/references/conversion.md#export-one-cadquery-assembly-occurrence-to-ifc4).
   6. [Export a selected Fusion solid to IFC4](cad-format-translator/references/conversion.md#export-a-selected-fusion-solid-to-ifc4).
   7. [Inspect scalar properties of an IFC model material](cad-format-translator/references/conversion.md#inspect-scalar-properties-of-an-ifc-model-material).
   8. [Inspect construction in an open IFC model](cad-format-translator/references/conversion.md#inspect-construction-in-an-open-ifc-model).
   9. [Review and revise an IFC building classification](cad-format-translator/references/conversion.md#review-and-revise-an-ifc-building-classification).

6. [Material catalogue](material-catalogue/SKILL.md) — searches source metadata, registers originals, and compiles, searches and corrects reviewed local records. [Identify material candidates from pictures, records or details](material-catalogue/SKILL.md#identify-material-candidates-from-source-evidence). [Standalone material source download](material-catalogue/references/material-source-download.md).
   1. [Use a reviewed record for IFC assignment](material-catalogue/SKILL.md#use-a-reviewed-record-for-ifc-assignment).

7. [Assign a reviewed material to a DXF object](cad-ocs-engineering/SKILL.md#assign-a-reviewed-material-to-a-dxf-object) — saves an exact reviewed catalogue assignment on one modelspace DXF `3DSOLID` or `MESH` in a new drawing.

8. [Assign a reviewed material in OpenCADStudio](cad-ocs-engineering/SKILL.md#assign-a-reviewed-material-in-opencadstudio) writes the reviewed reference to one selected native entity and optionally saves a new DWG or DXF.

Install these skills using the [README instructions](../README.md#installing). The [tools page](../docs/tools.md) lists the Python helpers. Each skill directory includes its runtime files and dependencies. OCS engineering (`cad-ocs-engineering`) includes its OCS control and geometry adapters. [Package maintenance](../docs/skill-packaging.md).

## Component CAD procedure index

1. **Job contract:** [component requirements and action records](cad-ocs-engineering/references/component-procedure.md).
2. **Model reuse:** [existing-model checks, catalogue status and configuration selection](cad-ocs-engineering/references/existing-model-start-check.md).
3. **Source interpretation:** [drawing features](cad-ocs-engineering/references/drawing-feature-checks.md), [limits, datums, drawing scale and dual units](cad-ocs-engineering/references/dimension-limits-and-datums.md), [source-image inspection and retrieval routes](cad-ocs-engineering/references/source-view-evidence.md), [variant tables and fastener standard editions](cad-ocs-engineering/references/source-variant-tables.md).
4. **Traced geometry:** [calibrated coordinates](cad-ocs-engineering/references/calibrated-trace.md), [source-vector perimeter chains](cad-ocs-engineering/references/source-perimeter-chains.md), [profile extrusion](cad-ocs-engineering/references/profile-reference.md).
5. **Construction:** [rounded hollow sections](cad-ocs-engineering/references/source-first-and-tube.md), [axial motors, finite drill points and round-ended keyways](cad-ocs-engineering/references/axial-motor.md), [rectangular envelopes](cad-ocs-engineering/references/envelope-reference.md), [guarded envelope runner](cad-ocs-engineering/references/envelope-job-runner.md), [Pixhawk clearance geometry](cad-ocs-engineering/references/pixhawk.md), [annular references](cad-ocs-engineering/references/annular-reference.md), [guarded annular job runner](cad-ocs-engineering/references/annular-job-runner.md), [hexagonal references](cad-ocs-engineering/references/hexagonal-reference.md), [toroidal references](cad-ocs-engineering/references/toroidal-reference.md), [spherical-seat profiles](cad-ocs-engineering/references/spherical-seat-profile.md), [conical-washer profiles](cad-ocs-engineering/references/conical-washer-profile.md).
6. **Component checks:** [bearing geometry](cad-ocs-engineering/references/existing-bearing.md), [battery shells and terminals](cad-ocs-engineering/references/existing-battery.md), [tabbed battery cases](cad-ocs-engineering/references/tabbed-battery.md), [smallBMS saved geometry](cad-ocs-engineering/references/small-bms.md), [shared feature comparisons](cad-ocs-engineering/references/shared-feature-checks.md).
7. **Assemblies:** [manufacturer placements](cad-ocs-engineering/references/manufacturer-assembly.md), [scaled imports](cad-ocs-engineering/references/scaled-assemblies.md), [root unit-change plans](cad-ocs-engineering/references/assembly-units.md), [STEP solid inventories](cad-ocs-engineering/references/step-solid-inventory.md), [annular seat contact checks](cad-ocs-engineering/references/assembly-evidence.md#interfaces-installation-and-contact), [equal-angle countersunk fit](cad-ocs-engineering/references/assembly-evidence.md#equal-angle-countersunk-fit).
8. **Completion:** [saved source metadata](cad-ocs-engineering/references/source-metadata.md), [retained-file manifests and native gallery previews](cad-ocs-engineering/references/retained-artifact-checks.md), [owned-document cleanup](cad-ocs-engineering/references/document-cleanup.md), [required package completion and registration](cad-ocs-engineering/references/package-completion.md).

The [tools page](../docs/tools.md) lists the packaged helper implementations and their source-bound geometry roles.

## OCS engineering procedures

Carry the assembly planner's `inventory_pin` into the batch preview. If a model, input sheet or catalogue revision changes, refresh the plan before the write. A saved occurrence keeps its definition key when only its placement changes.

Use `selected_route` with `resource` and `method` to select a qualified batch route. For cost ranking, supply `objective` with the `metric` (`elapsed` or `charge`), `unit`, `observation` and `basis`. Supply matching `cost_observation` records on the candidate methods. Each record identifies its `qualification_sha256` and the measured `setup`, `execution`, `correction` and `verification` times, or its `charge`. The ranker checks capability and reuse priority before cost and keeps catalogue order when costs tie or a comparison lacks evidence.

The [CAD reader descriptors](cad-ocs-engineering/scripts/cad_review_contracts.json) describe the installed CAD operations and their dependency files. A staged isolated entry calls `run_isolated(expected_operation, request_path)` with its fixed operation. Supply the `operation` and `inputs` envelope and check the returned `request_sha256` against the request bytes. The isolated `projection` and `purpose` readers accept data records. File-dependent readers and scalar receipt verification use the authorized project runner. Use `operation_catalogue.py --catalogue CATALOGUE cad-reader OPERATION` to check a local registration.

For an assembly purpose request, first save the project reader's result from `assembly_plan.py`. Run `cad_review.py ASSEMBLY_RESULT.json --assembly-occurrence HOUSING/BRACKET` and supply the exported JSON to the isolated reader. The export includes checks that passed prerequisite validation, including prerequisites on other occurrences.

Run `assembly_plan.py REQUEST.json` for a read-only assembly decision. Provide `stage` with the project `stage_ref`, its eligibility `status` and the decision `purpose`. Use `spatial` for layout, `interface` for a named mounting or connection question and `exact` for comparison against the complete source inventory. The planner includes transitive prerequisites across occurrences and retains open checks when the current representation supplies only part of the evidence.

Each entry in `occurrences` supplies its `path` as a list of occurrence IDs, a relative `component_request`, `domain`, `representation`, `geometry_state` as nominal or actual, and `placement` with `unit`, `origin`, `axes` and `pose`. Supply the source `inventory` keyed by feature ID, the current `revisions` and existing `checks`. Each source feature names its `source`, revision `dependencies`, applicable `purposes` and available `operation`. Use `feature_ids` to select the interface under review. Spatial and interface omissions carry their reason and the condition that reopens them.

Use the feature priority `contradiction`, `shared_datum` or `local`. Declare other feature prerequisites using their `occurrence_path` and `feature`. When recording a check, retain its `input_sha256`, evidence and the planner's `prerequisite_pins`. Interface measurements include a measurement record or a scalar assessment. Exact results require detailed geometry and an independent comparison for every source feature. Scalar checks require the applicable source-backed limit and the Feature Tolerances receipt. Retain nominal and surveyed dimensions with their respective scopes.

Run the planner again after each result. The next operation names the occurrence and feature. The result also includes reusable evidence, unresolved prerequisites, omissions, and any proposed work-list update for the authorized runner. Include the latest attempt for each feature to suppress repeated attempts with identical inputs. For an uncertain attempt, retain its original request ID for recovery.

[Deliver a batch using local methods](cad-ocs-engineering/references/batch-delivery.md) covers catalogue-based method selection, recovery and saved-model verification.

For a project with an Engineering Skills CAD stage policy, use the guarded `ocs_control.py execute` and `batch_delivery.py` entry points. Run from the project or its bound runtime and set `ENG_SK_LAUNCHER` to the operator's installed launcher. Set `ENG_SK_SESSION` when the operator prepared the job in a named launcher session. Supply `--stage-file` with the prepared job's `request_id`, `operation`, `stage_ref` and authorized `effect_id`. Each entry point asks the launcher to verify project policy and the prepared job in the operator journal.

- For an editor write, the effect target contains the editor document ID as text and its integer revision. The payload digest hashes the canonical JSON object containing `session_id` and `payload`, where `payload` is the native request. After an uncertain response, use `ocs_control.py reconcile` with the original session, document ID, editor request ID, job request ID and handoff ID. Supply the original write payload with `--request-file` and the original effect ID with `--effect-id`. The launcher verifies the session, document revision and editor request through the effect binding.
- For a batch, the effect target contains `source_digest` and the absolute `output_target`. The payload digest hashes canonical JSON with `preview_digest`, absolute `request` and `catalogue` paths, `catalogue_digest`, `selected` as the catalogue row and resource pair, `runner_digest`, `delegated` and `child_effect_id`. Pass `--child-effect-id` for a delegated writer. The worker uses its own effect with `delegated: false`, a null `child_effect_id` and the original parent handoff ID. If delivery stops after staging the readback, run `batch_delivery.py REQUEST OUTPUT --recover-workspace WORKSPACE` with the original request and output. Recovery checks the artifact set, measures required footprint clearances and submits the bound receipts. Recovery needs the footprint verification dependencies for an interior footprint request.

Canonical JSON uses sorted keys, UTF-8 text, comma and colon separators without spaces, and finite numbers. Digests use SHA-256. Editor and batch result submissions include the original target, payload digest and effect ID. A batch publishes only the expected regular files after the launcher confirms the applicable receipts are current and match their handoffs.

[Reusable geometry, recovery and artifact methods](cad-ocs-engineering/references/generic-integration.md) covers stable records, incremental checkpoints, plates, bounded profiles, equal-radius belt wraps, sidewall cuts, insertion, world-space translations of nested inserts, quantities, native solid and straight polyline boundary views and split straight-edge checks with caller-supplied inputs.

1. [OCS control](cad-ocs-engineering/references/ocs-control.md) — session discovery, installed schemas and guarded requests.
   [Model-aligned native views](cad-ocs-engineering/references/ocs-control.md#capture-a-model-aligned-native-view) covers the model up direction and mating-interface close-ups.
   [Incremental saving](cad-ocs-engineering/SKILL.md#save-work-in-progress) preserves IN_PROGRESS native models and supporting files at verified checkpoints throughout long jobs. The pre-save audit uses the checkpoint destination.
2. [Computational engineering](cad-ocs-engineering/references/computational-engineering.md) — equations, geometry/material/solver contracts and representation handoffs.
3. [Capability evidence](cad-ocs-engineering/references/sources-and-capabilities.md) — original dated OCS and tool findings with source locators.
4. [Non-geometric requirements](cad-ocs-engineering/references/non-geometric-requirements.md) — explicit source-pinned tasks whose scope requires no CAD geometry.
5. [Prepare a batch of CAD operations](cad-ocs-engineering/SKILL.md#prepare-a-batch-of-cad-operations) covers grouping targets by action, input entity and output, reviewing unit-normalized rows, and qualifying the selected catalogue operation with readback before applying those rows.
6. [Resolve batch targets against measured geometry](cad-ocs-engineering/SKILL.md#resolve-batch-targets-against-measured-geometry) covers occurrence paths, named selections, distance conditions from measured references, DXF inventories, and target and reference checks after reopening.
7. [Generate positions on a planar reference](cad-ocs-engineering/references/planar-positions.md) covers ordered coordinates, tangent directions, and transferring position IDs, units and frames to a batch action.
8. [Position and orient occurrences in 3D](cad-ocs-engineering/references/spatial-positions.md) covers prism, cylinder and sphere positions, mounting directions, parent and world transforms, and distance and placement checks.
9. [Resolve row spacing and measure surface gaps](cad-ocs-engineering/references/row-spacing.md) covers centre pitches, face gaps, border margins, residual spacing and clearance measurements between placed shapes.
10. [Place existing occurrences at reviewed destinations](cad-ocs-engineering/references/existing-batch-placement.md) covers matching DXF INSERT entities to position IDs, moving them in their parent frames, resuming individual requests and checking saved placements.

11. [Create a group of elements](cad-ocs-engineering/references/batch-creation.md) covers drawing circles, holes in a selected solid and shared part occurrences.
12. [Modify selected dimensions and properties](cad-ocs-engineering/references/batch-modification.md) covers reuse of verified correction steps, driving sketch dimensions, STEP bore enlargement and changes to selected XCAF bar lengths and occurrence names.
13. [Replace selected occurrences or features](cad-ocs-engineering/references/batch-replacement.md) covers the `replace occurrence` action, catalogue part selection, measured keyed seats and placement readback.

## Installed package references

1. [Bundled OCS runtime](cad-ocs-engineering/references/ocs-runtime.md), [model and coordinate-check contract](cad-ocs-engineering/references/model-contract.md) and [caller-owned paths](cad-ocs-engineering/references/paths.md) explain cad-ocs-engineering execution from its installed directory.
2. [Package maintenance](../docs/skill-packaging.md) records canonical code ownership, distribution generation and isolated checks.
3. [Generate and verify Sculta IFC models](cad-ocs-engineering/references/sculta-ifc.md) covers reviewed size recipes, Sculta-Pipe templates and standalone IFC export with independent geometry readback.

Choose a modeling operation using the [operation selection procedure](../docs/modeling-operation-selection.md).

## Component-driven implementation

[Component CAD iterations](cad-ocs-engineering/SKILL.md) checks source readiness, records individual action occurrences and requires an applied verified skill or script improvement per completed CAD design. Use the [parts catalogue configured at setup or refresh](cad-ocs-engineering/references/modeling-operation-selection.md#set-up-and-refresh-the-local-operation-catalogue) to find existing components. Save component models, recipes and inspection results in the modeling job's configured output directory. [Part-index access](../scripts/part_index.py) and [component source and action records](../scripts/component_records.py) operate on explicit data paths.

## Source intake

For an image region that deterministic inspection leaves open in a project with stage control, use `vision_provider.py` with the selected crop and registered deployment. Put the prepared `request_id`, `stage_ref`, `evidence_digest`, `cad_request_id` and `exception` in the vision configuration. Use the exception kind `image-region` and retain its authorized `trigger`, `deterministic_failure` and `scope`. The dispatcher checks the prepared input and records the attempt. Use the original launcher request ID to reconcile an uncertain send. Use the saved-response input for local replay.

1. [Record source files, revisions and job scope](cad-source-intake/SKILL.md) implements source capture, corrections and protected revisions for the shared intake action. Explicit visual requests publish reusable observation receipts; component jobs can bind their IDs through `required_observations`, and `model_plan.py` verifies artifact digests, units, permitted use and any required planar estimate before reuse.

## DXF inspection

1. [Inspect a DXF drawing before selecting a profile](cad-drawing-inspection/SKILL.md) records source entities, units, spaces, layers and nested block transforms.
2. [Search one DXF layout](cad-drawing-inspection/SKILL.md#search-one-dxf-layout) finds entities by their stored properties and returns their lookup handles.

## Circular opening inspection

1. [Saved circular boundaries](cad-ocs-engineering/references/circular-boundary-checks.md) — associates full circular cap loops, analytic curve parameters and reciprocal cylindrical face boundaries.
2. [Material between parallel bores](cad-ocs-engineering/references/shared-feature-checks.md#check-material-between-parallel-bores) — checks separation and available material for indexed holes through a common wall.

## Source-bound screw construction

1. [Hex-head and cylindrical-shaft reference](cad-ocs-engineering/references/hex-screw-reference.md) — source pins, explicit frame, joined solid and native feature checks.
2. [Shorten a retained nominal shaft](cad-ocs-engineering/references/hex-screw-reference.md#shorten-a-retained-nominal-shaft) — checked source copy, bounded tip cut and head preservation.

## Exact source and partial-work procedures

1. [Exact source checks](cad-ocs-engineering/references/exact-source-checks.md) — complete curves, material-domain proofs, outward face orientation, ruled patches, persistence, capture identities and shaded layer colours.
2. [Component completion](cad-ocs-engineering/references/component-completion.md) — incremental saves and final source/metadata/persistence/cleanup evidence plus an applied verified reusable improvement.

## Reversible source workflows

1. [Conditioning, exact equivalence and solid transfer](cad-ocs-engineering/references/reversible-source-workflows.md) — bounded input transforms, preserved strict failures, unchanged native evidence and checkpoint identity.

## Insertion recovery and verified resume

1. [Insertion, resume and assembly verification](cad-ocs-engineering/references/insertion-resume-verification.md) — verified defaults, point-only correction, pinned checkpoints, repeated-instance matching and preserved source anomalies, and separate storage and installed occurrence checks.
2. [Recover a batch of DXF block insertions](cad-ocs-engineering/references/insertion-resume-verification.md#recover-a-batch-of-dxf-block-insertions) covers request journals, saved DXF readback and dependent writes after interruption.
3. [Replace individually addressed nested inserts](cad-ocs-engineering/references/insertion-resume-verification.md#replace-individually-addressed-nested-inserts) covers occurrence uniqueness, exact handle erasure and retained geometry comparisons.
4. [Review an installation on a revised host](cad-ocs-engineering/references/assembly-evidence.md#interfaces-installation-and-contact) checks occurrence geometry and placement changes before reusing mating and service evidence.

4. [Verify an assembly at a second index position](cad-ocs-engineering/references/assembly-evidence.md#verify-an-assembly-at-a-second-index-position) checks moving and fixed occurrences and lock geometry.

5. [Relieve a headed pin at a flat seat](cad-ocs-engineering/references/generic-integration.md#relieve-a-headed-pin-at-a-flat-seat) preserves the shank and checks installed withdrawal.

## Surface and mesh recovery

1. [Numerical surface and mesh recovery](cad-ocs-engineering/references/surface-mesh-recovery.md) — bounded rational evaluation, triangle checks, DXF layer derivatives, cancellation effects and caller-selected persistence operations.

## Optional contributions

1. [Contribute a verified modeling improvement](cad-ocs-engineering/references/contributing.md) covers the local preview, checked branch and separate choice to publish.

## CAD MCP translator procedures

1. [Bootstrap, adapt and verify one operation](cad-mcp-translator/references/operations.md).
2. [Contribute a translator improvement](cad-mcp-translator/references/contributing.md).
3. [Model, edit and export through Sculta MCP](cad-mcp-translator/references/operations.md#sculta-mcp-modeling-and-export).
4. [Plan a SOLIDWORKS dimension edit and prepare a VBA handoff](cad-mcp-translator/references/solidworks.md).

## Navigation and repair

1. [Model navigation](cad-model-navigation/SKILL.md) covers occurrence identities, nested placement, materials, visible layers and catalogue lookup. [Saved assembly checks](cad-model-navigation/references/assembly-validation.md) · [Object names and floor assignment](cad-model-navigation/references/floor-assignment.md) · [Editable object tags](cad-model-navigation/references/object-tags.md) · [Review and edit thermal zones](cad-model-navigation/references/thermal-zones.md).
2. [Model repair](cad-model-repair/SKILL.md) checks the original geometry and native history, the repaired assignments, and repeat application. [Source-linked correction](cad-model-repair/SKILL.md#source-linked-correction) binds role, diameter and outline changes to the affected source revision and model feature, then checks the saved revision.
3. [Assign a reviewed material to a Blender mesh object](cad-model-repair/SKILL.md#assign-a-reviewed-material-to-a-blender-mesh-object) saves the exact reviewed catalogue reference on one Blender Object and reads it from a saved `.blend` file.
4. [Search an open Blender view layer](cad-model-repair/SKILL.md#search-an-open-blender-view-layer) returns native Object references that match the supplied clues.
5. [Select a Blender search result](cad-model-repair/SKILL.md#select-a-blender-search-result) applies and verifies a selection of exact Object references in the current view layer. The same procedure covers single-object Select Pattern in the editor.
6. [Name or classify a selected IFC object](cad-format-translator/references/conversion.md#name-or-classify-a-selected-object-in-an-open-ifc-model) applies when creating or inserting IFC occurrences or revising one by GlobalId. [Selected model object revision](cad-model-repair/SKILL.md#name-or-classify-a-selected-model-object) covers selection, history and reporting.

## Service clearance

1. [Service clearance](cad-ocs-engineering/references/service-clearance.md) covers sampled lock withdrawal, feature-height settings, extruded-profile gaps, straight translation, nominal seating contact, seated lifts, nested bore guards, source-attributed endpoints and interference witnesses. It includes support-footprint clearance on plates with circular apertures, static box separation, continuous planar linkage bounds and a continuous reserve bound from sampled fixed-axis poses. See the [tool approach to an installed opening](cad-ocs-engineering/references/service-clearance.md#check-a-straight-tool-approach-to-an-installed-opening).

- [Staged service clearance](cad-ocs-engineering/references/service-clearance.md#carry-removed-occurrences-through-a-service-sequence) checks ordered straight moves and exact occurrence releases.
- [Source assembly evidence](cad-ocs-engineering/references/assembly-evidence.md) covers occurrence frames, installed boundary samples with colour and layer, fit and contact witnesses, source trims, source-preserving STEP wrappers and shell orientation. [Fit datums over retained solids](cad-ocs-engineering/references/assembly-evidence.md#fit-datums-over-retained-solids) checks layout lines on an existing assembly.
- [Job history archives](cad-ocs-engineering/references/job-history-archive.md) preserve and verify raw receipts and debug histories for each revision.

[Photo and multi-view blueprint handoff](cad-ocs-engineering/references/source-view-evidence.md#ruler-photographs-and-multi-view-blueprints) covers independent photo controls and orthographic landmark agreement. [Mating-interface evaluation](cad-ocs-engineering/references/assembly-evidence.md#judge-a-mating-interface) applies the job’s stated fit to measured geometry.

[Modeling operation selection](cad-ocs-engineering/references/modeling-operation-selection.md) specifies component reuse, family edits, scripted and guided providers and job evidence. Each skill includes the procedure, local operation catalogue and OpenCV operation probes. Setup and refresh record user-confirmed resources and operation dependencies.

[Optional OpenCV setup](cad-opencv-setup/SKILL.md) qualifies a selected interpreter for the image operations in drawing inspection and source intake.

[Source intake](cad-source-intake/SKILL.md) can run a supplied local SAM checkpoint with box or point prompts and preserve the earlier mask when correcting an instance.

[Two-photo measurement and learned-mesh readback](cad-ocs-engineering/references/source-view-evidence.md#two-product-photos-and-a-learned-mesh) covers camera sensitivity, independent dimensions and geometric checks after an edit.

[Hand-drawn concept sketches](cad-drawing-inspection/SKILL.md#hand-drawn-concept-sketch) links each part, relationship and dimension to its mark on the page. The [CAD handoff](cad-ocs-engineering/references/source-view-evidence.md#use-a-hand-drawn-concept-for-cad) uses those observations for catalogue lookup, approximate layout and dimensioned features.

[Standard fastener variants](cad-ocs-engineering/references/source-variant-tables.md) covers generator checks and the represented diameter of cosmetic threads.

Model workflows require existing local files or a user-supplied service with the model already loaded. Skill installation and execution must never fetch models.

[Installed modeling operations](cad-ocs-engineering/references/modeling-input-operations.md) gives runtime inputs and outputs for family generation, geometry retrieval, feature recovery, editable sequences and metric reconstruction. [Standard screw selection and generation](cad-ocs-engineering/references/modeling-input-operations.md#a-missing-standard-fastener) covers reviewed ISO 4017 rows, catalogue reuse, exposed length parameters and cosmetic-thread STEP generation.

[Plan a component job and compile reviewed source tables](cad-ocs-engineering/references/job-planning.md).

Use `occurrences[].observations[feature]` in an assembly request to identify an open feature's required `boundaries`, `operation_revision` and `candidates`. Each candidate supplies its view ID, view or section kind, source revision, unit, reference axes, evidence of visibility, independent reference, registration measurements and measured effort in a common unit. Classify each boundary as `visible`, `obscured` or `unobserved`. Record observation attempts in time order under `occurrences[].attempts`. Keep the assessment input digest, operation revision, observation digest and returned observation record. Use `observation_result: "OBSCURED"` when the performed observation still obscures the boundary and keep prior valid evidence in `last_valid_result`.

Run [local feature recovery](../scripts/shape_recover.py) with `--feature-request REQUEST.json`. Provide `family` as `slot`, `pattern`, `revolution` or `hollow_sweep`. Provide two acquisitions under `primary` and `independent`, each with the view ID, acquisition ID, source revision, reference axes, section plane, withheld registration landmarks and measured material or void boundaries. Supply the profile measurements in `primary.measurements`. Supply measured bore circles in both sections for a pattern. Supply the exchange path and SHA-256 under `exchange`. Local recovery reads one STEP solid for slots, patterns and revolutions, or a watertight indexed OBJ mesh for a hollow sweep. The request uses millimetres. Supply `boundary_mm`, `plane_precision_mm` and dimensionless `parallel_tolerance` in `limits`. Also supply `chord_error_mm` for STEP sections and `center_mm` and `radius_mm` for patterns. Use a local Python 3.12 environment with CadQuery, SciPy and Shapely for section assessment, and Trimesh for OBJ readback. Keep requests, source material and assessment output in the owning project.

Set `physical_decision.outcome` to `fit`, `clash-list`, `motion`, `check-order` or `find-order` in an assembly request. The planner returns a CAD review request only for an eligible decision. Order trials require an interface or exact purpose and verified feature checks. Supply `required_features` with occurrence paths and feature IDs to identify the relevant checks when the assembly request covers additional work. Run the returned request through [CAD review](../scripts/cad_review.py).

For fit and motion, supply the occurrence inventory, common unit, required gap, numerical uncertainty and a nonempty coverage source string. Each occurrence supplies its geometry kind, source, revision and frame. Use `boxes` for actual material boxes with positive extent on all three axes, `enclosure` for conservative boxes or `step` for a pinned millimetre STEP solid. A required box clearance covers the whole linear path. Overlapping enclosures leave the pair open. Supply `fractions` and `solid_controls` when STEP refinement is required. A fixed-axis rotation uses a reviewed range, radius bound, sample error, pivot, axis and one fixed obstacle. A deformable cable requires separate continuous evidence.

For an order, supply the occurrence roles, initial occurrences, task definitions, joints and coverage source. Each task gives its prerequisites, tools, support, physical access requirements and constraint source. Use `state: "fixed"` for each support that stays in place during the task. The order check requires this support state. Released tools and aids cannot provide support. Engagement and lock tasks identify the joint and its participants. Joint withdrawal entries identify withdrawal tasks. Provide a motion for each placement, move, seating and withdrawal, plus a seating contact witness for a seat task. Withdrawal requires a nonzero translation. Each displacement carries its supplied uncertainty into later clearance checks. Record a prescribed order under `order` for `check-order`. An interrupted trial resumes with its checkpoint and the same job, order and verified prefix. For `find-order`, place the task records under `job` and supply a positive `budget` for prefix expansions and trials per call. Supply an optional `candidate` order to check first. Use `objective: "duration_s"` with measured task durations or previous-task durations to compare alternatives. Store checkpoints and evidence in the owning project.
