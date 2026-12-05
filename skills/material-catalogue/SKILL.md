---
name: material-catalogue
description: Find material data sources for CAD materials by material, grade or property. Read publisher, release, resource location and licence evidence from the bundled source directory. Register material source files already present locally.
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

1. Use the selected catalogue source ID and resource ID, the existing original file and the local catalogue directory selected during setup. Obtain the release from the resource entry. Report an absent release as `UNKNOWN`.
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

3. Report the source ID, resource ID, release, original filename, saved path, SHA-256, registration status and manifest path when returned. A `conflict` result preserves the conflicting bytes or release observation. For `unregistered`, correct the reported file or directory error and repeat registration with the returned saved path and the same destination.
