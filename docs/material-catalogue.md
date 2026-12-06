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

## Use a reviewed record for IFC assignment

1. Inspect the selected entry from the same local catalogue directory. Use Python 3.12 from the installed material-catalogue skill directory and substitute the five selectors from the reviewed entry.

   ```sh
   python3 -B scripts/material_catalogue_cli.py inspect-values \
     --destination "$CATALOGUE_DIRECTORY" --source SOURCE_ID \
     --resource RESOURCE_ID --release RELEASE --record ENTRY_ID --revision REVISION
   ```

2. Select the occurrence by GlobalId in the open IFC4 or IFC4X3 model. Pass the same catalogue directory and five selectors to the [IFC material assignment procedure]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/cad-format-translator/references/conversion.md#assign-a-catalogue-material-to-an-open-ifc-object). The procedure assigns the reviewed material to an unassigned occurrence. An existing different, inherited or layered material assignment stays in place.
3. Use the same GlobalId when [reviewing or revising the building classification]({{ site.repository_url }}/blob/{{ site.source_branch }}/skills/cad-format-translator/references/conversion.md#review-and-revise-an-ifc-building-classification). For a requested saved-file check, find that GlobalId in the reopened IFC and compare the occurrence's catalogue name, release and entry ID with the reviewed entry.
