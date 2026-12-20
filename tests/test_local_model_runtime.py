"""Verify that model clients use the supplied destination and existing resources."""

import hashlib
import json
import os
import subprocess
from tempfile import TemporaryDirectory
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(os.environ.get("CAD_MODEL_ADAPTER_TEST_SCRIPTS", Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(SCRIPTS))
from learned_cad_provider import run as run_cad
from local_model_runtime import (
    ModelDispatchError, dispatch_model, inference_endpoint, offline_model_libraries,
)


class OfflineModels(unittest.TestCase):
    def test_supplied_server(self):
        for url in (
            "https://models.example.invalid/api",
            "http://192.0.2.4:9000/infer",
            "http://[::1]:8080/infer",
        ):
            self.assertEqual(inference_endpoint(url).geturl(), url)
    def test_explicit_cad_deployment_and_unknown_identity(self):
        from argparse import Namespace

        with TemporaryDirectory() as work:
            folder = Path(work)
            prompt = folder / "prompt"
            prompt.write_text("fixture plate")
            args = Namespace(endpoint="https://models.example.invalid/chat",
                             model="fixture/request", deployment="fixture",
                             prompt=prompt, image=[], output=folder / "result")

            def send(command, *, input, stdout):
                self.assertEqual(stdout, subprocess.PIPE)
                self.assertEqual(command[-1], "dispatch")
                request = json.loads(input)
                self.assertEqual(request["expected_endpoint"], args.endpoint)
                self.assertEqual(request["expected_model"], args.model)
                self.assertEqual(request["deployment"], args.deployment)
                result = [dict(op="add", shape="rectangle", center=[0, 0, 0],
                               width=4, height=2, depth=1)]
                row = dict(status="RESULT", request_id=request["request_id"],
                           requested_model=args.model, actual_model="UNKNOWN",
                           deployment=args.deployment, result=result)
                return subprocess.CompletedProcess(command, 0, json.dumps(row).encode())

            with patch.dict(os.environ, ENG_SK_LAUNCHER=__file__), patch(
                    "subprocess.run", side_effect=send) as dispatch:
                run_cad(args)
                dispatch.assert_called_once()
            self.assertEqual(json.loads((args.output / "sequence.json").read_text())["model"], "UNKNOWN")

    def test_vision_prompt_needs_deployment(self):
        from PIL import Image
        from vision_provider import run

        with TemporaryDirectory() as work, patch("vision_provider.build_opener") as opener:
            source = Path(work) / "image.png"
            Image.new("RGB", (5, 5)).save(source)
            config = dict(url="https://example.invalid", format="qwen", model="fixture",
                          payload={"image":"$image_base64"}, prompt="identify regions")
            with self.assertRaisesRegex(ValueError, "deployment"):
                run(source, config, Path(work) / "result")
            opener.assert_not_called()

    def test_invalid_destinations(self):
        for url in ("file:///tmp/model", "http://user@server", "http://host/#fragment"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                inference_endpoint(url)

    def test_offline_settings_override_environment(self):
        with patch.dict(os.environ, HF_HUB_OFFLINE="0"):
            offline_model_libraries()
            self.assertEqual(os.environ["HF_HUB_OFFLINE"], "1")
            self.assertEqual(os.environ["TRANSFORMERS_OFFLINE"], "1")
            self.assertEqual(
                os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"], "True"
            )

    def test_missing_local_yolo_checkpoint_fails_before_import(self):
        from tempfile import TemporaryDirectory
        from vision_provider import local_yolo_response

        with (
            TemporaryDirectory() as job,
            patch.dict(sys.modules, {"ultralytics": None}),
        ):
            with self.assertRaises(FileNotFoundError):
                local_yolo_response(None, Path(job) / "unavailable.pt")

    def test_vision_posts_to_user_supplied_server_without_local_yolo(self):
        import importlib.util
        from tempfile import TemporaryDirectory

        if not all(importlib.util.find_spec(name) for name in ("PIL", "numpy")):
            self.skipTest("Pillow and NumPy required")
        import numpy  # Keep native modules loaded when the sys.modules patch exits.
        from PIL import Image
        from vision_provider import run

        with TemporaryDirectory() as job:
            source = Path(job) / "image.png"
            Image.new("RGB", (5, 5)).save(source)
            config = dict(
                url="https://vision.example.invalid:8443/predict",
                model="deployed",
                format="yolo",
                coordinate_units="pixels",
                payload={"image": "$image_base64"},
            )
            with (
                patch.dict(sys.modules, {"ultralytics": None}),
                patch("vision_provider.build_opener") as opener,
            ):
                opened = opener.return_value.open
                opened.return_value.__enter__.return_value.read.return_value = b"[]"
                run(source, config, Path(job) / "result")
                self.assertEqual(opened.call_args.args[0].full_url, config["url"])


class GovernedDispatch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        directory = self.root / ".engineering-skills"
        directory.mkdir()
        (directory / "policy.json").write_text(json.dumps(dict(stage_control=dict(
            operator_uid=os.getuid(), project="fixture", journal=str(self.root / "journal"),
            governed_operations={"vision": "model"},
        ))))
        (directory / "policy.json").chmod(0o600)
        launcher = self.root / "eng_sk.py"
        launcher.touch()
        self.enterContext(patch.dict(os.environ, ENG_SK_LAUNCHER=str(launcher), ENG_SK_SESSION="fixture-session",
                                     ENGINEERING_SKILLS_BINDING=""))
        self.enterContext(patch("local_model_runtime.SYSTEM_POLICY", self.root / "system-policy.json"))
        self.context = dict(
            request_id="fixture-vision-1",
            stage_ref=dict(project="fixture", route_id="review", route_revision=1,
                           stage_id="vision", artifact_revision="A", authorization_event_id="authorization-1"),
            evidence_digest="1" * 64, cad_request_id="source-crop",
            exception=dict(kind="image-region", trigger="fixture boundary ambiguous",
                           deterministic_failure="fixture detector result open", scope="upper-left crop"),
        )
        self.payload = dict(model="fixture", image="fixture crop", label="café")
        self.received = []
        self.status = "RESULT"
        self.attempts = {}
        self.sent = []
        self.rewrite = None

    def dispatch(self, **options):
        return dispatch_model(
            "vision", "test-deployment", "https://fixture.invalid/model", "fixture", self.payload,
            "image", "fixture purpose", "fixture evidence", source_paths=(self.root / "crop.png",),
            **options,
        )

    def send(self, command, **options):
        self.assertEqual(command[-3:], ["--session", "fixture-session", "dispatch"])
        self.assertEqual(options["cwd"], self.root)
        request = json.loads(options["input"])
        self.received.append(request)
        digest = hashlib.sha256(json.dumps(
            request["input"], sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
        ).encode()).hexdigest()
        identity = request["request_id"]
        if self.status == "BLOCKED":
            return subprocess.CompletedProcess(command, 2, b"")
        if identity not in self.attempts:
            row = {key: request[key] for key in self.context}
            row.update(status=self.status, deployment="test-deployment", requested_model="fixture",
                       actual_model="UNKNOWN", task="vision", input_digest=digest,
                       attempt_id="attempt-" + identity, send_handoffs=1, retry_limit=0)
            if self.status == "UNKNOWN":
                row.update(uncertain_sends=1, calls=None, charge=None)
            else:
                row.update(confirmed_calls=1, calls=1, result=[])
            self.attempts[identity] = row
            self.sent.append(identity)
        row = dict(self.attempts[identity])
        if self.rewrite:
            row.update(self.rewrite)
        return subprocess.CompletedProcess(command, int(row["status"] == "UNKNOWN"),
                                           json.dumps(row).encode())

    def test_prepared_identity_and_same_crop_in_two_stage_revisions(self):
        first = self.context.copy()
        second = dict(first, request_id="fixture-vision-2", evidence_digest="2" * 64, stage_ref=dict(
            first["stage_ref"], route_revision=2, artifact_revision="B",
            authorization_event_id="authorization-2",
        ))
        with patch("local_model_runtime.subprocess.run", side_effect=self.send):
            a = self.dispatch(context=first)
            self.assertEqual(self.dispatch(context=first), a)
            b = self.dispatch(context=second)
        self.assertNotEqual(a["attempt_id"], b["attempt_id"])
        self.assertEqual(a["input_digest"], b["input_digest"])
        self.assertEqual(a["cad_request_id"], b["cad_request_id"])
        self.assertEqual(self.sent, [first["request_id"], second["request_id"]])
        self.assertEqual(self.received[0], self.received[1])
        for expected, received in [(first, self.received[0]), (second, self.received[2])]:
            self.assertEqual({key: received[key] for key in expected}, expected)

    def test_missing_and_invalid_stage_fields_stop_before_launcher(self):
        with patch("local_model_runtime.subprocess.run") as send:
            with self.assertRaisesRegex(ValueError, "prepared request"):
                self.dispatch()
            for key in self.context:
                with self.subTest(key=key):
                    incomplete = {name: value for name, value in self.context.items() if name != key}
                    with self.assertRaisesRegex(ValueError, "prepared request"):
                        self.dispatch(context=incomplete)
            invalid = dict(self.context, exception=dict(self.context["exception"], kind="passage-extraction"))
            with self.assertRaisesRegex(ValueError, "image-region"):
                self.dispatch(context=invalid)
            send.assert_not_called()

    def test_held_withdrawal_and_uncertain_send_preserve_original_identity(self):
        self.status = "BLOCKED"
        with patch("local_model_runtime.subprocess.run", side_effect=self.send) as process:
            with self.assertRaises(ModelDispatchError) as blocked:
                self.dispatch(context=self.context)
            self.assertEqual(blocked.exception.attempt["status"], "BLOCKED")
            self.assertEqual(self.sent, [])
            self.status = "UNKNOWN"
            with self.assertRaises(ModelDispatchError) as interrupted:
                self.dispatch(context=self.context)
            self.assertEqual(interrupted.exception.attempt["request_id"], self.context["request_id"])
            self.assertEqual(interrupted.exception.attempt["uncertain_sends"], 1)
            self.assertIsNone(interrupted.exception.attempt["charge"])
            self.assertNotIn("result", interrupted.exception.attempt)
            self.assertEqual(process.call_count, 2)
            with self.assertRaises(ModelDispatchError) as repeated:
                self.dispatch(context=self.context)
            self.assertEqual(repeated.exception.attempt, interrupted.exception.attempt)
            self.assertEqual(self.sent, [self.context["request_id"]])

    def test_reply_for_another_cad_request_cannot_publish(self):
        self.rewrite = {"cad_request_id": "unrelated"}
        with patch("local_model_runtime.subprocess.run", side_effect=self.send) as process:
            with self.assertRaisesRegex(ModelDispatchError, "Mismatched") as failure:
                self.dispatch(context=self.context)
            self.assertNotIn("result", failure.exception.attempt)
            process.assert_called_once()
