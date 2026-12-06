---
name: material-catalogue
description: Find material data sources for CAD materials by material, grade or property. Read publisher, release, resource location and licence evidence. Compile, search and correct reviewed local material records from registered originals. Identify material candidates from pictures, historical records or construction details for user review.
---

# Find material data sources

1. Use the [bundled source directory](references/materials-catalogue-sources.md) and its [Python reader](scripts/material_catalogue.py). Run the reader with Python 3.12 from the installed skill directory. Use only bundled data for this lookup. Read publisher resource URLs as evidence and leave them unopened.
2. Call `load_catalogue().search()` with the user's search terms. Filter by `material`, `grade`, `property`, `source`, `publisher` or `format` as applicable.

   ```sh
   python3 -B - <<'PY'
   from scripts.material_catalogue import load_catalogue

   catalogue = load_catalogue()
   result = catalogue.search(material="roofing tiles", grade="Creaton Visio", property="BRDF")
   for match in result.sources:
       source = match.source
       print(source.id, source.title, source.publisher, source.release)
   PY
   ```

3. Use `get_source(source_id)` to read a matched entry. Report the source ID, title, publisher, and release. Give the relevant resources with URL, route, release and manual procedure when recorded. Include the licence findings, their evidence and their scope.
4. Report `UNINDEXED` as source-only results. Use the source entry for evidence about which properties the publisher describes. The copied directory also preserves Energy Sim 3D's application procedures for provenance. Use this skill's procedure for local lookup.

## Register a local original

1. Use the selected catalogue source ID and resource ID, the existing original file and the local catalogue directory selected during setup. Identify the publisher release and URL of that file. Report an absent release as `UNKNOWN`. Use the source directory's metadata for the artifact that entry describes.
2. Call `register_original` from the [acquisition module](scripts/material_catalogue_download.py). Use this local operation for direct, publisher and manual routes. Only use files already present locally during skill execution. For a requested download, report the publisher route and the [standalone command](references/material-source-download.md).

   ```sh
   python3 -B - SOURCE_ID RESOURCE_ID ORIGINAL_FILE CATALOGUE_DIRECTORY <<'PY'
   import sys
   from pathlib import Path
   from scripts.material_catalogue import load_catalogue
   from scripts.material_catalogue_download import register_original

   source_id, resource_id, original, destination = sys.argv[1:]
   resource = load_catalogue().get_resource(source_id, resource_id)
   if resource is None:
       raise SystemExit(f"Unknown catalogue resource {source_id}/{resource_id}")
   print(register_original(
       source_id=source_id, resource=resource, release=resource.release,
       file=Path(original).expanduser(), destination=Path(destination).expanduser(),
   ))
   PY
   ```

3. For an original from a different publisher URL or release, pass a `Resource` representing that artifact to the same `register_original` call. Supply its actual URL and release, and its own published filename, byte count and checksum when available. The [acquisition guide](references/material-source-download.md#register-a-file-from-another-publisher-release) shows the existing Python interface.
4. Report the source ID, resource ID, release, publisher URL, original filename, saved path, SHA-256, registration status and manifest path when returned. A `conflict` result preserves the conflicting bytes or release observation. For `unregistered`, correct the reported file or directory error and repeat registration with the returned saved path and the same destination.

## Compile and review local records

1. Use the same fixed catalogue directory used for acquisition or registration. For source `001`, use the SHA-256 of `brdf-am15g` or `brdf-spectral` and the registered `materials` CSV. For source `002`, use the SHA-256 of `solids` or `soil` and the registered `base-classes` file. The two files must share the release recorded in their manifests and fit the reader's CSV or Modelica layout. Use `--resource ID` to resolve an ambiguous original and `--dependency SHA256` to select among registered dependency files for that release.
2. Run the [local commands](scripts/material_catalogue_cli.py) with Python 3.12 from the installed skill directory. Set `CATALOGUE_DIRECTORY`, `SOURCE_ID` and `ORIGINAL_SHA256` from the selected local registration. Extraction stages a candidate JSON file and reports its SHA-256. Validation checks the candidate and reports errors and findings.

   ```sh
   python3 -B scripts/material_catalogue_cli.py extract --destination "$CATALOGUE_DIRECTORY" \
     --source "$SOURCE_ID" --artifact "$ORIGINAL_SHA256"
   python3 -B scripts/material_catalogue_cli.py validate --destination "$CATALOGUE_DIRECTORY" \
     --candidate "$CANDIDATE_SHA256"
   ```

3. Check each observation against its original source. Compare material, grade, property, literal and unit, converted value and unit, conditions, evidence status and exact source locator. For local originals, check the registered filename, digest and publisher URL. Inspect any dependency locator, publication reference, repeated condition or source conflict. Keep unavailable values and the source directory’s licence findings as recorded.
4. Run `review --destination DIRECTORY --candidate SHA256 --reason TEXT` when review of that candidate is authorized. The index records the accepted candidate, reason and record revision together under `.catalogue/`.

## Search and inspect reviewed records

1. Run `find-materials QUERY --destination DIRECTORY`. Add `--material`, `--grade`, `--property`, `--source`, `--publisher` or `--format` as needed. A source may appear without reviewed records.
2. Run `inspect-values --destination DIRECTORY --source ID --record RECORD` to display original and converted quantities, source evidence and conditions. Add `--release`, `--resource`, `--revision` or `--property` to select the required observations. The default revision is the latest reviewed revision for each record identity.

## Identify material candidates from source evidence

1. Identify the target object, element, surface or layer. Use any supplied pictures, historical records or construction details, separately or together. Reuse an existing source-intake revision when it identifies the supplied originals.
2. Read the source and record the observation with a locator.
   - **Picture.** Open the original pixels using the available image viewer or source-bound image inspection. Cite the picture and the visible side and region. Describe the visible feature or transcribe the marking. Attribute captions, filenames, metadata and supplied descriptions to their text sources. Limit the inference to the photographed surface and what the feature supports. A finish can cover a different substrate, and colour or texture alone can leave a material family or grade unresolved.
   - **Historical record.** Read the relevant page or entry. Cite the document and page, entry or line, and quote the material statement. Include any stated date and object or location reference that ties the statement to the target.
   - **Construction detail.** Read the drawing, specification or schedule using the available document or drawing inspection. Trace the callout to the target element or layer. Cite the sheet, detail, row or callout and quote the designation. Include the layer position, reference side, and stated thickness and unit when relevant.
3. Use material names, designations or other supported search terms from the observations in `find-materials QUERY --destination DIRECTORY`, with the filters above where useful. Use the job's selected local catalogue throughout. Source-directory matches identify data sources. Candidate matches come from reviewed records in the local index. Open each evidence-supported result with `inspect-values --destination DIRECTORY --source SOURCE_ID --resource RESOURCE_ID --release RELEASE --record ENTRY_ID --revision REVISION` using the identity returned by the search. Check how the designation, feature or property supports that entry. When a property comparison helps distinguish candidates, cite the catalogue property's source locator, units and relevant conditions.
4. Present each plausible candidate for user review. Give the target, material name, grade where recorded, catalogue source title, release, source ID, resource ID, entry ID and reviewed revision. Give each supporting observation and its source locator, then explain the link to the entry. Label any catalogue property values separately from the source observations. Keep different plausible records visible. Reconcile clues by target, layer and date. For a conflict that still affects the same target, show each attributed statement and the candidate it supports. When a supplied source is unreadable or inaccessible, identify the affected evidence and use the sources you can inspect. If an observation supports only a family or yields no reviewed candidate, state what the observation supports and where the match stops.
5. Return the candidates for the user's choice. Material assignment is a separate operation using the reviewed identity the user selects.

## Use a reviewed record for IFC assignment

1. In the job's local catalogue, open the selected entry with `inspect-values --destination DIRECTORY --source SOURCE_ID --resource RESOURCE_ID --release RELEASE --record ENTRY_ID --revision REVISION`. Use the five selectors from that reviewed entry.
2. Use the `cad-format-translator` procedure **Assign a catalogue material to an open IFC object** to select the occurrence or the intended shared element type by GlobalId in the open IFC4 or IFC4X3 model. Pass the catalogue directory and all five identity selectors. A direct occurrence assignment takes precedence over its type material. A verified assignment can acquire missing catalogue or publication references when its material belongs to the selected object alone. The operation reports and preserves shared materials with missing links, conflicting references, different assignments and inherited materials.
3. Inspect the assigned material's `IfcLibraryReference` and its `ReferencedLibrary` for the record, source resource and catalogue release. Use the material's catalogue name, source ID, release, resource ID, source record ID and reviewed revision to open the exact local record. Publication references identify their own source and locator.
4. Use the same GlobalId when **Review and revise an IFC building classification** in `cad-format-translator`. For a requested authored-model check, reopen the saved model and compare the selected object's material reference with the reviewed entry. A type assignment can be inspected on the type and on an occurrence that inherits it.

## Select a reviewed record for DXF assignment

1. Use `inspect-values --destination DIRECTORY --source SOURCE_ID --resource RESOURCE_ID --release RELEASE --record ENTRY_ID --revision REVISION` to review the selected entry. Give the `cad-ocs-engineering` procedure **Assign a reviewed material to a DXF object** the catalogue directory and all five selectors.
2. The DXF tool reads the local index directly. It stores the source directory title as the catalogue name and retains the release, entry ID, source ID, resource ID and reviewed revision on the selected object. Use those same selectors to reopen the exact catalogue record.

## Verify the assigned material in source CAD

1. Open the reviewed record with `inspect-values` using the job's catalogue directory and the selected source ID, resource ID, release, source record ID and revision. The source record ID is the entry ID passed to the CAD assignment procedure. A candidate returned by material identification remains a suggestion until the selected object has an assignment.
2. Select the existing authoring operation for the target object.
   - **OpenCADStudio.** In `cad-ocs-engineering`, use **Assign a reviewed material in OpenCADStudio** with the drawing ID and observed Model Space entity handle. Read the resulting reference from the entity's XDATA.
   - **DXF.** Use **Assign a reviewed material to a DXF object** in `cad-ocs-engineering`. Inspect the saved DXF by the same modelspace handle and read the reference from the object's XDATA.
   - **Blender.** In `cad-model-repair`, use **Assign a reviewed material to a Blender mesh object**. Inspect the saved `.blend` using the exact local Object name and its navigation ID when available. Read the reference from the Object property.
3. For an authorized source-model save/reopen check, find the same object in the reopened model and compare the stored catalogue name, source ID, resource ID, release, source record ID and revision with the reviewed entry. For a layer or collection change, use the existing CAD edit and compare the same fields after the changed model is saved and reopened. Record the application release, model revision, object identity and observed result.
4. Local project application checks cover FreeCAD, OpenCADStudio and OpenSCAD where the relevant operation exists. The Blender save/reopen and collection move are retained fixture evidence. For an application unavailable locally, use the official documentation for the selected release. Record the documented object property and save procedure separately from an observed assignment or reopen. This procedure checks the authored CAD model. The selected exporter supplies the output file for an IFC export request.

## Add sourced values and correct records

1. Copy the full record object from the candidate JSON into a separate JSON file, or supply a record object or an array of record objects in the same format. For a new record, set `identity.revision` to `1`. For a correction, keep the source ID, release, resource ID and source record ID, and enter the reviewed revision that the edit uses. Inspect the record to confirm that revision. The index checks the base revision and assigns the next reviewed revision. If another review has advanced the record, compare the latest values against the correction before staging it again.
2. Include unchanged observations and preserve the original literal, unit and locator for each observation. Provide an exact source locator for each addition or correction. Use the registered filename, SHA-256 and publisher URL for local originals, and retain dependency locators such as the Modelica unit declaration. For publication evidence, give the publication title and exact location.
3. For a scalar conversion, give the original value and unit and the converted value and unit. For example, enter `"original_value": "0.840"`, `"original_unit": "kJ/(kg·K)"`, `"normalized_value": 840` and `"normalized_unit": "J/(kg·K)"` for a source value of 0.840 kJ/(kg·K). Keep source arrays and unsupported expressions as source evidence without generating a scalar conversion.
4. Run `extract --destination DIRECTORY --source ID --manual FILE`, then validate and review the new candidate with the correction or addition reason. Use `inspect-values --revision N` to retrieve a prior revision. The original source files and their manifests stay in the fixed catalogue directory.
5. Keep each observation from the reviewed record separate, including equal measurements with different source locations. Retain the original and normalized values and units, evidence status, date and conditions when supplied. Preserve the difference between an omitted field and an empty literal. For a spectral series, retain its wavelength axis and unavailable samples alongside the source filename, checksum and locator. Use the `cad-format-translator` procedure **Inspect material source observations in an open IFC model** when assigning the record in an open IFC model.
6. For thermal conductivity, specific heat capacity and density, keep separate observations for conflicting values and unavailable data. The IFC model editor writes a standard scalar when the reviewed record supplies one distinct value in a supported unit and the source has not flagged that property as conflicting. The `Modelica source conflict` condition flags a conflict even when the observation has `library-default` status. A usable library default keeps its original evidence status and source location. The `cad-format-translator` procedure **Inspect scalar properties of an IFC model material** shows how to verify the value and unit in the authored model.
