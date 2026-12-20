"""Reopen synthetic CAD features in mm. Every rule belongs only to its test fixture."""

import hashlib
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import cad_review as cad
from service_clearance import static_box_gap

ASSESSOR = os.environ.get('FEATURE_TOLERANCES_ASSESSOR')


class DomainCases(unittest.TestCase):
    def setUp(self):
        import cadquery as cq
        self.cq = cq
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def save(self, name, shape):
        path = self.directory / (name + '.step')
        self.cq.exporters.export(shape, str(path))
        return dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def review(self, operation, **inputs):
        request = self.directory / 'request.json'
        request.write_text(json.dumps(dict(operation=operation, inputs=inputs)))
        run = subprocess.run([sys.executable, '-B', str(ROOT/'scripts/cad_review.py'), str(request)],
                             cwd=self.directory, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)['result']

    def housing(self, diameter, depth):
        host = self.cq.Solid.makeBox(30, 30, 12)
        bore = self.cq.Solid.makeCylinder(diameter / 2, depth, (15, 15, 0))
        return host.cut(bore)

    def test_damaged_exchange_section_and_missing_bore(self):
        from drawing_review import compare_section_boundaries, match_section_boundaries
        from joint_review import step_section

        plane = dict(origin=[0, 0, 9], normal=[0, 0, 1], x_direction=[1, 0, 0],
                     chord_error_mm=0.001)
        complete = self.save('through-section', self.housing(8, 12))
        blind = self.save('blind-section', self.housing(8, 6))
        loops = step_section(pin=complete, **plane)
        source = {row['role']: row for row in loops}
        measured = match_section_boundaries(source, step_section(pin=blind, **plane))
        result = compare_section_boundaries(source=source, model=measured, tolerance=0.01)
        self.assertEqual(result['missing'], ['void'])
        self.assertEqual(result['extra'], [])
        obscured = compare_section_boundaries(source=source, model=measured, tolerance=0.01,
                                               obscured=['void'])
        self.assertEqual(obscured['result'], 'OPEN')
        self.assertEqual(obscured['obscured'], ['void'])
        added = compare_section_boundaries(source=measured, model=source, tolerance=0.01)
        self.assertEqual(added['extra'], ['void'])
        content = b'ISO-10303-21; truncated exchange'
        Path(complete['path']).write_bytes(content)
        with self.assertRaisesRegex(ValueError, 'STEP file could not be loaded'):
            step_section(pin=dict(complete, sha256=hashlib.sha256(content).hexdigest()), **plane)

    def test_blind_bore_vs_through_hole(self):
        # Both routes inspect the same Z-axis entry datum and external envelope.
        a = self.save('blind', self.housing(8, 6))
        b = self.save('through', self.housing(8, 12))
        args = dict(property_name='bores', baseline={'seat': a}, candidate={'seat': b})
        out = self.review('step-comparison', **args)
        self.assertEqual(out['issues'], {})
        before, = out['baseline']['bores']
        after, = out['candidate']['bores']
        self.assertEqual(before['entry'], [15, 15, 0])
        self.assertEqual(before['bottom'], [15, 15, 6])
        self.assertEqual(after['exit'], [15, 15, 12])
        self.assertEqual(after['direction'], [0, 0, 1])
        self.assertEqual(before['diameter'], after['diameter'])
        self.assertEqual(out['count_change'], 0)
        b['sha256'] = a['sha256']
        stale = cad.step_comparison(**args)
        self.assertEqual(set(stale['issues']), {'candidate'})
        self.assertEqual(stale['baseline'], out['baseline'])
        self.assertNotIn('count_change', stale)

    def test_wall_opening_vs_recess_with_same_front_loop(self):
        # XY elevation, Z wall depth. The backing skin closes the second window.
        S = self.cq.Solid
        window = S.makeBox(800, 900, 200, (300, 500, 0))
        front = S.makeBox(1800, 2100, 140).cut(window)
        rear = S.makeBox(1800, 2100, 60, (0, 0, 140))
        skin = self.save('front', front)
        out = cad.step_comparison(
            property_name='opening', window_xy_mm=[300, 500, 800, 900],
            baseline={'front': skin, 'back': self.save('open', rear.cut(window))},
            candidate={'front': skin, 'back': self.save('closed', rear)})
        self.assertEqual(out['issues'], {})
        for key in ('baseline', 'candidate'):
            layer = out[key]['layers']['front']
            self.assertAlmostEqual(layer['thickness_mm'], 140)
            self.assertEqual([len(x) for x in layer['inner_loops_mm2']], [1, 1])
        self.assertEqual(out['baseline']['obstruction_mm3'], 0)
        self.assertEqual(out['candidate']['layers']['back']['inner_loops_mm2'], [[], []])
        self.assertAlmostEqual(out['change']['obstruction_mm3'] / (800 * 900), 60)
        self.assertEqual(out['baseline']['layers']['back']['extent_z_mm'], [140, 200])

    def test_concealed_bearing_and_deliberate_assembly_gap(self):
        S = self.cq.Solid
        post = S.makeBox(100, 100, 100).cut(S.makeBox(22, 32, 50, (39, 34, 50)))
        seat = self.save('post', post)
        joint = lambda z: self.save('tenon-' + str(z), S.makeBox(20, 30, 120-z, (40, 35, z)))
        out = cad.step_comparison(property_name='contact', baseline={'post': seat, 'tenon': joint(50)},
                                  candidate={'post': seat, 'tenon': joint(50.5)})
        self.assertEqual(out['issues'], {})
        self.assertAlmostEqual(out['baseline']['common_face_area_mm2'], 600)
        self.assertEqual(out['baseline']['patches'][0]['center_mm'], (50, 50, 50))
        self.assertAlmostEqual(out['change']['gap_mm'], 0.5)
        self.assertAlmostEqual(out['change']['common_face_area_mm2'], -600)
        self.assertEqual(out['candidate']['overlap_mm3'], 0)
        self.assertNotIn('physical_status', out)

    def test_flange_revision_only_reopens_affected_boundary(self):
        S = self.cq.Solid
        housing = self.housing(8, 6)
        flange = S.makeBox(5, 30, 3, (30, 0, 0))
        obstacle = [[32, 0, 0], [42, 30, 12]]

        def envelope(shape):
            box = shape.BoundingBox()
            return [[box.xmin, box.ymin, box.zmin], [box.xmax, box.ymax, box.zmax]]

        outer = envelope(housing)
        enlarged = envelope(housing.fuse(flange))
        self.assertEqual(outer, envelope(self.housing(8.1, 6)))
        self.assertEqual(outer[0], enlarged[0])
        self.assertEqual(static_box_gap(outer, obstacle)['result'], 'DISJOINT_BOUNDS')
        self.assertEqual(static_box_gap(enlarged, obstacle)['result'], 'CANDIDATE')

    def assess(self, record, rules=None):
        path = self.directory / 'record.json'
        path.write_text(json.dumps(record))
        cmd = [sys.executable, '-B', str(Path(ASSESSOR).resolve()), str(path)]
        if rules is not None:
            rule_path = self.directory / 'rules.json'
            rule_path.write_text(json.dumps(rules))
            cmd += ['--rules', str(rule_path)]
        run = subprocess.run(cmd, cwd=self.directory, capture_output=True, text=True)
        self.assertIn(run.returncode, (0, 1), run.stderr)
        receipt = json.loads(run.stdout)
        self.assertEqual(receipt['record'], record)
        feature = record.get('feature') or record['selection']['feature']
        requirement = dict(source='fixture detail 1', dependencies=['body'], tolerance_record=record)
        if rules is not None:
            requirement['tolerance_rules'] = rules
        inputs = dict(occurrence='fixture', domain=record['project'], placement='fixture origin',
                      representation='detailed', requirements={'exact': {feature: requirement}},
                      revisions={'body': record['revision']}, checks={})
        pin = cad.purpose_review(**inputs)['purposes']['exact']['features'][feature]['input_sha256']
        inputs['checks'] = {'exact': {feature: dict(input_sha256=pin, evidence='assessor',
                                                   assessor=receipt)}}
        result = self.review('purpose', **inputs)
        if rules and receipt['assessment']['status'] == 'WITHIN':
            for change in (
                {'id': 'replacement'},
                {'source': dict(rules[0]['source'], revision='B')},
                {'range': rules[1]['range']},
                {'selection': rules[1]['selection']},
                {'size_interval': dict(rules[0]['size_interval'], lower=dict(value='6', inclusive=True))},
                {'state': 'PROVISIONAL'},
            ):
                with self.subTest(change=change):
                    stale = deepcopy(inputs)
                    stale['requirements']['exact'][feature]['tolerance_rules'][0].update(change)
                    def current():
                        return cad.purpose_review(**stale)['purposes']['exact']['features'][feature]
                    self.assertEqual(current()['reason'], 'missing or stale check')
                    # A new request digest still cannot validate the previous rule receipt.
                    stale['checks']['exact'][feature]['input_sha256'] = current()['input_sha256']
                    self.assertEqual(current()['state'], 'OPEN')
                    self.assertNotIn('geometry_action', current())
        return result['purposes']['exact']['features'][feature], run.returncode

    @unittest.skipUnless(ASSESSOR, 'Select the installed Feature Tolerances checker')
    def test_existing_assessor_on_step_bore(self):
        a = self.save('nominal', self.housing(8, 6))
        for diameter, expected in [(7.95, 'PASS'), (8.05, 'PASS'), (8.1, 'FAIL'), (8.2, 'FAIL')]:
            b = self.save(str(diameter), self.housing(diameter, 6))
            measurements = cad.step_comparison(property_name='bores', baseline={'body': a},
                                               candidate={'body': b})
            observed, = measurements['candidate']['bores']
            self.assertAlmostEqual(observed['diameter'], diameter)
            record = dict(project='mechanical', revision=b['sha256'], feature='housing bore',
                          characteristic='diameter', unit='mm', datum='Z axis through (15,15) mm',
                          requirement=dict(state='SPECIFIED', source='fixture drawing D, detail 1',
                                           range=dict(lower=dict(value='7.95', inclusive=True),
                                                      upper=dict(value='8.10', inclusive=False))),
                          observation=dict(value=str(observed['diameter']), unit='mm', source=b['sha256']))
            result, exit_code = self.assess(record)
            self.assertEqual(exit_code, 0)
            self.assertEqual(result['state'], expected)
            if expected == 'PASS':
                self.assertEqual(result['geometry_action'], 'RETAIN')
            self.assertEqual(hashlib.sha256(Path(b['path']).read_bytes()).hexdigest(), b['sha256'])
            record['requirement'] = dict(state='UNDEFINED', reason='No override for this revision')
            open_row, _ = self.assess(record)
            self.assertEqual(open_row['state'], 'OPEN')
            self.assertNotIn('geometry_action', open_row)

    @unittest.skipUnless(ASSESSOR, 'Select the installed Feature Tolerances checker')
    def test_existing_assessor_distinguishes_timber_fit_conditions(self):
        def bounds(a, b):
            return dict(lower=dict(value=a, inclusive=True), upper=dict(value=b, inclusive=True))

        selection = dict(characteristic='mating_fit', feature='tenon', material='fixture softwood',
                         quality='fixture grade', purpose='press fit', scale='fixture small', unit='mm')
        joint = dict(project='timber', revision='A', selection=selection,
                     measurement=dict(type='mating_fit', male='5.3', opening='5.0', axis='width X',
                                      source='fixture measurement 1', unit='mm'),
                     requirement=dict(state='UNDEFINED', reason='use selected rule'))
        rule = dict(id='press', state='SPECIFIED', selection=selection, size_interval=bounds('1','10'),
                    range=bounds('0.2','0.4'),
                    source=dict(id='fixture', title='Fixture', revision='A', locator='detail 1'))
        slide = dict(rule, id='slide', selection=dict(selection, purpose='sliding fit'),
                     range=bounds('-0.4','-0.2'))
        rules = [rule, slide]
        for purpose, expected in [('press fit','PASS'), ('sliding fit','FAIL'), ('unassigned','OPEN')]:
            joint['selection'] = dict(selection, purpose=purpose)
            row, status = self.assess(joint, rules)
            self.assertEqual(row['state'], expected)
            self.assertEqual(status, 1 if expected == 'OPEN' else 0)
            if expected == 'PASS':
                self.assertEqual(row['geometry_action'], 'RETAIN')
                self.assertEqual(row['check']['assessor']['assessment']['fit_condition'], 'INTERFERENCE')

    @unittest.skipUnless(ASSESSOR, 'Select the installed Feature Tolerances checker')
    def test_scoped_mounting_rule_and_survey_datum(self):
        nominal = dict(value='10.1', unit='mm', source='fixture nominal drawing')
        surveyed = dict(value='10.2', unit='mm', source='fixture survey')
        record = dict(
            project='fixture', revision='A', feature='face', characteristic='seat height',
            dimension_basis='nominal', datum='base plane', source_revision='A', unit='mm',
            observation=nominal,
            requirement=dict(state='SPECIFIED', source='fixture requirement',
                             range=dict(upper=dict(value='10.2', inclusive=False))),
        )
        requirement = dict(
            source='fixture inventory', dependencies=['datum', 'source'], purposes=['interface'],
            characteristic='seat height', unit='mm', datum='base plane', source_revision='A',
            dimension_basis='nominal', dimension_records=dict(nominal=nominal, surveyed=surveyed),
            tolerance_record=record,
        )
        inputs = dict(
            occurrence='fixture', domain='building', purpose='interface',
            placement=dict(pose='bench fixture', unit='mm'), representation='partial',
            inventory={'face': requirement}, revisions=dict(datum='A', source='A'), checks={},
        )
        record_path = self.directory / 'scoped-record.json'

        def receipt():
            record_path.write_text(json.dumps(record))
            run = subprocess.run([sys.executable, '-B', ASSESSOR, str(record_path)],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads(run.stdout)

        def feature():
            return cad.purpose_review(**inputs)['purposes']['interface']['features']['face']

        def pin(**extra):
            inputs['checks']['interface'] = {'face': dict(
                input_sha256=feature()['input_sha256'], evidence='fixture measurement',
                result='PASS', **extra,
            )}

        original = receipt()
        pin(assessor=original)
        self.assertEqual(feature()['state'], 'PASS')
        self.assertEqual(feature()['geometry_action'], 'RETAIN')
        self.assertEqual(feature()['dimension_records'], dict(nominal=nominal, surveyed=surveyed))

        requirement.pop('tolerance_record')
        pin()
        self.assertEqual(feature()['reason'], 'missing applicable tolerance record')
        self.assertEqual(feature()['state'], 'OPEN')
        requirement['tolerance_record'] = record
        requirement['datum'] = 'ceiling plane'
        pin(assessor=original)
        self.assertEqual(feature()['reason'], 'tolerance datum differs from the source inventory')
        requirement['datum'] = 'base plane'

        record.update(dimension_basis='surveyed', observation=surveyed)
        requirement['dimension_basis'] = 'surveyed'
        pin(assessor=original)
        self.assertEqual(feature()['state'], 'OPEN')
        pin(assessor=receipt())
        self.assertEqual(feature()['state'], 'FAIL')
        self.assertEqual(feature()['comparison'], 'OUTSIDE')
        pin(assessor=dict(receipt(), comparison='WITHIN'))
        self.assertEqual(feature()['state'], 'OPEN')
        record.update(feature='other-face', dimension_basis='nominal', observation=nominal)
        requirement['dimension_basis'] = 'nominal'
        other_face = receipt()
        self.assertEqual(other_face['comparison'], 'WITHIN')
        pin(assessor=other_face)
        self.assertEqual(feature()['state'], 'OPEN')
        record.update(feature='face', dimension_basis='surveyed', observation=surveyed)
        requirement['dimension_basis'] = 'surveyed'
        requirement.update(
            uncertainty_spans_limit=True,
            next_observation='Measure the seat height from the base plane',
        )
        pin(assessor=receipt())
        self.assertEqual(feature()['state'], 'OPEN')
        self.assertEqual(feature()['next_observation'], requirement['next_observation'])
