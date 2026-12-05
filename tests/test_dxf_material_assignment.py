"""Verify reviewed catalogue references in independently reopened DXF derivatives."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
CATALOGUE_SCRIPTS = ROOT / "skills/material-catalogue/scripts"
SAT = ROOT / "tests/fixtures/sat-sab-persistence/before-save.sat"
sys.path[0:0] = [str(SCRIPTS), str(CATALOGUE_SCRIPTS)]

import dxf_material_assignment as dxf
from material_catalogue import IndexState, RecordIndex, load_catalogue
from material_catalogue_store import read_record_index, review_candidate, stage_manual_candidate


@unittest.skipUnless(importlib.util.find_spec("ezdxf"), "requires local ezdxf native reader")
class DXFMaterialAssignment(unittest.TestCase):
    def setUp(self):
        import ezdxf

        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.catalogue_directory = self.directory / "catalogue"
        self.catalogue = load_catalogue()
        self.source = self.directory / "source.dxf"
        self.target = self.directory / "assigned.dxf"
        self.identity = {
            "source_id": "002", "release": "15.0.0", "resource_id": "soil",
            "source_record_id": "Soil.Concrete", "revision": 1,
        }
        self.reference = {"catalogue_name": self.catalogue.get_source("002").title, **self.identity}
        self.payload = SAT.read_text().splitlines()
        drawing = ezdxf.new("R2010", units=4)
        drawing.header.custom_vars.append("Drawing ID", "Fixture A")
        for layer in ("Before", "After"):
            drawing.layers.new(layer)
        drawing.appids.new("CADTOOLS_SOURCE")
        modelspace = drawing.modelspace()
        self.handles = []
        for index in range(2):
            solid = modelspace.add_3dsolid({"layer": "Before", "color": 2 + index})
            solid.sat = self.payload
            solid.set_xdata("CADTOOLS_SOURCE", [(1000, f"source-{index}")])
            self.handles.append(solid.dxf.handle)
        self.first, self.second = self.handles
        self.material_handle = drawing.materials.new("Sample appearance").dxf.handle
        drawing.entitydb[self.first].dxf.material_handle = self.material_handle
        block = drawing.blocks.new("Nested")
        nested_solid = block.add_3dsolid()
        nested_solid.sat = self.payload
        self.nested = nested_solid.dxf.handle
        self.other_type = modelspace.add_line((0, 0), (1, 0)).dxf.handle
        drawing.saveas(self.source)
        self.source_hash = hashlib.sha256(self.source.read_bytes()).hexdigest()

    def review(self, revision=1):
        manual = self.directory / f"manual-{revision}.json"
        manual.write_text(json.dumps({
            "identity": self.identity, "material": "Concrete",
            "values": [{
                "property_id": "thermal_conductivity", "property_name": "Thermal conductivity",
                "original_value": f"{revision}.1", "original_unit": "W/(m.K)",
                "evidence_status": "library-default",
                "source_locator": {"location": "table 4, concrete row", "publication_title": "Fixture data"},
            }],
        }), encoding="utf-8")
        candidate = stage_manual_candidate(self.catalogue_directory, "002", manual, catalogue=self.catalogue)
        reviewed, = review_candidate(self.catalogue, self.catalogue_directory, candidate.sha256, "Checked fixture")
        self.assertEqual(reviewed.identity.revision, revision)
        return reviewed

    def assign(self, **overrides):
        return dxf.assign(**{
            "source": self.source, "target": self.target, "handle": self.first,
            "source_sha256": self.source_hash, "catalogue_directory": self.catalogue_directory,
            **self.identity, **overrides,
        })

    def test_cli_assignment_survives_disk_reopen_and_layer_change(self):
        import ezdxf

        self.review()
        self.assertIsNone(dxf.inspect(self.source, self.first))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(
            item for item in (str(CATALOGUE_SCRIPTS), os.environ.get("PYTHONPATH")) if item
        ))
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "dxf_material_assignment.py"), "assign",
             self.source, self.target, "--handle", self.first.lower(), "--source-sha256", self.source_hash,
             "--catalogue-directory", self.catalogue_directory, "--source-id", "002", "--release", "15.0.0",
             "--resource-id", "soil", "--entry-id", "Soil.Concrete", "--revision", "1"],
            env=env, cwd=self.directory, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["handle"], self.first)
        self.assertEqual(receipt["assignment"], self.reference)
        self.assertIsNone(receipt["previous_assignment"])
        self.assertEqual(receipt["layer"], "Before")
        self.assertEqual(receipt["result_sha256"], hashlib.sha256(self.target.read_bytes()).hexdigest())
        first_reopen = ezdxf.readfile(self.target)
        moved = self.directory / "moved.dxf"
        first_reopen.entitydb[self.first].dxf.layer = "After"
        first_reopen.saveas(moved)
        for path, target_layer in ((self.source, "Before"), (self.target, "Before"), (moved, "After")):
            with self.subTest(path=path):
                readback = ezdxf.readfile(path)
                self.assertFalse(readback.audit().has_issues)
                self.assertEqual(list(readback.header.custom_vars), [("Drawing ID", "Fixture A")])
                solids = list(readback.modelspace().query("3DSOLID"))
                self.assertEqual([solid.dxf.handle for solid in solids], self.handles)
                self.assertEqual([solid.dxf.layer for solid in solids], [target_layer, "Before"])
                self.assertEqual([solid.dxf.color for solid in solids], [2, 3])
                self.assertEqual([list(solid.sat) for solid in solids], [self.payload, self.payload])
                self.assertEqual(readback.entitydb[self.nested].sat, solids[0].sat)
                self.assertEqual([solid.get_xdata("CADTOOLS_SOURCE") for solid in solids],
                                 [[(1000, "source-0")], [(1000, "source-1")]])
                self.assertEqual(solids[0].dxf.material_handle, self.material_handle)
                self.assertFalse(solids[1].dxf.hasattr("material_handle"))
                self.assertFalse(solids[1].has_xdata(dxf.APPID))
                if path == self.source:
                    self.assertFalse(solids[0].has_xdata(dxf.APPID))
                else:
                    self.assertEqual(json.loads("".join(tag.value for tag in solids[0].get_xdata(dxf.APPID))),
                                     self.reference)
        self.assertEqual(dxf.inspect(moved, self.first), self.reference)
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), self.source_hash)

    def test_replacement_selects_exact_revision_and_preserves_input(self):
        self.review()
        self.assign()
        self.review(revision=2)
        replacement = self.directory / "replacement.dxf"
        assigned_hash = hashlib.sha256(self.target.read_bytes()).hexdigest()
        receipt = self.assign(source=self.target, source_sha256=assigned_hash, target=replacement, revision=2)
        self.assertEqual(receipt["previous_assignment"], self.reference)
        self.assertEqual(dxf.inspect(replacement, self.first), {**self.reference, "revision": 2})
        self.assertEqual(dxf.inspect(self.target, self.first), self.reference)
        self.assertEqual(hashlib.sha256(self.target.read_bytes()).hexdigest(), assigned_hash)
        prior = self.directory / "prior.dxf"
        self.assign(target=prior)
        self.assertEqual(dxf.inspect(prior, self.first), self.reference)

    def test_long_unicode_entry_id_uses_dxf_safe_strings(self):
        import ezdxf

        entry_id = "Concrete Café " * 25 + "A"
        self.identity["source_record_id"] = entry_id
        self.review()
        self.assign()
        self.assertEqual(dxf.inspect(self.target, self.first)["source_record_id"], entry_id)
        drawing = ezdxf.readfile(self.target)
        tags = drawing.entitydb[self.first].get_xdata(dxf.APPID)
        self.assertGreater(len(tags), 1)
        self.assertTrue(all(tag.code == 1000 and len(tag.value.encode("ascii")) <= 255 for tag in tags))

    def test_assignment_requires_exact_available_record_and_modelspace_solid(self):
        with self.assertRaisesRegex(ValueError, "unindexed"):
            self.assign()
        self.assertFalse(self.target.exists())
        reviewed = self.review()
        for error, overrides in (
            ("modelspace 3DSOLID", {"handle": "FFFF"}),
            ("modelspace 3DSOLID", {"handle": self.nested}),
            ("modelspace 3DSOLID", {"handle": self.other_type}),
            ("nonempty catalogue", {"resource_id": ""}),
            ("one exact reviewed", {"revision": 2}),
            ("SHA-256 differs", {"source_sha256": "0" * 64}),
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaisesRegex(ValueError, error):
                    self.assign(**overrides)
                self.assertFalse(self.target.exists())
        self.assertEqual(read_record_index(self.catalogue_directory).state, IndexState.AVAILABLE)
        with patch("material_catalogue_store.read_record_index",
                   return_value=RecordIndex(IndexState.AVAILABLE, (reviewed, reviewed))):
            with self.assertRaisesRegex(ValueError, "one exact reviewed"):
                self.assign()
        self.assertFalse(self.target.exists())
        (self.catalogue_directory / ".catalogue/records.sqlite3").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.assign()
        self.assertFalse(self.target.exists())
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), self.source_hash)

    def test_assignment_preserves_existing_destination_and_rejects_bad_metadata(self):
        import ezdxf

        self.review()
        self.target.write_bytes(b"caller file")
        with self.assertRaisesRegex(ValueError, "new, distinct DXF"):
            self.assign()
        self.assertEqual(self.target.read_bytes(), b"caller file")
        with self.assertRaisesRegex(ValueError, "new, distinct DXF"):
            self.assign(target=self.source)
        drawing = ezdxf.readfile(self.source)
        drawing.appids.new(dxf.APPID)
        drawing.entitydb[self.first].set_xdata(dxf.APPID, [(1000, "{}")])
        broken = self.directory / "broken.dxf"
        drawing.saveas(broken)
        new_output = self.directory / "new.dxf"
        digest = hashlib.sha256(broken.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "Invalid catalogue XDATA fields"):
            self.assign(source=broken, source_sha256=digest, target=new_output)
        self.assertFalse(new_output.exists())


if __name__ == "__main__":
    unittest.main()
