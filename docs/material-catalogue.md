---
layout: default
title: Local material catalogue guide
permalink: /material-catalogue.html
---

# Local material catalogue guide

## Find a material data source

1. Browse the [Materials Catalogue](materials-catalogue.html) for the source ID, material, grade, property, release and data licence findings. The source index links to each publisher's entry.
2. Ask the [material-catalogue skill]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/material-catalogue/SKILL.md) to search the bundled register. The skill reads that register locally and returns source and resource details, including the route and URL.
3. Use the source entry to select a resource ID and its release. Use `UNKNOWN` when the resource entry has no release. Check the recorded licence terms for the intended use.

## Set the catalogue directory

1. Choose one directory on the computer that will retain the source files. Use the same directory for each download, command-line registration and skill registration.
2. Set `CATALOGUE_DIRECTORY` to the absolute path to the selected directory in the shell that will run the standalone command. Pass that same directory to the skill for local registration.

   ```sh
   CATALOGUE_DIRECTORY='/path/to/material-catalogue'
   ```

3. Keep the saved originals and registration manifests in that directory. The manifest ties the original file to its source ID, resource ID, release, publisher URL, acquisition time, byte count and SHA-256. Its file path is relative to the catalogue directory.

## Download or register a source file

Run the standalone command from the installed material-catalogue skill directory with Python 3.12. Substitute the selected IDs, release and catalogue directory.

1. For a `direct` route, run the download command to contact the publisher and save the selected original in the catalogue directory.

   ```sh
   python3 -B scripts/material_catalogue_cli.py fetch \
     --source SOURCE_ID --resource RESOURCE_ID --release RELEASE \
     --destination "$CATALOGUE_DIRECTORY"
   ```

2. For a `publisher` or `manual` route, follow the procedure in the source entry and save the original file. Register that original with the skill or with the standalone command.

   ```sh
   python3 -B scripts/material_catalogue_cli.py register \
     --source SOURCE_ID --resource RESOURCE_ID --release RELEASE \
     --destination "$CATALOGUE_DIRECTORY" --file ORIGINAL_FILE
   ```

3. The skill registers files already available on the computer. Standalone `fetch` downloads one selected resource per command. Browse the catalogue website to read source details and open publisher links.
4. A successful registration reports the stored original path, SHA-256 and manifest path. If registration reports `unregistered` and gives a saved path, correct the reported error and retry `register` with that path and the same source ID, resource ID, release and catalogue directory.

See the [standalone command reference]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/material-catalogue/references/material-source-download.md) for conflict and retry results.

## Assign a reviewed material in the source CAD model

1. Select the reviewed catalogue entry for the object. A search match is a candidate for selection. The assignment is the reference stored on the selected object.
2. Open that entry in the local catalogue used for the job. Pass the same catalogue directory and five values to the assignment procedure.
   - Source ID.
   - Resource ID.
   - Release.
   - Source record ID (`ENTRY_ID` in the commands).
   - Reviewed revision.
3. Use the existing procedure for the source model.
   - **OpenCADStudio.** Use the current drawing ID and observed Model Space entity handle. The procedure stores the reference in the entity's extended data (XDATA). [OpenCADStudio assignment]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/cad-ocs-engineering/SKILL.md#assign-a-reviewed-material-in-opencadstudio)
   - **DXF file.** Use the modelspace object handle and a distinct output DXF path. The procedure stores the reference in the object's XDATA. [DXF assignment]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/cad-ocs-engineering/SKILL.md#assign-a-reviewed-material-to-a-dxf-object)
   - **Blender.** Use the local mesh object's exact name in the active scene and its navigation ID when available. The procedure stores the reference in a property on the Object. [Blender assignment]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/cad-model-repair/SKILL.md#assign-a-reviewed-material-to-a-blender-mesh-object)
4. For a requested source-model persistence check, use a saved native model and inspect the same object after reopen. Compare the stored catalogue name and all five values with the selected entry. To check a layer or collection move, move that object through the CAD application's existing operation, then compare the same reference again after saving and reopening. The placement on a layer or in a collection is separate from the material reference.
5. Local project application checks cover FreeCAD, OpenCADStudio and OpenSCAD where the relevant operation exists. The Blender save/reopen and collection move are retained fixture evidence. For an application unavailable locally, use the official documentation for the selected release. Record the documented object property and save procedure separately from an observed reopen. These checks concern the authored CAD model. An IFC export ends with the file written by the selected exporter.

## Use a reviewed record for IFC assignment

1. Inspect the selected entry from the same local catalogue directory. Use Python 3.12 from the installed material-catalogue skill directory and substitute the five selectors from the reviewed entry.

   ```sh
   python3 -B scripts/material_catalogue_cli.py inspect-values \
     --destination "$CATALOGUE_DIRECTORY" --source SOURCE_ID \
     --resource RESOURCE_ID --release RELEASE --record ENTRY_ID --revision REVISION
   ```

2. Use the [IFC material assignment procedure]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/cad-format-translator/references/conversion.md#assign-a-catalogue-material-to-an-open-ifc-object) to select the occurrence or the intended shared element type by GlobalId in the open IFC4 or IFC4X3 model. Pass the catalogue directory and all five identity selectors. A direct occurrence assignment takes precedence over its type material. A verified assignment can acquire missing catalogue or publication references when its material belongs to the selected object alone. The operation reports and preserves shared materials with missing links, conflicting references, different assignments and inherited materials.
3. Inspect the assigned material's `IfcLibraryReference` and its `ReferencedLibrary` for the record, source resource and catalogue release. Use the material's catalogue name, source ID, release, resource ID, source record ID and reviewed revision to open the exact local record. Publication references identify their own source and locator.
4. Use the same GlobalId when [reviewing or revising the building classification]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/cad-format-translator/references/conversion.md#review-and-revise-an-ifc-building-classification). For a requested authored-model check, reopen the saved model and compare the selected object's material reference with the reviewed entry. A type assignment can be inspected on the type and on an occurrence that inherits it.
