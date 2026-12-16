"""Regression cases for reusable profiles, sweeps and the IFC family workflow."""

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/cad-ocs-engineering'
EXAMPLES = SKILL / 'examples'
RUNNER = SKILL / 'scripts/sculta_ifc_job.py'
sys.path.insert(0, str(ROOT / 'scripts'))
from formed_profiles import formed_strip_profile
from hollow_sweeps import mesh_obj, planar_hollow_sweep
from sculta_ifc_workflow import digest, qualification_plan

FORMED = (
    ('channel', [[0, 18], [0, 0], [30, 0], [30, 18]], 2, [[-1, -1, 0], [31, 18, 24]]),
    ('track', [[0, 15], [0, 0], [40, 0], [40, 15], [35, 15]], 3, [[-1, -1, 0], [41, 16, 24]]),
)


def sweep_fixture(angle):
    stations = [dict(center=(40 * math.sin(t), 40 * (1 - math.cos(t)), 0),
                     tangent=(math.cos(t), math.sin(t), 0), inner_radius=6, outer_radius=8)
                for t in (math.radians(angle * i / 24) for i in range(25))]
    return stations, planar_hollow_sweep(stations, plane_normal=(0, 0, 1), sides=48)


class GeometryTests(unittest.TestCase):
    def test_strip_radii_wall_and_unavailable_straight_run(self):
        for name, points, count, _ in FORMED:
            with self.subTest(name=name):
                result = formed_strip_profile(points, 2, [2] * count, max_chord_error=.01)
                outline = result['outline']
                self.assertAlmostEqual(math.dist(outline[0], outline[-1]), 2)
                for bend in result['bends']:
                    cx, cy = bend['center']
                    for radius in (2, 4):
                        arc_samples = [point for point in outline
                                       if math.isclose(math.dist(point, (cx, cy)), radius, abs_tol=1e-10)]
                        self.assertGreater(len(arc_samples), 4)
                    self.assertAlmostEqual(bend['outside_radius'] - bend['inside_radius'], 2)
        with self.assertRaisesRegex(ValueError, 'setbacks'):
            formed_strip_profile([[0, 18], [0, 0], [4, 0], [4, 18]], 2, [2, 2],
                                 max_chord_error=.01)

    def test_sweep_ring_radii_bore_and_endpoint_orientation(self):
        for angle in (90, 180):
            with self.subTest(angle=angle):
                stations, result = sweep_fixture(angle)
                self.assertTrue(result['shell']['closed_manifold'])
                self.assertEqual(result['shell']['euler_characteristic'], 0)
                for index, station in enumerate(stations):
                    start = 96 * index
                    points = result['vertices'][start:start + 96]
                    vectors = [[q - p for p, q in zip(station['center'], vertex)] for vertex in points]
                    for point, radius in zip(vectors, (8,) * 48 + (6,) * 48):
                        self.assertAlmostEqual(math.hypot(*point), radius)
                        self.assertAlmostEqual(sum(a * b for a, b in zip(point, station['tangent'])), 0)
                a, b, _ = stations[-1]['tangent']
                self.assertAlmostEqual(a, 0 if angle == 90 else -1)
                self.assertAlmostEqual(b, 1 if angle == 90 else 0)


class FamilyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        for file in EXAMPLES.glob('sculta-tube*'):
            (self.directory / file.name).write_bytes(file.read_bytes())
        self.manifest = self.directory / 'sculta-tube-qualification.json'

    def call(self, *args, succeeds=True, json_output=True):
        process = subprocess.run([sys.executable, '-B', str(RUNNER), *map(str, args)],
                                 cwd=self.directory, text=True, capture_output=True)
        self.assertEqual(process.returncode, 0 if succeeds else 2, process.stdout + process.stderr)
        return json.loads(process.stdout) if json_output else process.stdout

    def write_json(self, path, value):
        path.write_text(json.dumps(value), encoding='utf-8')
        return path

    def test_qualification_rejects_duplicate_and_unknown_rows(self):
        raw = json.loads(self.manifest.read_text())
        raw['cases'].append(raw['cases'][0])
        self.write_json(self.manifest, raw)
        with self.assertRaisesRegex(ValueError, 'Duplicate qualification size'):
            qualification_plan(self.manifest)
        raw['cases'][-1] = dict(size='D20-L60', reason='Unlisted combination')
        self.write_json(self.manifest, raw)
        with self.assertRaisesRegex(ValueError, 'Unsupported size'):
            qualification_plan(self.manifest)

    @unittest.skipUnless(os.environ.get('SCULTA_IFC_EXPORTER'), 'Requires a local Sculta IFC exporter')
    def test_qualification_regression_handoff_and_recovery(self):
        exporter = Path(os.environ['SCULTA_IFC_EXPORTER']).resolve(strict=True)
        commands = ('--exporter', exporter)
        first_run = self.call(*commands, 'qualify', self.manifest, 'first')
        self.assertEqual([row['result'] for row in first_run['cases']], ['PASS', 'PASS'])
        baseline = self.directory / 'first/case-0001/model.ifc'
        raw = json.loads(self.manifest.read_text())
        raw['cases'][0].update(baseline=dict(ifc='first/case-0001/model.ifc', sha256=digest(baseline)),
                               match_vertices=True)
        self.write_json(self.manifest, raw)
        repeated = self.call(*commands, 'qualify', self.manifest, 'regression')
        self.assertEqual(repeated['cases'][0]['regression']['world_vertex_residual_mm'], {'tube': 0})
        resumed = self.call(*commands, 'qualify', '--resume', self.manifest, 'regression')
        self.assertEqual([r['reused'] for r in resumed['cases']], [True, True])
        changed = self.directory / 'regression/case-0002/model.ifc'
        changed.write_bytes(b'changed')
        resumed = self.call(*commands, 'qualify', '--resume', self.manifest, 'regression')
        self.assertEqual([r['reused'] for r in resumed['cases']], [True, False])
        self.assertEqual(changed.read_bytes(), b'changed')
        job = self.directory / 'first/case-0001'
        receipt = json.loads((job / 'receipt.json').read_text())
        text = self.call('companion', job, json_output=False)
        self.assertIn('export model.sculta checks.json', text)
        self.assertIn(receipt['output_sha256'], text)
        image = job / 'view.png'
        image.write_bytes(b'local captured view')
        record = self.write_json(job / 'preview.json',
                                 dict(image='view.png', image_sha256=digest(image), model_sha256=digest(baseline),
                                      view='Isometric', renderer='Fixture renderer 1'))
        text = self.call('companion', job, '--preview-record', record, json_output=False)
        self.assertIn('Isometric', text)
        image.write_bytes(b'changed view')
        self.call('companion', job, '--preview-record', record, succeeds=False, json_output=False)

        # The first case has an invalid feature expectation. The second still qualifies.
        recipe_path = self.directory / 'sculta-tube.json'
        recipe = json.loads(recipe_path.read_text())
        recipe['sizes']['D20-L40']['checks']['products']['tube']['sections'][1]['bore_diameter_mm'] -= 1
        self.write_json(recipe_path, recipe)
        partial = self.call(*commands, 'qualify', self.manifest, 'partial', succeeds=False)
        self.assertEqual([row['result'] for row in partial['cases']], ['FAIL', 'PASS'])
        self.assertFalse((self.directory / 'partial/case-0001/model.ifc').exists())
        recipe['sizes']['D20-L40']['checks']['products']['tube']['sections'][1]['bore_diameter_mm'] += 1
        self.write_json(recipe_path, recipe)
        recovered = self.call(*commands, 'qualify', '--resume', self.manifest, 'partial')
        self.assertEqual([r['reused'] for r in recovered['cases']], [False, True])

    @unittest.skipUnless(os.environ.get('SCULTA_IFC_EXPORTER'), 'Requires a local Sculta IFC exporter')
    def test_formed_and_swept_geometry_export_and_readback(self):
        exporter = Path(os.environ['SCULTA_IFC_EXPORTER']).resolve(strict=True)
        for name, points, count, bounds in FORMED:
            profile = formed_strip_profile(points, 2, [2] * count, max_chord_error=.01)
            body = f'extrude2d({profile["outline"]},0,24)'
            self.export_geometry(exporter, name, body, bounds, 2)
        for angle, high_y in ((90, 40), (180, 88)):
            _, sweep = sweep_fixture(angle)
            name = f'sweep{angle}'
            obj = self.directory / f'{name}.obj'
            obj.write_text(mesh_obj(sweep['vertices'], sweep['faces']))
            self.export_geometry(exporter, name, f'load("{obj.name}")',
                                 [[0, -8, -8], [48, high_y, 8]], 0, asset=obj.name)

    @unittest.skipUnless(os.environ.get('SCULTA_IFC_EXPORTER'), 'Requires a local Sculta IFC exporter')
    def test_vertex_regression_detects_moved_opening_with_equal_bounds_and_volume(self):
        exporter = Path(os.environ['SCULTA_IFC_EXPORTER']).resolve(strict=True)
        checks = dict(length_unit_m=.001, tolerance_mm=.001, products={
            'plate': dict(bounds_mm=[[-10, -6, 0], [10, 6, 3]], closed=True, shell_euler=[0],
                          signed_volume_mm3=672, volume_tolerance_mm3=.01)})
        path = self.write_json(self.directory / 'plate-checks.json', checks)
        for name, shift in (('baseline', 0), ('candidate', 2)):
            source = self.directory / f'{name}.sculta'
            source.write_text('units("mm")\nplate = box(20,12,3,z0=0) | '
                              f'cut(box(4,4,5,z0=-1) | move({shift},0,0))\n')
            self.call('--exporter', exporter, 'export', source, path, name)
        files = ('baseline/model.ifc', 'candidate/model.ifc', path)
        self.assertEqual(self.call('compare', *files)['result'], 'PASS')
        self.call('compare', *files, '--match-vertices', succeeds=False, json_output=False)

    def export_geometry(self, exporter, name, body, bounds, euler, asset=None):
        with self.subTest(name=name):
            source = self.directory / f'{name}.sculta'
            source.write_text(f'units("mm")\n{name} = {body}\n')
            checks = dict(length_unit_m=.001, tolerance_mm=.001, products={
                name: dict(bounds_mm=bounds, closed=True, shell_euler=[euler])})
            path = self.write_json(self.directory / f'{name}-checks.json', checks)
            extra = ('--asset', asset) if asset else ()
            receipt = self.call('--exporter', exporter, 'export', source, path, name, *extra)
            self.assertEqual(receipt['products'][name]['shell_euler'], [euler])
