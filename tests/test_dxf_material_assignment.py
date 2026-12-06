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
SAB = ROOT / "tests/fixtures/sat-sab-persistence/after-reopen.sab"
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
            "catalogue_directory": self.catalogue_directory,
            **self.identity, **overrides,
        })

    def write_source_variant(self, drawing, filename):
        from ezdxf.lldxf.tagwriter import TagWriter

        source = self.directory / filename
        # Export the selected header and tables without ezdxf's pre-save normalization.
        with source.open("w", encoding="utf-8") as stream:
            drawing.export_sections(TagWriter(stream, dxfversion=drawing.dxfversion))
        return source, hashlib.sha256(source.read_bytes()).hexdigest()

    def test_cli_assignment_survives_disk_reopen_and_layer_change(self):
        import ezdxf

        self.review()
        self.assertIsNone(dxf.inspect(self.source, self.first))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(
            item for item in (str(CATALOGUE_SCRIPTS), os.environ.get("PYTHONPATH")) if item
        ))
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "dxf_material_assignment.py"), "assign",
             self.source, self.target, "--handle", self.first.lower(),
             "--catalogue-directory", self.catalogue_directory, "--source-id", "002", "--release", "15.0.0",
             "--resource-id", "soil", "--entry-id", "Soil.Concrete", "--revision", "1"],
            env=env, cwd=self.directory, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"handle": self.first, "assignment": self.reference})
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

    def test_mesh_assignment_survives_save_reopen_and_layer_change(self):
        import ezdxf
        from ezdxf.lldxf.const import DXF2000, LATEST_DXF_VERSION
        from ezdxf.lldxf.validator import is_binary_dxf_file

        self.review()
        for version, encoding in ((DXF2000, "asc"), (LATEST_DXF_VERSION, "bin")):
            with self.subTest(version=version, encoding=encoding):
                source = self.directory / f"mesh-source-{version}.dxf"
                output = self.directory / f"mesh-assigned-{version}.dxf"
                moved = self.directory / f"mesh-moved-{version}.dxf"
                drawing = ezdxf.new(version, units=4)
                for layer in ("Before", "After"):
                    drawing.layers.new(layer)
                layout = drawing.modelspace()
                selected = layout.add_mesh(dxfattribs={"layer": "Before"})
                sibling = layout.add_mesh(dxfattribs={"layer": "Before"})
                nested = drawing.blocks.new("Nested mesh").add_mesh()
                paper = drawing.layout().add_mesh()
                faces = [(0, 1, 2)]
                vertices = [(0, 0, 0), (3, 0, 0), (0, 2, 1)]
                for mesh in (selected, nested, paper):
                    mesh.vertices = vertices
                    mesh.faces = faces
                sibling_vertices = [(10 + x, y, z) for x, y, z in vertices]
                sibling.vertices = sibling_vertices
                sibling.faces = faces
                handle = selected.dxf.handle
                sibling_handle = sibling.dxf.handle
                drawing.saveas(source, fmt=encoding)
                source_bytes = source.read_bytes()

                self.assertIsNone(dxf.inspect(source, handle))
                for other in (nested, paper):
                    with self.assertRaisesRegex(ValueError, "modelspace 3DSOLID or MESH"):
                        self.assign(source=source, target=output, handle=other.dxf.handle)
                    with self.assertRaisesRegex(ValueError, "modelspace 3DSOLID or MESH"):
                        dxf.inspect(source, other.dxf.handle)
                self.assertFalse(output.exists())
                self.assertEqual(
                    self.assign(source=source, target=output, handle=handle.lower()),
                    {"handle": handle, "assignment": self.reference},
                )
                assigned = ezdxf.readfile(output)
                with self.assertRaisesRegex(ValueError, f"modelspace 3DSOLID at handle {handle}"):
                    dxf._solid(assigned, handle)
                assigned.entitydb[handle].dxf.layer = "After"
                assigned.saveas(moved, fmt=encoding)

                for path, layer in ((output, "Before"), (moved, "After")):
                    reopened = ezdxf.readfile(path)
                    self.assertFalse(reopened.audit().has_issues)
                    self.assertEqual(reopened.loaded_dxfversion, version)
                    self.assertEqual(is_binary_dxf_file(path), encoding == "bin")
                    for mesh_handle, expected_vertices, expected_layer in (
                        (handle, vertices, layer), (sibling_handle, sibling_vertices, "Before"),
                    ):
                        mesh = reopened.entitydb[mesh_handle]
                        self.assertEqual(mesh.dxftype(), "MESH")
                        self.assertEqual(list(map(tuple, mesh.vertices)), expected_vertices)
                        self.assertEqual(list(map(tuple, mesh.faces)), faces)
                        self.assertEqual(mesh.dxf.layer, expected_layer)
                    self.assertEqual(dxf.inspect(path, handle), self.reference)
                    self.assertIsNone(dxf.inspect(path, sibling_handle))
                self.assertEqual(source.read_bytes(), source_bytes)

    def test_assignment_reports_mesh_that_the_writer_would_omit(self):
        import ezdxf

        self.review()
        drawing = ezdxf.new()
        mesh = drawing.modelspace().add_mesh()
        mesh.vertices = [(0, 0, 0), (3, 0, 0), (0, 2, 1)]
        # Simulate an existing source saved by a writer that emits a mesh without faces.
        with patch.object(mesh, "preprocess_export", return_value=True):
            drawing.saveas(self.source)
        handle = mesh.dxf.handle
        source_bytes = self.source.read_bytes()
        self.assertIsNone(dxf.inspect(self.source, handle))
        with self.assertRaisesRegex(ValueError, "cannot save the MESH"):
            self.assign(handle=handle)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.source.read_bytes(), source_bytes)

    def test_replacement_selects_exact_revision_and_preserves_input(self):
        self.review()
        self.assign()
        self.review(revision=2)
        replacement = self.directory / "replacement.dxf"
        assigned_hash = hashlib.sha256(self.target.read_bytes()).hexdigest()
        self.assign(source=self.target, target=replacement, revision=2)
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

    def test_assignment_accepts_source_without_writer_appids(self):
        import ezdxf

        self.review()
        drawing = ezdxf.readfile(self.source)
        writer_appids = {"HATCHBACKGROUNDCOLOR", "EZDXF"}
        for appid in writer_appids:
            drawing.appids.remove(appid)
        source, digest = self.write_source_variant(drawing, "minimal-appids.dxf")
        original = ezdxf.readfile(source)
        self.assertEqual({record.dxf.name for record in original.appids}, {"ACAD", "CADTOOLS_SOURCE"})
        self.assign(source=source)
        reopened = ezdxf.readfile(self.target)
        self.assertEqual({record.dxf.name for record in reopened.appids},
                         {"ACAD", "CADTOOLS_SOURCE", dxf.APPID} | writer_appids)
        for record in original.appids:
            self.assertEqual(reopened.appids.get(record.dxf.name).dxf.all_existing_dxf_attribs(),
                             record.dxf.all_existing_dxf_attribs())
        self.assertEqual(dxf.inspect(self.target, self.first), self.reference)
        for handle in self.handles:
            old, new = original.entitydb[handle], reopened.entitydb[handle]
            self.assertEqual(new.get_xdata("CADTOOLS_SOURCE"), old.get_xdata("CADTOOLS_SOURCE"))
            self.assertEqual(new.dxf.all_existing_dxf_attribs(), old.dxf.all_existing_dxf_attribs())
            self.assertEqual(new.sat, old.sat)
        self.assertIsNone(dxf.inspect(self.target, self.second))
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)

    def test_assignment_preserves_preexisting_drawing_limits(self):
        import ezdxf

        self.review()
        drawing = ezdxf.readfile(self.source)
        limits = {
            "$LIMMIN": (-10, -20), "$LIMMAX": (1234, 5678),
            "$PLIMMIN": (-30, -40), "$PLIMMAX": (310, 220),
        }
        for key, value in limits.items():
            drawing.header[key] = value
        source, digest = self.write_source_variant(drawing, "drawing-limits.dxf")
        original = ezdxf.readfile(source)
        self.assertNotEqual(tuple(original.modelspace().dxf.limmax), limits["$LIMMAX"])
        self.assertEqual({key: tuple(original.header[key]) for key in limits}, limits)
        self.assign(source=source)
        reopened = ezdxf.readfile(self.target)
        self.assertEqual({key: tuple(reopened.header[key]) for key in limits}, limits)
        for old, new in ((original.modelspace(), reopened.modelspace()),
                         (original.active_layout(), reopened.active_layout())):
            self.assertEqual((new.dxf.limmin, new.dxf.limmax), (old.dxf.limmin, old.dxf.limmax))
        self.assertEqual(dxf.inspect(self.target, self.first), self.reference)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)

    def test_assignment_reads_the_source_once_and_saves_without_validation_pass(self):
        import ezdxf
        from ezdxf.document import Drawing
        from ezdxf.lldxf.tagwriter import TagCollector

        self.review()
        with (
            patch.object(ezdxf, "readfile", wraps=ezdxf.readfile) as reader,
            patch.object(Drawing, "saveas", autospec=True, side_effect=Drawing.saveas) as writer,
            patch.object(TagCollector, "dxftags", side_effect=AssertionError("unexpected tag comparison")),
            patch.object(hashlib, "file_digest", side_effect=AssertionError("unexpected file digest")),
        ):
            self.assign()
        reader.assert_called_once_with(self.source)
        writer.assert_called_once()
        self.assertEqual(dxf.inspect(self.target, self.first), self.reference)

    def test_assignment_preserves_older_and_latest_supported_dxf_versions(self):
        import ezdxf
        from ezdxf.lldxf.const import DXF2000, LATEST_DXF_VERSION
        from ezdxf.lldxf.validator import is_binary_dxf_file

        self.review()
        for version, encoding, content in (
            (DXF2000, "asc", self.payload),
            (LATEST_DXF_VERSION, "bin", SAB.read_bytes()),
        ):
            with self.subTest(version=version, encoding=encoding):
                source = self.directory / f"source-{version}.dxf"
                output = self.directory / f"assigned-{version}.dxf"
                drawing = ezdxf.new(version, units=4)
                solid = drawing.modelspace().add_3dsolid({"color": 5})
                if version == DXF2000:
                    solid.sat = content
                else:
                    solid.sab = content
                drawing.saveas(source, fmt=encoding)
                original = ezdxf.readfile(source)
                digest = hashlib.sha256(source.read_bytes()).hexdigest()
                self.assign(source=source, target=output, handle=solid.dxf.handle)
                reopened = ezdxf.readfile(output)
                self.assertEqual(reopened.loaded_dxfversion, original.loaded_dxfversion)
                self.assertEqual(reopened.loaded_dxfversion, version)
                self.assertEqual(is_binary_dxf_file(output), is_binary_dxf_file(source))
                read_solid = reopened.entitydb[solid.dxf.handle]
                self.assertEqual(read_solid.dxf.color, 5)
                self.assertEqual(read_solid.acis_data, original.entitydb[solid.dxf.handle].acis_data)
                self.assertEqual(dxf.inspect(output, solid.dxf.handle), self.reference)
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)

    def test_assignment_preserves_input_version_when_provider_would_upgrade_it(self):
        import ezdxf
        from ezdxf.lldxf.const import DXF14, DXF2000

        self.review()
        source = self.directory / "legacy.dxf"
        drawing = ezdxf.new(DXF2000)
        solid = drawing.modelspace().add_3dsolid()
        solid.sat = self.payload
        drawing.saveas(source)
        data = source.read_bytes().replace(DXF2000.encode("ascii"), DXF14.encode("ascii"), 1)
        source.write_bytes(data)
        legacy = ezdxf.readfile(source)
        self.assertEqual(legacy.loaded_dxfversion, DXF14)
        self.assertEqual(legacy.dxfversion, DXF2000)
        with self.assertRaisesRegex(ValueError, "cannot save the source DXF version"):
            self.assign(source=source, handle=solid.dxf.handle)
        self.assertFalse(self.target.exists())
        self.assertEqual(source.read_bytes(), data)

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

    def test_assignment_preserves_existing_destination(self):
        self.review()
        self.target.write_bytes(b"caller file")
        with self.assertRaisesRegex(ValueError, "new, distinct DXF"):
            self.assign()
        self.assertEqual(self.target.read_bytes(), b"caller file")
        with self.assertRaisesRegex(ValueError, "new, distinct DXF"):
            self.assign(target=self.source)

    def test_assignment_replaces_unreadable_existing_metadata(self):
        import ezdxf

        self.review()
        drawing = ezdxf.readfile(self.source)
        appid = dxf.APPID.lower()
        drawing.appids.new(appid)
        drawing.entitydb[self.first].set_xdata(appid, [(1000, "x" * 250)] * 65)
        broken = self.directory / "broken.dxf"
        drawing.saveas(broken)
        digest = hashlib.sha256(broken.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "Catalogue XDATA exceeds size limit"):
            dxf.inspect(broken, self.first)
        self.assign(source=broken)
        self.assertEqual(dxf.inspect(self.target, self.first), self.reference)
        reopened = ezdxf.readfile(self.target)
        self.assertEqual(reopened.appids.get(dxf.APPID).dxf.name, appid)
        self.assertEqual(reopened.entitydb[self.first].get_xdata("CADTOOLS_SOURCE"), [(1000, "source-0")])
        self.assertEqual(hashlib.sha256(broken.read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main()
