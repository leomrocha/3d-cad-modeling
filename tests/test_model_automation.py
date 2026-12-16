"""Offline behavior checks for job preparation, evidence reuse and comparison."""

import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assembly_verification as assembly
import build_skill_packages as builder
import component_records
from model_plan import plan
import operation_catalogue as operations
import part_index
from table_recipe import compile_table


class Automation(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data))
        return path

    def test_digest_once_per_index_and_source(self):
        index = self.write("index", [dict(id=str(n), name="item") for n in range(10)])
        with patch.object(hashlib, "sha256", wraps=hashlib.sha256) as digest:
            rows = part_index.load_index(index)
            self.assertEqual(digest.call_count, 1)
        features = [
            dict(
                name=name,
                source=str(index),
                source_sha256=rows[0]["index_sha256"],
                unit="mm",
                value=10,
                required=True,
                source_location="fixture",
                evidence_status="example",
            )
            for name in ("width", "height")
        ]
        job = dict(
            job_id="job",
            part_id="A",
            part_name="A",
            units="mm",
            frame="XYZ",
            representation="test",
            features=features,
        )
        with patch.object(
            component_records, "observe_file", wraps=component_records.observe_file
        ) as check:
            self.assertEqual(
                len(component_records.readiness(job)["source_observations"]), 2
            )
            self.assertEqual(check.call_count, 1)
        index.write_text("[]")
        with self.assertRaises(ValueError):
            component_records.readiness(job)

    def test_plan_and_table(self):
        table = self.write(
            "table",
            dict(
                headers=["B", "A"],
                table_id="table",
                source_location="p1",
                rows=[dict(label="width", values=[None, "2"])],
            ),
        )
        checks = dict(
            length_unit_m=0.001,
            tolerance_mm=0.01,
            products={"box": dict(closed=True, bounds_mm=[[0, 0, 0], [20, 1, 1]])},
        )
        spec = dict(
            source="table",
            source_sha256=hashlib.sha256(table.read_bytes()).hexdigest(),
            family="example",
            checks={"A": checks, "B": checks},
            parameters={
                "w": dict(
                    row="width", unit="mm", source_unit="cm", evidence_status="fixture"
                )
            },
        )
        out = compile_table(self.write("mapping", spec))
        self.assertEqual(out["recipe"]["sizes"]["A"]["parameters"], {"w": 20})
        self.assertEqual(list(out["unresolved"]), ["B"])
        self.write("recipe", out["recipe"])
        (self.root / "template").write_text("box($w,1,1)")
        self.write("parts", [dict(id="PART1", name="plate", file="sheet")])
        self.write("work", dict(jobs=[]))
        request = dict(
            id="PART1",
            index="parts",
            work_index="work",
            project=".",
            cad=".",
            output="IFC",
            catalogue="operations",
        )

        def action():
            return plan(self.write("request", request))["action"]

        self.assertEqual(action(), "NEEDS_SOURCE_INPUT")
        job = dict(
            job_id="a",
            part_id="PART1",
            part_name="plate",
            units="mm",
            frame="XYZ",
            representation="test",
            features=out["features"]["A"],
        )
        self.write("job", job)
        request.update(job="job")
        self.assertEqual(action(), "PROVIDER_UNAVAILABLE")
        inventory = dict(connection="fixture", complete=True, available_dependencies=[],
                         tools=[dict(name="convert", inputSchema={})],
                         operations=[{"tool":"convert","from":"STEP","to":"IFC","preserves":["units"],
                                      "losses":[],"bindings":{},"accessible":True,
                                      "dependencies":[],"evidence":"fixture"}])
        self.write("tools", inventory)
        request.update(conversion="tools", connection="fixture", input="STEP", preserve=["units"])
        self.assertEqual(action(), "REVIEW_CONVERSION")
        request.update(recipe="recipe", template="template", size="A")
        self.assertEqual(action(), "GENERATE_FROM_TEMPLATE")
        self.write("catalogue.json", [dict(id="PART1", name="saved candidate")])
        self.write("catalogue.sqlite", {})
        self.write(
            "operations",
            dict(
                version=2,
                operations=[],
                resources=[
                    dict(
                        id="parts",
                        location=str(self.root),
                        methods=[dict(probe="parts", name="find")],
                    )
                ],
            ),
        )
        self.assertEqual(action(), "REVIEW_EXISTING_CANDIDATES")
        self.write("catalogue.json", [])
        (self.root / "PART1.ifc").write_bytes(b"candidate")
        self.assertEqual(action(), "REVIEW_EXISTING_CANDIDATES")
        self.write("work", dict(jobs=[dict(part_id="PART1", model="PART1.ifc")]))
        self.assertEqual(action(), "REUSE_EXISTING_MODEL")
        spec["parameters"]["w"]["unit"] = "kg"
        with self.assertRaises(ValueError):
            compile_table(self.write("mapping", spec))
        table.write_text("{}")
        with self.assertRaisesRegex(ValueError, "revision"):
            compile_table(self.root / "mapping")

    def test_selective_refresh(self):
        path = self.root / "catalogue"
        resources = [
            dict(
                id=name,
                kind="guide",
                location=str(self.write(name, {})),
                methods=[dict(name="inspect", probe="guided", input="A", output="B")],
            )
            for name in ("one", "two")
        ]
        operations.refresh(path, resources)
        before = path.read_bytes()
        (self.root / "one").write_text("revision")
        with patch.object(operations, "qualify", wraps=operations.qualify) as qualify:
            result = operations.refresh(path, resources, explain=True)
            self.assertEqual(
                [r["decision"] for r in result["decisions"]], ["recheck", "reuse"]
            )
            self.assertEqual(path.read_bytes(), before)
            operations.refresh(path, resources, selective=True)
            self.assertEqual(qualify.call_count, 1)

    def test_geometry_index(self):
        a = {(i / 100, 0, 0) for i in range(200)}
        b = {(x + 0.001, y, z) for x, y, z in a}
        expected = max(min(math.dist(p, q) for q in b) for p in a)
        self.assertEqual(assembly._directed_error(a, b, 0.002), expected)

        def row(name, points):
            return dict(id=name, points=points, face_count=1, closed=True)

        for t, result in [(0.002, "PASS"), (0.0001, "FAIL")]:
            self.assertEqual(
                assembly.match_world_vertices(
                    [row("a", a)], [row("b", b)], length_tolerance=t
                )["result"],
                result,
            )

    def test_preflight_reports_every_pin(self):
        report = builder.prerequisites(self.root, self.root)
        self.assertFalse(report["cli"])
        pins = [
            line
            for line in (ROOT / "requirements-native.txt").read_text().splitlines()
            if "==" in line
        ]
        self.assertEqual(len(report["reader_issues"]), len(pins))
