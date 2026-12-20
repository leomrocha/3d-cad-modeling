"""Verify editor and batch stage handoffs with recording transports."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import batch_delivery as batch
import ocs_control as ocs


def wire_digest(value):
    encoded = json.dumps(
        value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


class JournalTransport:
    def __init__(self):
        self.events = []
        self.handoffs = {}
        self.bindings = {}
        self.receipts = {}
        self.withdrawn = False
        self.fail_result = False
        self.result_flags = dict(current=True, binding_verified=True)

    def send(self, command, **call):
        action = command[-1]
        request = json.loads(call["input"])
        self.events.append((action, request))
        exit_code = 0
        if action == "stage-check":
            key = (request["request_id"], request["effect_id"])
            parent = request.get("parent_handoff_id")
            if self.withdrawn:
                exit_code, reply = 2, {"status": "BLOCKED", "reason": "withdrawn"}
            elif key in self.handoffs:
                exit_code, reply = 2, {"status": "BLOCKED", "reason": "effect already handed off"}
            elif parent and parent not in self.handoffs.values():
                exit_code, reply = 2, {"status": "BLOCKED", "reason": "original parent handoff required"}
            else:
                handoff = self.handoffs[key] = "handoff-" + request["effect_id"]
                self.bindings[handoff] = {
                    field: request[field] for field in ("target", "payload_digest", "effect_id")
                }
                reply = dict(status="AUTHORIZED", handoff_id=handoff, effect_id=request["effect_id"])
        elif action == "stage-result":
            handoff = request["handoff_id"]
            if self.fail_result:
                raise subprocess.TimeoutExpired(command, call["timeout"])
            if self.withdrawn:
                exit_code, reply = 1, dict(status="QUARANTINED", handoff_id=handoff)
            elif any(request.get(field) != value
                     for field, value in self.bindings[handoff].items()):
                exit_code, reply = 2, {"status": "BLOCKED", "reason": "result binding differs"}
            elif (past := self.receipts.get(handoff)) is not None and past != request:
                exit_code, reply = 2, {"status": "BLOCKED", "reason": "result receipt conflict"}
            else:
                self.receipts[handoff] = request
                reply = dict(status="RECORDED", handoff_id=handoff, **self.result_flags)
        else:
            raise AssertionError(action)
        stdout = json.dumps(reply) if exit_code != 2 else ""
        stderr = json.dumps(reply) if exit_code == 2 else ""
        return subprocess.CompletedProcess(command, exit_code, stdout, stderr)


class StageFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        policy = self.root / ".engineering-skills" / "policy.json"
        policy.parent.mkdir()
        policy.write_text(json.dumps({
            "stage_control": {"governed_operations": {"fixture-cad": "cad"}}
        }))
        policy.chmod(0o600)
        launcher = self.root / "eng_sk.py"
        launcher.touch()
        self.enterContext(patch.dict(os.environ, ENG_SK_LAUNCHER=str(launcher)))
        self.enterContext(patch.object(ocs, "stage_project", return_value=self.root))
        self.journal = JournalTransport()
        self.launcher = self.enterContext(patch.object(
            ocs.subprocess, "run", side_effect=self.journal.send
        ))
        self.stage = dict(
            request_id="fixture-job", operation="fixture-cad", effect_id="root",
            stage_ref=dict(project="fixture", route_id="route", route_revision=1,
                           stage_id="fixing", artifact_revision="A",
                           authorization_event_id="authorization"),
        )
        self.editor = dict(
            op="set_properties", request_id="native-one", document_id=41,
            revision=3, value="Café",
        )
        self.descriptor = dict(session_id="test-editor", token="not-in-journal")
        self.response = {"ok": True, "status": "completed", "result": {"updates": 1}}
        self.native_ops = []

    def native(self, descriptor, request, timeout):
        self.native_ops.append(request["op"])
        self.journal.events.append((request["op"], request))
        if request["op"] == "state":
            return dict(ok=True, document_id=41, revision=3)
        return self.response

    def editor_write(self, **kw):
        return ocs.execute_checked(
            self.descriptor, self.editor, True, transport=self.native, **kw
        )

class EditorStageTests(StageFixture):
    def test_native_stage_guard_uses_policy_when_reference_missing(self):
        with self.assertRaisesRegex(ocs.StageError, "requires stage_ref"):
            self.editor_write()
        self.assertEqual(self.native_ops, ["state"])
        self.launcher.assert_not_called()

    def test_missing_launcher_never_sends_editor_write(self):
        with patch.dict(os.environ, ENG_SK_LAUNCHER="/missing/eng_sk.py"):
            with self.assertRaisesRegex(ocs.StageError, "ENG_SK_LAUNCHER"):
                self.editor_write(stage=self.stage)
        self.assertEqual(self.native_ops, ["state"])
        self.launcher.assert_not_called()

    def test_malformed_launcher_response_never_sends_editor_write(self):
        for response in ("not json", "[]", '{"status":"AUTHORIZED"}'):
            with self.subTest(response=response):
                self.launcher.side_effect = None
                self.launcher.return_value = subprocess.CompletedProcess([], 0, response, "")
                with self.assertRaises(ocs.StageError):
                    self.editor_write(stage=self.stage)
        self.assertEqual(self.native_ops, ["state"] * 3)

    def test_native_preflight_precedes_handoff_and_commits_one_result(self):
        self.editor["revision"] = 2
        with self.assertRaisesRegex(ocs.ControlError, "revision differs"):
            self.editor_write(stage=self.stage)
        self.launcher.assert_not_called()
        self.editor["revision"] = 3
        self.journal.events.clear()
        self.assertEqual(self.editor_write(stage=self.stage), self.response)
        self.assertEqual([x[0] for x in self.journal.events],
                         ["state", "stage-check", "set_properties", "stage-result"])
        self.assertEqual(self.journal.events[1][1], dict(
            self.stage, target={"document_id": "41", "revision": 3},
            payload_digest=wire_digest(dict(session_id="test-editor", payload=self.editor)),
        ))
        self.assertEqual(self.journal.receipts["handoff-root"], dict(
            request_id="fixture-job", handoff_id="handoff-root",
            result_digest=wire_digest(self.response), software_status="VERIFIED",
            **self.journal.bindings["handoff-root"],
        ))
        with self.assertRaisesRegex(ocs.StageError, "already handed off"):
            self.editor_write(stage=self.stage)
        self.assertEqual(self.native_ops.count("set_properties"), 1)

    def test_native_withdrawal_before_and_after_send(self):
        self.journal.withdrawn = True
        with self.assertRaisesRegex(ocs.StageError, "withdrawn"):
            self.editor_write(stage=self.stage)
        self.assertEqual(self.native_ops, ["state"])
        self.journal.withdrawn = False

        def withdraw_after_send(descriptor, request, timeout):
            result = self.native(descriptor, request, timeout)
            if request["op"] == "set_properties":
                self.journal.withdrawn = True
            return result

        with self.assertRaisesRegex(ocs.StageError, "QUARANTINED"):
            ocs.execute_checked(
                self.descriptor, self.editor, True, transport=withdraw_after_send,
                stage=self.stage,
            )
        self.assertEqual(self.native_ops.count("set_properties"), 1)
        self.assertFalse(self.journal.receipts)

    def test_native_interruption_reconciles_original_operation(self):
        def lose_reply(descriptor, request, timeout):
            result = self.native(descriptor, request, timeout)
            if request["op"] == "set_properties":
                raise TimeoutError
            return result

        with self.assertRaises(ocs.WriteUncertain) as lost:
            ocs.execute_checked(
                self.descriptor, self.editor, True, transport=lose_reply, stage=self.stage
            )
        self.assertEqual(lost.exception.handoff_id, "handoff-root")
        result = ocs.reconcile_editor(
            self.descriptor, 41, "native-one", "fixture-job", lost.exception.handoff_id,
            transport=self.native, payload=self.editor, effect_id="root",
        )
        self.assertEqual(result, self.response)
        self.assertEqual(self.native_ops, ["state", "set_properties", "operation"])
        self.assertEqual(self.journal.events[-2][1]["request_id"], "native-one")

    def test_native_reconciliation_rejects_another_editor_effect(self):
        self.journal.fail_result = True
        with self.assertRaises(ocs.StageError):
            self.editor_write(stage=self.stage)
        self.journal.fail_result = False
        for descriptor, payload, effect in (
            (dict(self.descriptor, session_id="unrelated"), self.editor, "root"),
            (self.descriptor, dict(self.editor, document_id=99), "root"),
            (self.descriptor, dict(self.editor, request_id="other"), "root"),
            (self.descriptor, dict(self.editor, revision=4), "root"),
            (self.descriptor, self.editor, "other"),
        ):
            with self.subTest(descriptor=descriptor["session_id"], payload=payload, effect=effect):
                with self.assertRaisesRegex(ocs.StageError, "result binding differs"):
                    ocs.reconcile_editor(
                        descriptor, payload["document_id"], payload["request_id"],
                        self.stage["request_id"], "handoff-root", transport=self.native,
                        payload=payload, effect_id=effect,
                    )
        self.assertEqual(self.native_ops.count("set_properties"), 1)
        self.assertFalse(self.journal.receipts)

    def test_malformed_stage_policy_never_sends_editor_write(self):
        policy = self.root / ".engineering-skills" / "policy.json"
        for control in ({}, {"governed_operations": {"fixture-cad": "CAD"}}):
            with self.subTest(control=control):
                policy.write_text(json.dumps({"stage_control": control}))
                with self.assertRaisesRegex(ocs.StageError, "Invalid stage policy"):
                    self.editor_write()
        self.assertEqual(self.native_ops, ["state"] * 2)
        self.launcher.assert_not_called()

    def test_editor_requires_current_bound_receipt(self):
        for flags in ({}, dict(current=False, binding_verified=True),
                      dict(current=True, binding_verified=False)):
            with self.subTest(flags=flags):
                self.journal.result_flags = flags
                self.stage["effect_id"] += "-next"
                with self.assertRaisesRegex(ocs.StageError, "did not record"):
                    self.editor_write(stage=self.stage)

    def test_standalone_editor_preserves_existing_transport(self):
        (self.root / ".engineering-skills" / "policy.json").unlink()
        self.assertEqual(self.editor_write(), self.response)
        self.assertEqual(self.native_ops, ["state", "set_properties"])
        self.launcher.assert_not_called()


class BatchStageTests(StageFixture):
    def setUp(self):
        super().setUp()
        self.catalogue = self.root / "catalogue.json"
        self.preview = self.root / "reviewed.json"
        self.output = self.root / "output"
        model = self.root / "source.xbf"
        model.write_bytes(b"fixture source")
        self.spec = dict(
            operation="occurrence name", model=model.name, revision=batch.file_digest(model),
            targets=[dict(id="member")],
        )
        self.preview.write_text(json.dumps(self.spec))
        self.preview_digest = batch.file_digest(self.preview)
        action, entity, output = batch.CONTRACTS[self.spec["operation"]]
        self.row = dict(resource="fixture", name="name", action=action, input=entity,
                        output=output, usable=True, readback_verified=True,
                        evidence_sha256="fixture-evidence", readback_file="sample")
        self.resource = dict(id="fixture", methods=[
            dict(name="name", sample_request=str(self.preview))
        ])
        self.catalogue.write_text(json.dumps(dict(
            version=2, resources=[self.resource], operations=[self.row],
        )))
        self.enterContext(patch.object(batch, "verify_job_sample", return_value="fixture-evidence"))
        self.writer = self.enterContext(patch.object(
            batch, "writer", return_value=self.write_geometry
        ))
        self.provider = self.enterContext(patch.object(
            batch, "provider_call", side_effect=self.call_provider
        ))
        self.interpreter = self.enterContext(patch.object(
            batch, "provider_python", return_value=Path(sys.executable)
        ))
        self.child_job = None
        self.lose_reply = False
        self.withdraw_before_child = False
        self.write_calls = 0

    def write_geometry(self, request, directory, *, reviewed_bytes):
        self.write_calls += 1
        self.journal.events.append(("write-geometry", {}))
        directory.mkdir()
        (directory / "request.json").write_bytes(reviewed_bytes)
        (directory / "result.xbf").write_bytes(b"fixture result")
        record = dict(
            request_sha256=self.preview_digest, source_sha256=self.spec["revision"],
            result_sha256=batch.file_digest(directory / "result.xbf"),
            operation=self.spec["operation"], elements=[dict(id="member")],
        )
        (directory / "readback.json").write_text(json.dumps(record))
        (directory / "manifest.json").write_text(json.dumps({
            name: batch.file_digest(directory / name)
            for name in ("request.json", "result.xbf", "readback.json")
        }))
        return record

    def call_provider(self, resource, runner, mode, job):
        self.assertEqual(mode, "execute-method")
        self.child_job = job
        if self.withdraw_before_child:
            self.journal.withdrawn = True
        with patch.object(batch, "provider_python", return_value=Path(sys.executable)):
            reply = batch.deliver_provider(json.loads(json.dumps(job)))
        if self.lose_reply:
            raise ValueError("provider response unavailable")
        return reply

    def deliver(self, **options):
        return batch.deliver(self.preview, self.catalogue, self.output, **options)

    def test_batch_missing_stage_stops_local_and_delegated_writes(self):
        for interpreter in (sys.executable, "/fixture/provider"):
            self.interpreter.return_value = Path(interpreter)
            with self.assertRaisesRegex(ocs.StageError, "prepared root stage"):
                self.deliver()
        self.writer.assert_not_called()
        self.provider.assert_not_called()

    def test_batch_missing_launcher_has_zero_provider_calls(self):
        self.interpreter.return_value = Path("/fixture/provider")
        with patch.dict(os.environ, ENG_SK_LAUNCHER="/missing/eng_sk.py"):
            with self.assertRaisesRegex(ocs.StageError, "ENG_SK_LAUNCHER"):
                self.deliver(stage=self.stage, child_effect_id="child")
        self.provider.assert_not_called()
        self.writer.assert_not_called()

    def test_local_batch_binds_source_provider_and_output(self):
        result = self.deliver(stage=self.stage)
        self.assertEqual(result["completed"], ["member"])
        self.assertEqual(self.write_calls, 1)
        self.assertTrue(self.output.is_dir())
        action, handoff = self.journal.events[0]
        self.assertEqual(action, "stage-check")
        self.assertEqual(handoff["target"], dict(
            source_digest=self.spec["revision"], output_target=str(self.output)
        ))
        self.assertEqual(handoff["payload_digest"], wire_digest(dict(
            preview_digest=self.preview_digest, request=str(self.preview),
            catalogue=str(self.catalogue), catalogue_digest=batch.file_digest(self.catalogue),
            selected=[self.row, self.resource], runner_digest=batch.file_digest(batch.__file__),
            delegated=False, child_effect_id=None,
        )))
        self.assertEqual(self.journal.receipts["handoff-root"]["result_digest"],
                         wire_digest(result["readback"]))

    def test_delegation_checks_parent_and_child_and_rejects_duplicate_child(self):
        self.interpreter.return_value = Path("/fixture/provider")
        # Leave the staging directory in place to exercise the exact same child twice.
        self.lose_reply = True
        with self.assertRaisesRegex(ocs.StageError, "provider response unavailable"):
            self.deliver(stage=self.stage, child_effect_id="child")
        self.assertEqual(self.child_job["stage"],
                         dict(self.stage, effect_id="child", parent_handoff_id="handoff-root"))
        with patch.object(batch, "provider_python", return_value=Path(sys.executable)):
            with self.assertRaisesRegex(ocs.StageError, "already handed off"):
                batch.deliver_provider(self.child_job)
        self.assertEqual(self.write_calls, 1)
        self.provider.assert_called_once()

    def test_withdrawal_between_parent_and_child_sends_zero_child_writes(self):
        self.interpreter.return_value = Path("/fixture/provider")
        self.withdraw_before_child = True
        with self.assertRaisesRegex(ocs.StageError, "withdrawn"):
            self.deliver(stage=self.stage, child_effect_id="child")
        self.assertEqual(self.write_calls, 0)
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.journal.handoffs), [("fixture-job", "root")])

    def test_interrupted_delegation_reconciles_original_child_and_parent(self):
        self.interpreter.return_value = Path("/fixture/provider")
        self.lose_reply = True
        with self.assertRaisesRegex(ocs.StageError, "Recovery directory"):
            self.deliver(stage=self.stage, child_effect_id="child")
        workspace = Path(self.child_job["directory"]).parent
        self.assertFalse(self.output.exists())
        self.assertTrue((workspace / "result" / "result.xbf").exists())
        self.assertEqual(list(self.journal.receipts), ["handoff-child"])
        record = batch.recover_delivery(self.preview, self.output, workspace)
        self.assertTrue((self.output / "result.xbf").exists())
        self.assertEqual(self.journal.receipts["handoff-root"]["result_digest"],
                         wire_digest(record))
        self.provider.assert_called_once()
        self.assertEqual(self.write_calls, 1)

    def test_batch_withdrawal_holds_staged_result_after_write(self):
        original = self.write_geometry

        def write_and_withdraw(*args, **kwargs):
            result = original(*args, **kwargs)
            self.journal.withdrawn = True
            return result

        self.writer.return_value = write_and_withdraw
        with self.assertRaisesRegex(ocs.StageError, "QUARANTINED"):
            self.deliver(stage=self.stage)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.write_calls, 1)
        self.assertFalse(self.journal.receipts)

    def interrupt_publication(self):
        with patch("batch_dxf_lines.publish_directory", side_effect=InterruptedError):
            with self.assertRaisesRegex(ocs.StageError, "Recovery directory"):
                self.deliver(stage=self.stage)
        self.assertIn("handoff-root", self.journal.receipts)
        self.assertFalse(self.output.exists())
        return next(self.root.glob(".cad-stage-*"))

    def test_recovery_rechecks_receipt_after_withdrawal(self):
        workspace = self.interrupt_publication()
        self.journal.withdrawn = True
        with self.assertRaisesRegex(ocs.StageError, "QUARANTINED"):
            batch.recover_delivery(self.preview, self.output, workspace)
        self.assertFalse(self.output.exists())
        self.assertTrue((workspace / "result").is_dir())
        self.assertEqual(self.write_calls, 1)

    def test_recovery_rejects_changed_output_binding(self):
        workspace = self.interrupt_publication()
        path = workspace / "parent.json"
        parent = json.loads(path.read_text())
        redirected = self.root / "redirected"
        parent["target"]["output_target"] = str(redirected)
        path.write_text(json.dumps(parent))
        with self.assertRaisesRegex(ocs.StageError, "result binding differs"):
            batch.recover_delivery(self.preview, redirected, workspace)
        self.assertFalse(redirected.exists())
        self.assertFalse(self.output.exists())

    def test_recovery_requires_exact_regular_artifact_set(self):
        workspace = self.interrupt_publication()
        directory = workspace / "result"
        extra = directory / "extra.txt"
        extra.touch()
        with self.assertRaisesRegex(ocs.StageError, "expected file set"):
            batch.recover_delivery(self.preview, self.output, workspace)
        extra.unlink()
        artifact = directory / "result.xbf"
        external = self.root / "external.xbf"
        artifact.rename(external)
        artifact.symlink_to(external)
        with self.assertRaisesRegex(ocs.StageError, "contain links"):
            batch.recover_delivery(self.preview, self.output, workspace)
        artifact.unlink()
        os.link(external, artifact)
        with self.assertRaisesRegex(ocs.StageError, "contain links"):
            batch.recover_delivery(self.preview, self.output, workspace)
        external.unlink()
        record = batch.recover_delivery(self.preview, self.output, workspace)
        self.assertEqual(record["operation"], self.spec["operation"])
        self.assertEqual(self.write_calls, 1)

    def test_delegated_footprint_recovery_requires_clearance_readback(self):
        import ezdxf
        import batch_creation

        model = self.root / "circle.dxf"
        ezdxf.new("R2010", units=4).saveas(model)
        self.interpreter.return_value = Path("/fixture/provider")
        for diameter in (8, 2):
            with self.subTest(diameter=diameter):
                self.spec = dict(
                    operation="circle", model=model.name, revision=batch.file_digest(model),
                    relationship="individual", value=dict(diameter=diameter),
                    pattern=dict(
                        kind="interior", layout="rows", origin=[2, 5], pitch_xy=[50, 50],
                        outer=dict(kind="polygon", vertices=[[0, 0], [10, 0], [10, 10], [0, 10]]),
                        containment="footprint", footprint=dict(kind="circle", centre=[0, 0], radius=1),
                        clearance=1, unit="mm", tolerance=0.001, reference="plate datum",
                        frame=dict(origin=[0, 0, 0], x=[1, 0, 0], y=[0, 1, 0]),
                    ),
                )
                self.stage["effect_id"] = f"root-{diameter}"
                self.preview.write_text(json.dumps(self.spec))
                action, entity, output = batch.CONTRACTS["circle"]
                self.row.update(action=action, input=entity, output=output)
                self.catalogue.write_text(json.dumps(dict(
                    version=2, resources=[self.resource], operations=[self.row],
                )))
                self.writer.return_value = batch_creation.execute
                # Construct a legacy writer result with the clearance fields absent.
                with patch("batch_creation.measure_disk_clearances", return_value=None):
                    with self.assertRaisesRegex(ocs.StageError, "supplemental footprint"):
                        self.deliver(stage=self.stage, child_effect_id=f"child-{diameter}")
                workspace = Path(self.child_job["directory"]).parent
                self.assertFalse(self.output.exists())
                if diameter == 8:
                    with self.assertRaisesRegex(ValueError, "clearance to outer border"):
                        batch.recover_delivery(self.preview, self.output, workspace)
                    self.assertFalse(self.output.exists())
                    self.assertNotIn("handoff-root-8", self.journal.receipts)
                else:
                    record = batch.recover_delivery(self.preview, self.output, workspace)
                    self.assertTrue((self.output / "result.dxf").is_file())
                    self.assertEqual(record["operation"], "circle")
        self.assertEqual(self.provider.call_count, 2)


if __name__ == "__main__":
    unittest.main()
