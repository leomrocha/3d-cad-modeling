"""Verify the standalone local catalogue review and query commands."""

import io
import json
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

SKILL_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "material-catalogue" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))

import material_catalogue_cli as cli
from material_catalogue import load_catalogue


class CatalogueCommandTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.catalogue = load_catalogue()
        transport = patch("material_catalogue_download.build_opener", side_effect=AssertionError("network opened"))
        transport.start()
        self.addCleanup(transport.stop)

    def run_cli(self, *args):
        output = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            status = cli.main(list(args))
        return status, output.getvalue(), errors.getvalue()

    def test_acquisition_cli_selects_listed_url_and_explains_alternate_release(self):
        destination = self.directory / "catalogues"
        resource = self.catalogue.get_resource("002", "soil")
        for operation, extra in (("register", ("--file", "Soil.mo")), ("fetch", ())):
            with self.subTest(operation=operation):
                status, _, errors = self.run_cli(
                    operation, "--source", "002", "--resource", "soil", "--release", "14.0.0",
                    "--destination", str(destination), *extra,
                )
                self.assertEqual(status, 1)
                self.assertIn(resource.url, errors)
                self.assertIn("Release '14.0.0' requires its own publisher URL", errors)
                self.assertFalse(destination.exists())

    def test_local_review_and_queries_distinguish_index_and_property_states(self):
        destination = self.directory / "catalogues"
        manual_file = self.directory / "manual.json"
        manual_file.write_text(json.dumps({
            "identity": {
                "source_id": "002", "release": "15.0.0", "resource_id": "soil",
                "source_record_id": "Soil.Concrete", "revision": 1,
            },
            "material": "Concrete",
            "grade": "Example Grade",
            "values": [{
                "property_id": "thermal_conductivity", "property_name": "Thermal conductivity",
                "original_value": "3.1", "original_unit": "W/(m.K)", "evidence_status": "library-default",
                "source_locator": {"location": "table 4, concrete row", "publication_title": "Source data"},
                "conditions": [["Humidity", "not specified"]],
            }],
        }), encoding="utf-8")
        local = ("--destination", str(destination))
        inspect = ("inspect-values", "--source", "002", "--record", "Soil.Concrete", *local)
        status, output, errors = self.run_cli(*inspect)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Index status: unindexed", output)
        self.assertFalse(destination.exists())
        status, output, errors = self.run_cli("extract", "--source", "002", "--manual", str(manual_file), *local)
        self.assertEqual((status, errors), (0, ""))
        candidate = output.splitlines()[0].split()[-1]
        status, output, errors = self.run_cli("validate", "--candidate", candidate, *local)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Validation status: passed", output)
        status, output, errors = self.run_cli("review", "--candidate", candidate, "--reason", "Checked table 4", *local)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Indexed material records: 1", output)

        status, output, errors = self.run_cli(*inspect, "--property", "thermal conductivity")
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Original value: 3.1", output)
        self.assertIn("Original unit: W/(m.K)", output)
        self.assertIn("Source locator: table 4, concrete row", output)
        status, output, errors = self.run_cli(*inspect, "--property", "emissivity")
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Property 'emissivity' unavailable", output)
        status, output, errors = self.run_cli("find-materials", "Concrete", "--grade", "Example Grade", *local)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Record Soil.Concrete | Revision 1", output)
        self.assertIn("Original values: available", output)

        index = destination / ".catalogue" / "records.sqlite3"
        manual_record = json.loads(manual_file.read_text(encoding="utf-8"))
        manual_record["identity"] = {
            "source_id": "001", "release": "1.0", "resource_id": "dataset",
            "source_record_id": "Concrete Tile", "revision": 1,
        }
        manual_record["material"] = "Concrete Tile"
        manual_file.write_text(json.dumps(manual_record), encoding="utf-8")
        status, output, errors = self.run_cli("extract", "--source", "001", "--manual", str(manual_file), *local)
        self.assertEqual((status, errors), (0, ""))
        independent_candidate = output.splitlines()[0].split()[-1]
        status, output, errors = self.run_cli(
            "review", "--candidate", independent_candidate, "--reason", "Checked independent source", *local,
        )
        self.assertEqual((status, errors), (0, ""))
        with closing(sqlite3.connect(index)) as connection, connection:
            connection.execute("UPDATE records SET payload = ? WHERE source_id = '002'", (b"\xff",))
        status, output, errors = self.run_cli("find-materials", "Concrete", *local)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Index status: available", output)
        self.assertIn("Source 002, release 15.0.0, resource soil, record Soil.Concrete, revision 1 is unavailable", output)
        self.assertIn("Record Concrete Tile | Revision 1", output)
        self.assertIn("Indexed records matched: 1", output)

        index.write_bytes(b"corrupt")
        status, output, errors = self.run_cli("find-materials", "reflectance", *local)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Index status: unavailable", output)
        self.assertIn(self.catalogue.get_source("001").title, output)
        status, output, errors = self.run_cli("recover-index", *local)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("Restored local record index:", output)
        self.assertIn("Original value: 3.1", self.run_cli(*inspect)[1])
