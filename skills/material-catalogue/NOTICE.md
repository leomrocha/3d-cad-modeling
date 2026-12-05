# Material catalogue attribution

Leo authored the materials source directory, reader, acquisition code, local record store, adapters, and tests in Energy Sim 3D. The source revision for the local copies is `269cec7e524bcee7ab6ea483f8fc948bdee82325`. [Energy Sim 3D source repository](https://github.com/leomrocha/energy-sim-3d/tree/269cec7e524bcee7ab6ea483f8fc948bdee82325)

| Energy Sim 3D file | Destination | Changes |
| --- | --- | --- |
| `web/catalogue_data/materials-catalogue-sources.md` | [Materials source directory](references/materials-catalogue-sources.md) | Byte-for-byte copy |
| `web/material_catalogue.py` | [Standalone reader](scripts/material_catalogue.py) | Resolve the source directory from the skill folder |
| `tests/test_material_catalogue.py` | `tests/test_material_catalogue_core.py` in 3dmodeling | Import the copied reader and check standalone reading |
| `web/material_catalogue_download.py` | [Acquisition and original registration](scripts/material_catalogue_download.py) | Support standalone imports and identify the 3dmodeling HTTP client. Write catalogue-relative paths, retain publisher size conflicts on replay, and record pending provenance before publishing the original. Share the original path resolver with the adapters. Report metadata mismatches against the supplied resource. |
| `web/material_catalogue_cli.py` | [Standalone command](scripts/material_catalogue_cli.py) | Adapt acquisition, extraction, validation, review, search, inspection and recovery commands. Require an explicit destination. |
| `tests/test_material_catalogue_download.py` | `tests/test_material_catalogue_download.py` in 3dmodeling | Use the standalone modules and an injected HTTP transport |
| `web/material_catalogue_store.py` | [Local record store](scripts/material_catalogue_store.py) | Support both import styles and validate records against local manifest evidence and supported scalar units. Use the saved artifact release and URL for extraction and review. |
| `web/material_catalogue_adapters/__init__.py` | [Adapter package](scripts/material_catalogue_adapters/__init__.py) | Byte-for-byte copy |
| `web/material_catalogue_adapters/hannover.py` | [Hannover adapter](scripts/material_catalogue_adapters/hannover.py) | Support both import styles, resolve relative original paths, and identify the release from the paired originals. |
| `web/material_catalogue_adapters/modelica.py` | [Modelica adapter](scripts/material_catalogue_adapters/modelica.py) | Support both import styles, resolve relative original paths, and identify the release from the paired originals. |
| `.agents/skills/material-catalogue-import/SKILL.md` and `.agents/skills/material-catalogue-review/SKILL.md` | [Local catalogue procedure](SKILL.md#compile-and-review-local-records) | Adapt the local import and review procedures for one explicit catalogue directory. |
| `tests/test_material_catalogue_adapters.py` | `tests/test_material_catalogue_adapters.py` in 3dmodeling | Adapt imports and test relative manifests produced by registration, absolute manifest compatibility and path confinement. |
| `tests/test_material_catalogue_store.py` | `tests/test_material_catalogue_store.py` in 3dmodeling | Adapt imports and exercise registered corrections, conversion arithmetic, provenance and pending registration. |
| `tests/test_material_catalogue_cli.py` | `tests/test_material_catalogue_cli.py` in 3dmodeling | Adapt the standalone local review, query and recovery fixture. |

The bundled 3dmodeling licence applies to the destination project's own files, including its package checker. The Energy Sim 3D files were copied or adapted under local-use authorization for this project. The source entries retain publisher attribution, source links, and the recorded licence findings for each resource. Publisher datasets are outside the copy scope.
