"""Verify that model clients use the supplied destination and existing resources."""

import json
import os
import subprocess
from tempfile import TemporaryDirectory
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from learned_cad_provider import run as run_cad
from local_model_runtime import inference_endpoint, offline_model_libraries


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
