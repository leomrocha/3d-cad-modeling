"""Regression checks for recipe validation and Sculta IFC section readback."""

import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from mesh_sections import concentric_tube_section, section_loops
from sculta_ifc_recipe import preview_size, recipe_rows, validate_checks

SKILL = ROOT / 'skills/cad-ocs-engineering'
EXAMPLES = SKILL / 'examples'
RECIPE = EXAMPLES / 'sculta-tube.json'
TEMPLATE = EXAMPLES / 'sculta-tube.sculta'
RUNNER = SKILL / 'scripts/sculta_ifc_job.py'


class RecipeTests(unittest.TestCase):
    def test_strict_input_and_known_legacy_version(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key: A'):
            recipe_rows(b'{"sizes":{"A":{},"A":{}}}')
        legacy = (EXAMPLES / 'sculta-plate.json').read_bytes()
        self.assertEqual(recipe_rows(legacy)[0], 0)
        recipe = json.loads(RECIPE.read_bytes())
        recipe['schema_version'] = 2
        with self.assertRaisesRegex(ValueError, 'schema_version is 1'):
            recipe_rows(json.dumps(recipe).encode())

    def test_unknown_root_check_is_rejected(self):
        checks = json.loads(RECIPE.read_bytes())['sizes']['D20-L40']['checks']
        checks['feature_checks'] = []
        with self.assertRaisesRegex(ValueError, 'unknown fields.*feature_checks'):
            validate_checks(checks)

    def test_preview_hash_binds_the_selected_variant_and_template(self):
        raw = RECIPE.read_bytes()
        template = TEMPLATE.read_bytes()
        first = preview_size(raw, template, 'D20-L40')
        second = preview_size(raw, template, 'D32-L60')
        self.assertEqual(first, preview_size(raw, template, 'D20-L40'))
        self.assertNotEqual(first['preview_sha256'], second['preview_sha256'])
        self.assertNotEqual(first['preview_sha256'],
                            preview_size(raw, template + b'\n', 'D20-L40')['preview_sha256'])
        with self.assertRaisesRegex(ValueError, 'Unsupported size'):
            preview_size(raw, template, 'D20-L60')


class SectionTests(unittest.TestCase):
    def setUp(self):
        # Two cylindrical walls. A section between their ends has two loops.
        sides = 128
        self.vertices = [(radius * math.cos(angle), radius * math.sin(angle), z)
                         for radius in (8, 10) for z in (0, 40)
                         for angle in (math.tau * i / sides for i in range(sides))]
        self.faces = []
        for start in (0, 2 * sides):
            for i in range(sides):
                a, b = start + i, start + (i + 1) % sides
                self.faces.extend(((a, b, b + sides), (a, b + sides, a + sides)))
        self.section = dict(type='concentric_tube', axis='z', station_mm=20, center_mm=[0, 0],
                            outside_diameter_mm=20, bore_diameter_mm=16, tolerance_mm=0.02)

    def test_section_checks_continuous_radius_at_segment_interiors(self):
        result = concentric_tube_section(self.vertices, self.faces, self.section)
        inner = result['measurements'][1]['observed']
        self.assertAlmostEqual(inner[0], 16 * math.cos(math.pi / 128))
        self.assertAlmostEqual(inner[1], 16)

    def test_wrong_bore_and_end_face_plane_fail(self):
        wrong = dict(self.section, bore_diameter_mm=15)
        with self.assertRaisesRegex(ValueError, 'bore diameter range'):
            concentric_tube_section(self.vertices, self.faces, wrong)
        with self.assertRaisesRegex(ValueError, 'mesh vertex'):
            section_loops(self.vertices, self.faces, axis=2, station=0)


class CommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def call(self, *args, succeeds=True):
        result = subprocess.run([sys.executable, '-B', str(RUNNER), *map(str, args)],
                                cwd=self.directory, text=True, capture_output=True)
        if succeeds:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        return result.stderr

    def test_list_preview_and_stale_preview_rejection(self):
        sizes = self.call('list', RECIPE)
        self.assertEqual(list(sizes['sizes']), ['D20-L40', 'D32-L60'])
        preview = self.call('preview', TEMPLATE, RECIPE, 'D20-L40')
        job = self.directory / 'stale-preview'
        error = self.call('generate', TEMPLATE, RECIPE, 'D32-L60', job,
                          '--preview-sha256', preview['preview_sha256'], succeeds=False)
        self.assertIn('differs from the selected preview', error)
        self.assertFalse(job.exists())

    @unittest.skipUnless(os.environ.get('SCULTA_IFC_EXPORTER'), 'Requires a local Sculta IFC exporter')
    def test_generate_and_verify_both_tubes_and_reject_wrong_bore(self):
        exporter = Path(os.environ['SCULTA_IFC_EXPORTER']).resolve(strict=True)
        for size in ('D20-L40', 'D32-L60'):
            with self.subTest(size=size):
                preview = self.call('preview', TEMPLATE, RECIPE, size)
                job = self.directory / size
                result = self.call('--exporter', exporter, 'generate', TEMPLATE, RECIPE, size, job,
                                   '--preview-sha256', preview['preview_sha256'])
                self.assertEqual(result['preview_sha256'], preview['preview_sha256'])
                self.assertEqual(len(result['products']['tube']['sections']), 3)
                verified = self.call('verify', job / 'model.ifc', job / 'checks.json')
                self.assertEqual(verified['products'], result['products'])
                self.assertEqual(verified['output_sha256'], result['output_sha256'])

        wrong = copy.deepcopy(preview['checks'])
        wrong['products']['tube']['sections'][1]['bore_diameter_mm'] -= 1
        check_path = self.directory / 'wrong-bore.json'
        check_path.write_text(json.dumps(wrong), encoding='utf-8')
        failed_job = self.directory / 'wrong-bore'
        error = self.call('--exporter', exporter, 'export', job / 'model.sculta', check_path,
                          failed_job, succeeds=False)
        self.assertIn('bore diameter range', error)
        self.assertFalse((failed_job / 'model.ifc').exists())
        self.assertFalse((failed_job / 'receipt.json').exists())
