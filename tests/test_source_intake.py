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


if __name__=='__main__':unittest.main()
