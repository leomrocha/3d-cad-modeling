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
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_ROOT = Path(os.environ.get("CAD_ASSEMBLY_PLAN_TEST_SCRIPTS", ROOT / "scripts"))
sys.path.insert(0, str(SCRIPT_ROOT))
from assembly_plan import plan
import model_inventory
import model_plan
import component_records
from model_plan import plan as component_plan
from batch_request import require_fresh_inventory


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

    def test_batch_inventory_one_scan_and_audit_matches_fresh_component_plans(self):
        second_model = self.root / "second.step"
        second_model.write_bytes(b"fixture second model")
        index = json.loads((self.root / "parts.json").read_text())
        index.append(dict(id="second", name="Second fixture", file="other.md", existing_cad=second_model.name))
        self.write("parts.json", index)
        request = json.loads((self.root / "component.json").read_text())
        self.write("second.json", dict(request, id="second"))
        second = deepcopy(self.entry)
        second.update(path=["frame", "second"], component_request="second.json")
        self.data["occurrences"].append(second)
        with patch.object(model_inventory, "inventory_models", wraps=model_inventory.inventory_models) as scan:
            batch = self.plan()
            repeated = self.plan()
            self.assertEqual(scan.call_count, 2)
            self.assertEqual(batch["inventory_work"], {"scans": 1, "audits": 1})
            self.assertEqual(repeated, batch)
            fresh = {row["component"]["component"]["part_id"]: component_plan(
                self.root / ("component.json" if row["component"]["component"]["part_id"] == "fixture" else "second.json")
            ) for row in batch["occurrences"]}
            self.assertEqual(scan.call_count, 4)
        for row in batch["occurrences"]:
            component = row["component"]
            expected = fresh[component["component"]["part_id"]]
            self.assertEqual(component["component"], expected["component"])
            self.assertEqual(component["action"], expected["action"])

    def test_repeated_reusable_occurrences_skip_operation_catalogue(self):
        second = deepcopy(self.entry)
        second["path"] = ["frame", "housing"]
        self.data["occurrences"].append(second)
        with patch.object(model_plan, "load", wraps=model_plan.load) as catalogue_load:
            result = self.plan()
        self.assertEqual(catalogue_load.call_count, 1)
        self.assertEqual(result["inventory_work"], {"scans": 1, "audits": 1})
        self.assertEqual(
            [row["component"]["action"] for row in result["occurrences"]],
            ["REUSE_EXISTING_MODEL", "REUSE_EXISTING_MODEL"],
        )
        self.assertTrue(all("inventory_pin" in row["component"] for row in result["occurrences"]))

    def test_batch_reuses_only_identical_validated_scalar_assessments(self):
        self.data["stage"]["purpose"] = "exact"
        self.entry["representation"] = "detailed"
        second = deepcopy(self.entry)
        second["path"] = ["frame", "housing"]
        self.data["occurrences"].append(second)
        record = dict(feature="blind_bore_depth", characteristic="depth", unit="mm",
                      observation=dict(value="8", unit="mm", source="fixture measurement"),
                      requirement=dict(state="SPECIFIED", source="fixture drawing",
                                       range={"upper": dict(value="10", inclusive=True)}))
        for occurrence in self.data["occurrences"]:
            occurrence["inventory"]["blind_bore_depth"].update(
                characteristic="depth", unit="mm", tolerance_record=record,
            )
        assessor = self.root / "assessor.py"
        assessor.write_text("# fixture assessor identity\\n")
        assessor_env = patch.dict(os.environ, FEATURE_TOLERANCES_ASSESSOR=str(assessor))
        assessor_env.start()
        self.addCleanup(assessor_env.stop)
        receipt = dict(record=record, comparison="WITHIN")
        with patch.object(component_records.subprocess, "run", return_value=subprocess.CompletedProcess(
                args=[], returncode=0, stdout=json.dumps(receipt), stderr="")) as run:
            pins = self.plan()
            for index, occurrence in enumerate(self.data["occurrences"]):
                path = occurrence["path"]
                planned = next(row for row in pins["occurrences"] if row["occurrence_path"] == path)
                pin = planned["checks"]["blind_bore_depth"]["assessment"]["input_sha256"]
                occurrence.setdefault("checks", {}).setdefault("exact", {})["blind_bore_depth"] = dict(
                    input_sha256=pin, evidence="same measurement receipt", assessor=receipt,
                    independent=True,
                )
            result = self.plan()
            self.assertEqual(run.call_count, 1)
            self.assertTrue(all(
                row["checks"]["blind_bore_depth"]["assessment"]["state"] == "PASS"
                for row in result["occurrences"]
            ))

            changed = self.data["occurrences"][1]["checks"]["exact"]["blind_bore_depth"]
            changed["evidence"] = "different measurement receipt"
            result = self.plan()
            self.assertEqual(run.call_count, 3)
            self.assertEqual(result["occurrences"][0]["checks"]["blind_bore_depth"]["assessment"]["state"], "PASS")
            self.assertEqual(result["occurrences"][1]["checks"]["blind_bore_depth"]["assessment"]["state"], "PASS")

    def test_move_rebinds_local_measurement_to_current_purpose_pose(self):
        self.data["stage"]["purpose"] = "interface"
        self.entry["feature_ids"] = ["face"]
        measurement = dict(datum="fixture seat", unit="mm", point=[0, 0, 0])
        self.receipt("face", measurement=measurement)
        first = self.plan()["occurrences"][0]["reusable_evidence"]["face"]
        self.entry["placement"].update(origin=[7, 0, 0], pose="new fixture seat")
        moved = self.plan()
        self.assertNotEqual(first["input_sha256"], moved["next_operation"]["input_sha256"])
        self.assertEqual(moved["occurrences"][0]["reusable_evidence"], {})
        self.receipt("face", measurement=measurement)
        rebound = self.plan()["occurrences"][0]["reusable_evidence"]["face"]
        self.assertEqual(rebound["input_sha256"], moved["next_operation"]["input_sha256"])
        self.assertEqual(rebound["measurement"], first["measurement"])

    def test_previous_plan_reuses_only_matching_unshadowed_observation(self):
        self.data["stage"]["purpose"] = "interface"
        self.entry["feature_ids"] = ["face"]
        self.receipt("face", measurement={"datum": "fixture seat", "unit": "mm"})
        previous = self.plan()
        prior_check = previous["occurrences"][0]["checks"]["face"]["assessment"]["check"]

        self.entry["checks"] = {}
        self.data["previous_plan"] = previous
        reused = self.plan()["occurrences"][0]
        self.assertEqual(reused["reusable_evidence"]["face"], prior_check)

        self.entry["checks"] = {"interface": {"face": dict(prior_check, input_sha256="stale-current-check")}}
        shadowed = self.plan()["occurrences"][0]
        self.assertEqual(shadowed["checks"]["face"]["assessment"]["state"], "OPEN")
        self.assertEqual(shadowed["checks"]["face"]["assessment"]["reason"], "missing or stale check")

        self.entry["checks"] = {}
        self.entry["placement"].update(origin=[7, 0, 0], pose="changed fixture seat")
        self.data["occurrences"].append(dict(self.entry, path=["independent", "housing"], checks={}))
        changed = self.plan()
        by_path = {tuple(row["occurrence_path"]): row for row in changed["occurrences"]}
        self.assertEqual(by_path[("housing",)]["reusable_evidence"], {})
        self.assertEqual(by_path[("independent", "housing")]["reusable_evidence"], {})

    def test_previous_plan_carries_obscured_attempt_to_alternate_view(self):
        self.data["stage"]["purpose"] = "interface"
        self.entry["feature_ids"] = ["face"]
        self.entry["inventory"].pop("face")
        points = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]
        registration = dict(
            landmarks={str(i): dict(source=list(p), reference=list(p)) for i, p in enumerate(points)},
            scale=[1, 1], position_tolerance=0.01, scale_tolerance=0.01,
        )
        def candidate(view, visibility):
            return dict(view=view, kind="view", source_revision="source-1", unit="mm",
                        effort=dict(value=1, unit="min"), reference_axes="world XYZ",
                        independent_reference="gauged landmarks", visibility_evidence="view coverage",
                        visibility=visibility, registration=registration)
        self.entry["inventory"]["face"] = self.feature(
            "datum", "interface", operation="measure mounting face",
        )
        self.entry["observations"] = {"face": dict(
            boundaries=["seat"], operation_revision="observation-1",
            candidates=[candidate("front", {"seat": "visible"}),
                        candidate("section", {"seat": "visible"})],
        )}
        other = deepcopy(self.entry)
        other["path"] = ["other"]
        self.data["occurrences"].append(other)
        first = self.plan()["next_operation"]
        self.assertEqual(first["observation"]["view"], "front")
        no_id_attempt = dict(first, feature="face", state="ASSESSED", observation_result="OBSCURED")
        no_id_attempt.pop("observation_sha256")
        self.entry["attempts"] = [no_id_attempt]
        self.data["previous_plan"] = self.plan()
        repeated = self.plan()
        housing = next(row for row in repeated["occurrences"] if row["occurrence_path"] == ["housing"])
        self.assertEqual(len(housing["checks"]["face"]["observation_attempts"]), 1)
        # The unchanged front observation stays excluded, while a changed
        # registration makes it a new observation identity and eligible again.
        self.entry["observations"]["face"]["candidates"][0]["registration"]["position_tolerance"] = 0.02
        changed_registration = self.plan()
        self.assertEqual(changed_registration["next_operation"]["observation"]["view"], "front")
        self.entry["observations"]["face"]["candidates"][0]["registration"]["position_tolerance"] = 0.01
        self.entry["attempts"] = [no_id_attempt]
        self.data["previous_plan"] = repeated
        unchanged = self.plan()
        self.assertEqual(unchanged["next_operation"]["observation"]["view"], "section")
        self.entry["observations"]["face"]["candidates"][1]["visibility"]["seat"] = "obscured"
        self.entry["attempts"] = [no_id_attempt, dict(unchanged["next_operation"], feature="face",
                                                       state="ASSESSED", observation_result="OBSCURED")]
        no_eligible = self.plan()
        rows = {tuple(row["occurrence_path"]): row for row in no_eligible["occurrences"]}
        stopped = rows[("housing",)]["checks"]["face"]
        self.assertIn("feature face", stopped["stop_reason"])
        self.assertIn("source revisions source-1", stopped["stop_reason"])
        self.assertIn("unresolved boundaries seat", stopped["stop_reason"])
        self.assertEqual(rows[("other",)]["next_operation"]["observation"]["view"], "front")
        incomplete = dict(no_id_attempt, observation=deepcopy(no_id_attempt["observation"]))
        incomplete["observation"].pop("observation_sha256")
        self.entry["attempts"] = [incomplete]
        incomplete_result = self.plan()
        housing_check = incomplete_result["occurrences"][0]["checks"]["face"]
        self.assertIn("missing its observation identity", housing_check["stop_reason"])
        self.entry["observations"]["face"]["candidates"][1]["visibility"]["seat"] = "visible"
        self.entry["attempts"] = []
        self.entry["attempts"] = [dict(first, feature="face", state="UNCERTAIN",
                                       request_id="native-55")]
        previous = self.plan()
        carried = previous["occurrences"][0]["checks"]["face"]["observation_attempts"]
        self.assertEqual(carried[-1], dict(state="UNCERTAIN", request_id="native-55"))
        self.data["previous_plan"] = previous
        self.entry["attempts"] = []
        recovery = self.plan()
        self.assertEqual(recovery["next_operation"]["operation"], "recover original operation")
        self.assertEqual(recovery["next_operation"]["request_id"], "native-55")
        self.entry["attempts"] = [dict(first, feature="face", state="ASSESSED",
                                       request_id="native-55", observation_result="OBSCURED")]
        resumed = self.plan()
        self.assertEqual(resumed["next_operation"]["observation"]["view"], "section")
        self.assertEqual(resumed["occurrences"][0]["checks"]["face"]["observation_attempts"][0]["observation"]["view"],
                         "front")
        other_result = next(row for row in resumed["occurrences"] if row["occurrence_path"] == ["other"])
        self.assertNotIn("observation_attempts", other_result["checks"]["face"])

    def test_shared_variant_keeps_other_components_unscoped_model_owners(self):
        (self.root / "sheet.md").write_text("[Supporting housing](example.step)")
        self.write("parts.json", [
            dict(id="fixture", name="Fixture", file="sheet.md"),
            dict(id="support", name="Support", file="support.md", existing_cad="example.step"),
        ])
        self.write("work.json", dict(jobs=[
            dict(part_id="fixture", configurations=[dict(name="base")], geometry_inputs=["support"]),
            dict(part_id="support", configurations=[dict(name="base")]),
        ]))
        request = json.loads((self.root / "component.json").read_text())
        self.write("component.json", dict(request, configuration="base"))
        raw = dict(index_path=self.root / "parts.json", work_index=self.root / "work.json",
                   cad_root=self.root, project_root=self.root, configuration="base", part_id="fixture")
        with patch.object(model_inventory, "inventory_models", wraps=model_inventory.inventory_models) as scan:
            batch = model_inventory.InventoryBatch()
            shared = model_inventory.audit(**raw, batch=batch)["components"][0]
            self.assertEqual(shared, model_inventory.audit(**raw, batch=batch)["components"][0])
            self.assertEqual(scan.call_count, 1)
        fresh = model_inventory.audit(**raw)["components"][0]
        self.assertEqual(shared, fresh)
        self.assertEqual(shared["action"], "NEW_MODEL_REQUIRED")
        self.assertEqual([Path(model["path"]).name for model in shared["dependency_models"]],
                         ["example.step"])

    def test_assembly_freshness_pins_request_and_lexical_sheet_target(self):
        sheet = self.root / "sheet.md"
        first = self.root / "sheet-1.md"
        second = self.root / "sheet-2.md"
        for path in (first, second):
            path.write_text("Fixture input sheet")
        sheet.symlink_to(first)
        pin = self.plan()["next_operation"]["inventory_pin"]
        self.assertEqual(pin["files"][str(sheet)]["path"], str(first))
        self.assertIn(str(self.root / "assembly.json"), pin["files"])
        require_fresh_inventory(pin)
        self.entry["placement"]["origin"][0] = 15
        self.request()
        with self.assertRaisesRegex(ValueError, "refresh the reviewed model inventory"):
            require_fresh_inventory(pin)
        pin = self.plan()["next_operation"]["inventory_pin"]
        sheet.unlink()
        sheet.symlink_to(second)
        with self.assertRaisesRegex(ValueError, "refresh the reviewed model inventory"):
            require_fresh_inventory(pin)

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
        pin = occurrence["component"]["inventory_pin"]
        job_path = self.root / "feature-job.json"
        self.assertIn(str(job_path), pin["files"])
        job_path.write_text(json.dumps(dict(part_id="fixture", features=[
            dict(id="blind_bore_depth", name="Blind bore depth revised", required=True),
        ])))
        with self.assertRaisesRegex(ValueError, "refresh the reviewed model inventory"):
            require_fresh_inventory(pin)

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
