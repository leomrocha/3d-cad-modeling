# Material catalogue attribution

Leo authored the materials source directory, reader, acquisition code, and tests in Energy Sim 3D. The source revision for the local copies is `269cec7e524bcee7ab6ea483f8fc948bdee82325`. [Energy Sim 3D source repository](https://github.com/leomrocha/energy-sim-3d/tree/269cec7e524bcee7ab6ea483f8fc948bdee82325)

| Energy Sim 3D file | Destination | Changes |
| --- | --- | --- |
| `web/catalogue_data/materials-catalogue-sources.md` | [Materials source directory](references/materials-catalogue-sources.md) | Byte-for-byte copy |
| `web/material_catalogue.py` | [Standalone reader](scripts/material_catalogue.py) | Resolve the source directory from the skill folder |
| `tests/test_material_catalogue.py` | `tests/test_material_catalogue_core.py` in 3dmodeling | Import the copied reader and check standalone reading |
| `web/material_catalogue_download.py` | [Acquisition and original registration](scripts/material_catalogue_download.py) | Support standalone imports and identify the 3dmodeling HTTP client. Write catalogue-relative paths, retain publisher size conflicts on replay, and record pending provenance before publishing the original. |
| `web/material_catalogue_cli.py` | [Standalone command](scripts/material_catalogue_cli.py) | Adapt the fetch and registration parser, resource/release selection and result reporting. Require an explicit destination. |
| `tests/test_material_catalogue_download.py` | `tests/test_material_catalogue_download.py` in 3dmodeling | Use the standalone modules and an injected HTTP transport |

The bundled 3dmodeling licence applies to the destination project's own files, including its package checker. The Energy Sim 3D source directory, reader, acquisition code, and adapted tests were copied under local-use authorization for this project. The source entries retain publisher attribution, source links, and the recorded licence findings for each resource. Publisher datasets are outside the copy scope.
