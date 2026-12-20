"""Portable controls for the read-only CAD review API."""

from copy import deepcopy
import hashlib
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
import cad_review as cad

FIXTURE = ROOT / 'tests/fixtures/cad_review_projection.json'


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
