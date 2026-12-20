"""Read-only assembly scheduling tests using source and model revision fixtures."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_ROOT = Path(os.environ.get("CAD_ASSEMBLY_PLAN_TEST_SCRIPTS", ROOT / "scripts"))
sys.path.insert(0, str(SCRIPT_ROOT))
from assembly_plan import plan


class AssemblyPlanning(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        model = self.root / "example.step"
        model.write_text("fixture model")
        self.write("parts.json", [dict(
            id="fixture", name="Fixture housing", file="sheet.md", existing_cad=model.name,
        )])
        model_check = dict(model_sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
                           result="PASS", evidence="fixture model completion check")
        self.write("work.json", dict(jobs=[
            dict(part_id="fixture", state="NOT_STARTED", checks=[model_check]),
        ]))
        self.write("component.json", dict(
            id="fixture", project=".", cad=".", index="parts.json", work_index="work.json",
            output="STEP",
        ))
        self.entry = dict(
            path=["housing"], component_request="component.json", domain="mechanical",
            geometry_state="nominal",
            placement=dict(
                unit="mm", origin=[0, 0, 0],
                axes=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], pose="assembly fixture",
            ),
            representation="partial",
            revisions=dict(body="B1", exterior="E1", datum="D1", interior="I1"),
            inventory=dict(
                body=self.feature("body", "spatial", operation="measure envelope"),
                handedness=self.feature(
                    "datum", "spatial", priority="contradiction", operation="check handedness",
                ),
                flange=self.feature(
                    "exterior", "spatial", priority="contradiction", operation="measure protrusion",
                ),
                face=self.feature("datum", "interface", operation="measure mounting face"),
                threaded_bore=self.feature("interior", "exact", operation="measure thread"),
                blind_bore_depth=self.feature("interior", "exact", operation="measure blind bore depth"),
            ),
        )
        self.data = dict(stage=dict(
            stage_ref=dict(project="fixture", route_id="layout", route_revision=1,
                           stage_id="housing", artifact_revision="A1", authorization_event_id="fixture"),
            purpose="spatial", status="ELIGIBLE",
        ), occurrences=[self.entry])

    def write(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data))
        return path

    def request(self):
        return self.write("assembly.json", self.data)

    def plan(self):
        return plan(self.request())

    def receipt(self, feature, *, index=0, **extra):
        entries = self.data["occurrences"]
        entry = entries[index]
        planned = self.plan()
        item = next(row for row in planned["occurrences"] if row["occurrence_path"] == entry["path"])
        node = item["checks"][feature]
        receipt = dict(result="PASS", evidence="fixture measurement document",
                       input_sha256=node["assessment"]["input_sha256"])
        if node["prerequisite_pins"]:
            receipt["prerequisite_pins"] = node["prerequisite_pins"]
        receipt.update(extra)
        purpose = self.data["stage"]["purpose"]
        entry.setdefault("checks", {}).setdefault(purpose, {})[feature] = receipt

    def test_decision_controls_order_and_omissions(self):
        result = self.plan()
        self.assertEqual(result["next_operation"]["feature"], "flange")
        self.assertEqual(set(result["occurrences"][0]["omitted_features"]),
                         {"face", "threaded_bore", "blind_bore_depth"})
        for feature in ("flange", "handedness", "body"):
            self.assertEqual(self.plan()["next_operation"]["feature"], feature)
            self.receipt(feature)
        result = self.plan()
        self.assertEqual(result["stop_reason"], "requested evidence suffices")
        self.assertEqual(set(result["occurrences"][0]["reusable_evidence"]), {"flange", "handedness", "body"})

    def test_layout_mounting_and_exact_on_the_same_geometry(self):
        for feature in ("flange", "handedness", "body"):
            self.receipt(feature)
        self.assertIsNone(self.plan()["next_operation"])
        self.assertEqual(self.plan()["occurrences"][0]["component"]["work_list_update"]["state"], "DONE")
        self.data["stage"]["purpose"] = "interface"
        self.entry["feature_ids"] = ["face"]
        self.assertEqual(self.plan()["next_operation"]["feature"], "face")
        self.receipt("face", measurement={"plane": "fixture datum plane"})
        self.assertIsNone(self.plan()["next_operation"])
        self.data["stage"]["purpose"] = "exact"
        del self.entry["feature_ids"]
        partial = self.plan()
        self.assertEqual(partial["occurrences"][0]["checks"]["blind_bore_depth"]["assessment"]["reason"],
                         "incomplete representation")
        self.entry["representation"] = "detailed"
        for feature in self.entry["inventory"]:
            if feature != "blind_bore_depth":
                self.receipt(feature, independent=True)
        self.assertEqual(self.plan()["next_operation"]["feature"], "blind_bore_depth")
        self.receipt("blind_bore_depth")
        self.assertEqual(self.plan()["occurrences"][0]["checks"]["blind_bore_depth"]["assessment"]["reason"],
                         "missing independent comparison with the source feature")

    def test_changed_flange_and_bore_have_separate_dependencies(self):
        for feature in ("flange", "handedness", "body"):
            self.receipt(feature)
        self.entry["revisions"]["interior"] = "I2"
        self.assertIsNone(self.plan()["next_operation"])
        self.entry["revisions"]["exterior"] = "E2"
        result = self.plan()
        self.assertEqual(result["next_operation"]["feature"], "flange")
        self.assertEqual(set(result["occurrences"][0]["reusable_evidence"]), {"body", "handedness"})

    def test_shared_datum_releases_dependent_branch_with_pinned_evidence(self):
        self.entry["inventory"] = {
            "datum": self.feature("datum", "spatial", priority="shared_datum", operation="measure datum"),
        }
        second = deepcopy(self.entry)
        second["path"] = ["other", "housing"]
        second["inventory"] = {"body": self.feature(
            "body", "spatial", operation="measure body",
            prerequisites=[dict(occurrence_path=["housing"], feature="datum")],
        )}
        self.data["occurrences"].append(second)
        self.assertEqual(self.plan()["next_operation"]["feature"], "datum")
        self.receipt("datum", result="FAIL")
        self.assertIsNone(self.plan()["next_operation"])
        self.receipt("datum")
        self.assertEqual(self.plan()["next_operation"]["feature"], "body")
        self.receipt("body", index=1)
        self.assertIsNone(self.plan()["next_operation"])
        self.receipt("datum", evidence="replacement inspection report")
        result = self.plan()
        self.assertEqual(result["next_operation"]["feature"], "body")
        component = result["occurrences"][1]["component"]
        self.assertEqual(component["purpose_review"]["purposes"]["spatial"]["state"], "OPEN")
        self.assertEqual(component["unresolved_checks"]["body"]["state"], "OPEN")
        self.entry["revisions"]["datum"] = "D2"
        self.assertEqual(self.plan()["next_operation"]["feature"], "datum")
        self.entry["inventory"]["datum"]["prerequisites"] = [
            dict(occurrence_path=["other", "housing"], feature="body")
        ]
        with self.assertRaisesRegex(ValueError, "prerequisite cycle"):
            self.plan()

    def test_interface_scope_includes_spatial_prerequisites_across_occurrences(self):
        self.data["stage"]["purpose"] = "interface"
        other = deepcopy(self.entry)
        other["path"] = ["support"]
        other["inventory"] = {"body": other["inventory"]["body"]}
        self.data["occurrences"].append(other)
        self.entry["feature_ids"] = ["face"]
        self.entry["inventory"]["face"]["prerequisites"] = [
            dict(occurrence_path=["support"], feature="body")
        ]
        other["inventory"]["body"]["prerequisites"] = [
            dict(occurrence_path=["housing"], feature="body")
        ]
        first = self.plan()["next_operation"]
        self.assertEqual((first["occurrence_path"], first["feature"]), (["housing"], "body"))
        self.receipt("body", measurement={"shape": "housing envelope"})
        second = self.plan()["next_operation"]
        self.assertEqual((second["occurrence_path"], second["feature"]), (["support"], "body"))
        self.receipt("body", index=1, measurement={"shape": "support envelope"})
        self.assertEqual(self.plan()["next_operation"]["feature"], "face")

    def test_stack_schedules_only_explicit_characteristic_coverage(self):
        self.entry["inventory"] = {"shaft": self.feature(
            "body", "spatial", assessment_kind="stack", characteristic="shaft stack",
            discipline_procedure="draw an unrelated wall",
        )}
        result = self.plan()
        self.assertIsNone(result["next_operation"])
        self.assertEqual(result["occurrences"][0]["checks"]["shaft"]["assessment"]["state"], "OPEN")
        self.entry["inventory"]["shaft"]["discipline_procedure"] = dict(
            operation="draw an unrelated wall", covers=["wall thickness"],
        )
        self.assertIsNone(self.plan()["next_operation"])
        self.entry["inventory"]["shaft"]["discipline_procedure"] = dict(
            operation="calculate shaft stack", covers=["shaft stack"],
        )
        self.assertEqual(self.plan()["next_operation"]["operation"], "calculate shaft stack")

    def test_exact_requires_job_features_when_reusing_existing_geometry(self):
        request = json.loads((self.root / "component.json").read_text())
        self.write("component.json", dict(request, job="feature-job.json"))
        self.write("feature-job.json", dict(part_id="fixture", features=[
            dict(id="blind_bore_depth", name="Blind bore depth", required=True),
        ]))
        del self.entry["inventory"]["blind_bore_depth"]
        self.entry["representation"] = "detailed"
        self.data["stage"]["purpose"] = "exact"
        for feature in self.entry["inventory"]:
            self.receipt(feature, independent=True)
        occurrence = self.plan()["occurrences"][0]
        self.assertEqual(occurrence["component"]["action"], "REUSE_EXISTING_MODEL")
        self.assertEqual(occurrence["component"]["purpose_review"]["purposes"]["exact"]["state"], "OPEN")
        row = occurrence["checks"]["blind_bore_depth"]["assessment"]
        self.assertEqual(row["reason"], "required job feature missing from occurrence inventory")
        self.assertIsNone(occurrence["next_operation"])

    def test_retry_recovery_and_stopping_conditions(self):
        result = self.plan()
        first = result["next_operation"]
        self.entry["attempts"] = [dict(first, state="FAILED")]
        self.assertEqual(self.plan()["next_operation"]["feature"], "handedness")
        self.entry["attempts"][0].update(state="UNCERTAIN", request_id="native-1")
        self.assertEqual(self.plan()["next_operation"]["request_id"], "native-1")
        self.entry["attempts"].clear()
        self.receipt("handedness", result="FAIL")
        self.data["stage"]["stop_on_contradiction"] = True
        self.assertEqual(self.plan()["stop_reason"], "verified contradiction settles the decision")
        self.data["stage"]["status"] = "BLOCKED"
        self.assertEqual(self.plan()["stop_reason"], "stage eligibility blocks scheduling")

    def test_shared_datum_rank_counts_open_dependents_before_stable_ids(self):
        datum = self.feature("datum", "spatial", priority="shared_datum", operation="measure datum")
        self.entry["inventory"] = {
            "datum-a": datum,
            "datum-b": deepcopy(datum),
            "body": self.feature("body", "spatial", operation="measure",
                                 prerequisites=[dict(occurrence_path=["housing"], feature="datum-b")]),
        }
        self.assertEqual(self.plan()["next_operation"]["feature"], "datum-b")

    def test_nominal_and_actual_placement_scope_reopens_existing_check(self):
        self.receipt("flange")
        self.assertNotEqual(self.plan()["next_operation"]["feature"], "flange")
        self.entry["geometry_state"] = "actual"
        self.assertEqual(self.plan()["next_operation"]["feature"], "flange")

    def test_stable_path_and_feature_order_with_multiple_occurrences(self):
        second = deepcopy(self.entry)
        second["path"] = ["door", "housing"]
        self.data["occurrences"].insert(0, second)
        request = self.request()
        before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in self.root.iterdir()}
        run = subprocess.run(
            [sys.executable, "-B", str(SCRIPT_ROOT / "assembly_plan.py"), str(request)],
            cwd=self.root, text=True, capture_output=True,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result["next_operation"]["occurrence_path"], ["door", "housing"])
        self.assertEqual(result["next_operation"]["feature"], "flange")
        self.assertEqual(before, {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in self.root.iterdir()})

    def feature(self, dependency, purpose, **fields):
        return dict(source="fixture source feature", dependencies=[dependency], purposes=[purpose], **fields)


if __name__ == "__main__":
    unittest.main()
