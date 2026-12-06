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
from textwrap import dedent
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


@unittest.skipUnless(importlib.util.find_spec("ifcopenshell"), "Requires local IfcOpenShell")
class CadQueryIFCAdapter(unittest.TestCase):
    """Use a CadQuery API double and write and reopen real IFC files."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.job = Path(temporary.name)
        self.provider = self.job / "cadquery.py"
        self.provider.write_text(dedent('''\
            from math import cos, radians, sin
            from types import SimpleNamespace
            import numpy as np

            class Location:
                def __init__(self, translation=(0, 0, 0), axis=(0, 0, 1), angle=0):
                    c, s = cos(radians(angle)), sin(radians(angle))
                    self.matrix = np.eye(4)
                    self.matrix[:3, :3] = ((c, -s, 0), (s, c, 0), (0, 0, 1)) if axis[2] else (
                        (1, 0, 0), (0, c, -s), (0, s, c))
                    self.matrix[:3, 3] = translation
                    self.wrapped = SimpleNamespace(Transformation=lambda: self)

                def __mul__(self, other):
                    result = Location()
                    result.matrix = self.matrix @ other.matrix
                    return result

                def Value(self, row, column):
                    return self.matrix[row - 1, column - 1]

            class Shape:
                def tessellate(self, tolerance, angularTolerance):
                    assert (tolerance, angularTolerance) == (.02, .2)
                    points = [(x, y, z) for x in (0, 1) for y in (0, 2) for z in (0, 3)]
                    return [SimpleNamespace(toTuple=lambda p=p: p) for p in points], [
                        (0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                        (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]

            class Workplane:
                def box(self, x, y, z):
                    assert (x, y, z) == (1, 2, 3)
                    return self

                def vals(self):
                    return [Shape()]

            class Assembly:
                def __init__(self, obj=None, loc=None, name=None, metadata=None):
                    self.obj, self.name, self.loc = obj, name, loc or Location()
                    self.metadata, self.children = metadata or {}, []

                def add(self, obj, **kwargs):
                    self.children.append(obj if isinstance(obj, Assembly) else Assembly(obj, **kwargs))
        '''))
        self.source = self.job / "assembly.py"
        self.source.write_text(dedent('''\
            import cadquery as cq
            model = cq.Assembly(name="root", loc=cq.Location((1, 2, 3)))
            group = cq.Assembly(name="group", loc=cq.Location((4, 0, 0), (0, 0, 1), 90))
            other = cq.Assembly(name="other")
            part = cq.Workplane().box(1, 2, 3)
            group.add(part, name="part", loc=cq.Location((1, 2, 3), (1, 0, 0), 90),
                      metadata={"type": "Panel", "level": "Upper", "thermal-zone": "West"})
            other.add(part, name="part", metadata={"type": "Other"})
            model.add(group)
            model.add(other)
        '''))
        self.target = self.job / "new.ifc"

    def export(self, occurrence="root/group/part"):
        provider_path = os.pathsep.join(filter(None, (str(self.job), os.environ.get("PYTHONPATH"))))
        result = subprocess.run(
            [sys.executable, "-B", TOOL, "python-ifc", self.source, self.target,
             "--object", occurrence, "--unit", "cm", "--tessellation-tolerance", ".02",
             "--angular-tolerance", ".2", "--trusted-source"],
            text=True, capture_output=True, env=dict(os.environ, PYTHONPATH=provider_path),
        )
        output = result.stdout + result.stderr
        match = re.search(r"(?:Export log: |\(export log: )([^\n)]+)", output)
        self.assertIsNotNone(match, output)
        log = Path(match[1])
        self.addCleanup(log.unlink, missing_ok=True)
        return result, log.read_text()

    def test_selected_cadquery_path_tessellation_and_ifc_readback(self):
        import ifcopenshell
        import numpy as np
        from ifcopenshell.util.element import get_pset
        from ifcopenshell.util.placement import get_local_placement

        before = self.source.read_bytes()
        outcome, log = self.export()
        self.assertEqual(outcome.returncode, 0, outcome.stderr)
        model = ifcopenshell.open(str(self.target))
        product, = model.by_type("IfcBuildingElementProxy")
        self.assertEqual((product.Name, product.Tag), ("part", "root/group/part"))
        self.assertIn(product.GlobalId, log)
        tags = {"type": "Panel", "level": "Upper", "thermal-zone": "West"}
        self.assertEqual({tag: get_pset(product, "CADToolsObjectTags", tag) for tag in tags}, tags)
        self.assertEqual(model.by_type("IfcProject")[0].UnitsInContext.Units[0].Name, "METRE")
        placement = get_local_placement(product.ObjectPlacement)
        np.testing.assert_allclose(placement, [[0, 0, 1, .03], [1, 0, 0, .03],
                                              [0, 1, 0, .06], [0, 0, 0, 1]], atol=1e-12, rtol=0)
        mesh, = product.Representation.Representations[0].Items
        local = np.array(mesh.Coordinates.CoordList)
        world = local @ placement[:3, :3].T + placement[:3, 3]
        expected = [[(3 + z) / 100, (3 + x) / 100, (6 + y) / 100]
                    for x in (0, 1) for y in (0, 2) for z in (0, 3)]
        np.testing.assert_allclose(world, expected, atol=1e-12, rtol=0)
        self.assertEqual(len(mesh.Faces), 12)
        self.assertEqual(self.source.read_bytes(), before)

        written = self.target.read_bytes()
        outcome, log = self.export()
        self.assertEqual(outcome.returncode, 1)
        self.assertIn("Destination already exists", log)
        self.assertEqual(self.target.read_bytes(), written)

    def test_wrong_path_missing_tag_and_missing_cadquery_report_failure(self):
        for path, error in (("root/part", "full assembly path"),
                            ("root/other/part", "no text metadata for 'level'")):
            with self.subTest(path=path):
                result, log = self.export(path)
                self.assertEqual(result.returncode, 1)
                self.assertIn(error, result.stderr)
                self.assertIn("Export failed", log)
                self.assertFalse(self.target.exists())
        self.provider.write_text('raise ModuleNotFoundError("No module named CadQuery")\n')
        result, log = self.export()
        self.assertEqual(result.returncode, 1)
        self.assertIn("No module named CadQuery", log)
        self.assertFalse(self.target.exists())

    def test_generator_exit_is_a_logged_export_failure(self):
        for value in (0, 7, "generator-private-detail"):
            with self.subTest(value=value):
                self.source.write_text(f"raise SystemExit({value!r})\n")
                result, log = self.export()
                message = "CadQuery source exited before supplying its model"
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertIn(f"Export failed: {message}", log)
                self.assertNotIn("generator-private-detail", result.stdout + result.stderr + log)
                self.assertFalse(self.target.exists())
