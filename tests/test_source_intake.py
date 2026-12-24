"""Source-intake contracts: fidelity, revisions, conflicts and protected output."""
import copy
from datetime import date
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import source_intake as intake


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.source=self.root/'drawing.txt';self.source.write_bytes(b'original drawing\n')
        self.observed_at = date.today().isoformat()
        self.spec={'job_name':'New source intake','revision_id':'r1','model':'test fixture',
                   'request':{'text':'Read drawing.\nPreserve café dimensions.','location':'test message'},
                   'scope':{'statement':'Record the supplied sources and correction.','requested_output':'source index',
                            'authorized_paths':[str(self.root)]},
                   'sources':[{'id':'drawing','title':'Original drawing','summary':'Fixture drawing source.',
                               'kind':'file','locator':str(self.source),'observed_at':self.observed_at}],
                   'corrections':[]}
    def execute(self,spec=None,name='result'):
        p=self.root/(name+'-input.json');p.write_text(json.dumps(spec or self.spec,ensure_ascii=False))
        result=intake.run(p,self.root/name)
        return Path(result['revision']),intake.verify_revision(Path(result['revision'])/'source-index.json')
    def test_file_hash_original_bytes_and_complete_output(self):
        before=self.source.read_bytes();folder,index=self.execute()
        self.assertEqual(index['sources'][0]['observation']['sha256'],hashlib.sha256(before).hexdigest())
        self.assertEqual(index['sources'][0]['observation']['bytes'],len(before))
        self.assertEqual(index['sources'][0]['observed_at'], self.observed_at)
        self.assertEqual(self.source.read_bytes(),before)
        self.assertTrue((folder/'scope.md').is_file())
        self.assertFalse((folder.parent/'incomplete').exists())
    def test_exact_text_correction_and_url_registration_without_network(self):
        s=copy.deepcopy(self.spec);s['sources'] += [
            dict(id='message',title='Correction message',summary='Exact supplied correction.',kind='text',locator='message:2',observed_at=self.observed_at,text='Ø22\n``` literal\n尾\n'),
            dict(id='url',title='Supplied reference',summary='URL locator only.',kind='url',locator='https://example.invalid/model?q=a%20b#source',observed_at=self.observed_at)]
        s['corrections']=[dict(id='correction1',source_id='drawing',statement='Use the revised drawing.',location='message:2')]
        with patch('socket.socket',side_effect=AssertionError('Network attempted')):
            folder,index=self.execute(s)
        self.assertEqual(index['request'],s['request']);self.assertEqual(index['sources'][1]['text'],s['sources'][1]['text'])
        self.assertEqual(index['corrections'],s['corrections'])
        self.assertEqual(index['sources'][2]['locator'],s['sources'][2]['locator'])
        self.assertEqual(index['sources'][2]['observation'],{'state':'registered_url_reference','network_requests':0})
    def test_new_revision_preserves_old_and_reports_changed_bytes(self):
        first,index=self.execute();old={p.name:p.read_bytes() for p in first.iterdir()}
        self.source.write_bytes(b'new drawing\n');spec=copy.deepcopy(self.spec);spec['revision_id']='r2';spec['prior_revision']=str(first/'source-index.json')
        second,current=self.execute(spec,'second')
        self.assertTrue(current['sources'][0]['content_changed'])
        self.assertEqual(current['sources'][0]['previous_observation'],index['sources'][0]['observation'])
        self.assertEqual(old,{p.name:p.read_bytes() for p in first.iterdir()})
    def test_equal_bytes_at_distinct_locators_keep_distinct_sources(self):
        second=self.root/'other.txt';second.write_bytes(self.source.read_bytes());s=copy.deepcopy(self.spec)
        row=copy.deepcopy(s['sources'][0]);row.update(id='other',locator=str(second));s['sources'].append(row)
        _,index=self.execute(s);a,b=index['sources'];self.assertNotEqual(a['locator'],b['locator'])
        self.assertEqual(a['observation']['sha256'],b['observation']['sha256'])
    def test_existing_completed_directory_is_protected(self):
        folder,_=self.execute();before={p.name:p.read_bytes() for p in folder.iterdir()}
        with self.assertRaises(FileExistsError):self.execute()
        self.assertEqual(before,{p.name:p.read_bytes() for p in folder.iterdir()})
    def test_duplicate_keys_and_nonfinite_input_rejected_before_output(self):
        for i,raw in enumerate(['{"job_name":"one","job_name":"two"}','{"n":NaN}','{"n":1e999}']):
            p=self.root/f'bad{i}.json';p.write_text(raw)
            with self.assertRaises(ValueError):intake.run(p,self.root/f'bad{i}')
            self.assertFalse((self.root/f'bad{i}').exists())
    def test_broken_references_duplicate_sources_and_cycles_rejected(self):
        bad=[]
        s=copy.deepcopy(self.spec);s['sources'].append(copy.deepcopy(s['sources'][0]));bad.append(s)
        s=copy.deepcopy(self.spec);s['sources'][0]['parent_id']='drawing';bad.append(s)
        s=copy.deepcopy(self.spec);s['corrections']=[dict(id='c',source_id='absent',statement='Change it.',location='m2')];bad.append(s)
        s=copy.deepcopy(self.spec);s['conflicts']=[dict(source_ids=['drawing','drawing'],summary='Duplicate source identity.',affected_scope='same source')];bad.append(s)
        for spec in bad:
            with self.assertRaises(ValueError):intake.validate(spec)
    def test_hash_conflict_retains_named_failed_attempt(self):
        s=copy.deepcopy(self.spec);s['sources'][0]['expected_sha256']='0'*64
        with self.assertRaises(intake.SourceConflict):self.execute(s)
        out=self.root/'result';self.assertTrue((out/'failure.json').is_file());self.assertTrue((out/'incomplete').is_dir())
        self.assertFalse((out/'revision').exists());self.assertEqual(json.loads((out/'failure.json').read_text())['state'],'FAILED')
    def test_missing_or_changing_file_retains_failure(self):
        for name,exception in [('missing',FileNotFoundError('source missing')),('changed',intake.RecordError('Source changed during capture'))]:
            original=intake.observe_file
            def observer(path):
                if Path(path)==self.source:raise exception
                return original(path)
            with patch.object(intake,'observe_file',side_effect=observer):
                with self.assertRaises(intake.SourceConflict):self.execute(name=name)
            self.assertTrue((self.root/name/'failure.json').is_file())
    def test_interrupted_publication_keeps_incomplete_attempt(self):
        with patch.object(intake.os,'rename',side_effect=OSError('publication interrupted')):
            with self.assertRaises(OSError):self.execute()
        out=self.root/'result';self.assertTrue((out/'incomplete/source-index.json').is_file())
        self.assertTrue((out/'failure.json').is_file());self.assertFalse((out/'revision').exists())
    def test_modified_prior_revision_is_detected(self):
        first,_=self.execute();(first/'scope.md').write_text('changed')
        s=copy.deepcopy(self.spec);s.update(revision_id='r2',prior_revision=str(first/'source-index.json'))
        with self.assertRaisesRegex(ValueError,'artifact changed'):self.execute(s,'second')
    def test_recorded_conflict_remains_attributed(self):
        s=copy.deepcopy(self.spec);row=copy.deepcopy(s['sources'][0]);row.update(id='other',parent_id='drawing');s['sources'].append(row)
        s['conflicts']=[dict(source_ids=['drawing','other'],summary='Two source claims differ.',affected_scope='terminal dimension')]
        _,index=self.execute(s);self.assertEqual(index['conflicts'],s['conflicts'])

    @unittest.skipUnless(importlib.util.find_spec('cv2') and importlib.util.find_spec('numpy'),
                         'optional OpenCV and NumPy')
    def test_scoped_visual_pixels_reuse_and_calibration_is_separate(self):
        import cv2
        import numpy as np
        import raster_features
        image=np.full((80,100,3),255,dtype=np.uint8)
        cv2.rectangle(image,(30,25),(55,50),(0,0,0),-1)
        ok,encoded=cv2.imencode('.png',image);self.assertTrue(ok)
        self.source.write_bytes(encoded.tobytes())
        folder,index=self.execute(name='visual')
        request={'source_id':'drawing','page':'page 1','feature_id':'test-block',
                 'region_px':[20,15,50,50],'threshold':127,'dark':True,
                 'permitted_use':'pixel outline of test block','units':'px'}
        output=self.root/'observations';calls=[];original=raster_features.trace
        def counted(*args,**kwargs):
            calls.append(1);return original(*args,**kwargs)
        with patch.object(raster_features,'trace',side_effect=counted):
            first=intake.process_visual(folder/'source-index.json',output,request)
            second=intake.process_visual(folder/'source-index.json',output,request)
        self.assertEqual(len(calls),1)
        self.assertEqual(first['observation_id'],second['observation_id'])
        self.assertEqual(first['source_sha256'],index['sources'][0]['observation']['sha256'])
        self.assertEqual(first['units'],'px')
        self.assertIn('calibration_controls missing',first['diagnostic'])
        controls={'source_sha256':first['source_sha256'],
                  'pixels':[[0,0],[100,0],[100,100],[0,100]],
                  'plane_mm':[[0,0],[10,0],[10,10],[0,10]],
                  'held_pixels':[[50,50]],'held_mm':[[5,5]],'limit_mm':0.01}
        request['calibration_controls']=controls
        calibration_calls=[];original_calibration=raster_features.calibration
        def counted_calibration(*args,**kwargs):
            calibration_calls.append(1)
            return original_calibration(*args,**kwargs)
        with patch.object(raster_features,'trace',side_effect=AssertionError('pixels re-extracted')), \
             patch.object(raster_features,'calibration',side_effect=counted_calibration):
            calibrated=intake.process_visual(folder/'source-index.json',output,request)
            replayed=intake.process_visual(folder/'source-index.json',output,request)
        self.assertEqual(calibrated['observation_id'],first['observation_id'])
        self.assertEqual(calibrated['estimate']['units'],'mm')
        self.assertEqual(replayed['estimate'],calibrated['estimate'])
        self.assertEqual(calibration_calls,[1])
        estimate=Path(calibrated['estimate']['artifact'])
        before=estimate.read_bytes();estimate.write_bytes(before+b' ')
        corrupt=intake.process_visual(folder/'source-index.json',output,request)
        self.assertIsNone(corrupt['estimate'])
        self.assertIn('integrity check',corrupt['diagnostic'])

    @unittest.skipUnless(importlib.util.find_spec('cv2') and importlib.util.find_spec('numpy'),
                         'optional OpenCV and NumPy')
    def test_real_intake_to_required_component_observation_reuses_saved_evidence(self):
        import cv2
        import numpy as np
        import raster_features
        image = np.full((80, 100, 3), 255, dtype=np.uint8)
        cv2.rectangle(image, (30, 25), (55, 50), (0, 0, 0), -1)
        ok, encoded = cv2.imencode('.png', image)
        self.assertTrue(ok)
        self.source.write_bytes(encoded.tobytes())
        input_path = self.root / 'component-input.json'
        input_path.write_text(json.dumps(self.spec), encoding='utf-8')
        component_job = self.root / 'component-job.json'
        original_job = {'job_id': 'job-1', 'part_id': 'PART1', 'part_name': 'test block',
                        'units': 'px', 'frame': 'stored image pixels', 'representation': '2D source evidence',
                        'features': [{'id': 'test-block', 'name': 'test block', 'required': True,
                                      'value': None, 'question': 'Retain the visible pixel outline'}]}
        component_job.write_text(json.dumps(original_job), encoding='utf-8')
        original_job_bytes = component_job.read_bytes()
        observation_root = self.root / 'observations'
        observation_root.mkdir()
        request = {'source_id': 'drawing', 'page': 'page 1', 'feature_id': 'test-block',
                   'region_px': [20, 15, 50, 50], 'threshold': 127, 'dark': True,
                   'permitted_use': 'visible pixel outline of test block', 'units': 'px'}
        calls = []
        original = raster_features.trace
        def counted(*args, **kwargs):
            calls.append(1)
            return original(*args, **kwargs)
        with patch.object(raster_features, 'trace', side_effect=counted):
            result = intake.run(input_path, self.root / 'visual-intake', request, observation_root,
                                component_job)
        reference = result['visual']['required_observation']
        self.assertEqual(result['component_job'].get('required_observation_id'), reference['id'], result)
        self.assertEqual(component_job.read_bytes(), original_job_bytes)
        from component_records import required_visual_observations, load_component_job, RecordError
        linked_job, linked_base = load_component_job(result['component_job']['path'])
        self.assertEqual(linked_base, component_job.resolve())
        consumed = required_visual_observations(linked_job, job_path=result['component_job']['path'])
        self.assertEqual(len(consumed), 1)
        self.assertEqual(consumed[0]['sha256'], reference['sha256'])
        self.assertEqual(consumed[0]['units'], 'px')
        for name, value in [('parts.json', [{'id': 'PART1', 'name': 'test block', 'file': 'part.ifc'}]),
                            ('work.json', {'jobs': []})]:
            (self.root / name).write_text(json.dumps(value), encoding='utf-8')
        (self.root / 'project').mkdir()
        (self.root / 'cad').mkdir()
        request_path = self.root / 'plan.json'
        request_path.write_text(json.dumps({'id': 'PART1', 'index': 'parts.json',
                                            'work_index': 'work.json', 'project': 'project',
                                            'cad': 'cad', 'output': 'IFC',
                                            'catalogue': 'missing-catalogue.json',
                                            'job': os.path.relpath(result['component_job']['path'], self.root)}),
                                encoding='utf-8')
        from model_plan import plan
        planned = plan(request_path)
        self.assertEqual(planned['required_observations'][0]['id'], reference['id'])
        self.assertEqual(calls, [1])
        with patch.object(raster_features, 'trace', side_effect=AssertionError('re-extracted')):
            replay = intake.process_visual(Path(result['revision']) / 'source-index.json',
                                           observation_root, request)
        self.assertEqual(replay['observation_id'], reference['id'])
        linked_job, _ = load_component_job(result['component_job']['path'])
        self.assertEqual(required_visual_observations(linked_job, job_path=result['component_job']['path'])[0]['id'], reference['id'])
        changed_use = copy.deepcopy(linked_job)
        changed_use['visual_observations'][0]['permitted_use'] = 'physical diameter measurement'
        with self.assertRaisesRegex(RecordError, 'use or identity differs'):
            required_visual_observations(changed_use, job_path=result['component_job']['path'])
        clipped_request = dict(request, region_px=[30, 25, 20, 20], require_complete_boundary=True)
        clipped = intake.process_visual(Path(result['revision']) / 'source-index.json',
                                        observation_root, clipped_request)
        self.assertEqual(clipped['state'], 'PARTIAL')
        clipped_link = intake.publish_component_job(component_job, clipped['required_observation'],
                                                    observation_root)
        clipped_job, _ = load_component_job(clipped_link['path'])
        with self.assertRaisesRegex(RecordError, 'boundary is partial'):
            required_visual_observations(clipped_job, job_path=clipped_link['path'])


    @unittest.skipUnless(importlib.util.find_spec('cv2') and importlib.util.find_spec('numpy'),
                         'optional OpenCV and NumPy')
    def test_scoped_component_views_through_consumer_and_corrected_controls(self):
        import contextlib
        import io
        import cv2
        import numpy as np
        import raster_features
        from component_records import load_component_job, required_visual_observations, RecordError
        for feature, dark, clip in [('flange', True, [44, 38, 18, 19]),
                                    ('window', False, [35, 40, 26, 9]),
                                    ('gusset', True, [40, 45, 28, 16])]:
            with self.subTest(feature=feature):
                root = self.root / feature
                root.mkdir()
                out = root / 'observations'
                spec = copy.deepcopy(self.spec)
                spec['job_name'] = feature
                spec['scope']['authorized_paths'] = [str(root)]
                spec['sources'] = []
                for label in ('front', 'rear'):
                    image = np.full((100, 100), 255 if dark else 0, np.uint8)
                    color = 0 if dark else 255
                    if feature == 'flange':
                        cv2.circle(image, (50, 50), 22, color, -1)
                    elif feature == 'window':
                        cv2.rectangle(image, (28, 30), (64, 59), color, -1)
                    else:
                        cv2.fillConvexPoly(image, np.array([[25, 70], [50, 22], [75, 70]]), color)
                    if label == 'front':
                        image[0, 0] = 100
                    src = root / (label + '.png')
                    self.assertTrue(cv2.imwrite(str(src), image))
                    spec['sources'].append(dict(self.spec['sources'][0], id=label, page=label, locator=str(src)))
                spec['sources'].append(dict(self.spec['sources'][0], kind='url', id='web',
                                            locator='https://example.invalid/forbidden'))
                primary = dict(source_id='front', page='front', feature_id=feature,
                               permitted_use=feature + ' outline', region_px=clip, units='px',
                               threshold=127, dark=dark, require_complete_boundary=True)
                rear = dict(source_id='rear', page='rear', region_px=[10, 10, 80, 80])
                request = dict(primary, alternate_views=[
                    None, dict(rear, permitted_use='other'), dict(rear, source_id='web'),
                    dict(rear, page='wrong'), dict(rear, region_px=[0]), rear, dict(rear, dark=not dark)])
                job = dict(features=[{'id': feature}], job_id='first', visual_request=request)
                job_path = root / 'job.json'
                job_path.write_text(json.dumps(job))
                inp = root / 'input.json'
                inp.write_text(json.dumps(spec))
                with (patch('socket.socket.connect', side_effect=AssertionError('network')) as network,
                      patch.object(raster_features, 'trace', wraps=raster_features.trace) as trace):
                    result = intake.run(inp, root / 'intake', visual_output=out, component_job=job_path)
                    self.assertEqual(trace.call_count, 2, result)
                    network.assert_not_called()
                index = Path(result['revision']) / 'source-index.json'
                visual = result['visual']
                self.assertEqual([x['state'] for x in visual['attempts']], ['PARTIAL'] + ['FAILED']*5 + ['COMPLETE'])
                self.assertEqual(visual['source_id'], 'rear')
                self.assertIsNone(visual['estimate'])
                first = result['component_job']['path']
                second_job = root / 'second.json'
                second_job.write_text(json.dumps(dict(job, job_id='inspection')))
                record = out / visual['required_observation']['record_path']
                record.unlink()  # simulate a lost pointer in this synthetic fixture
                with patch.object(raster_features, 'trace', side_effect=AssertionError('re-extracted')) as trace:
                    denied = intake.process_visual(index, out, dict(primary, **rear, permitted_use='unrelated'))
                    self.assertEqual(denied['state'], 'FAILED')
                    self.assertFalse(record.exists())
                    stdout = io.StringIO()
                    with contextlib.redirect_stdout(stdout):
                        status = intake.main(['--revision', str(index), '--component-job', str(second_job),
                                              '--visual-output', str(out)])
                    self.assertEqual(status, 0, stdout.getvalue())
                    second = json.loads(stdout.getvalue())['component_job']['path']
                    self.assertNotEqual(first, second)
                    for link in (first, second):
                        loaded, _ = load_component_job(link)
                        observation, = required_visual_observations(loaded, job_path=link)
                        self.assertEqual(observation['id'], visual['observation_id'])
                        self.assertEqual(observation['units'], 'px')
                        self.assertEqual(observation['sha256'], visual['sha256'])
                    limited = intake.process_visual(index, out, dict(primary, alternate_views=[
                        {k: primary[k] for k in ('page','source_id','region_px')}, dict(rear, source_id='missing')]))
                    self.assertEqual(limited['state'], 'PARTIAL')
                    self.assertEqual(limited['attempts'][1]['state'], 'SKIPPED')
                    link = intake.publish_component_job(job_path, limited['required_observation'], out)['path']
                    with self.assertRaisesRegex(RecordError, 'boundary is partial'):
                        required_visual_observations(load_component_job(link)[0], job_path=link)
                    controls = dict(source_sha256=visual['source_sha256'], pixels=[[0,0],[90,0],[90,90],[0,90]],
                                    held_pixels=[[45,45]], limit_mm=0.01)
                    estimates = []
                    for scale in (10, 15):
                        controls.update(plane_mm=[[0,0],[scale,0],[scale,scale],[0,scale]],
                                        held_mm=[[scale/2, scale/2]])
                        for bad in (dict(source_sha256='wrong'), dict(held_pixels=[[0,0]]), dict(held_mm=[[25,25]])):
                            missing = intake.process_visual(index, out, dict(primary, **rear,
                                calibration_controls=dict(controls, **bad)))
                            self.assertIsNone(missing['estimate'])
                            self.assertEqual(missing['sha256'], visual['sha256'])
                        corrected = intake.process_visual(index, out, dict(primary, **rear, calibration_controls=controls))
                        self.assertEqual(corrected['observation_id'], visual['observation_id'])
                        estimates.append(json.loads(Path(corrected['estimate']['artifact']).read_text())['features'])
                    self.assertNotEqual(*estimates)
                    calibrated_request = dict(primary, **rear, require_calibrated_estimate=True)
                    for bad in (None, dict(controls, source_sha256='wrong'), dict(controls, held_mm=[[25,25]])):
                        trial = dict(calibrated_request, calibration_controls=bad)
                        partial = intake.process_visual(index, out, trial)
                        self.assertEqual(partial['state'], 'PARTIAL')
                        missing_link = intake.publish_component_job(job_path, partial['required_observation'], out)['path']
                        with self.assertRaisesRegex(RecordError, 'estimate unavailable'):
                            required_visual_observations(load_component_job(missing_link)[0], job_path=missing_link)
                        trial['alternate_views'] = [dict(rear, calibration_controls=controls)]
                        chosen = intake.process_visual(index, out, trial)
                        self.assertEqual([x['state'] for x in chosen['attempts']], ['PARTIAL', 'COMPLETE'])
                        self.assertEqual(chosen['observation_id'], visual['observation_id'])
                        success = intake.publish_component_job(job_path, chosen['required_observation'], out)['path']
                        consumed, = required_visual_observations(load_component_job(success)[0], job_path=success)
                        self.assertEqual(consumed['estimate'], corrected['estimate'])
                    Path(corrected['estimate']['artifact']).write_bytes(b'changed')
                    with self.assertRaisesRegex(RecordError, 'estimate changed'):
                        required_visual_observations(load_component_job(success)[0], job_path=success)
                    self.assertEqual(required_visual_observations(load_component_job(first)[0], job_path=first)[0]['units'], 'px')
                    trace.assert_not_called()
                second_job.write_text(json.dumps(dict(job, job_id='corrected')))
                with self.assertRaisesRegex(RecordError, 'revision changed'):
                    load_component_job(second)
                with self.assertRaisesRegex(ValueError, 'changed during'):
                    intake.publish_component_job(second_job, visual['required_observation'], out,
                                                 expected_job_sha256='old')
                self.assertEqual(load_component_job(first)[0]['job_id'], 'first')


if __name__=='__main__':unittest.main()
