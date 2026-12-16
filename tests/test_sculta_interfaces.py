"""Synthetic source, mesh generation, material and IFC interface cases."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/cad-ocs-engineering"
sys.path.insert(0, str(ROOT / "scripts"))
from sculta_ifc_recipe import preview_size
from sculta_ifc_workflow import digest
from step_placements import eye


class Interfaces(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.examples = SKILL / "examples"

    def test_changed_source(self):
        for path in self.examples.glob("sculta-bends*"):
            shutil.copyfile(path, self.base / path.name)
        (self.base / "sculta-bends-source.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "source revision"):
            preview_size(
                (self.base / "sculta-bends.json").read_bytes(),
                (self.base / "sculta-bends.sculta").read_bytes(),
                "elbow",
                base=self.base,
            )

    def cli(self, *args, fail=False, markdown=False):
        if not os.environ.get("SCULTA_IFC_EXPORTER"):
            self.skipTest("Set SCULTA_IFC_EXPORTER for live readback")
        exporter = Path(os.environ["SCULTA_IFC_EXPORTER"]).resolve()
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                SKILL / "scripts/sculta_ifc_job.py",
                "--exporter",
                exporter,
                *args,
            ],
            cwd=self.base,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode, 2 if fail else 0, result.stderr + result.stdout
        )
        if fail:
            return result.stderr
        return result.stdout if markdown else json.loads(result.stdout)

    def export(self, name, model, bounds, **checks):
        source = self.base / (name + ".sculta")
        source.write_text('units("mm")\n' + name + " = " + model + "\n")
        check_path = self.base / (name + ".json")
        check_path.write_text(
            json.dumps(
                dict(
                    length_unit_m=0.001,
                    tolerance_mm=0.001,
                    products={name: dict(closed=True, bounds_mm=bounds, **checks)},
                )
            )
        )
        return self.cli("export", source, check_path, name)["products"][name]

    def test_bends(self):
        result = self.cli(
            "qualify", self.examples / "sculta-bends-qualification.json", "bends"
        )
        self.assertEqual([case["result"] for case in result["cases"]], ["PASS", "PASS"])
        for case in result["cases"]:
            job = self.base / "bends" / case["job"]
            receipt = json.loads((job / "receipt.json").read_text())
            self.assertEqual(
                digest(job / "profile.obj"), receipt["generated_obj_sha256"]
            )
            self.assertIn("hollow_sweeps.py", receipt["helper_sha256"])
            self.assertIn(
                "sculta-bends-source.json", self.cli("companion", job, markdown=True)
            )

    def test_counterbores(self):
        for name, centers, end in [("rail", [-10, 10], 0), ("blind", [0], 2)]:
            model = "box(40,16,10,z0=0)"
            for x in centers:
                for radius, z in ((4, 7), (2, end if end else -1)):
                    model += f" | cut(cyl({radius},12,segs=64,z0={z}) | move({x},0,0))"
            spec = dict(
                axis="z",
                centers_mm=[[x, 0] for x in centers],
                entry_mm=10,
                end_mm=end,
                diameter_mm=4,
                counterbore_mm=8,
                depth_mm=3,
                tolerance_mm=0.005,
                blind=bool(end),
            )
            row = self.export(
                name, model, [[-20, -8, 0], [20, 8, 10]], bore_pattern=spec
            )
            self.assertAlmostEqual(row["bore_pattern"]["holes"][0]["depth_mm"], 3)
            if not end:
                self.assertAlmostEqual(row["bore_pattern"]["pitches_mm"][0], 20)
            path = self.base / (name + ".json")
            data = json.loads(path.read_text())
            data["products"][name]["bore_pattern"]["blind"] = not bool(end)
            path.write_text(json.dumps(data))
            self.assertIn(
                "floor",
                self.cli("verify", self.base / name / "model.ifc", path, fail=True),
            )

    def test_panel(self):
        layers = [
            dict(material="Face", thickness_mm=4,
                 identity=dict(source_id="example", release="1", resource_id="panel",
                               source_record_id="face", revision=2)),
            dict(material="Core", thickness_mm=6),
        ]
        metadata = dict(
            objects=[
                dict(
                    select=dict(kind="part", name="panel"),
                    id="0000000000000000000001",
                    ifc_class="IfcSlab",
                )
            ],
            materials=[
                dict(key=layer["material"], name=layer["material"]) for layer in layers
            ],
            layer_assignments=[
                dict(
                    element_id="0000000000000000000001",
                    layers=[
                        dict(
                            material_key=layer["material"],
                            thickness=layer["thickness_mm"],
                        )
                        for layer in layers
                    ],
                )
            ],
        )
        model = (
            "box(40,20,10,z0=0)\n# sculta-ifc:begin v1\n# "
            + json.dumps(metadata)
            + "\n# sculta-ifc:end"
        )
        row = self.export(
            "panel",
            model,
            [[-20, -10, 0], [20, 10, 10]],
            layer_stack=dict(axis="z", layers=layers),
        )
        self.assertEqual(row["layer_stack"]["total_mm"], 10)
        self.assertEqual(row["layer_stack"]["layers"][0]["requested_identity"], layers[0]["identity"])
        path = self.base / "panel.json"
        data = json.loads(path.read_text())
        data["products"]["panel"]["layer_stack"]["layers"].reverse()
        path.write_text(json.dumps(data))
        self.assertIn("layer 1", self.cli("verify", "panel/model.ifc", path, fail=True))

    def test_pin_and_bore(self):
        self.export("pin", "cyl(4,10,z0=0,segs=64)", [[-4, -4, 0], [4, 4, 10]])
        self.export(
            "sleeve",
            "cyl(8,10,z0=0,segs=64) | cut(cyl(5,12,z0=-1,segs=64))",
            [[-8, -8, 0], [8, 8, 10]],
        )
        self.measure("pin", "sleeve", 0, [-1, 1], 1)

    def test_rib_and_groove(self):
        self.export(
            "pulley",
            "extrude2d([(-6,0),(6,0),(6,4),(2,4),(0,2),(-2,4),(-6,4)],0,5)",
            [[-6, 0, 0], [6, 4, 5]],
        )
        self.export(
            "belt",
            "extrude2d([(-5,4),(-2,4),(0,2),(2,4),(5,4),(5,6),(-5,6)],0,5)",
            [[-5, 2, 0], [5, 6, 5]],
        )
        self.measure("pulley", "belt", 0.25, [-4, 4], 0.25)

    def measure(self, first, second, shift, span, expected):
        def item(name, side):
            path = self.base / name / "model.ifc"
            return dict(
                ifc=f"{name}/model.ifc",
                sha256=digest(path),
                checks=f"{name}/checks.json",
                body=name,
                matrix=eye(),
                side=side,
                loop=0,
            )

        request = dict(
            axis="z",
            station_mm=1,
            direction="y",
            span_mm=span,
            first=item(first, "max"),
            second=item(second, "max" if second == "sleeve" else "min"),
        )
        request["second"]["matrix"][1][3] = shift
        path = self.base / "gap.json"
        path.write_text(json.dumps(request))
        result = self.cli("gap", path)
        self.assertAlmostEqual(result["minimum_mm"], expected, delta=0.01)
        request["first"]["sha256"] = "0" * 64
        path.write_text(json.dumps(request))
        self.assertIn("hash mismatch", self.cli("gap", path, fail=True))
