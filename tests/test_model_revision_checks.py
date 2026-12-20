"""Exercise correction reuse and inspect reopened geometry through the installed-style APIs."""
from copy import deepcopy
import hashlib
import importlib.util
import json
import math
import os
import re
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [os.environ.get("CAD_REVISION_TEST_SCRIPTS", str(ROOT/"scripts")), str(ROOT/"format_translation")]
from correction_sequence import run
from assembly_verification import revision_checks
from service_clearance import static_box_gap
from step_placements import eye
from mesh_repair_evidence import compare
from operation_catalogue import file_digest
from convert import convert


class IncrementalAssemblyChecks(unittest.TestCase):
    def test_scoped_reuse_agrees_with_fresh_checks_for_each_change(self):
        def occurrence(name, x, digest):
            matrix = eye()
            matrix[0][3] = x
            return dict(
                path=[name], world_matrix=matrix, bounds=[[x, 0, 0], [x + 1, 1, 1]],
                native_shape_sha256=digest * 64, interaction_sha256="b" * 64,
                visibility_sha256="c" * 64, local_features=dict(width="width-v1", rib="rib-v1"),
            )

        scene = dict(
            unit="mm", method_revision="fixture checks v1", interaction_margin=0,
            occurrences=[occurrence("A", 0, "a"), occurrence("B", 6, "a"), occurrence("C", 12, "d")],
            revisions=dict(datum="D1", camera="C1"),
            measurements=dict(
                width_A=dict(path=["A"], feature="width", observation="body width", dependencies=["datum"]),
                width_B=dict(path=["B"], feature="width", observation="body width", dependencies=["datum"]),
                rib_A=dict(path=["A"], feature="rib", observation="rib inspection"),
            ),
            cameras=dict(east=dict(bounds=[[9, -1, -1], [14, 2, 2]], observation="east view",
                                   dependencies=["camera"])),
            decisions=dict(layout=dict(requirement="R1", checks=[dict(kind="measurement", id="width_A")])),
        )

        def observe(kind, data):
            if kind == "interaction":
                a, b = [item["bounds"] for item in data["occurrences"]]
                return dict(static=static_box_gap(a, b)["result"], motion=data["motion_bounds"])
            if kind == "visibility":
                return [item["path"] for item in data["occurrences"]]
            return data

        def compare(before, name, expected, *, alternatives=None):
            current = revision_checks(scene, observe, previous=before)
            fresh = revision_checks(scene, observe)
            self.assertEqual(current["checks"], fresh["checks"], name)
            self.assertEqual([row["paths"] for row in current["pairs"] if row["current"]],
                             [row["paths"] for row in fresh["pairs"] if row["current"]], name)
            self.assertEqual(fresh["transient_checks"], {}, name)
            self.assertEqual(current["counts"]["observed"], expected, name)
            if alternatives is not None:
                self.assertEqual(sum(fresh["counts"]["observed"].values()), alternatives)
            return current

        initial = compare(None, "first", {"placement": 3, "measurement": 2, "visibility": 1, "decision": 1})
        self.assertEqual(initial["counts"]["reused"], {"measurement": 1})
        compare(initial, "unchanged", {}, alternatives=7)
        scene["occurrences"][0]["native_shape_sha256"] = "e" * 64
        scene["occurrences"][0]["local_features"]["rib"] = "rib-v2"
        interior = compare(initial, "internal rib", {"measurement": 1}, alternatives=7)
        scene["occurrences"][0]["world_matrix"][0][3] = 11.5
        scene["occurrences"][0]["bounds"] = [[11.5, 0, 0], [12.5, 1, 1]]
        moved = compare(interior, "new neighbour", {
            "placement": 1, "interaction": 1, "visibility": 1,
            "swept_interaction": 2, "swept_visibility": 1,
        }, alternatives=8)
        self.assertTrue(any(row["paths"] == [["A"], ["C"]] and row["current"] for row in moved["pairs"]))
        self.assertTrue(any(row["paths"] == [["A"], ["B"]] and row["swept"] and not row["current"]
                            for row in moved["pairs"]))
        scene["revisions"]["camera"] = "C2"
        camera = compare(moved, "camera", {"visibility": 1}, alternatives=8)
        scene["revisions"]["datum"] = "D2"
        datum = compare(camera, "shared datum", {"measurement": 1, "decision": 1}, alternatives=8)
        scene["decisions"]["layout"]["requirement"] = "R2"
        rule = compare(datum, "requirement", {"decision": 1}, alternatives=8)
        corrupt = deepcopy(rule)
        corrupt["checks"][json.dumps(["measurement", "rib_A"])]["result"] = "tampered"
        compare(corrupt, "receipt corruption", {"measurement": 1}, alternatives=8)
        del scene["revisions"]["datum"]
        missing = compare(rule, "missing shared datum", {}, alternatives=6)
        self.assertEqual(missing["checks"][json.dumps(["decision", "layout"])]["status"], "OPEN")
        self.assertEqual(missing["checks"][json.dumps(["measurement", "rib_A"])]["status"], "CHECKED")

    def test_swept_occluder_and_missing_measurement_occurrence(self):
        def occurrence(name, x):
            matrix = eye()
            matrix[0][3] = x
            return dict(
                path=[name], world_matrix=matrix, bounds=[[x, 0, 0], [x + 1, 1, 1]],
                native_shape_sha256="b" * 64,
            )

        scene = dict(
            unit="mm", method_revision="fixture checks v1", interaction_margin=0,
            occurrences=[occurrence("A", 0), occurrence("B", 5), occurrence("removed", 15)],
            revisions={}, cameras=dict(east=dict(bounds=[[4, -1, -1], [6, 2, 2]],
                                                 observation="east view")),
            measurements=dict(a=dict(path=["removed"], feature="width", observation="width"),
                              b=dict(path=["B"], feature="width", observation="width")),
            decisions=dict(layout=dict(requirement="R1", checks=[dict(kind="measurement", id="a")])),
        )

        def observe(kind, data):
            if kind == "visibility":
                return [item["path"] for item in data["occurrences"]]
            return data

        previous = revision_checks(scene, observe)
        scene["occurrences"] = [occurrence("A", 10), occurrence("B", 5)]
        incremental = revision_checks(scene, observe, previous=previous)
        fresh = revision_checks(scene, observe)
        self.assertEqual(incremental["checks"], fresh["checks"])
        self.assertEqual(incremental["checks"]['["visibility", "east"]']["result"], [["B"]])
        self.assertEqual(incremental["transient_checks"]['["swept_visibility", "east"]']["result"],
                         [["A"], ["B"]])
        self.assertIn('["swept_interaction", [["A"], ["B"]]]', incremental["transient_checks"])
        self.assertEqual(incremental["checks"]['["measurement", "a"]']["status"], "OPEN")
        self.assertEqual(incremental["checks"]['["measurement", "b"]']["status"], "CHECKED")
        self.assertEqual(incremental["checks"]['["decision", "layout"]']["status"], "OPEN")

    def test_additional_evidence_parents_block_and_recover_independently(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            graph = [
                dict(id="geometry", edit=dict(operation="bore diameter", model="source.step", revision="g")),
                dict(id="child", after="geometry", evidence_after=["inspection"],
                     edit=dict(operation="bore diameter")),
                dict(id="inspection", edit=dict(operation="bore diameter", model="inspect.step", revision="i")),
                dict(id="independent", edit=dict(operation="bore diameter", model="other.step", revision="u")),
            ]
            path = root / "steps.json"
            calls = []

            def execute(request, directory):
                spec = json.loads(request.read_bytes())
                del spec["model"]
                raw = json.dumps(spec, sort_keys=True).encode()
                artifact = directory / "result.step"
                if artifact.exists():
                    if artifact.read_bytes() != raw:
                        raise ValueError("corrupt predecessor")
                else:
                    directory.mkdir()
                    artifact.write_bytes(raw)
                    calls.append(directory)
                return {"result_sha256": hashlib.sha256(raw).hexdigest()}

            def evaluate(name="cache"):
                path.write_text(json.dumps({"steps": graph}))
                return run(path, root / name)
            with (patch("correction_sequence.execute", side_effect=execute),
                  patch("correction_sequence.writer_identity", return_value={"method": "test"})):
                initial = evaluate()
                self.assertEqual(len(calls), 4)
                self.assertEqual(len(evaluate()), 4)
                self.assertEqual(len(calls), 4)
                for parent in ("inspection", "geometry"):
                    artifact = Path(initial[parent]["output"])
                    raw = artifact.read_bytes()
                    artifact.write_bytes(b"corrupt")
                    blocked = evaluate()
                    self.assertEqual(blocked[parent]["status"], "FAILED")
                    self.assertEqual(blocked["child"]["dependency"], parent)
                    self.assertTrue(blocked["independent"]["reused"])
                    artifact.write_bytes(raw)
                    self.assertEqual(evaluate()["child"]["status"], "PASS")
                graph[2]["edit"]["revision"] = "inspection-new"
                changed = evaluate()
                self.assertEqual({key for key, row in changed.items() if not row["reused"]},
                                 {"inspection", "child"})
                fresh = evaluate("fresh")
                self.assertEqual(fresh["child"]["sha256"], changed["child"]["sha256"])
                graph[0]["evidence_after"] = ["child"]
                with self.assertRaisesRegex(ValueError, "dependency cycle"):
                    evaluate()


@unittest.skipUnless(importlib.util.find_spec("cadquery"), "requires local CadQuery")
class CorrectionTests(unittest.TestCase):
    def test_chain_and_independent_sources(self):
        import cadquery as cq
        from batch_modification import solid_difference

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shape = cq.Solid.makeBox(30, 16, 5)
            for x in (6, 18):
                shape = shape.cut(cq.Solid.makeCylinder(1,5,cq.Vector(x,6,0)))
            model = root/"source.step"
            cq.exporters.export(shape, str(model))

            def step(name,x,parent=None):
                edit = dict(unit="mm",operation="bore diameter",targets=[
                    dict(id=name,anchor="entry centre",diameter=2,depth=5,end="through",
                         entry=[x,6,5],direction=[0,0,-1])],value={"diameter":{"value":3,"unit":"mm"}})
                if parent:
                    return dict(id=name,after=parent,edit=edit)
                edit.update(model=model.name,revision=file_digest(model))
                return dict(id=name,edit=edit)

            steps = [step("first",6),step("second",18,"first"),step("independent",18)]
            plan = root/"plan.json"
            def execute(cache="cache"):
                plan.write_text(json.dumps(dict(steps=steps)))
                return run(plan,root/cache)
            initial = execute()
            self.assertTrue(all(r["status"]=="PASS" for r in initial.values()),initial)
            self.assertTrue(all(r["reused"] for r in execute().values()))
            steps[1]["edit"]["value"]["diameter"]["value"] = 3.5
            late = execute()
            self.assertEqual([r["reused"] for r in late.values()],[True,False,True])
            steps[0]["edit"]["value"]["diameter"]["value"] = 4
            early = execute()
            self.assertEqual([r["reused"] for r in early.values()],[False,False,True])
            fresh = execute("fresh")
            for key in fresh:
                a,b = [cq.importers.importStep(rows[key]["output"]).val() for rows in (early,fresh)]
                self.assertLess(solid_difference(a,b),1e-7)
            # A corrupt output cannot be reused or passed to dependent edits.
            Path(early["first"]["output"]).write_bytes(b"incomplete")
            corrupt = execute()
            self.assertEqual([r["status"] for r in corrupt.values()], ["FAILED","BLOCKED","PASS"])
            self.assertTrue(corrupt["independent"]["reused"])
            steps[0]["edit"]["targets"][0]["entry"] = [10,6,5]
            failure = execute()
            self.assertEqual([r["status"] for r in failure.values()],["FAILED","BLOCKED","PASS"])
            self.assertTrue(failure["independent"]["reused"])

    def test_reference_identity_on_reopened_plate(self):
        import cadquery as cq
        from batch_creation import measure_cut
        from batch_replacement import interface

        row = dict(id="selected", xyz=[4,5,5], value=dict(diameter=4,depth=5,end="through"))
        axis = cq.Vector(0,0,-1)
        def plate(holes):
            shape = cq.Solid.makeBox(20,10,5)
            for x,radius in holes:
                shape = shape.cut(cq.Solid.makeCylinder(radius,5,cq.Vector(x,5,0)))
            return shape

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"plate.step"
            right = plate([(14,1),(4,2)])
            wrong = plate([(4,1),(14,2)])
            self.assertAlmostEqual(right.Volume(),wrong.Volume())
            for shape,valid in ((right,True),(wrong,False)):
                cq.exporters.export(shape,str(path))
                saved = cq.importers.importStep(str(path)).val()
                if valid:
                    self.assertEqual(measure_cut(saved,row,axis)["diameter"],4)
                else:
                    with self.assertRaisesRegex(ValueError,"different geometry"):
                        measure_cut(saved,row,axis)
        box = cq.Solid.makeBox(10,10,2)
        corners = [[0,0,2],[10,0,2],[0,10,2]]
        face = interface(box,corners)[2]
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            interface(cq.Compound.makeCompound([face,face.copy()]),corners)
        split = cq.Compound.makeCompound([cq.Solid.makeBox(5,10,2),
                                         cq.Solid.makeBox(5,10,2,cq.Vector(5,0,0))])
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            interface(split,corners)
        with self.assertRaisesRegex(ValueError,"missing"):
            interface(box,[[0,0,3],[10,0,3],[0,10,3]])

    def test_step_mixed_occurrences(self):
        import cadquery as cq
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            box = cq.Solid.makeBox(2,3,4)
            model = cq.Assembly(name="assembly")
            model.add(box,name="block")
            group = cq.Assembly(name="group")
            group.add(box.Faces()[0],name="surface",loc=cq.Location((20,0,0)))
            model.add(group, loc=cq.Location((80,0,0)))
            path = root/"assembly.step"
            model.export(str(path))
            convert("step-inspect",path,root/"report.json")
            report = json.loads((root/"report.json").read_text())
            self.assertEqual(report["source_length_units"], ["millimetre"])
            rows = report["components"]
            origins = {r["occurrence"][-1]:r["component_to_world"][0][3] for r in rows}
            self.assertEqual(origins, {"block":0, "surface":100})
            by_name = {r["occurrence"][-1]:r["bodies"][0] for r in rows}
            self.assertEqual(by_name["block"]["classification"],"closed solid")
            self.assertAlmostEqual(by_name["block"]["volume_mm3"],24)
            self.assertEqual(by_name["surface"]["classification"],"surface geometry")
            self.assertTrue(by_name["surface"]["planes"])
            self.assertNotIn("volume_mm3",by_name["surface"])
            centimetres = root/"centimetres.step"
            content = path.read_text()
            self.assertIn("SI_UNIT(.MILLI.,.METRE.)", content)
            centimetres.write_text(content.replace("SI_UNIT(.MILLI.,.METRE.)", "SI_UNIT(.CENTI.,.METRE.)"))
            receipt = convert("step-inspect", centimetres, root/"centimetres.json")["checks"]
            self.assertEqual(receipt["units"], "mm")
            self.assertEqual(receipt["source_length_units"], ["centimetre"])
            surface, = [r for r in receipt["components"] if r["occurrence"][-1] == "surface"]
            self.assertAlmostEqual(surface["component_to_world"][0][3], 1000)

    def test_nested_step_length_unit_contexts(self):
        import cadquery as cq
        from convert import inspect_step

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested.step"
            group = cq.Assembly(name="Group")
            group.add(cq.Solid.makeBox(1, 2, 3), name="Part",
                      loc=cq.Location(cq.Vector(2, 0, 0), cq.Vector(1, 0, 0), 90))
            root = cq.Assembly(name="Root")
            root.add(group, loc=cq.Location(cq.Vector(0, 5, 0), cq.Vector(0, 0, 1), 90))
            root.add(cq.Solid.makeBox(2, 3, 4), name="Other")
            root.export(str(path))
            source = path.read_text()
            self.assertIn("AUTOMOTIVE_DESIGN", source)
            unit = "SI_UNIT(.MILLI.,.METRE.)"
            units = source.split(unit)
            self.assertEqual(len(units), 5)
            length_ref = r"(GLOBAL_UNIT_ASSIGNED_CONTEXT\s*\(\s*\()#\d+,"

            def centimetres(index):
                return unit.join(units[:index + 1]) + unit.replace("MILLI", "CENTI") + unit.join(units[index + 1:])

            for label, content, names, missing, volume in [
                ("millimetres", source, ["millimetre"], 0, 6),
                ("mixed root", centimetres(0), ["centimetre", "millimetre"], 0, 6),
                ("mixed child", centimetres(2), ["centimetre", "millimetre"], 0, 6000),
                ("partial", re.sub(length_ref, r"\1", source, count=1), ["millimetre"], 1, 6),
                ("absent", re.sub(length_ref, r"\1", source), [], 4, 6),
            ]:
                with self.subTest(label=label):
                    path.write_text(content)
                    report = inspect_step(path)
                    self.assertEqual(report["source_length_units"], names)
                    self.assertEqual(report["shape_representations_without_length_unit"], missing)
                    parts = {r["occurrence"][-1]: r for r in report["components"]}
                    self.assertAlmostEqual(parts["Part"]["bodies"][0]["volume_mm3"], volume)
                    self.assertAlmostEqual(parts["Other"]["bodies"][0]["volume_mm3"], 24)
                    if label == "millimetres":
                        matrix = parts["Part"]["component_to_world"]
                        expected = [[0, 0, 1, 0], [1, 0, 0, 7], [0, 1, 0, 0], [0, 0, 0, 1]]
                        for row, expected_row in zip(matrix, expected, strict=True):
                            for value, expected_value in zip(row, expected_row, strict=True):
                                self.assertAlmostEqual(value, expected_value)


@unittest.skipUnless(importlib.util.find_spec("numpy"), "requires NumPy for cylinder fit")
class MeshRepairTests(unittest.TestCase):
    def test_cylindrical_wall_and_added_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vertices = [(round(2*math.cos(i*math.pi/4),12),round(2*math.sin(i*math.pi/4),12),z)
                        for z in (0,3) for i in range(8)]
            walls, cap = [], []
            for i in range(8):
                j = (i+1)%8
                walls.extend([(i,j,j+8),(i,j+8,i+8)])
                if 0<i<7:
                    cap.append((8,i+8,j+8))
            def write(name,faces):
                path = root/name
                path.write_text("".join("v %s %s %s\n"%p for p in vertices)
                                +"".join("f %s %s %s\n"%tuple(i+1 for i in f) for f in faces))
                return path
            source = write("source.obj",walls)
            repaired = write("saved.obj",cap+list(reversed(walls)))
            result = compare(source,repaired,cylinder=dict(source_triangles=list(range(16)),axis=[0,0,1]))
            self.assertEqual(len(result["original_triangles"]),16)
            self.assertEqual(result["repair"]["saved_triangles"],list(range(6)))
            self.assertEqual(len(result["repair"]["original_boundary_edges_mm"]),8)
            self.assertAlmostEqual(result["fit"]["radius_mm"],2)
            self.assertLess(result["fit"]["maximum_sampled_radial_error_mm"],1e-10)
