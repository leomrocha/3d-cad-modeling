"""Portable controls for the read-only CAD review API."""

from copy import deepcopy
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(os.environ.get('CAD_REVIEW_TEST_SCRIPTS', ROOT / 'scripts'))
sys.path.insert(0, str(SCRIPTS))
import cad_review as cad
import operation_catalogue as catalogue
from assembly_plan import plan as assembly_plan

FIXTURE = ROOT / 'tests/fixtures/cad_review_projection.json'


class ReaderContracts(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.path = self.directory / 'request.json'
        config = json.loads((SCRIPTS / 'cad_review_contracts.json').read_text())
        self.assertEqual(config['schema_version'], 1)
        self.readers = config['readers']

    def field(self, value, path):
        for key in path.split('.'):
            value = value[key]
        return value

    def write(self, name, value):
        path = self.directory / name
        path.write_text(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                   allow_nan=False, separators=(',', ':')))
        return path

    def copy_worker(self, operation):
        reader = self.readers[operation]
        target = self.directory / 'worker' / 'scripts'
        target.mkdir(parents=True, exist_ok=True)
        for relative in [reader['entry'], *reader['dependencies']]:
            leaf = Path(relative).name
            shutil.copyfile(SCRIPTS / leaf, target / leaf)
        return target

    def cli(self, entry, operation, request):
        return subprocess.run(
            [sys.executable, '-B', str(entry), str(request), '--isolated-operation', operation],
            cwd=self.directory, capture_output=True, text=True,
        )

    def test_exact_agreement_with_dispatch_and_catalogue(self):
        self.assertEqual(self.readers.keys(), cad.OPERATIONS.keys())
        self.assertEqual(self.readers.keys(), catalogue.CAD_REVIEWS.keys())
        self.assertEqual({name for name, row in self.readers.items() if row['runner'] == 'isolated'},
                         cad.ISOLATED_OPERATIONS)
        for name, row in self.readers.items():
            with self.subTest(operation=name):
                self.assertEqual(row['operation'], name)
                self.assertEqual(row['registry_operation'], 'cad-' + name)
                self.assertIs(type(row['revision']), int)
                self.assertGreater(row['revision'], 0)
                self.assertEqual(row['entry'], 'scripts/cad_review.py')
                self.assertEqual(row['input']['envelope'], ['operation', 'inputs'])
                self.assertEqual(row['output']['envelope'], ['operation', 'result', 'request_sha256'])
                kinds = inspect.signature(cad.OPERATIONS[name]).parameters
                declared = set(row['input']['required']) | set(row['input']['optional'])
                actual = {field for field, p in kinds.items() if p.kind != p.VAR_KEYWORD}
                if name == 'ifc-section':
                    actual.update('origin normal x_direction plane_precision pixels'.split())
                self.assertEqual(declared, actual)
                source, target, _ = catalogue.CAD_REVIEWS[name]
                self.assertEqual((row['input']['label'], row['output']['label']), (source, target))
                self.assertTrue(row['checks'])
                self.assertEqual(len(row['dependencies']), len(set(row['dependencies'])))
                for _, path in catalogue.cad_reader_paths({'scripts': SCRIPTS}, row):
                    self.assertTrue(path.is_file(), path)
                if row['runner'] == 'isolated':
                    self.assertEqual(row['callable'], 'run_isolated')
                    self.assertTrue(row['cases'])

    def test_isolated_cases_match_direct_results_with_only_declared_dependencies(self):
        for op in ('projection', 'purpose'):
            worker = self.copy_worker(op)
            for case in self.readers[op]['cases']:
                with self.subTest(operation=op, case=case['expected']):
                    path = self.write('request.json', case['input'])
                    process = self.cli(worker / 'cad_review.py', op, path)
                    self.assertEqual(process.returncode, 0, process.stderr)
                    actual = json.loads(process.stdout)
                    expected = dict(cad.review(case['input']),
                                    request_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                    self.assertEqual(actual, expected)
                    for field in self.readers[op]['checks']:
                        self.assertIsNotNone(self.field(actual, field))
                    for field, expected_value in case['expected'].items():
                        value = self.field(actual, field)
                        if isinstance(expected_value, dict) and 'minimum' in expected_value:
                            self.assertLessEqual(expected_value['minimum'], value)
                            self.assertLessEqual(value, expected_value['maximum'])
                        else:
                            self.assertEqual(value, expected_value)

    def test_isolated_reader_refuses_operation_swap_and_missing_dependency(self):
        worker = self.copy_worker('purpose')
        data = dict(operation='step-comparison', inputs=dict(baseline='/private/model.step'))
        request = self.write('request.json', data)
        swapped = self.cli(worker / 'cad_review.py', 'purpose', request)
        self.assertNotEqual(swapped.returncode, 0)
        self.assertIn('differs from the staged CAD reader', swapped.stderr)
        with self.assertRaisesRegex(ValueError, 'project runner'):
            cad.run_isolated('step-comparison', request)
        (worker / 'drawing_review.py').unlink()
        missing = self.cli(worker / 'cad_review.py', 'purpose', request)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn('drawing_review', missing.stderr)

    def test_scalar_receipt_retains_open_state_without_project_io(self):
        data = deepcopy(self.readers['purpose']['cases'][1]['input'])
        inputs = data['inputs']
        record = dict(feature='mounting_face', characteristic='seat height', unit='mm',
                      requirement=dict(state='SPECIFIED', source='fixture drawing',
                                       range=dict(upper=dict(value='1', inclusive=True))),
                      observation=dict(value='0', unit='mm', source='fixture measurement'))
        inputs['inventory']['mounting_face'].update(
            characteristic='seat height', unit='mm', tolerance_record=record,
        )
        inputs['checks'] = {}
        pin = cad.review(data)['result']['purposes']['interface']['features']['mounting_face']
        inputs['checks']['interface'] = {'mounting_face': dict(
            input_sha256=pin['input_sha256'], evidence='fixture evidence',
            assessor=dict(record=record, comparison='WITHIN'),
        )}
        request = self.write('request.json', data)
        with patch('component_records.subprocess.run') as process:
            row = cad.run_isolated('purpose', request)['result']['purposes']['interface']['features']['mounting_face']
        process.assert_not_called()
        self.assertEqual(row['state'], 'OPEN')
        self.assertIn('project Feature Tolerances assessor', row['reason'])

    def assembly_component(self):
        model = self.directory / 'housing.step'
        model.write_text('fixture model')
        self.write('index.json', [dict(id='fixture-housing', name='Housing',
                                      file='sheet.md', existing_cad=model.name)])
        self.write('work.json', dict(jobs=[]))
        self.write('operations.json', dict(version=2, resources=[], operations=[]))
        self.write('component.json', dict(id='fixture-housing', project='.', cad='.', output='STEP',
                                          catalogue='operations.json', index='index.json', work_index='work.json'))

    def test_assembly_layout_and_mounting_against_the_isolated_reader(self):
        self.assembly_component()
        for case in self.readers['purpose']['cases']:
            data = deepcopy(case['input'])
            inputs = data['inputs']
            purpose = inputs['purpose']
            feature, = inputs['checks'][purpose]
            placement = dict(inputs['placement'])
            geometry_state = placement.pop('geometry_state')
            entry = dict(
                path=inputs['occurrence'].split('/'), component_request='component.json',
                placement=placement, geometry_state=geometry_state, domain=inputs['domain'],
                representation=inputs['representation'], inventory=inputs['inventory'],
                revisions=inputs['revisions'],
            )
            if 'feature_ids' in inputs:
                entry['feature_ids'] = inputs['feature_ids']
            stage = dict(status='ELIGIBLE', purpose=purpose, stage_ref=dict(
                project='fixture', route_id='assembly', route_revision=1, stage_id=purpose,
                artifact_revision='B1', authorization_event_id='fixture',
            ))
            plan = dict(stage=stage, occurrences=[entry])
            result = assembly_plan(self.write('assembly.json', plan))['occurrences'][0]
            planned = result['checks'][feature]['assessment']
            inputs['checks'][purpose][feature]['input_sha256'] = planned['input_sha256']
            entry['checks'] = inputs['checks']
            planned = assembly_plan(self.write('assembly.json', plan))
            result = planned['occurrences'][0]
            request = cad.export_assembly_purpose(planned, entry['path'])
            readback = cad.run_isolated('purpose', self.write('request.json', request))['result']
            self.assertEqual(readback, result['component']['purpose_review'])
            self.assertEqual(readback['purposes'][purpose]['state'], 'PASS')

    def test_export_uses_only_current_cross_occurrence_checks(self):
        self.assembly_component()
        template = deepcopy(self.readers['purpose']['cases'][0]['input']['inputs'])
        placement = dict(template['placement'])
        geometry_state = placement.pop('geometry_state')
        entry = dict(
            component_request='component.json', placement=placement,
            geometry_state=geometry_state, domain=template['domain'],
            representation=template['representation'], revisions={'geometry': 'A'},
        )
        feature = dict(purposes=['spatial'], dependencies=['geometry'], source='fixture drawing')
        flange = dict(entry, path=['support', 'bracket'], inventory={'flange': feature})
        body = dict(entry, path=['housing'], inventory={'body': dict(
            feature, prerequisites=[dict(occurrence_path=flange['path'], feature='flange')],
        )})
        stage = dict(status='ELIGIBLE', purpose='spatial', stage_ref=dict(
            project='fixture', route_id='assembly', route_revision=1, stage_id='layout',
            artifact_revision='B1', authorization_event_id='fixture',
        ))
        plan = dict(stage=stage, occurrences=[body, flange])

        def replan():
            return assembly_plan(self.write('assembly.json', plan))

        def receipt(occurrence, name):
            node = next(row for row in replan()['occurrences']
                        if row['occurrence_path'] == occurrence['path'])['checks'][name]
            return dict(
                input_sha256=node['assessment']['input_sha256'], evidence='fixture report',
                result='PASS', prerequisite_pins=node['prerequisite_pins'],
            )

        flange['checks'] = {'spatial': {'flange': receipt(flange, 'flange')}}
        body['checks'] = {'spatial': {'body': receipt(body, 'body')}}
        original = replan()
        valid = cad.export_assembly_purpose(original, body['path'])
        self.assertIn('body', valid['inputs']['checks']['spatial'])
        valid_reply = cad.run_isolated('purpose', self.write('request.json', valid))
        self.assertEqual(valid_reply['result']['purposes']['spatial']['state'], 'PASS')

        flange['checks']['spatial']['flange']['evidence'] = 'updated inspection report'
        updated = replan()
        self.assertEqual(updated['occurrences'][0]['checks']['body']['assessment']['state'], 'OPEN')
        result_path = self.write('assembly-result.json', updated)
        export = subprocess.run(
            [sys.executable, '-B', str(SCRIPTS / 'cad_review.py'), str(result_path),
             '--assembly-occurrence', 'housing'],
            cwd=self.directory, capture_output=True, text=True,
        )
        self.assertEqual(export.returncode, 0, export.stderr)
        withheld = json.loads(export.stdout)
        self.assertEqual(withheld['inputs']['checks']['spatial'], {})
        reply = cad.run_isolated('purpose', self.write('request.json', withheld))
        self.assertEqual(reply['result']['purposes']['spatial']['state'], 'OPEN')
        current_flange = cad.export_assembly_purpose(updated, flange['path'])
        reply = cad.run_isolated('purpose', self.write('request.json', current_flange))
        self.assertEqual(reply['result']['purposes']['spatial']['state'], 'PASS')

    def test_custom_catalogue_reports_distinct_reader_outcomes(self):
        path = self.directory / 'catalogue' / 'operations.json'
        self.assertEqual(catalogue.cad_reader_status(path, 'purpose')['status'], 'MISSING_CATALOGUE')
        self.assertEqual(catalogue.cad_reader_status(path, 'unknown')['status'], 'MISSING_ALGORITHM')
        worker = self.copy_worker('purpose')
        shutil.copyfile(SCRIPTS / 'cad_review_contracts.json', worker / 'cad_review_contracts.json')
        resource = dict(id='selected', kind='cad-review', scripts=str(worker), python=sys.executable)
        resource['methods'] = [method for method in catalogue.methods(resource) if method['name'] == 'purpose']
        catalogue.refresh(path, [resource])
        correct = catalogue.cad_reader_status(path, 'purpose')
        self.assertEqual(correct['status'], 'AVAILABLE')
        self.assertEqual(correct['registrations'][0]['reader'],
                         dict(operation='purpose', revision=1, runner='isolated'))
        entry = worker / 'cad_review.py'
        original = entry.read_text()
        for changed in (
            original.replace('def run_isolated(', 'def renamed_isolated('),
            original + "\nISOLATED_OPERATIONS = frozenset({'projection'})\n",
        ):
            with self.subTest(entry=changed[-80:]):
                entry.write_text(changed)
                catalogue.refresh(path, [resource])
                self.assertEqual(catalogue.cad_reader_status(path, 'purpose')['status'], 'MISSING_ALGORITHM')
        entry.write_text(original)
        contract = worker / 'cad_review_contracts.json'
        original_contract = contract.read_text()
        redirected = json.loads(original_contract)
        redirected['readers']['purpose']['callable'] = 'review'
        contract.write_text(json.dumps(redirected))
        catalogue.refresh(path, [resource])
        self.assertEqual(catalogue.cad_reader_status(path, 'purpose')['status'], 'MISSING_ALGORITHM')
        contract.write_text(original_contract)
        catalogue.refresh(path, [resource])
        self.assertEqual(catalogue.cad_reader_status(path, 'purpose')['status'], 'AVAILABLE')
        self.assertEqual(catalogue.cad_reader_status(path, 'projection')['status'], 'UNREGISTERED')
        (self.directory / 'guide.md').write_text('Generic fixture guide')
        resource['location'] = str(self.directory / 'guide.md')
        resource['methods'].append(dict(name='projection', input='guide', output='notes', probe='guided'))
        catalogue.refresh(path, [resource])
        self.assertEqual(catalogue.cad_reader_status(path, 'projection')['status'], 'UNREGISTERED')
        dependency = worker / 'drawing_review.py'
        dependency.unlink()
        catalogue.refresh(path, [resource])
        self.assertEqual(catalogue.cad_reader_status(path, 'purpose')['status'], 'MISSING_DEPENDENCY')
        shutil.copyfile(SCRIPTS / dependency.name, dependency)
        (worker / 'cad_review.py').write_text('OPERATIONS = {}\n')
        catalogue.refresh(path, [resource])
        self.assertEqual(catalogue.cad_reader_status(path, 'purpose')['status'], 'MISSING_ALGORITHM')


class Drawing(unittest.TestCase):
    def test_registration(self):
        request = json.loads(FIXTURE.read_text())
        response = cad.review(request)['result']
        self.assertEqual(response['features']['rim']['occluded_by'], ['post'])
        self.assertEqual(response['features']['edge']['occluded_by'], [])
        inputs = request['inputs']
        inputs.update(distance=6, local_shift_px=[2, 1], occluders={})
        rim = cad.review(request)['result']['features']['rim']
        self.assertEqual(rim['occluded_by'], [])
        self.assertAlmostEqual(rim['residual_px'][0], -2)
        self.assertAlmostEqual(rim['local_residual_px'][0], 0)
        inputs['withheld'] = {'alias': inputs['controls']['upper']}
        with self.assertRaisesRegex(ValueError, 'Withheld'):
            cad.review(request)

    def test_bands(self):
        spans = dict(top=['roof', 'upper'], opening=['upper', 'lower'], bottom=['lower', 'rail'])
        out = cad.dimensions(view='section', axis='y', picks=dict(upper=10, lower=87, rail=114),
                             baseline=dict(upper=10, lower=90, rail=139),
                             candidate=dict(upper=10, lower=114, rail=141),
                             spans=spans, pick_uncertainty_px=None)
        self.assertEqual(out['spans']['opening']['error_growth_px'], 24)
        self.assertEqual(out['spans']['bottom']['error_growth_px'], -22)
        self.assertIsNone(out['spans']['top']['source'])

    def test_inclined_section(self):
        tetra = dict(points=[[0,0,0], [1,0,0], [0,1,0], [0,0,1]],
                     faces=[[0,1,2], [0,1,3], [0,2,3], [1,2,3]])
        inputs = dict(meshes={'a':tetra, 'bad':{}}, normal=[1,1,1], x_direction=[1,-1,0],
                      origin=[0,0,0.5], unit='mm', plane_precision=0,
                      pixels=[[1,0,100],[0,-1,200]])
        out = cad.section(**inputs)
        self.assertIn('bad', out['issues'])
        loop = out['sections']['a']['loops'][0]
        self.assertAlmostEqual(math.dist(loop[0],loop[1]),math.sqrt(0.5))
        self.assertAlmostEqual(out['sections']['a']['pixel_loops'][0][0][1], 200-loop[0][1])
        inputs['origin'] = [0,0,2]
        self.assertEqual(cad.section(**inputs)['sections']['a']['loops'], [])
        inputs['origin'] = [0,0,1]
        self.assertIn('a',cad.section(**inputs)['issues'])


class Assembly(unittest.TestCase):
    def test_pair_changes(self):
        with tempfile.TemporaryDirectory() as root:
            a,b = Path(root)/'a',Path(root)/'b'
            for path,area in [(a, 2), (b, 0)]:
                path.mkdir()
                data = str(area).encode()
                (path/'assembly.ifc').write_bytes(data)
                row = dict(left='A',right='B',left_id='1',right_id='2',
                           faces=[dict(area_mm2=area)],overlap_mm3=0)
                report = dict(occurrence_count=2, pair_count=1, pairs=[row],
                              bom=[dict(global_id='1',occurrence='A'),dict(global_id='2',occurrence='B')],
                              input_sha256={'assembly.ifc':hashlib.sha256(data).hexdigest()},
                              issues=[], outcome='complete')
                (path/'static.json').write_text(json.dumps(report))
            options = dict(baseline=a,candidate=b,area_resolution_mm2=0)
            self.assertEqual(cad.pair_changes(**options)['lost_contact'], [('1','2')])
            for bad in ([], [row,row]):
                report.update(pairs=bad,pair_count=len(bad))
                (b/'static.json').write_text(json.dumps(report))
                with self.assertRaises(ValueError):
                    cad.pair_changes(**options)
            (b/'assembly.ifc').write_text('different')
            with self.assertRaisesRegex(ValueError,'different IFC'):
                cad.pair_changes(**options)

    def test_dependencies_and_resume(self):
        def box(x,kind='permanent'):
            return dict(kind=kind,bounds=[[x,0,0],[x+1,1,1]])
        pair = dict(joint='J',participants=['a','b'])
        job = dict(unit='mm',occurrences=dict(a=box(0),b=box(1),key=box(5),aid=box(-3,'aid')),
                   initial=['a','b'],tasks=[
                       dict(id='hold',action='place',part='aid',after=[],translation=[2,0,0],
                            allow_boundary=['a'],contacts=[dict(pair=['a','aid'],dimension=2)]),
                       dict(id='seat',action='engage',after=['hold'],**pair),
                       dict(id='insert',action='place',after=['seat'],part='key',
                            translation=[-3,0,0],allow_boundary=['b']),
                       dict(id='lock',action='lock',part='key',after=['insert'],**pair),
                       dict(id='free',action='release',part='aid',after=['lock'],requires=['lock']),
                       dict(id='exit',action='withdraw',part='aid',after=['free'],
                            translation=[-2,0,0],allow_boundary=['a'])],
                   joints={'J':dict(engage='seat',lock='lock',locking_part='key',
                                    participants=['a','b'],closures=['free'])})
        result = cad.sequence(**job)
        self.assertEqual(result['issues'],[])
        self.assertEqual(result['remaining_transients'],[])
        checkpoint = cad.sequence(**job,stop_after='free')['checkpoint']
        self.assertEqual(cad.sequence(**job,checkpoint=checkpoint),result)
        job['tasks'][4]['after']=['hold']
        with self.assertRaisesRegex(ValueError,'Changed checkpoint'):
            cad.sequence(**job,checkpoint=checkpoint)
        self.assertEqual(cad.sequence(**job)['unresolved_locks'],['J'])
        job['tasks'][0]['translation']=[1,0,0]
        self.assertEqual(cad.sequence(**job)['issues'][0]['reason'],'contact mismatch')
        job['tasks'][4]['after']=['lock']
        job['joints']['J']['locking_part']='a'
        self.assertEqual(cad.sequence(**job)['unresolved_locks'],['J'])

    def test_tool_path(self):
        data = dict(unit='mm',initial=['tool'],occurrences={
            'cover':dict(kind='permanent',bounds=[[2,0,0],[3,1,1]]),
            'tool':dict(kind='tool',bounds=[[0,0,0],[1,1,1]])},
            tasks=[dict(id='entry',action='move',part='tool',translation=[5,0,0],after=[]),
                   dict(id='fix',action='work',part='tool',after=['entry']),
                   dict(id='release',action='release',part='tool',after=['fix'],requires=['fix']),
                   dict(id='exit',action='withdraw',part='tool',after=['release'],translation=[-5,0,0])],
            joints={})
        self.assertEqual(cad.sequence(**data)['issues'],[])
        data['initial'].append('cover')
        self.assertEqual([x['task'] for x in cad.sequence(**data)['issues']],['entry','exit'])

    def test_tool_pose_and_work_order_survive_restart(self):
        job = dict(unit='mm', initial=['tool', 'other'], occurrences={
            'tool': dict(kind='tool', bounds=[[0,0,0],[1,1,1]]),
            'other': dict(kind='tool', bounds=[[0,5,0],[1,6,1]])},
            tasks=[
                dict(id='entry', action='move', part='tool', translation=[5,0,0], after=[]),
                dict(id='independent', action='work', part='other', after=[]),
                dict(id='work', action='work', part='tool', after=[]),
                dict(id='release', action='release', part='tool', after=['entry'], requires=['entry']),
                dict(id='exit', action='withdraw', part='tool', after=['release'], translation=[-5,0,0])],
            joints={})
        bad = cad.sequence(**job)
        self.assertEqual([(r['task'], r['prerequisite']) for r in bad['issues']],
                         [('work', 'entry'), ('release', 'work'), ('exit', 'work')])
        for boundary in ('entry', 'release'):
            checkpoint = cad.sequence(**job, stop_after=boundary)['checkpoint']
            self.assertEqual(cad.sequence(**job, checkpoint=checkpoint), bad)
        job['tasks'][2]['after'] = ['entry']
        job['tasks'][3]['after'] = ['work']
        good = cad.sequence(**job)
        self.assertEqual(good['issues'], [])
        checkpoint = cad.sequence(**job, stop_after='release')['checkpoint']
        self.assertEqual(cad.sequence(**job, checkpoint=checkpoint), good)
        job['tasks'].insert(2, dict(id='adjust', action='move', part='tool',
                                    translation=[1,0,0], after=['entry']))
        self.assertEqual(cad.sequence(**job)['issues'][0]['prerequisite'], 'adjust')

    def test_motion_waits_for_pose_work_and_withdrawal_waits_for_motion(self):
        tasks = [
            dict(id='entry', action='move', part='tool', translation=[5,0,0], after=[]),
            dict(id='work', action='work', part='tool', after=['entry']),
            dict(id='move_out', action='move', part='tool', translation=[-1,0,0], after=['entry']),
            dict(id='release', action='release', part='tool', after=['work','move_out'],
                 requires=['work']),
            dict(id='exit', action='withdraw', part='tool', translation=[-4,0,0], after=['release'])]
        job = dict(unit='mm', initial=['tool'], occurrences={
            'tool': dict(kind='tool', bounds=[[0,0,0],[1,1,1]])}, tasks=tasks, joints={})

        def check(*missing):
            full = cad.sequence(**job)
            self.assertEqual([(r['task'], r['prerequisite']) for r in full['issues']], list(missing))
            for row in tasks[:-1]:
                checkpoint = cad.sequence(**job, stop_after=row['id'])['checkpoint']
                self.assertEqual(cad.sequence(**job, checkpoint=checkpoint), full)

        check(('move_out', 'work'))
        tasks[2]['after'] = ['work']
        check()
        tasks[3]['after'] = ['work']
        check(('exit', 'move_out'))
        tasks[4]['after'] = ['release', 'move_out']
        check()
        tasks.insert(2, dict(id='inspect', action='work', part='tool', after=['entry']))
        tasks[4]['after'].append('inspect')
        check(('move_out', 'inspect'))
        tasks[3]['after'].append('inspect')
        tasks.insert(4, dict(id='verify', action='work', part='tool', after=['move_out']))
        tasks[5]['after'].append('verify')
        check()
        tasks.insert(0, dict(id='prepare', action='work', part='tool', after=[]))
        tasks[6]['after'].append('prepare')
        check(('entry', 'prepare'))
        tasks[1]['after'] = ['prepare']
        check()

    def test_purpose_and_assessor(self):
        assessor = os.environ.get('FEATURE_TOLERANCES_ASSESSOR')
        if not assessor:
            self.skipTest('Select the installed Feature Tolerances checker')

        def assess(record):
            with tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / 'record.json'
                path.write_text(json.dumps(record))
                return subprocess.run([sys.executable, '-B', assessor, str(path)],
                                      capture_output=True, text=True)

        for domain,feature in [('mechanical','bore'),('architectural','wall layers'),
                               ('structural','bearing faces')]:
            contract = dict(source='drawing A',dependencies=['outer'])
            interior = dict(source='drawing B',dependencies=['inside'])
            request = dict(occurrence='one',domain=domain,placement='pose-1',representation='envelope',
                           requirements={'spatial':{'layout':contract},'exact':{feature:interior}},
                           revisions={'outer':'1','inside':'2'},checks={})
            read = lambda: cad.purpose_review(**request)['purposes']
            pin = read()['spatial']['features']['layout']['input_sha256']
            request['checks']['spatial']={'layout':dict(input_sha256=pin,evidence='verified',result='PASS')}
            self.assertEqual(read()['spatial']['state'],'PASS')
            self.assertEqual(read()['exact']['state'],'OPEN')
            request['representation']='detailed'
            request['revisions']['inside']='3'
            self.assertEqual(read()['spatial']['state'],'PASS')
            request['revisions']['outer']='flange'
            self.assertEqual(read()['spatial']['state'],'OPEN')
            record = dict(project=domain, revision='3', feature=feature,
                          characteristic='width', unit='mm',
                          requirement=dict(state='UNDEFINED', reason='record absent'))
            interior['tolerance_record']=record
            evidence = dict(input_sha256=read()['exact']['features'][feature]['input_sha256'],
                            evidence='assessor receipt')
            request['checks']['exact']={feature:evidence}
            def expect_open():
                evidence['input_sha256'] = read()['exact']['features'][feature]['input_sha256']
                result = read()['exact']['features'][feature]
                self.assertEqual(result['state'], 'OPEN')
                self.assertNotIn('geometry_action', result)
            undefined = assess(record)
            self.assertEqual(undefined.returncode, 0, undefined.stderr)
            evidence['assessor'] = json.loads(undefined.stdout)
            expect_open()
            record['requirement'] = dict(state='SPECIFIED', source='fixture drawing',
                                          range={'upper':dict(value='10', inclusive=True)})
            unmeasured = assess(record)
            self.assertEqual(unmeasured.returncode, 0, unmeasured.stderr)
            evidence['assessor'] = json.loads(unmeasured.stdout)
            expect_open()
            record['observation'] = dict(value='10', unit='m', source='measurement 1')
            self.assertEqual(assess(record).returncode, 2)
            evidence['assessor'] = dict(record=record, comparison='WITHIN')
            expect_open()
            record['observation']['unit'] = 'mm'
            for value, comparison, state in [('10', 'WITHIN', 'PASS'), ('10.1', 'OUTSIDE', 'FAIL')]:
                record['observation']['value'] = value
                result = assess(record)
                self.assertEqual(result.returncode, 0, result.stderr)
                evidence['assessor'] = json.loads(result.stdout)
                self.assertEqual(evidence['assessor']['comparison'], comparison)
                evidence['input_sha256'] = read()['exact']['features'][feature]['input_sha256']
                self.assertEqual(read()['exact']['state'], state)

    def test_cut_and_bearing(self):
        def prism(xy,axis,xdir,length,z):
            return dict(profile_mm=xy,axis=axis,x_direction=xdir,length_mm=length,origin_mm=[0,0,z])
        host = prism([[-5,-5],[5,-5],[5,5],[-5,5]],[0,0,1],[1,0,0],10,0)
        for degrees in [90,108]:
            members = {}
            for angle in [0, math.radians(degrees)]:
                c,s = math.cos(angle),math.sin(angle)
                members[str(angle)] = prism([[-1,-1],[1,-1],[1,1],[-1,1]],
                                            [c,s,0],[-s,c,0],10,5)
            first = cad.receiving_cuts(receiver=host,cutters=members,stations_mm=[3,5])
            self.assertGreater(first['cuts'][0]['overlap_mm3'],0)
            self.assertAlmostEqual(first['sections'][0]['areas_mm2'][0],100)
            members['0']['separation_planes']=[dict(origin_mm=[0,0,0],normal=[1,-1,0],
                                                     keep_mm=[1,0,0])]
            fitted = cad.fit_ends(receiver=host,members=members)
            self.assertEqual(fitted['pairs'][0]['overlap_mm3'],0)
            self.assertTrue(all(r['has_bearing'] for r in fitted['members'].values()))
            members['0']['origin_mm'][-1]=2
            separate = cad.receiving_cuts(receiver=host,cutters=members,stations_mm=[3.5])
            self.assertEqual(separate['cuts'][0]['overlap_mm3'],0)



class PhysicalReviewCases(unittest.TestCase):
    def geometry(self, low, high, geometry='boxes'):
        return dict(kind='permanent', boxes=[[low, high]], geometry=geometry,
                    frame='chute XYZ', revision='fixture-v1', source='synthetic bounded geometry')

    def test_plant_chute_clash_list_and_protruding_bolt(self):
        chute = self.geometry([0, 0, 0], [3, 1, 1])
        bolt = self.geometry([2, 0, 0], [4, 1, 1])
        frame = self.geometry([10, 0, 0], [11, 1, 1])
        inputs = dict(unit='mm', occurrences=dict(chute=chute, bolt=bolt, frame=frame),
                      required_gap=0.1, uncertainty=0, coverage='fixture assembly scope')
        fit = cad.review(dict(operation='fit', inputs=inputs))['result']
        self.assertEqual((fit['result'], fit['checked_pairs']), ('FAIL', 1))
        clash = cad.review(dict(operation='clash-list', inputs=inputs))['result']
        self.assertEqual(clash['checked_pairs'], 3)
        self.assertEqual(clash['full_order_trials'], 0)
        self.assertEqual([row['result'] for row in clash['pairs']], ['FAIL', 'PASS', 'PASS'])
        inputs['occurrences']['bolt'] = dict(bolt, geometry='enclosure')
        self.assertEqual(cad.review(dict(operation='fit', inputs=inputs))['result']['result'], 'OPEN')
        inputs['occurrences']['bolt'] = self.geometry([4, 0, 0], [5, 1, 1])
        self.assertEqual(cad.review(dict(operation='fit', inputs=inputs))['result']['result'], 'PASS')

    def test_relative_translation_free_space_and_unresolved_robot_cable(self):
        inputs = dict(unit='mm', required_gap=0.25, uncertainty=0.01,
                      occurrences=dict(robot=self.geometry([0, 0, 0], [1, 1, 1]),
                                       cable=self.geometry([3, 0, 0], [4, 1, 1])),
                      motions=[dict(id='track', kind='translation',
                                    displacements=dict(robot=[4, 0, 0], cable=[4, 0, 0]))],
                      coverage='fixture translation'
                      )
        self.assertEqual(cad.review(dict(operation='motion', inputs=inputs))['result']['result'], 'PASS')
        inputs['motions'][0]['displacements']['cable'] = [0, 0, 0]
        self.assertEqual(cad.review(dict(operation='motion', inputs=inputs))['result']['result'], 'FAIL')
        inputs['motions'][0].update(kind='deformable-cable')
        verdict = cad.review(dict(operation='motion', inputs=inputs))['result']
        self.assertEqual(verdict['result'], 'OPEN')
        self.assertIn('relative bound', verdict['stages'][0]['witnesses'][0]['reason'])

    def test_free_space_requires_supported_geometry(self):
        body = self.geometry([0, 0, 0], [1, 1, 1], geometry='deformable-cable')
        zone = self.geometry([-5, -5, -5], [5, 5, 5])
        inputs = dict(unit='mm', required_gap=0, uncertainty=0.01,
                      coverage='fixture translation', occurrences=dict(body=body),
                      motions=[dict(id='track', kind='translation', displacements=dict(body=[1, 0, 0]),
                                    free_space=dict(body=zone))])
        self.assertEqual(cad.review(dict(operation='motion', inputs=inputs))['result']['result'], 'OPEN')
        body['geometry'] = 'enclosure'
        self.assertEqual(cad.review(dict(operation='motion', inputs=inputs))['result']['result'], 'PASS')

    def test_fit_requires_positive_extent_for_exact_material_boxes(self):
        block = self.geometry([0, 0, 0], [2, 2, 2])
        point = self.geometry([1, 1, 1], [1, 1, 1])
        inputs = dict(unit='mm', occurrences=dict(block=block, point=point),
                      required_gap=0, uncertainty=0, coverage='fixture scope')
        result = cad.review(dict(operation='fit', inputs=inputs))['result']
        self.assertEqual(result['result'], 'OPEN')
        self.assertIn('positive extent', result['pairs'][0]['reason'])

    def test_step_unit_and_checkpoint_require_current_geometry(self):
        import cadquery as cq

        with tempfile.TemporaryDirectory() as directory:
            step = Path(directory) / 'job.step'
            cq.exporters.export(cq.Solid.makeBox(1, 1, 1), str(step))
            geometry = self.geometry([0, 0, 0], [1, 1, 1], geometry='step')
            geometry['step'] = dict(path=str(step), sha256=hashlib.sha256(step.read_bytes()).hexdigest())
            other = self.geometry([4, 0, 0], [5, 1, 1])
            inputs = dict(unit='inch', occurrences=dict(part=geometry, other=other),
                          required_gap=0.1, uncertainty=0, coverage='fixture geometry survey')
            self.assertEqual(cad.review(dict(operation='fit', inputs=inputs))['result']['result'], 'OPEN')
            inputs['unit'] = 'mm'
            self.assertEqual(cad.review(dict(operation='fit', inputs=inputs))['result']['result'], 'PASS')
            tasks = [dict(id=name, action='work', part='part', after=after, requires_active=[],
                          requires_absent=[], tools=[], supports=[], constraints_source='fixture survey')
                     for name, after in [('first', []), ('second', ['first'])]]
            trial = dict(unit='mm', occurrences={'part': geometry}, initial=['part'], tasks=tasks,
                         joints={}, order=['first', 'second'], coverage='fixture scope')
            result = cad.review(dict(operation='check-order', inputs=dict(trial, stop_after='first')))
            checkpoint = result['result']['checkpoint']
            step.write_bytes(b'changed source solid')
            with self.assertRaisesRegex(ValueError, 'stale geometry'):
                cad.review(dict(operation='check-order', inputs=dict(trial, checkpoint=checkpoint)))

    def test_fixed_axis_requires_full_path_and_readback_error(self):
        inputs = dict(unit='mm', required_gap=0.1, uncertainty=0.01,
                      occurrences=dict(arm=self.geometry([0, 0, 0], [1, 1, 1]),
                                       post=self.geometry([3, 0, 0], [4, 1, 1])),
                      motions=[dict(id='sweep', kind='fixed-axis-rotation', pair=['arm', 'post'],
                                    source='fixture samples', fixed_obstacle=True, pivot=[0, 0, 0],
                                    axis=[0, 0, 1], radius_bound=1, angle_limits_deg=[0, 90],
                                    sample_error_bound=0.01, samples=[[0, 0.5], [90, 0.5]])],
                      coverage='fixture rotation')
        self.assertEqual(cad.review(dict(operation='motion', inputs=inputs))['result']['result'], 'OPEN')
        inputs['motions'][0]['samples'] = [[0, 0.5], [45, 0], [90, 0.5]]
        self.assertEqual(cad.review(dict(operation='motion', inputs=inputs))['result']['result'], 'FAIL')
        inputs['motions'][0]['samples'] = [[0, 1], [45, 1], [90, 1]]
        self.assertEqual(cad.review(dict(operation='motion', inputs=inputs))['result']['result'], 'PASS')


if __name__ == '__main__':
    unittest.main()
