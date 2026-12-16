# Repository audit and improvement propositions

The audit covers Git tree `1e6b726`. Start with index loading and package diagnostics. Both changes remove work from repeated checks without changing the model, the material record or the engineering tolerance. Then automate the choice of the next operation and recovery after interruption.

## Scope and evidence

Git lists 710 files and 20,806,498 bytes of content. The inventory includes 126 files under [scripts](../scripts), 362 under [skills](../skills), 157 under [tests](../tests), 39 under [docs](../docs), eight under [format translation](../format_translation), four under [MCP translation](../translator), two under [maintenance](.) and twelve under the root and GitHub configuration combined. Python accounts for 478 files, including 113 test modules whose names start with `test_`. Grouping by exact bytes gives 263 distinct Python contents. Python parsed each distinct source. The review followed selected execution paths across those directories. The [snapshot audit](check_repository.py) checked paths, file links, text rules and generated package content. The [materials page check](../docs/generate-materials-catalogue.sh) compared the published Markdown source with the catalogue.

The snapshot audit reported zero errors and 560 review notices. The materials page check passed. The behavioral sample covered 12 modules under `tests/` with the names `test_component_tools.py`, `test_model_inventory.py`, `test_repository_audit.py`, `test_operation_catalogue.py`, `test_material_catalogue_core.py`, `test_material_catalogue_store.py`, `test_skill_portability.py`, `test_skill_package_build.py`, `test_ifc_architecture.py`, `test_annular_job_runner.py`, `test_envelope_job_runner.py` and `test_batch_selection.py`. Pytest reported 230 passes, 211 passing subtests and one portability failure. Proposition 7 identifies the failing reference. The inventory covers the whole tree. The behavioral sample covers selected workflows.

The nine skills include independent distributions. Identical files account for 2,237,507 of the 5,356,613 Python bytes beyond one copy of each distinct content. Keep independent installations. Merge maintenance responsibilities at the source. A syntax tree comparison found no identical function bodies spanning at least seven lines in different filenames among distinct non-test Python contents. This comparison ignores signatures and comments and retains local names. The consolidation candidates below share responsibilities across different implementations.

## Measured performance

[Part index loading](../scripts/part_index.py#L33) computes SHA-256 over the entire input inside the row loop. An index with N rows and B bytes causes N × B bytes of hash input. For the larger fixture this means 791,120,000 bytes instead of 197,780 bytes per call.

| Synthetic rows | JSON bytes | Current median, seconds | One digest per call, seconds |
| ---: | ---: | ---: | ---: |
| 1,000 | 47,780 | 0.1465 | 0.0142 |
| 4,000 | 197,780 | 1.9827 | 0.0459 |

The measurement used Python 3.12 and three sequential calls per condition. For each integer i from zero through N minus one, the fixture stored `id` as its decimal string and `name` as `Example component ` followed by that string. Python wrote the list with default `json.dumps` settings. A process-local experiment reused the first SHA-256 object within each call. Every output row matched the original result, including the path and hash. These times cover index loading only. The remaining performance propositions need their own measurements.

## Propositions in implementation order

### 1. Compute one index hash and prepare one inventory per audit

Move the digest before the loop in `load_index`. [Inventory reconciliation](../scripts/model_inventory.py#L262) already scans the project once per audit. Each [component check](../scripts/model_inventory.py#L159) rebuilds the path dictionary and normalizes candidate names again. The [annular runner](../scripts/annular_job_runner.py#L108) requests the audit and then selects one component. Prepare the path map and normalized filenames once. Retain ownership across all components so dependency geometry stays separate from candidate geometry. Recheck the live inventory before construction.

**Pass condition.** Count one index hash per load. Compare complete results for both index formats, configurations, duplicate identifiers, stale reviews, dependency models, linked drawings and an added model between runs. Measure total audit time independently of parsing.

### 2. Report all package prerequisites before generation

The [native requirements](../requirements-native.txt) specify NumPy `2.5.4` and Pillow `12.3.0`. The [development environment](../pyproject.toml) specifies `2.5.5` and `13.0.0`. The [installed package checker](../scripts/package_check.py#L32) stops at the first mismatch. The [builder](../scripts/build_skill_packages.py#L303) checks for an existing reader directory and CLI before starting the suites. One directory containing ezdxf can still fail multiple version checks.

**Proposition.** Add a read-only prerequisite report to the builder. Inspect the selected reader directory, interpreter, CLI and optional exporter. List every missing package, actual and required version, affected suite and exact remedy in one result. Preserve separate dependency profiles and exact pins. Continue independent checks. Give each suite an explicit policy for missing prerequisites and skipped tests.

**Pass condition.** Supply two mismatches and one missing distribution. Show all three together, run independent checks, and prevent a completion result until each mandatory suite passes. Exercise the clean environment too.

### 3. Give agents one read-only next-operation report

[Model inventory](../scripts/model_inventory.py), [source readiness](../scripts/component_records.py#L88), [operation availability](../scripts/operation_catalogue.py), [batch preparation](../scripts/batch_request.py#L78) and [conversion planning](../format_translation/routes.py) answer separate parts of one decision. The [main skill](../skills/cad-ocs-engineering/SKILL.md) contains 31,938 bytes of instructions. Agents currently have to connect these results.

**Proposition.** Compose existing readers in a command that takes the component identifier, configuration, selected roots and requested output. Return a short summary and a JSON record containing the matching model or candidate, missing source fields, selected procedure link, usable operation, evidence paths, reason for each exclusion and next read-only command. Apply the [reuse order](../docs/modeling-operation-selection.md). Keep project state and private paths outside skill packages. Generate the route table in the skill from the same operation descriptions. Retain a short entry procedure and load format-specific instructions on demand.

**Pass condition.** Exercise an existing model, ambiguous candidate, non-geometric item, missing parameter, unavailable provider and usable template. Preserve exact questions. Issue zero CAD writes or provider replays during planning. Compare agent command count and documents opened against the current procedure.

### 4. Resume Sculta qualification by verified case

[Qualification](../scripts/sculta_ifc_workflow.py#L68) saves the report after each case and requires a new job directory. It launches generation for each size and another process for each regression comparison. [Preview](../scripts/sculta_ifc_recipe.py#L174) parses the recipe again for every selected size.

**Proposition.** Add an explicit resume operation. Read the prior report, verify the manifest, exporter, helper, preview, baseline, checks and output hashes and rerun only missing, failed or changed cases in new attempt directories. Keep earlier evidence. Parse the size table once during planning and preserve the independent generation check. Keep exporter process limits.

**Pass condition.** Interrupt a three-case job after two successes. Resume with one export. Change one completed output and require regeneration of that case. Change a baseline and repeat its comparison. Compare the final geometry results with a clean run.

### 5. Generate recipe inputs from reviewed source tables

[Variant selection](../scripts/source_variant_table.py) validates a header and row. [Component readiness](../scripts/component_records.py) checks units, values and evidence. [Recipe preview](../scripts/sculta_ifc_recipe.py) validates parameter groups and template substitution. Agents still map these fields between formats.

**Proposition.** Define a mapping from a reviewed table cell to a parameter, source location, source unit, target unit, evidence status and explicit conversion. Emit existing recipe rows, feature records and a list of unresolved values. Share one observation per source within a readiness pass. Recheck source identity before export. Keep independently supplied check dimensions so a transcription error cannot set both geometry and its expected result.

**Pass condition.** Exercise reordered columns, repeated labels, changed source bytes, conflicting units and missing values. Produce the same preview for equivalent inputs. Preserve unknown values and block only dependent sizes.

### 6. Share material identity and narrow material searches

The [DXF adapter](../scripts/dxf_material_assignment.py#L30) resolves a reviewed record. [OpenCADStudio](../scripts/ocs_material_assignment.py#L11) imports private DXF helpers. [IFC assignment](../format_translation/ifc_architecture.py#L1456) also imports the DXF resolver. The [installation procedure](../skills/cad-format-translator/references/conversion.md#assign-a-catalogue-material-to-an-open-ifc-object) asks for two other script directories. The [search command](../skills/material-catalogue/scripts/material_catalogue_cli.py#L147) reads every current record before [search](../skills/material-catalogue/scripts/material_catalogue.py#L220) filters sources.

The [catalogue loader](../skills/material-catalogue/scripts/material_catalogue.py#L427) read 48 source entries in a median of 0.0162 seconds over three calls. Prioritize the number of SQLite payloads decoded during search. The source directory timing alone gives little reason to build a persistent Markdown cache.

**Proposition.** Expose one public reviewed-record lookup in the material catalogue. Keep DXF attributes, native readback and IFC units and relationships in their adapters. Resolve source and publisher filters to matching source IDs first, then restrict the [SQLite query](../skills/material-catalogue/scripts/material_catalogue_store.py#L695). Preserve partial text matches, directory-only results and record diagnostics. Let the panel recipe identify each ply by reviewed record and revision. Keep physical properties, render appearance and layer thickness separate.

**Pass condition.** Compare search results, ordering and diagnostic coverage on mixed sources. Count decoded payloads. Test exact revisions, missing records, shared materials, reversed plies, inherited assignments and zero-thickness membranes in the installed workflows.

### 7. Check skill portability and documentation in pull requests

The [pull-request workflow](../.github/workflows/repository-audit.yml) runs the snapshot audit and its own tests. The [portability suite](../tests/test_skill_portability.py#L23) checks three skills for external links and allows a specific author-credit form. The [Sculta procedure](../skills/cad-ocs-engineering/references/sculta-ifc.md#L8) includes two external technical references in an instruction. The snapshot audit permits these links. Its [link resolver](check_repository.py#L292) also checks file paths without validating heading fragments.

**Proposition.** Keep original technical links in a dedicated source section and permit only explicit reference entries there. Keep operational links local. Preserve the existing author-credit rule. Add the portability suite, materials page check and local heading checks to the workflow. Select behavior suites by canonical source and import dependencies, including tests for the installed copies. Use the [IFC test runner](../tests/run_ifc_checks.py) as the example for reporting mandatory skips. Run the existing full distribution checks separately.

**Pass condition.** Catch an external operational link, a broken heading, a stale materials page and a missing mandatory suite. Preserve licence links and source citations. Exercise each independent check even when another check fails.

### 8. Build the import graph once and write changed files only

The [builder](../scripts/build_skill_packages.py#L114) parses imports for each dependency closure and computes the availability closure repeatedly. [Generation](../scripts/build_skill_packages.py#L243) writes every planned file, including unchanged files. Seven skills have manifests. Navigation and repair receive shared files through a separate loop. The result lists only the seven manifest packages.

**Proposition.** Compute an import graph per input snapshot. Reuse source bytes within that snapshot. Compare content before writing, then replace changed files atomically. Keep the final independent comparison against current sources. Register navigation and repair with explicit lists of their own assets and shared inputs. Report all nine skills and distinguish shared-file coverage from full manifest coverage during migration.

**Pass condition.** A second generation changes zero file timestamps. A shared import change updates every dependent copy. An unrelated skill retains identical bytes. A change during validation still fails. Verify navigation and repair from separate directories.

### 9. Split IFC editing and native job execution at existing boundaries

[IFC architecture](../format_translation/ifc_architecture.py) contains 2,171 lines covering object selection, edits, materials, spatial membership, groups and command dispatch. The [annular runner](../scripts/annular_job_runner.py#L19) imports 13 names from the [envelope runner](../scripts/envelope_job_runner.py). An edit to one shape runner can therefore change another shape's save or cleanup behavior.

**Proposition.** Extract IFC material observations and assignments first, then room and zone operations. Keep current imports and command entry points as forwarding functions. Move shared native session, receipt, path and cleanup functions into a runner support module. Keep shape-specific validation, resume checks and geometry in each runner. Keep [MCP intent recovery](../translator/state.py) separate from [format conversion](../format_translation/convert.py) because an uncertain remote mutation requires different recovery evidence from a local conversion.

**Pass condition.** Compare IFC identities, unit conversions, material associations, undo history, zone membership and existing command output. Exercise both runners with interrupted saves, stale revisions and unrelated dirty documents. Confirm the same document ownership checks before cleanup.

### 10. Reduce memory and comparison work on large models

[File inventory](../scripts/model_inventory.py#L27) reads a full model into memory for hashing. [Source observation](../scripts/component_records.py#L74) already streams 1 MiB blocks and checks file identity before and after the read. [World geometry comparison](../scripts/assembly_verification.py#L250) checks all occurrence pairs before filtering by signature and bounds. Each unmatched point can trigger a scan of all points in the other set in both directions.

**Proposition.** Reuse the streaming reader for hash-only operations. Preserve separate checks around mutations. Group target occurrences by signature and index bounds. For dense point sets, benchmark exact spatial nearest-neighbour queries with a fallback to the current implementation. Preserve bidirectional distances, tolerance units, repeated-instance multiplicity and ambiguity reporting.

**Pass condition.** Measure peak memory and elapsed time on the same fixtures before and after. Compare full match sets and residuals for duplicated parts, equal bounds with shifted openings, tolerance boundaries, transformed placements and disjoint sets. Reject a source change during capture.

### 11. Reuse provider evidence with explicit invalidation

[Operation refresh](../scripts/operation_catalogue.py#L353) qualifies each method and requests replay for batch actions. [Batch delivery](../scripts/batch_delivery.py) already checks method evidence. [Image analysis](../scripts/vision_provider.py#L261) can decode a saved result after checking the source image hash.

**Proposition.** Add a read-only explanation of changed inputs before a refresh. Track the method, provider or local model revision, dependency versions, request, input hashes, units, coordinate frame, decoder and evidence. Permit selective refresh for unchanged independent methods only when their evidence still meets the operation contract. Keep live state checks and explicit full replay. Exclude credentials from persisted input records.

**Pass condition.** Change one provider and identify only its dependent methods. Change the image or frame and reject stale observations. Keep unrelated evidence readable when one provider fails. Count provider calls, replay calls and agent retries.

## Delivery sequence and measurement

| Order | Propositions | Measure before and after |
| --- | --- | --- |
| First | 1, 2, 7 | Index time and hash calls, prerequisite discovery attempts, portability failures caught before packaging |
| Second | 3, 4, 5 | Commands per component, questions repeated, cases regenerated after interruption, parameters transcribed twice |
| Third | 6, 8, 9 | Records decoded per query, files rewritten per build, number of adapters importing private implementation details |
| Fourth | 10, 11 | Peak memory, geometry comparison time, provider calls and unchanged outputs |

Use the same fixtures and environment for each comparison. Record correctness, timing and skipped coverage separately. Keep measurements of agent effort in commands, repeated inputs and recovery steps until timed workflow trials establish elapsed savings.
