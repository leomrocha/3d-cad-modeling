"""Check actual intake contracts for model boxes, path masks and restored model logits."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(os.environ.get("CAD_MODEL_ADAPTER_TEST_SCRIPTS", Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(SCRIPTS))
import vision_provider as provider

HAS_VISION = all(importlib.util.find_spec(m) for m in ("PIL", "numpy"))


@unittest.skipUnless(HAS_VISION, "image runtime required")
class VisionProviderTest(unittest.TestCase):
    def test_qwen_nested_reply_and_coordinates(self):
        cfg = dict(
            model="qwen-test",
            format="qwen",
            coordinate_units="normalized1000",
            response_path=["choices", 0, "message", "content"],
        )
        response = {
            "choices": [
                {
                    "message": {
                        "content": '```json\n[{"label":"nut","bbox_2d":[200,100,800,900]}]\n```'
                    }
                }
            ]
        }
        got = provider.decode(response, cfg, "hash", (100, 40))
        self.assertEqual(
            got["instances"][0]["points"], [[20, 4], [80, 4], [80, 36], [20, 36]]
        )
        cfg.update(provider_size_px=[20, 20])
        with self.assertRaisesRegex(ValueError, "inverse resize"):
            provider.decode(response, cfg, "hash", (100, 40))

    def test_yolo_segments_and_empty(self):
        cfg = dict(model="detect", format="yolo", coordinate_units="normalized")
        row = dict(
            name="pin",
            box=dict(x1=0.1, y1=0.2, x2=0.6, y2=0.9),
            segments=dict(x=[0.1, 0.6, 0.6], y=[0.2, 0.9, 0.2]),
        )
        objs = provider.decode([row], cfg, "hash", (80, 20))["instances"]
        self.assertEqual(objs[1]["points"], [[8, 4], [48, 18], [48, 4]])
        self.assertEqual(provider.decode([], cfg, "hash", (80, 20))["instances"], [])
        row["segments"]["x"].append(0.8)
        with self.assertRaises(ValueError):
            provider.decode([row], cfg, "hash", (80, 20))

    def test_source_bound_detector_to_sam_box(self):
        from vision_provider_sam2 import grounded_prompt

        obs = {
            "source_sha256": "abc",
            "size_px": [10, 8],
            "instances": [
                {
                    "id": "part-1",
                    "kind": "box",
                    "points_px": [[0, 0], [10, 0], [10, 8], [0, 8]],
                }
            ],
        }
        prompt = {"id": "plate", "box_observation_id": "part-1"}
        self.assertEqual(
            grounded_prompt(prompt, obs, "abc", 10, 8)["box"], [0, 0, 9, 7]
        )
        with self.assertRaisesRegex(ValueError, "another source"):
            grounded_prompt(prompt, obs, "obsolete", 10, 8)

    def test_lisa_multi_instance_logits(self):
        cfg = dict(model="reasoner", format="lisa", response_path=["pred_masks"])
        planes = [[[1, 0], [-1, 1]], [[0, -1], [2, 0]]]
        obs = provider.decode(dict(pred_masks=planes), cfg, "hash", (2, 2))["instances"]
        self.assertEqual(obs[0]["mask"], [[1, 0], [0, 1]])
        self.assertEqual(obs[1]["mask"], [[0, 0], [1, 0]])
        with self.assertRaisesRegex(ValueError, "finite"):
            provider.decode(dict(pred_masks=[[[float("nan")]]]), cfg, "hash", (1, 1))

    @unittest.skipUnless(
        importlib.util.find_spec("torch"), "optional LISA tensor runtime"
    )
    def test_lisa_model_evaluate_handoff(self):
        import torch

        class PreparedModel:
            def evaluate(self, clip, image, tokens, resize, original, **kwargs):
                if (resize, original) != ([(4, 4)], [(2, 2)]):
                    raise AssertionError("Image sizes lost")
                return tokens, [
                    torch.tensor(
                        [[[1.0, -1.0], [-2.0, 0.0]], [[-1.0, 0.0], [1.0, 2.0]]]
                    )
                ]

        output = provider.evaluate_lisa(
            PreparedModel(),
            None,
            None,
            torch.tensor([[1, 2, 3]]),
            (4, 4),
            (2, 2),
            object(),
        )
        got = provider.decode(
            output,
            dict(model="lisa-contract", format="lisa", response_path=["pred_masks"]),
            "hash",
            (2, 2),
        )
        self.assertEqual(output["token_ids"], [1, 2, 3])
        self.assertEqual(
            [obj["mask"] for obj in got["instances"]],
            [[[1, 0], [0, 0]], [[0, 0], [1, 1]]],
        )

    @unittest.skipUnless(importlib.util.find_spec("cairosvg"), "optional CairoSVG")
    def test_moondream_box_relative_path_and_hole(self):
        import numpy as np

        cfg = dict(model="segment", format="moondream", instance_id="washer")
        path = "M0 0H1V1H0Z M.25 .25V.75H.75V.25Z"
        record = provider.decode(
            dict(path=path, bbox=dict(x_min=0.25, y_min=0.25, x_max=0.75, y_max=0.75)),
            cfg,
            "hash",
            (80, 40),
        )
        mask = np.asarray(record["instances"][0]["mask"])
        self.assertEqual(mask.sum(), 600)
        self.assertEqual((mask[0, 0], mask[12, 25], mask[20, 40]), (0, 1, 0))

    def test_offline_cli_source_binding_and_overlay(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            image = job / "source.png"
            Image.new("RGB", (10, 8)).save(image)
            reply = job / "data.json"
            reply.write_text('{"objects":[]}')
            cfg = dict(
                model="source-test",
                format="instances",
                response_path=["objects"],
                source_sha256="stale",
            )
            with self.assertRaisesRegex(ValueError, "matching"):
                provider.run(image, cfg, job / "result", reply)
            cfg["source_sha256"] = hashlib.sha256(image.read_bytes()).hexdigest()
            provider.run(image, cfg, job / "result", reply)
            result = json.loads((job / "result/observations.json").read_text())
            self.assertEqual(result["instances"], [])
            provider.run(image, cfg, job / "repeat", job / "result/response.json")
            with self.assertRaisesRegex(ValueError, "contract"):
                provider.run(image, dict(cfg, coordinate_units="pixels"), job / "changed",
                             job / "result/response.json")
            self.assertTrue((job / "result/overlay.png").is_file())
            with self.assertRaises(FileExistsError):
                provider.run(image, cfg, job / "result", reply)


@unittest.skipUnless(HAS_VISION, "image runtime required")
class GovernedVision(unittest.TestCase):
    def setUp(self):
        from PIL import Image

        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        directory = self.root / ".engineering-skills"
        directory.mkdir()
        self.binding = directory / "binding.json"
        (directory / "policy.json").write_text(json.dumps(dict(stage_control=dict(
            operator_uid=os.getuid(), project="fixture", journal=str(self.root / "journal"),
            governed_operations={"vision": "model"},
        ))))
        (directory / "policy.json").chmod(0o600)
        launcher = self.root / "eng_sk.py"
        launcher.touch()
        self.enterContext(patch.dict(os.environ, ENG_SK_LAUNCHER=str(launcher), ENGINEERING_SKILLS_BINDING=""))
        self.enterContext(patch("local_model_runtime.SYSTEM_POLICY", self.root / "site-policy.json"))
        self.source = self.root / "capture" / "crop.png"
        self.source.parent.mkdir()
        Image.new("RGB", (4, 3)).save(self.source)
        self.config = dict(
            url="https://fixture.invalid/model", model="fixture",
            format="yolo", coordinate_units="pixels", payload={"image": "$image_data_url"},
        )
        self.context = dict(
            request_id="fixture-vision",
            stage_ref=dict(project="fixture", route_id="review", route_revision=1,
                           stage_id="vision", artifact_revision="A", authorization_event_id="authorization"),
            evidence_digest="a" * 64, cad_request_id="crop-11",
            exception=dict(kind="image-region", trigger="fixture edge obscured",
                           deterministic_failure="fixture contour remains open", scope="named crop"),
        )
        self.output = self.root / "result"
        self.status = "RESULT"
        self.received = []

    def send(self, command, **options):
        self.assertEqual(options["cwd"], self.root)
        self.assertEqual(command[-1], "dispatch")
        request = json.loads(options["input"])
        self.received.append(request)
        self.assertEqual({key: request[key] for key in self.context}, self.context)
        self.assertTrue(request["input"]["image"].startswith("data:image/png;base64,"))
        if self.status == "BLOCKED":
            return subprocess.CompletedProcess(command, 2, b"")
        row = dict(self.context, status=self.status, requested_model="fixture", deployment="fixture",
                   actual_model="UNKNOWN", task="vision", attempt_id="fixture-attempt",
                   input_digest=hashlib.sha256(json.dumps(
                       request["input"], sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                   ).encode()).hexdigest())
        if self.status == "UNKNOWN":
            row.update(uncertain_sends=1, send_handoffs=1, charge=None)
        else:
            row["result"] = []
        return subprocess.CompletedProcess(command, int(self.status == "UNKNOWN"), json.dumps(row).encode())

    def test_policy_blocks_direct_http_and_local_vision_without_stage_fields(self):
        with (
            patch.object(provider, "build_opener") as opener,
            patch.object(provider, "local_yolo_response") as local,
            patch("local_model_runtime.subprocess.run") as launcher,
        ):
            with self.assertRaisesRegex(ValueError, "prepared request"):
                provider.run(self.source, self.config, self.output)
            for fields in ({}, self.context):
                config = dict(self.config, local_checkpoint="not-read.pt", **fields)
                with self.assertRaisesRegex(ValueError, "Direct local"):
                    provider.run(self.source, config, self.output)
            for transport in (opener, local, launcher):
                transport.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_standalone_entry_helpers_stop_before_local_provider_work(self):
        with self.assertRaisesRegex(ValueError, "Direct inference"):
            provider.local_yolo_response(self.source, "not-read.pt")
        model = Mock()
        with patch.dict(os.environ, ENGINEERING_SKILLS_BINDING=str(self.binding)):
            with self.assertRaisesRegex(ValueError, "Direct inference"):
                provider.evaluate_lisa(model, None, None, None, (1, 1), (1, 1), None)
        model.evaluate.assert_not_called()

    def test_policy_from_named_configuration_applies_to_external_image(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory())) / "outside.png"
        outside.write_bytes(self.source.read_bytes())
        with (
            patch.object(provider, "build_opener") as opener,
            patch("local_model_runtime.subprocess.run") as launcher,
            self.assertRaisesRegex(ValueError, "prepared request"),
        ):
            provider.run(outside, self.config, self.output, config_path=self.root / "settings.json")
        opener.assert_not_called()
        launcher.assert_not_called()

    def test_destination_policy_blocks_external_http_and_local_vision(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        image = outside / "crop.png"
        image.write_bytes(self.source.read_bytes())
        config_path = outside / "settings.json"
        config_path.write_text(json.dumps(self.config))
        with (
            patch("local_model_runtime.Path.cwd", return_value=outside),
            patch.object(provider, "build_opener") as opener,
            patch.object(provider, "local_yolo_response") as local,
            patch("local_model_runtime.subprocess.run") as launcher,
        ):
            for config, reason in (
                (self.config, "prepared request"),
                (dict(self.config, local_checkpoint="not-read.pt", url=None), "Direct local"),
            ):
                with self.subTest(reason=reason):
                    with self.assertRaisesRegex(ValueError, reason):
                        provider.run(image, config, self.output, config_path=config_path)
                    with (
                        patch.object(provider, "model_scope", return_value=(outside, False)),
                        self.assertRaisesRegex(ValueError, "Direct inference"),
                    ):
                        provider.run(image, config, self.output, config_path=config_path)
            for transport in (opener, local, launcher):
                transport.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_dispatch_and_saved_replay_keep_crop_and_confirmation_evidence(self):
        config = dict(self.config, deployment="fixture", source_sha256=hashlib.sha256(
            self.source.read_bytes()).hexdigest())
        with (
            patch.object(provider, "build_opener") as opener,
            patch.object(provider, "local_yolo_response") as local,
            patch("local_model_runtime.subprocess.run", side_effect=self.send) as launcher,
        ):
            provider.run(self.source, dict(config, **self.context), self.output)
            attempt = json.loads((self.output / "attempt.json").read_text())
            self.assertEqual(attempt["cad_request_id"], self.context["cad_request_id"])
            self.assertEqual(attempt["stage_ref"], self.context["stage_ref"])
            replay = self.root / "saved-replay"
            provider.run(self.source, config, replay, self.output / "response.json")
            self.assertEqual((self.output / "observations.json").read_bytes(),
                             (replay / "observations.json").read_bytes())
            launcher.assert_called_once()
            local.assert_not_called()
            opener.assert_not_called()

    def test_blocked_and_unknown_attempts_publish_no_observations(self):
        config = dict(self.config, deployment="fixture", **self.context)
        with (
            patch.object(provider, "build_opener") as opener,
            patch.object(provider, "local_yolo_response") as local,
            patch("local_model_runtime.subprocess.run", side_effect=self.send) as launcher,
        ):
            for state in ("BLOCKED", "UNKNOWN"):
                self.status = state
                folder = self.root / state
                with self.assertRaisesRegex(ValueError, "Check the launcher journal"):
                    provider.run(self.source, config, folder)
                evidence = json.loads((folder / "attempt.json").read_text())
                self.assertEqual(evidence["status"], state)
                self.assertEqual(evidence["request_id"], self.context["request_id"])
                self.assertFalse((folder / "observations.json").exists())
                self.assertFalse((folder / "response.json").exists())
                if state == "UNKNOWN":
                    self.assertIsNone(evidence["charge"])
                    self.assertEqual(evidence["send_handoffs"], 1)
            self.assertEqual(launcher.call_count, 2)
            local.assert_not_called()
            opener.assert_not_called()

    def test_governed_payload_requires_the_selected_crop(self):
        import base64
        from PIL import Image

        other = self.root / "other.png"
        Image.new("RGB", (4, 3), "white").save(other)
        different = "data:image/png;base64," + base64.b64encode(other.read_bytes()).decode()
        cases = (
            {"image": "unrelated"},
            {"metadata": {"image": "$image_data_url"}},
            {"metadata": "$image_data_url", "image": different},
            {"image": "$image_data_url", "images": ["$image_base64", different]},
            {"messages": [{"role": "user", "content": [
                {"type": "text", "text": "$image_data_url"},
                {"type": "image_url", "image_url": {"url": different}},
            ]}]},
        )
        with patch("local_model_runtime.subprocess.run") as launcher:
            for payload in cases:
                with self.subTest(fields=sorted(payload)):
                    config = dict(self.config, deployment="fixture", payload=payload, **self.context)
                    with self.assertRaisesRegex(ValueError, "selected source image"):
                        provider.run(self.source, config, self.output)
            launcher.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_governed_named_and_message_image_attachments(self):
        payloads = (
            {"images": ["$image_base64"]},
            {"messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "$image_data_url"}},
            ]}]},
            {"input": [{"role": "user", "content": [
                {"type": "input_image", "image_url": "$image_data_url"},
            ]}]},
        )
        for index, payload in enumerate(payloads):
            output = self.root / f"valid-{index}"
            config = dict(self.config, deployment="fixture", payload=payload, **self.context)
            with patch.object(provider, "dispatch_model", return_value=dict(
                result=[], actual_model="fixture", attempt_id="fixture-attempt",
            )) as dispatch:
                provider.run(self.source, config, output)
            dispatch.assert_called_once()
            self.assertEqual(dispatch.call_args.kwargs["source_paths"][-1], output)
            self.assertTrue((output / "observations.json").is_file())
