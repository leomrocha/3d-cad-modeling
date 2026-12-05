---
name: material-catalogue
description: Find material data sources for CAD materials by material, grade or property. Read publisher, release, resource location and licence evidence from the bundled source directory.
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
