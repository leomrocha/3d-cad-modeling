"""Regression cases for source-bound feature sequences and named sketch conflicts."""

import importlib.util
import json
import os
from argparse import Namespace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(os.environ.get("CAD_MODEL_ADAPTER_TEST_SCRIPTS", ROOT / "scripts"))
sys.path.insert(0, str(SCRIPTS))
import learned_cad_provider as provider
import learned_cad_sequence as sequence
import learned_cad_solver as solver

FIXTURE = Path(__file__).resolve().parent / "fixtures/learned-cad"


class LearnedCadTest(unittest.TestCase):
    def test_governed_generation_refuses_omitted_stage_fields_before_dispatch(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            directory = root / ".engineering-skills"
            directory.mkdir()
            (directory / "policy.json").write_text(json.dumps(dict(stage_control=dict(
                operator_uid=os.getuid(), project="fixture", journal=str(root / "journal"),
                governed_operations={"vision": "model"},
            ))))
            (directory / "policy.json").chmod(0o600)
            args = Namespace(endpoint="https://fixture.invalid/cad", model="fixture",
                             deployment="fixture", image=[], prompt=root / "unavailable.txt",
                             output=root / "output")
            with patch.object(provider, "dispatch_model") as dispatch:
                with self.assertRaisesRegex(ValueError, "Direct inference"):
                    provider.run(args)
                args.stage_ref = {}
                with self.assertRaisesRegex(ValueError, "Learned CAD generation"):
                    provider.run(args)
                dispatch.assert_not_called()
            self.assertFalse(args.output.exists())

    def test_destination_policy_refuses_external_learned_cad(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            outside = root / "outside"
            outside.mkdir()
            prompt = outside / "prompt.txt"
            prompt.write_text("fixture plate")
            project = root / "project"
            directory = project / ".engineering-skills"
            directory.mkdir(parents=True)
            policy = directory / "policy.json"
            policy.write_text(json.dumps(dict(stage_control=dict(
                operator_uid=os.getuid(), project="fixture", journal=str(project / "journal"),
                governed_operations={"vision": "model"},
            ))))
            policy.chmod(0o600)
            args = Namespace(endpoint="https://fixture.invalid/cad", model="fixture",
                             deployment="fixture", image=[], prompt=prompt,
                             output=project / "output")
            with (
                patch.dict(os.environ, ENGINEERING_SKILLS_BINDING=""),
                patch("local_model_runtime.Path.cwd", return_value=outside),
                patch("local_model_runtime.SYSTEM_POLICY", root / "site-policy.json"),
                patch("local_model_runtime.subprocess.run") as transport,
            ):
                with self.assertRaisesRegex(ValueError, "Direct inference"):
                    provider.run(args)
                self.assertFalse(args.output.exists())
                with patch.object(provider, "require_standalone_model"):
                    with self.assertRaisesRegex(ValueError, "Only prepared image-region inference"):
                        provider.run(args)
                transport.assert_not_called()
            self.assertFalse((args.output / "sequence.json").exists())

    def test_generated_geometry_is_data_only(self):
        good = {
            "op": "cut",
            "shape": "circle",
            "diameter": 4,
            "depth": 5,
            "center": [0, 0, 0],
        }
        with self.assertRaises(ValueError):
            provider.expand(json.dumps([good]), "fixture", {})
        good["op"] = "add"
        self.assertEqual(
            provider.expand(json.dumps([good]), "fixture", {})["features"][0]["id"],
            "feature1",
        )
        with self.assertRaises(ValueError):
            provider.expand(json.dumps([dict(good, code="invalid")]), "fixture", {})
        with self.assertRaises(ValueError):
            provider.expand("[]", "fixture", {})
        with self.assertRaises(ValueError):
            provider.expand("null", "fixture", {})

    def test_inference_parameters_are_finite(self):
        for value in (float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                sequence.finite(value)

    @unittest.skipUnless(
        importlib.util.find_spec("cadquery"), "requires optional CadQuery"
    )
    def test_edit_preserves_original_and_rejects_stale_source(self):
        source = FIXTURE / "text-sequence.json"
        original = json.loads(source.read_text())
        paths = {"prompt": FIXTURE / "prompt.txt"}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with self.assertRaisesRegex(ValueError, "Source revision mismatch"):
                sequence.run(source, directory / "stale", {"prompt": source})
            a = sequence.run(source, directory / "a", paths)
            original["parameters"]["diameter"]["value_mm"] = 10
            edited = directory / "edited.json"
            edited.write_text(json.dumps(original))
            b = sequence.run(edited, directory / "b", paths)
            self.assertTrue(a["geometry"]["valid"] and b["geometry"]["valid"])
            self.assertEqual(a["geometry"]["bounds_mm"], b["geometry"]["bounds_mm"])
            self.assertGreater(a["geometry"]["volume_mm3"], b["geometry"]["volume_mm3"])
            with self.assertRaises(FileExistsError):
                sequence.run(edited, directory / "a", paths)

    @unittest.skipUnless(
        importlib.util.find_spec("slvs"), "requires optional SolveSpace"
    )
    def test_native_constraint_handles_and_revision(self):
        a = FIXTURE / "conflicted-sketch.json"
        b = FIXTURE / "corrected-sketch.json"
        result = solver.run(a, b)
        self.assertEqual(
            set(result["before"]["failed_constraints"]),
            {"nominal-span", "alternate-span"},
        )
        self.assertEqual(result["after"]["degrees_of_freedom"], 0)
        self.assertEqual(result["after"]["points_mm"]["end"], [5.0, 0.0])
        self.assertEqual(
            solver.run(FIXTURE / "free-sketch.json")["before"]["degrees_of_freedom"], 1
        )
        with self.assertRaisesRegex(ValueError, "another original"):
            solver.run(FIXTURE / "free-sketch.json", b)
