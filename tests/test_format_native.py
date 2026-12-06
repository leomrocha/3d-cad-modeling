"""Actual optional CAD runtimes. Use CADQUERY_PYTHON and BUILD123D_PYTHON to run."""

import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "format_translation/convert.py"
FIXTURE = ROOT / "skills/cad-format-translator/fixtures/plate.scad"
CQ = os.environ.get("CADQUERY_PYTHON")
READER = os.environ.get("BUILD123D_PYTHON")


def run(python, mode, source, target, *options):
    result = subprocess.check_output(
        [python, "-B", TOOL, mode, source, target, *options], text=True
    )
    return json.loads(result)


@unittest.skipUnless(
    CQ and READER and shutil.which("openscad"),
    "Requires local CadQuery, build123d and OpenSCAD",
)
class NativeRoutes(unittest.TestCase):
    def test_editable_program_and_independent_solid_reader(self):
        with tempfile.TemporaryDirectory() as folder:
            job = Path(folder)
            generated = job / "editable.py"
            run(sys.executable, "scad-python", FIXTURE, generated)
            for diameter in (10, 12):
                with self.subTest(diameter=diameter):
                    source = job / f"p{diameter}.scad"
                    source.write_text(
                        FIXTURE.read_text().replace("bore = 10;", f"bore = {diameter};")
                    )
                    target = job / f"p{diameter}.py"
                    target.write_text(
                        generated.read_text().replace(
                            "bore = 10.0", f"bore = {diameter}.0"
                        )
                    )
                    mesh = source.with_suffix(".stl")
                    a = run(
                        sys.executable, "scad-stl", source, mesh, "--trusted-source"
                    )["checks"]
                    facet_check = subprocess.check_output(
                        [
                            sys.executable,
                            "-B",
                            ROOT / "translator/bore_check.py",
                            mesh,
                            "--diameter-mm",
                            str(diameter),
                        ],
                        text=True,
                    )
                    self.assertEqual(json.loads(facet_check)["result"], "PASS")
                    step = source.with_suffix(".step")
                    b = run(CQ, "python-step", target, step, "--trusted-source")[
                        "checks"
                    ]
                    self.assertAlmostEqual(
                        a["signed_volume_mm3"], b["volume_mm3"], delta=0.03
                    )
                    self.assertEqual(b["cylinder_radii_mm"], [])
                    self.assertEqual(a["bounds_mm"], b["bounds_mm"])
                    # Preserve the faceted bore position/diameter, not just the volume.
                    translated_mesh = job / f"cq-{diameter}.stl"
                    run(CQ, "step-stl", step, translated_mesh)
                    observed = subprocess.check_output(
                        [
                            sys.executable,
                            "-B",
                            ROOT / "translator/bore_check.py",
                            translated_mesh,
                            "--diameter-mm",
                            str(diameter),
                        ],
                        text=True,
                    )
                    self.assertEqual(json.loads(observed)["result"], "PASS")
            analytic = job / "analytic.py"
            run(
                sys.executable, "scad-python", FIXTURE, analytic, "--analytic-cylinders"
            )
            step = job / "analytic.step"
            run(CQ, "python-step", analytic, step, "--trusted-source")
            inspect = (
                "import build123d as b,json,sys; s=b.import_step(sys.argv[1]); "
                "print(json.dumps([len(s.solids()),s.volume,[f.radius for f in s.faces() "
                "if f.geom_type==b.GeomType.CYLINDER]]))"
            )
            count, volume, radii = json.loads(
                subprocess.check_output([READER, "-B", "-c", inspect, step], text=True)
            )
            self.assertEqual((count, radii), (1, [5.0]))
            self.assertAlmostEqual(volume, 24000 - math.pi * 250, places=6)

    def test_assembly(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "assembly.py"
            source.write_text(
                "import cadquery as cq\nmodel=cq.Assembly(name='fixture')\n"
                "group=cq.Assembly(name='group')\npart=cq.Workplane('XY').box(2,3,4)\n"
                "group.add(part,name='first')\n"
                "group.add(part,name='second',loc=cq.Location((10,20,30),(0,0,1),45))\n"
                "model.add(group,loc=cq.Location((2,0,0)))\n"
            )
            checks = run(
                CQ,
                "python-step",
                source,
                source.with_suffix(".step"),
                "--trusted-source",
            )["checks"]
            self.assertEqual(checks["placements"], "PASS")
            self.assertIn(["fixture", "group", "second"], checks["assembly_paths"])


@unittest.skipUnless(shutil.which("openscad") and importlib.util.find_spec("ifcopenshell"),
                     "Requires local OpenSCAD and IfcOpenShell")
class OpenScadIFC(unittest.TestCase):
    def test_selected_position_and_authored_tags(self):
        import ifcopenshell
        import numpy as np
        from ifcopenshell.util.element import get_pset
        from ifcopenshell.util.placement import get_local_placement

        original = FIXTURE.read_bytes()
        tags = {"type": "Plate fixture", "level": "Test level", "thermal-zone": "Test zone"}
        parent = [[0, -1, 0, 20], [-1, 0, 0, 30], [0, 0, 1, 5], [0, 0, 0, 1]]
        with tempfile.TemporaryDirectory() as folder:
            job = Path(folder)
            request = job / "request.json"
            request.write_text(json.dumps(dict(
                reference="Test host", unit="mm", kind="cylinder", radius=5, height=12,
                levels=[0], angles_deg=[0, 180], parent_to_world=parent,
                frame=dict(origin=[0, 0, 10], axis=[0, 1, 0], meridian=[0, 0, 1]),
                orientation=dict(mode="normal", x="azimuth"),
            )))
            positions = job / "positions.json"
            recorded = subprocess.check_output(
                [sys.executable, "-B", ROOT / "scripts/spatial_positions.py", request]
            )
            positions.write_bytes(recorded)
            selected = json.loads(recorded)["positions"][0]
            self.assertEqual(selected["hand"], "MIRRORED")
            target = job / "plate.ifc"
            command = [sys.executable, "-B", TOOL, "scad-ifc", FIXTURE, target,
                       "--positions", positions, "--position", selected["id"],
                       "--object", "Placed plate", "--trusted-source"]
            for key, value in tags.items():
                command.extend((f"--{key}-tag", value))
            outcome = subprocess.run(command, capture_output=True, text=True, check=True)
            export_log = Path(outcome.stdout.split("Export log: ")[1].strip())
            self.addCleanup(export_log.unlink)
            model = ifcopenshell.open(str(target))
            product, = model.by_type("IfcBuildingElementProxy")
            self.assertEqual((product.Name, product.Tag), ("Placed plate", selected["id"]))
            self.assertEqual({key: get_pset(product, "CADToolsObjectTags", key) for key in tags}, tags)
            self.assertEqual(model.by_type("IfcProject")[0].UnitsInContext.Units[0].Name, "METRE")
            transform = get_local_placement(product.ObjectPlacement)
            np.testing.assert_allclose(transform[:3, 3], [.02, .03, .02], atol=1e-12, rtol=0)
            self.assertAlmostEqual(np.linalg.det(transform[:3, :3]), 1)
            mesh, = product.Representation.Representations[0].Items
            coords = np.array(mesh.Coordinates.CoordList)
            world = (coords @ transform[:3, :3].T + transform[:3, 3]) * 1000

            def render(source, dest):
                subprocess.run(["openscad", "--export-format", "asciistl", "-o", dest, source],
                               check=True, capture_output=True)

            local = job / "local.stl"
            render(FIXTURE, local)
            placed = job / "placed.scad"
            placed.write_text(f'multmatrix({selected["world_transform"]}) import("local.stl");\n')
            reference = job / "reference.stl"
            render(placed, reference)
            expected = {tuple(map(float, s.split()[1:])) for s in reference.read_text().splitlines()
                        if s.strip().startswith("vertex ")}
            self.assertEqual(len(world), len(expected))
            self.assertLess(max(min(math.dist(vertex, point) for point in expected) for vertex in world), .0001)
            self.assertIn(product.GlobalId, export_log.read_text())
            self.assertEqual((FIXTURE.read_bytes(), positions.read_bytes()), (original, recorded))

            before = target.read_bytes()
            rejected = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(rejected.returncode, 1)
            self.assertIn("Destination already exists", rejected.stderr)
            error_log = Path(re.search(r"\(export log: (.+)\)", rejected.stderr)[1])
            self.addCleanup(error_log.unlink)
            self.assertIn("Export failed", error_log.read_text())
            self.assertEqual(target.read_bytes(), before)
