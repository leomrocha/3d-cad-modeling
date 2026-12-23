"""Check reviewed request pinning, target identity and command exit status."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE_SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
sys.path[:0] = [os.environ.get("CAD_REVISION_TEST_SCRIPTS", SOURCE_SCRIPTS), SOURCE_SCRIPTS]
import batch_delivery as delivery
from model_inventory import InventoryBatch


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.request = self.root / "request.json"
        self.catalogue = self.root / "catalogue.json"
        self.job = self.root / "job"
        operation = "occurrence name"
        self.spec = dict(
            operation=operation,
            targets=[{"id": "selected"}],
            value={"name": "reviewed"},
        )
        self.request.write_text(json.dumps(self.spec))
        action, entity, out = delivery.CONTRACTS[operation]
        method = dict(name="name", sample_request=str(self.request))
        resource = dict(id="native", methods=[method])
        row = dict(
            resource="native",
            name="name",
            action=action,
            input=entity,
            output=out,
            usable=True,
            readback_verified=True,
            evidence_sha256="digest",
            readback_file="sample",
        )
        self.catalogue.write_text(
            json.dumps(dict(version=2, resources=[resource], operations=[row]))
        )

    def test_added_removed_and_replaced_models_stop_before_handoff(self):
        linked = self.root / "existing.step"
        linked.write_bytes(b"reviewed geometry")
        added = self.root / "new.step"
        edits = [(lambda: added.write_bytes(b"new geometry"), added.unlink),
                 (linked.unlink, lambda: linked.write_bytes(b"reviewed geometry")),
                 (lambda: linked.write_bytes(b"substituted geometry"),
                  lambda: linked.write_bytes(b"reviewed geometry"))]
        for edit, restore in edits:
            self.spec["inventory_pin"] = InventoryBatch().freshness((self.root,), [self.catalogue])
            self.request.write_text(json.dumps(self.spec))
            edit()
            with (patch.object(delivery, "writer") as writer,
                  patch.object(delivery, "provider_call") as provider):
                with self.assertRaisesRegex(ValueError, "refresh the reviewed model inventory"):
                    delivery.deliver(self.request, self.catalogue, self.job)
                writer.assert_not_called()
                provider.assert_not_called()
            restore()

    def test_inventory_changes_during_qualification_stop_before_first_effect(self):
        self.spec["inventory_pin"] = InventoryBatch().freshness((self.root,), [self.catalogue])
        self.request.write_text(json.dumps(self.spec))
        def qualify(*args, **kwargs):
            (self.root / "new.step").write_bytes(b"fixture geometry after qualification")
            return "digest"
        with (patch.object(delivery, "verify_job_sample", side_effect=qualify),
              patch.object(delivery, "writer") as writer):
            with self.assertRaisesRegex(ValueError, "refresh the reviewed model inventory"):
                delivery.deliver(self.request, self.catalogue, self.job)
            writer.assert_not_called()

    def prepare_governed_batch(self):
        source = self.root / "source.step"
        source.write_bytes(b"fixture source")
        self.spec.update(model=source.name, revision=delivery.file_digest(source))
        self.spec["inventory_pin"] = InventoryBatch().freshness((self.root,), [self.catalogue])
        self.request.write_text(json.dumps(self.spec))
        return dict(request_id="job", effect_id="root")

    def fixture_writer(self, request, directory, *, reviewed_bytes):
        directory.mkdir()
        (directory / "request.json").write_bytes(reviewed_bytes)
        artifact = directory / "result.xbf"
        artifact.write_bytes(b"fixture result")
        receipt = dict(
            request_sha256=delivery.file_digest(request), operation=self.spec["operation"],
            source_sha256=self.spec["revision"], result_sha256=delivery.file_digest(artifact),
            elements=[{"id": "selected"}],
        )
        (directory / "readback.json").write_text(json.dumps(receipt))
        (directory / "manifest.json").write_text(json.dumps({
            name: delivery.file_digest(directory / name)
            for name in ("request.json", "readback.json", artifact.name)
        }))
        return receipt

    def test_inventory_change_during_stage_reservation_blocks_writer(self):
        stage = self.prepare_governed_batch()

        def reserve(*args):
            (self.root / "new.step").write_bytes(b"appeared during stage-check")
            return "handoff"

        with (patch.object(delivery, "verify_job_sample", return_value="digest"),
              patch.object(delivery, "stage_handoff", side_effect=reserve),
              patch.object(delivery, "writer") as writer):
            with self.assertRaisesRegex(delivery.StageError, "refresh the reviewed model inventory"):
                delivery.deliver(self.request, self.catalogue, self.job, stage=stage)
            writer.assert_not_called()
        self.assertFalse(self.job.exists())

    def test_receipt_time_inventory_changes_withhold_publication_and_recovery(self):
        stage = self.prepare_governed_batch()
        added = self.root / "new.step"

        def record(*args, **kwargs):
            added.write_bytes(b"appeared during stage-result")

        with (patch.object(delivery, "verify_job_sample", return_value="digest"),
              patch.object(delivery, "stage_handoff", return_value="handoff"),
              patch.object(delivery, "stage_record", side_effect=record),
              patch.object(delivery, "writer", return_value=self.fixture_writer)):
            with self.assertRaisesRegex(delivery.StageError, "refresh the reviewed model inventory"):
                delivery.deliver(self.request, self.catalogue, self.job, stage=stage)
        self.assertFalse(self.job.exists())
        workspace, = self.root.glob(".cad-stage-*")
        added.unlink()
        with patch.object(delivery, "stage_record", side_effect=record):
            with self.assertRaisesRegex(ValueError, "refresh the reviewed model inventory"):
                delivery.recover_delivery(self.request, self.job, workspace)
        self.assertFalse(self.job.exists())
        added.unlink()
        with patch.object(delivery, "stage_record"):
            delivery.recover_delivery(self.request, self.job, workspace)
        self.assertTrue((self.job / "result.xbf").is_file())

    def test_interrupted_publication_rejects_changed_request_then_recovers_once(self):
        import batch_dxf_lines

        stage = self.prepare_governed_batch()
        reviewed_bytes = self.request.read_bytes()
        publish = batch_dxf_lines.publish_directory
        publish_calls = 0

        def interrupt_once(source, target):
            nonlocal publish_calls
            publish_calls += 1
            if publish_calls == 1:
                raise InterruptedError("fixture interruption after stage receipt")
            return publish(source, target)

        with (patch.object(delivery, "verify_job_sample", return_value="digest"),
              patch.object(delivery, "stage_handoff", return_value="handoff"),
              patch.object(delivery, "stage_record") as stage_record,
              patch.object(delivery, "writer", return_value=self.fixture_writer) as writer,
              patch.object(delivery, "provider_call") as provider_call,
              patch.object(batch_dxf_lines, "publish_directory", side_effect=interrupt_once)):
            with self.assertRaisesRegex(delivery.StageError, "Recovery directory"):
                delivery.deliver(self.request, self.catalogue, self.job, stage=stage)
            workspace, = self.root.glob(".cad-stage-*")
            self.spec["value"]["name"] = "changed during recovery"
            self.request.write_text(json.dumps(self.spec))
            record_calls = stage_record.call_count
            with self.assertRaisesRegex(
                delivery.StageError,
                "Recovery source, preview or output differs from the original batch",
            ):
                delivery.recover_delivery(self.request, self.job, workspace)
            self.assertEqual(stage_record.call_count, record_calls)
            self.assertFalse(self.job.exists())
            self.assertEqual(publish_calls, 1)

            self.request.write_bytes(reviewed_bytes)
            record_calls = stage_record.call_count
            delivery.recover_delivery(self.request, self.job, workspace)

            writer.assert_called_once()
            provider_call.assert_not_called()
            self.assertEqual(stage_record.call_count, record_calls + 1)
            self.assertEqual(publish_calls, 2)
            self.assertTrue((self.job / "result.xbf").is_file())

    def test_explicit_empty_route_refuses_to_select_a_writer(self):
        self.spec["selected_route"] = {}
        self.request.write_text(json.dumps(self.spec))
        with patch.object(delivery, "writer") as writer:
            with self.assertRaisesRegex(ValueError, "An explicit route requires resource and method"):
                delivery.deliver(self.request, self.catalogue, self.job)
            writer.assert_not_called()

    def test_equivalent_cost_ranking_preserves_selection_and_registration_order(self):
        data = json.loads(self.catalogue.read_bytes())
        row = data["operations"][0]
        objective = dict(metric="elapsed", unit="s", observation="fixture name check",
                         basis="pin sample on this interpreter")
        evidence = self.root / "qualification.json"
        evidence.write_bytes(b"fixture receipt")
        revision = delivery.file_digest(evidence)
        def alternative(resource, name, setup, *, output=row["output"], record=objective):
            operation = dict(row, resource=resource, name=name, output=output,
                             readback_file=str(evidence), evidence_sha256=revision)
            method = dict(name=name, sample_request=str(self.request), reuse="script",
                          cost_observation=dict(record, qualification_sha256=revision,
                                                setup=setup, execution=1, correction=0, verification=1))
            return operation, dict(id=resource, methods=[method])
        options = [alternative("registered", "slow", 5), alternative("second", "fast", 1),
                   alternative("incompatible", "faster", 0, output="other result")]
        data["operations"], data["resources"] = map(list, zip(*options))
        self.spec["objective"] = objective

        def selected():
            self.catalogue.write_text(json.dumps(data))
            self.request.write_text(json.dumps(self.spec))
            with (patch.object(delivery, "verify_job_sample", return_value=revision),
                  patch.object(delivery, "writer", return_value=lambda *a, **k: {"elements": [{"id": "selected"}]})):
                outcome = delivery.deliver(self.request, self.catalogue, self.job)
            self.assertEqual(outcome["completed"], ["selected"])
            return outcome["attempts"][0]["resource"]
        self.assertEqual(selected(), "second")
        self.assertEqual(selected(), "second")
        self.spec["selected_route"] = {"resource": "registered", "method": "slow"}
        self.assertEqual(selected(), "registered")
        self.spec.pop("selected_route")
        data["resources"][1]["methods"][0]["cost_observation"]["unit"] = "ms"
        self.assertEqual(selected(), "registered")
        data["resources"][1]["methods"][0]["cost_observation"].update(unit="s", setup=5)
        self.assertEqual(selected(), "registered")

    @unittest.skipUnless(importlib.util.find_spec("cadquery"), "requires local CadQuery")
    def test_shared_xcaf_definition_survives_interrupted_publication(self):
        import cadquery as cq
        import batch_creation

        model = self.root / "source.step"
        cq.exporters.export(cq.Solid.makeBox(1, 2, 3), str(model))
        spec = dict(
            operation="occurrence", relationship="individual", model=model.name, revision=delivery.file_digest(model),
            part=dict(id="fixture-part", data="fixture-parts", search_cli="fixture-search.py"),
            pattern=dict(kind="explicit", unit="mm", reference="fixture datum", tolerance=0.001,
                         frame=dict(origin=[0, 0, 0], x=[1, 0, 0], y=[0, 1, 0]),
                         positions=[dict(id="A", xy=[0, 0]), dict(id="B", xy=[5, 0])]),
        )
        self.request.write_text(json.dumps(spec))
        data = json.loads(self.catalogue.read_text())
        action, entity, output = delivery.CONTRACTS["occurrence"]
        data["operations"][0].update(action=action, input=entity, output=output)
        self.catalogue.write_text(json.dumps(data))
        spec["inventory_pin"] = InventoryBatch().freshness((self.root,), [self.catalogue])
        self.request.write_text(json.dumps(spec))
        publish = batch_creation.publish_directory

        def lose_receipt(staged, output):
            publish(staged, output)
            raise InterruptedError("fixture acknowledgement lost after rename")

        with (patch.object(delivery, "verify_job_sample", return_value="digest"),
              patch.object(batch_creation, "selected_part", return_value=model),
              patch.object(batch_creation, "load_solid", wraps=batch_creation.load_solid) as definition,
              patch.object(batch_creation, "publish_directory", side_effect=lose_receipt) as saves):
            interrupted = delivery.deliver(self.request, self.catalogue, self.job)
            self.assertIn("acknowledgement lost", interrupted["blocker"])
            recovered = delivery.deliver(self.request, self.catalogue, self.job)
            repeated = delivery.deliver(self.request, self.catalogue, self.job)
            definition.assert_called_once()
            saves.assert_called_once()
        self.assertEqual(repeated, recovered)
        self.assertEqual(recovered["completed"], ["A", "B"])
        self.assertEqual(len({row["definition_key"] for row in recovered["occurrences"]}), 1)
        self.assertEqual([row["world_matrix"][0][3] for row in recovered["occurrences"]], [0, 5])
        first, second = cq.Assembly.load(str(self.job / "result.xbf")).children
        self.assertTrue(first.obj.wrapped.IsPartner(second.obj.wrapped))

    def test_pinned_payload_and_wrong_output_id(self):
        original = self.request.read_bytes()

        def change(*args, **kwargs):
            self.spec["value"]["name"] = "unreviewed"
            self.request.write_text(json.dumps(self.spec))
            return "digest"

        def execute(path, directory, *, reviewed_bytes):
            self.assertEqual(reviewed_bytes, original)
            self.assertNotEqual(path.read_bytes(), reviewed_bytes)
            return {"elements": [{"id": "unselected"}]}

        with (
            patch.object(delivery, "verify_job_sample", side_effect=change),
            patch.object(delivery, "writer", return_value=execute),
        ):
            result = delivery.deliver(
                self.request,
                self.catalogue,
                self.job,
                request_sha256=hashlib.sha256(original).hexdigest(),
            )
        self.assertIn("blocker", result)
        self.assertEqual(result["remaining"], ["selected"])

    def test_empty_or_duplicate_target_fails_command(self):
        for targets in ([], [{"id": "A"}, {"id": "A"}], [{"id": ""}]):
            self.spec["targets"] = targets
            self.request.write_text(json.dumps(self.spec))
            cmd = [
                sys.executable,
                delivery.__file__,
                str(self.request),
                str(self.job),
                "--catalogue",
                str(self.catalogue),
                "--request-sha256",
                delivery.file_digest(self.request),
            ]
            p = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("nonempty reviewed target IDs", p.stderr)
            self.assertFalse(self.job.exists())

    def test_worker_response_requires_job_and_target_evidence(self):
        data = json.loads(self.catalogue.read_bytes())
        pattern = dict(
            kind="explicit",
            unit="mm",
            reference="plate",
            tolerance=0.001,
            frame=dict(origin=[0, 0, 0], x=[1, 0, 0], y=[0, 1, 0]),
            positions=[dict(id="A", xy=[0, 0])],
        )
        self.spec = dict(
            operation="circle",
            relationship="individual",
            pattern=pattern,
            model="source.dxf",
            revision="original",
        )
        self.request.write_text(json.dumps(self.spec))
        action, entity, out = delivery.CONTRACTS["circle"]
        data["operations"][0].update(action=action, input=entity, output=out)
        self.catalogue.write_text(json.dumps(data))
        for completed, record in (
            (["A"], "garbage"),
            (["wrong"], {"elements": [{"id": "wrong"}]}),
            (["A"], {"elements": [{"id": "A"}]}),
        ):
            response = dict(completed=completed, remaining=[], readback=record)
            with (
                patch.object(
                    delivery, "provider_python", return_value=Path("/other/python")
                ),
                patch.object(delivery, "provider_call", return_value=response),
            ):
                result = delivery.deliver(self.request, self.catalogue, self.job)
            self.assertIn("blocker", result)
            self.assertEqual(result["completed"], [])
            self.assertEqual(result["remaining"], ["A"])
            self.assertFalse(self.job.exists())

    def test_no_provider_retains_pending_pattern_and_diagnostic(self):
        data = json.loads(self.catalogue.read_bytes())
        data["resources"][0]["methods"][0].update(name="circle")
        action, entity, out = delivery.CONTRACTS["circle"]
        data["operations"][0].update(
            name="circle",
            action=action,
            input=entity,
            output=out,
            usable=False,
            reason="configured writer missing",
        )
        self.catalogue.write_text(json.dumps(data))
        pattern = dict(
            kind="interior",
            unit="mm",
            reference="plate",
            tolerance=0.001,
            frame=dict(origin=[0, 0, 0], x=[1, 0, 0], y=[0, 1, 0]),
        )
        for unit, diagnostic in (("mm", "Shapely"), ("bad", "Unsupported length unit")):
            pattern["unit"] = unit
            self.request.write_text(
                json.dumps(dict(operation="circle", pattern=pattern))
            )
            cmd = [
                sys.executable,
                "-E",
                "-S",
                delivery.__file__,
                str(self.request),
                str(self.job),
                "--catalogue",
                str(self.catalogue),
                "--request-sha256",
                delivery.file_digest(self.request),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(
                result["attempts"][0]["outcome"], "configured writer missing"
            )
            self.assertEqual(result["unresolved_pattern"], pattern)
            self.assertIn(diagnostic, result["target_error"])
            self.assertIn("configured writer missing", result["blocker"])

    def test_package_catalogue_excludes_engineering_adapter(self):
        import build_skill_packages as pkg

        for skill in pkg.SKILLS:
            if skill != "cad-ocs-engineering":
                self.assertNotIn("scripts/batch_delivery.py", pkg.inputs(skill), skill)
