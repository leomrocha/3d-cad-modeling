# Prepare component jobs

Run the selected Python with [model_plan.py](../scripts/model_plan.py) and a request JSON file. The command reads project files and prints JSON. Resolve all request paths relative to that file.

```json
{"id":"P001","project":".","cad":"cad","index":"parts.json","work_index":"work.json",
 "job":"jobs/P001.json","output":"IFC","template":"plate.sculta","recipe":"plate.json","size":"A"}
```

Supply the parts index, work index and input sheets used by [inventory reconciliation](../scripts/model_inventory.py). Supply the [feature job](../scripts/component_records.py) for a new model. Include the same optional `configuration` in the request and job. Inspect the returned model paths, candidate reviews, source questions and exclusions. The planner checks saved local parts snapshots for exact identifiers, names, designations and part numbers. Use the catalogue search for partial matches and check any unavailable sources. Resolve component identity before constructing geometry. The command only previews a caller-selected template. Check that the component, frame and representation match. A previous `qualification` report can identify interrupted cases.

For a registered operation provide `catalogue`, `input`, `output` and the applicable `action`. An optional `batch` path requests a row preview. Check live revision and evidence with the selected runner before writing. Run [operation_catalogue.py](../scripts/operation_catalogue.py) with `refresh --explain` for a read-only comparison. Use `refresh --selective` to reuse unchanged local guidance files. A plain refresh probes every method.

For a conversion, supply a directional tool inventory in `conversion`, its `connection`, exact `input` and `output` representations, and a `preserve` list. Review the returned steps and losses before running any tool.

## Compile a source table

Run [table_recipe.py](../scripts/table_recipe.py) with a mapping file beside the intended recipe. Supply the relative `source` JSON path, `source_sha256`, `family`, `parameters` and `checks`. The [table reader](../scripts/source_variant_table.py) requires a table identifier, source location, variant headers and rows. Each check key names a variant header and supplies independent IFC expectations. Each parameter maps to a row as in this example.

```json
{"width_mm":{"row":"Width","source_unit":"cm","unit":"mm","evidence_status":"reviewed"}}
```

Use matching units or explicit length conversions among mm, cm, m and in. Retain the output features with the original values and scale factors. An unknown cell such as `?` produces a question for the affected variant. Save the `recipe` object beside the mapping and use [Sculta preview](sculta-ifc.md). Review unresolved values before adding the affected sizes.

## Operation results

| Action | Next step |
| --- | --- |
| REUSE_EXISTING_MODEL | Use the linked component and its recorded checks. |
| REVIEW_EXISTING_CANDIDATES | Check candidate identity against the requested part. |
| SKIP_NON_GEOMETRIC | Retain the source classification. |
| LOCATE_COMPLETED_MODEL | Recover the recorded model before construction. |
| NEEDS_SOURCE_INPUT | Resolve the listed questions. |
| PROVIDER_UNAVAILABLE | Inspect operation exclusions and catalogue evidence. |
| GENERATE_FROM_TEMPLATE | Review the resolved preview and independent checks. |
| RESUME_INTERRUPTED_JOB | Verify previous cases with qualification resume. |
| REVIEW_CONVERSION | Review the steps and documented information losses. |
| SELECT_OPERATION | Check method evidence and current model revision. |
