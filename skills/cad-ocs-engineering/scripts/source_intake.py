#!/usr/bin/env python3
"""Record immutable local source/scope revisions using existing observation code.

No network or CAD connection. Each explicit output directory is reserved once.
Success publishes its revision subdirectory atomically; failed observations keep
an incomplete directory and a failure receipt. Earlier revisions are read-only.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

from component_records import observe_file, RecordError
from part_index import parse_json, read_json


class SourceConflict(ValueError):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Nonempty text required: ' + label)
    return value


def dump(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False,
                                    allow_nan=False)+'\n', encoding='utf-8')


def validate(spec):
    if not isinstance(spec, dict):
        raise ValueError('Input must be an object')
    # Also rejects finite JSON syntax whose exponent overflows float parsing.
    json.dumps(spec, allow_nan=False)
    for key in ['job_name', 'revision_id', 'model']:
        text(spec.get(key), key)
    for key in ['text', 'location']:
        text(spec.get('request', {}).get(key), 'request.'+key)
    scope=spec.get('scope', {})
    for key in ['statement', 'requested_output']:
        text(scope.get(key), 'scope.'+key)
    paths=scope.get('authorized_paths')
    if not isinstance(paths, list) or not paths or any(not isinstance(p,str) or not Path(p).is_absolute() for p in paths):
        raise ValueError('scope.authorized_paths must contain absolute paths')
    sources=spec.get('sources')
    if not isinstance(sources, list) or not sources:
        raise ValueError('Nonempty sources required')
    ids=set()
    for s in sources:
        if not isinstance(s,dict):raise ValueError('Source must be an object')
        for key in ['id','title','summary','kind','locator','observed_at']:
            text(s.get(key), 'source.'+key)
        if s['id'] in ids:raise ValueError('Duplicate source ID: '+s['id'])
        ids.add(s['id'])
        datetime.fromisoformat(s['observed_at'].replace('Z','+00:00'))
        if s['kind']=='file':
            if not Path(s['locator']).is_absolute():raise ValueError('File source locator must be absolute')
        elif s['kind']=='text':
            if not isinstance(s.get('text'),str):raise ValueError('Exact text field required')
        elif s['kind']=='url':
            u=urlsplit(s['locator'])
            if u.scheme not in ['http','https'] or not u.hostname:raise ValueError('HTTP(S) URL locator required')
        else:raise ValueError('Unsupported source kind: '+s['kind'])
        if 'expected_sha256' in s and (not isinstance(s['expected_sha256'],str) or len(s['expected_sha256'])!=64 or any(c not in '0123456789abcdef' for c in s['expected_sha256'])):
            raise ValueError('Lowercase SHA-256 required')
    parents={s['id']:s.get('parent_id') for s in sources}
    for sid,parent in parents.items():
        chain={sid}
        while parent is not None:
            if parent not in ids:raise ValueError('Unknown parent source: '+str(parent))
            if parent in chain:raise ValueError('Source parent cycle: '+sid)
            chain.add(parent);parent=parents[parent]
    correction_ids=set()
    for c in spec.get('corrections',[]):
        for key in ['id','source_id','statement','location']:text(c.get(key),'correction.'+key)
        if c['id'] in correction_ids:raise ValueError('Duplicate correction ID: '+c['id'])
        correction_ids.add(c['id'])
        if c['source_id'] not in ids:raise ValueError('Unknown correction source: '+c['source_id'])
    for c in spec.get('conflicts',[]):
        text(c.get('summary'),'conflict.summary');text(c.get('affected_scope'),'conflict.affected_scope')
        if not isinstance(c.get('source_ids'),list) or len(set(c['source_ids']))<2 or not set(c['source_ids'])<=ids:
            raise ValueError('Conflict must reference at least two known sources')
    return spec


def verify_revision(path):
    """Verify published artifacts before consuming an explicit prior revision."""
    path=Path(path).resolve()
    receipt=read_json(path.parent/'receipt.json')
    if receipt.get('state')!='COMPLETE':raise ValueError('Prior intake must be complete')
    for name in ['source-index.json','scope.md']:
        if digest((path.parent/name).read_bytes())!=receipt['artifacts'][name]['sha256']:
            raise ValueError('Prior intake artifact changed: '+name)
    if path.name!='source-index.json':raise ValueError('Prior revision must identify source-index.json')
    return read_json(path)


def _visual_identity(index_path, index, request, source):
    receipt_path = Path(index_path).resolve().parent / 'receipt.json'
    return {
        'source_index_sha256': digest(Path(index_path).read_bytes()),
        'receipt_sha256': digest(receipt_path.read_bytes()),
        'revision_id': index['revision_id'], 'source_id': request['source_id'],
        'source_sha256': source['observation']['sha256'], 'page': request['page'],
        'frame': 'stored pixels, top-left pixel center (0,0), x right, y down',
        'feature_id': request['feature_id'], 'region_px': request['region_px'],
        'threshold': request['threshold'], 'dark': request['dark'],
        'operation': 'raster_features.trace', 'operation_revision': 1,
    }


def _check_artifacts(folder, names):
    manifest = read_json(folder / 'manifest.json')
    for name in names:
        path = folder / name
        if digest(path.read_bytes()) != manifest['artifacts'][name]:
            raise ValueError('Saved visual artifact changed: ' + name)
    return manifest


def _evidence_record(folder, manifest, observation_id, request):
    """Publish the stable stage-evidence pointer for this saved observation."""
    path = folder / 'features.json'
    features = read_json(path)
    clipped = [row['id'] for row in features['loops']
               if row.get('boundary_visibility') == 'clipped_at_region_edge']
    record = {'id': observation_id, 'path': 'features.json',
              'sha256': manifest['artifacts']['features.json'],
              'feature_id': request['feature_id'],
              'boundary_complete': not clipped, 'clipped_features': clipped,
              'units': request['units'], 'permitted_use': request['permitted_use'],
              'dependencies': manifest['dependencies'],
              'source_revision': manifest['identity']['revision_id'],
              'source_index_sha256': manifest['identity']['source_index_sha256']}
    record_path = folder / 'evidence.json'
    if record_path.exists():
        prior = read_json(record_path)
        if prior != record:
            raise ValueError('Saved stage evidence differs from this observation')
    else:
        dump(record_path, record)
    return {'id': observation_id, 'path': folder.name + '/features.json',
            'sha256': manifest['artifacts']['features.json'],
            'feature_id': request['feature_id'],
            'record_path': folder.name + '/evidence.json',
            'record_sha256': digest(record_path.read_bytes()),
            'boundary_complete': not clipped,
            'units': request['units'], 'permitted_use': request['permitted_use'],
            'dependencies': manifest['dependencies']}


def publish_component_job(job_path, observation, output_dir, *, expected_job_sha256=None):
    """Publish a compact, digest-bound sidecar for one component job observation."""
    job_path = Path(job_path).resolve()
    before = observe_file(job_path)
    job = parse_json(job_path.read_text(encoding='utf-8'))
    if (observe_file(job_path)['sha256'] != before['sha256']
            or expected_job_sha256 is not None and before['sha256'] != expected_job_sha256):
        raise ValueError('Component job changed during visual handoff')
    feature_id = observation.get('feature_id')
    features = job.get('features')
    if not isinstance(features, list) or not any(
        isinstance(feature, dict) and feature.get('id', feature.get('name')) == feature_id
        for feature in features
    ):
        raise ValueError('Visual feature_id does not identify a component job feature')
    target_root = Path(output_dir).resolve()
    encoded = json.dumps({
        'record_type': 'component_visual_observation_link',
        'component_job_path': os.path.relpath(job_path, target_root),
        'component_job_sha256': before['sha256'],
        'required_observations': [observation['id']],
        'visual_observations': [observation],
    }, indent=2, ensure_ascii=False, allow_nan=False) + '\n'
    # One observation can serve distinct jobs, revisions and boundary requirements.
    legacy = target_root / ('component-job-' + observation['id'] + '.json')
    target = target_root / ('component-job-' + digest(encoded.encode())[:32] + '.json')
    if legacy.is_file() and legacy.read_bytes() == encoded.encode():
        target = legacy
    try:
        with target.open('x', encoding='utf-8') as stream:
            stream.write(encoded)
    except FileExistsError:
        if target.read_bytes() != encoded.encode():
            raise ValueError('Linked component job output already exists with different contents')
    return {'path': str(target), 'sha256': digest(target.read_bytes()),
            'parent_job_sha256': before['sha256'], 'required_observation_id': observation['id']}


def process_visual(source_index_path, output_dir, request):
    """Try only the registered local views explicitly supplied for this feature."""
    index_path = Path(source_index_path).resolve()
    index = verify_revision(index_path)
    if not isinstance(request, dict) or 'alternate_views' not in request:
        return _process_view(index_path, index, output_dir, request)
    primary = dict(request)
    views = primary.pop('alternate_views')
    if not isinstance(views, list):
        return {'state': 'FAILED', 'diagnostic': 'alternate_views must be a list'}
    allowed = {'source_id', 'page', 'region_px', 'threshold', 'dark', 'calibration_controls'}
    attempts, seen = [], set()
    best = None
    for pos, view in enumerate([primary, *views]):
        if pos and (not isinstance(view, dict) or set(view) - allowed
                    or not {'source_id', 'page', 'region_px'} <= view.keys()):
            attempts.append({'index': pos, 'state': 'FAILED',
                             'diagnostic': 'Invalid alternate view fields or scope override'})
            continue
        # A scale for one source must never carry over to another view.
        candidate = {k: v for k, v in primary.items() if k != 'calibration_controls'}
        candidate.update(view)
        key = json.dumps(candidate, sort_keys=True)
        if key in seen:
            attempts.append({'index': pos, 'state': 'SKIPPED', 'diagnostic': 'Duplicate view'})
            continue
        seen.add(key)
        result = _process_view(index_path, index, output_dir, candidate)
        attempts.append({'index': pos, 'source_id': candidate.get('source_id'),
                         'page': candidate.get('page'), 'region_px': candidate.get('region_px'),
                         **{k: result[k] for k in ('state', 'observation_id', 'diagnostic') if k in result}})
        if best is None or (result['state'] == 'PARTIAL' and best['state'] == 'FAILED'):
            best = result
        if result['state'] == 'COMPLETE':
            best = result
            break
    return dict(best, attempts=attempts)


def _process_view(index_path, index, output_dir, request):
    required = ('source_id', 'page', 'feature_id', 'region_px', 'threshold',
                'dark', 'permitted_use', 'units')
    if not isinstance(request, dict) or any(key not in request for key in required):
        missing = [key for key in required if not isinstance(request, dict) or key not in request]
        return {'state': 'FAILED', 'diagnostic': 'Missing visual request field: ' + ', '.join(missing)}
    if (not isinstance(request['region_px'], list) or len(request['region_px']) != 4
            or any(type(v) is not int for v in request['region_px'])):
        return {'state': 'FAILED', 'diagnostic': 'region_px must be [x,y,width,height] in stored pixels'}
    if type(request['threshold']) is not int or not 0 <= request['threshold'] <= 255:
        return {'state': 'FAILED', 'diagnostic': 'threshold must be an integer in [0,255]'}
    if type(request['dark']) is not bool:
        return {'state': 'FAILED', 'diagnostic': 'dark must be boolean foreground polarity'}
    if 'require_calibrated_estimate' in request and type(request['require_calibrated_estimate']) is not bool:
        return {'state': 'FAILED', 'diagnostic': 'require_calibrated_estimate must be boolean'}
    if 'require_complete_boundary' in request and type(request['require_complete_boundary']) is not bool:
        return {'state': 'FAILED', 'diagnostic': 'require_complete_boundary must be boolean'}
    if any(not isinstance(request[key], str) or not request[key].strip()
           for key in ('page', 'feature_id', 'permitted_use', 'units')):
        return {'state': 'FAILED', 'diagnostic': 'page, feature_id, permitted_use and units must be nonempty text'}
    if request['units'] != 'px':
        return {'state': 'FAILED', 'diagnostic': 'Pixel extraction units must be px; calibrated estimates report mm separately'}
    rows = [s for s in index['sources'] if s['id'] == request['source_id']]
    if len(rows) != 1:
        return {'state': 'FAILED', 'diagnostic': 'source_id does not identify one registered source'}
    source = rows[0]
    if source.get('kind') != 'file' or source.get('observation', {}).get('state') != 'local_file_observed':
        return {'state': 'FAILED', 'diagnostic': 'Selected source has no local file pixels'}
    if 'page' in source and source['page'] != request['page']:
        return {'state': 'FAILED', 'diagnostic': 'Requested page differs from registered source page'}
    output_root = Path(output_dir).resolve()
    allowed = [Path(p).resolve() for p in index['scope'].get('authorized_paths', [])]
    if not any(output_root == root or output_root.is_relative_to(root) for root in allowed):
        return {'state': 'FAILED', 'diagnostic': 'visual output directory is outside scope.authorized_paths'}
    try:
        raw = Path(source['locator']).read_bytes()
    except OSError as error:
        return {'state': 'FAILED', 'diagnostic': 'Source pixels unavailable: ' + str(error)}
    source_hash = digest(raw)
    if source_hash != source['observation']['sha256']:
        return {'state': 'FAILED', 'diagnostic': 'Source bytes differ from registered source revision'}
    identity = _visual_identity(index_path, index, request, source)
    observation_id = digest(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode())[:24]
    folder = Path(output_dir).resolve() / observation_id
    if folder.is_symlink() or (folder / 'estimates').is_symlink():
        return {'state': 'FAILED', 'diagnostic': 'Visual output must stay under its authorized directory'}
    names = ('features.json', 'overlay.png')
    if folder.exists():
        try:
            manifest = _check_artifacts(folder, names)
            if manifest['identity'] != identity:
                raise ValueError('Saved visual identity differs')
            if any(manifest.get(k) != request[k] for k in ('permitted_use', 'units')):
                raise ValueError('Saved visual use or units differ')
            return _visual_result(folder, manifest, observation_id, request, index, index_path)
        except (OSError, KeyError, ValueError, TypeError) as error:
            return {'state': 'FAILED', 'observation_id': observation_id,
                    'diagnostic': 'Existing visual result cannot be reused: ' + str(error)}
    try:
        from raster_features import trace
        features, overlay = trace(raw, request['threshold'], request['dark'],
                                  region_px=request['region_px'])
        if not features['loops']:
            return {'state': 'FAILED', 'observation_id': observation_id,
                    'diagnostic': 'No visible contour detected in requested region_px'}
        folder.mkdir(parents=True, exist_ok=False)
        dump(folder / 'features.json', features)
        (folder / 'overlay.png').write_bytes(overlay)
        manifest = {'identity': identity, 'permitted_use': request['permitted_use'],
                    'units': request['units'], 'dependencies': ['source-index.json', source['id']],
                    'artifacts': {name: digest((folder / name).read_bytes()) for name in names}}
        dump(folder / 'manifest.json', manifest)
        return _visual_result(folder, manifest, observation_id, request, index, index_path)
    except Exception as error:
        return {'state': 'FAILED', 'observation_id': observation_id,
                'diagnostic': 'Pixel extraction failed: ' + str(error)}


def _visual_result(folder, manifest, observation_id, request, index, index_path):
    features = read_json(folder / 'features.json')
    clipped = [row['id'] for row in features['loops']
               if row.get('boundary_visibility') == 'clipped_at_region_edge']
    evidence_ref = _evidence_record(folder, manifest, observation_id, request)
    if request.get('require_complete_boundary') is True:
        evidence_ref['require_complete_boundary'] = True
    result = {'state': 'COMPLETE', 'observation_id': observation_id,
              'artifact': str(folder / 'features.json'),
              'sha256': manifest['artifacts']['features.json'],
              'overlay': str(folder / 'overlay.png'),
              'overlay_sha256': manifest['artifacts']['overlay.png'],
              'source_revision': index['revision_id'],
              'source_index_sha256': digest(Path(index_path).read_bytes()),
              'source_id': request['source_id'], 'source_sha256': manifest['identity']['source_sha256'],
              'page': request['page'], 'feature_id': request['feature_id'],
              'region_px': request['region_px'], 'permitted_use': request['permitted_use'],
              'units': request['units'], 'dependencies': manifest['dependencies'],
              'required_observation': evidence_ref,
              'diagnostic': 'Pixel evidence saved and reusable.'}
    if clipped:
        result['state'] = 'PARTIAL'
        result['diagnostic'] = ('Pixel evidence saved; contour boundary touches region_px edge '
                                + '(feature IDs: ' + ', '.join(map(str, clipped))
                                + '); expand region_px to check boundary visibility.')
    if request.get('require_calibrated_estimate'):
        evidence_ref['require_calibrated_estimate'] = True
        result['state'] = 'PARTIAL'
    controls = request.get('calibration_controls')
    if controls is None:
        result['estimate'] = None
        if not clipped:
            result['diagnostic'] = 'Pixel evidence saved; physical estimate unavailable: calibration_controls missing.'
        return result
    try:
        import numpy as np
        from raster_features import calibration, projection
        if controls.get('source_sha256') != features.get('source_sha256'):
            raise ValueError('calibration_controls.source_sha256 must match saved source pixels')
        estimate_key = digest(json.dumps(controls, sort_keys=True, separators=(',', ':')).encode())[:24]
        estimate_folder = folder / 'estimates' / estimate_key
        if estimate_folder.is_symlink():
            raise ValueError('Estimate must stay inside the observation directory')
        if estimate_folder.exists():
            estimate_path = estimate_folder / 'estimates.json'
            receipt_path = estimate_folder / 'receipt.json'
            receipt = read_json(receipt_path)
            if (receipt.get('controls_sha256') != estimate_key
                    or receipt.get('source_features_sha256') != manifest['artifacts']['features.json']
                    or digest(estimate_path.read_bytes()) != receipt.get('estimates_sha256')):
                raise ValueError('Saved calibrated estimate failed its integrity check')
        else:
            _, calibrated = calibration(controls)
            estimate_folder.mkdir(parents=True)
            h = np.asarray(calibrated['forward'], dtype=float)
            estimates = [{'id': row['id'], 'loop_mm': projection(row['samples_px'], h).tolist()}
                         for row in features['loops']]
            dump(estimate_folder / 'estimates.json', {'source_features_sha256': manifest['artifacts']['features.json'],
                                                       'controls_sha256': estimate_key,
                                                       'units': 'mm', 'features': estimates,
                                                       'calibration': calibrated})
            estimate_path = estimate_folder / 'estimates.json'
            dump(estimate_folder / 'receipt.json', {'source_features_sha256': manifest['artifacts']['features.json'],
                                                      'controls_sha256': estimate_key,
                                                      'estimates_sha256': digest(estimate_path.read_bytes())})
        estimate_path = estimate_folder / 'estimates.json'
        result['estimate'] = {'artifact': str(estimate_path), 'sha256': digest(estimate_path.read_bytes()),
                              'units': 'mm', 'controls_sha256': estimate_key}
        if request.get('require_calibrated_estimate'):
            evidence_ref['estimate'] = dict(result['estimate'], artifact=estimate_path.relative_to(folder).as_posix())
        if not clipped:
            result['state'] = 'COMPLETE'
            result['diagnostic'] = 'Calibrated estimate available for the saved pixels.'
    except Exception as error:
        result['estimate'] = None
        result['diagnostic'] = 'Pixel evidence saved; physical estimate unavailable: ' + str(error)
    return result


def capture(spec):
    prior=None
    if spec.get('prior_revision'):
        prior=verify_revision(spec['prior_revision'])
        if prior['revision_id']==spec['revision_id']:raise ValueError('New revision ID required')
        if prior['job_name']!=spec['job_name']:raise ValueError('Prior job identity differs')
    previous={s['id']:s for s in prior['sources']} if prior else {}
    rows=[]
    for source in spec['sources']:
        row=dict(source)
        try:
            if source['kind']=='file':
                obs=observe_file(source['locator'])
                row['observation']={'state':'local_file_observed',**obs}
            elif source['kind']=='text':
                raw=source['text'].encode('utf-8')
                row['observation']={'state':'supplied_text_retained','sha256':digest(raw),'bytes':len(raw)}
            else:
                row['observation']={'state':'registered_url_reference','network_requests':0}
            expected=source.get('expected_sha256')
            if expected and row['observation'].get('sha256')!=expected:
                raise SourceConflict('Pinned source bytes changed: '+source['id'])
        except (OSError,RecordError) as error:
            raise SourceConflict('Source '+source['id']+': '+str(error)) from error
        if source['id'] in previous:
            old=previous[source['id']]
            row['previous_observation']=old['observation']
            row['content_changed']=old['observation'].get('sha256')!=row['observation'].get('sha256')
            row['locator_changed']=old['locator']!=source['locator']
        rows.append(row)
    return {'format_version':1,'job_name':spec['job_name'],'revision_id':spec['revision_id'],
            'request':spec['request'],'request_sha256':digest(spec['request']['text'].encode('utf-8')),
            'scope':spec['scope'],'sources':rows,'corrections':spec.get('corrections',[]),
            'conflicts':spec.get('conflicts',[]),'prior_revision':spec.get('prior_revision'),
            'prior_index_sha256':digest(Path(spec['prior_revision']).read_bytes()) if prior else None,
            'scope_path':'scope.md'}


def scope_markdown(index):
    def block(s):
        fence='`'*(max([len(v) for v in __import__('re').findall(r'`+',s)]+[2])+1)
        return fence+'text\n'+s+'\n'+fence+'\n'
    return ('# '+index['job_name']+'\n\nRevision: '+index['revision_id']+'\n\n'
            '## Exact request\n\n'+block(index['request']['text'])+'\n'
            'Source location: '+index['request']['location']+'\n\n'
            '## Recorded scope\n\n'+block(index['scope']['statement'])+'\n'
            'Requested output: '+index['scope']['requested_output']+'\n\n'
            'Authorized paths:\n\n'+''.join(str(i)+'. '+p+'\n' for i,p in enumerate(index['scope']['authorized_paths'],1))+'\n'
            'Source observations, corrections and conflicts: source-index.json\n')


def _job_request(job_path):
    raw = Path(job_path).read_bytes()
    job = parse_json(raw.decode('utf-8'))
    if not isinstance(job, dict) or not isinstance(job.get('features'), list):
        raise ValueError('Component job needs a feature list')
    request = job.get('visual_request')
    if not isinstance(request, dict) or not any(
        isinstance(f, dict) and f.get('id', f.get('name')) == request.get('feature_id')
        for f in job.get('features', [])
    ):
        raise ValueError('Component job needs a visual_request for a listed feature')
    return request, digest(raw)


def run(input_path, output, visual_request=None, visual_output=None, component_job=None):
    started=time.perf_counter();input_path=Path(input_path).resolve();output=Path(output).absolute()
    before=observe_file(input_path);raw=input_path.read_bytes();spec=validate(parse_json(raw.decode('utf-8')))
    if digest(raw)!=before['sha256'] or observe_file(input_path)['sha256']!=before['sha256']:
        raise SourceConflict('Input changed during capture')
    # Exclusive reservation protects completed and incomplete attempts alike.
    output.mkdir(mode=0o700,parents=False,exist_ok=False)
    stage=output/'incomplete';stage.mkdir()
    try:
        index=capture(spec)
        dump(stage/'source-index.json',index)
        (stage/'scope.md').write_text(scope_markdown(index),encoding='utf-8')
        artifacts={name:observe_file(stage/name) for name in ['source-index.json','scope.md']}
        for obs in artifacts.values():obs.pop('path')
        receipt={'state':'COMPLETE','revision_id':spec['revision_id'],'model':spec['model'],
                 'input':before,'artifacts':artifacts,'python':sys.version.split()[0],
                 'tool_sha256':digest(Path(__file__).read_bytes()),
                 'completed_at':datetime.now(timezone.utc).isoformat(),
                 'elapsed_seconds':time.perf_counter()-started,'network_requests':0}
        dump(stage/'receipt.json',receipt)
        # Validate the staged output set before its atomic publication.
        verify_revision(stage/'source-index.json')
        os.rename(stage,output/'revision')
        result = {'state':'COMPLETE','revision':str(output/'revision'),
                  'source_count':len(index['sources']),'elapsed_seconds':receipt['elapsed_seconds']}
        if visual_request is not None or (component_job is not None and visual_output is not None):
            try:
                job_hash = None
                if visual_request is None:
                    visual_request, job_hash = _job_request(component_job)
                result['visual'] = process_visual(output/'revision'/'source-index.json',
                                                  visual_output, visual_request)
                if component_job is not None and result['visual']['state'] in ('COMPLETE', 'PARTIAL'):
                    try:
                        result['component_job'] = publish_component_job(
                            component_job, result['visual']['required_observation'], visual_output,
                            expected_job_sha256=job_hash)
                    except (OSError, ValueError, KeyError, TypeError) as error:
                        result['component_job'] = {'state': 'FAILED', 'diagnostic': str(error)}
            except Exception as error:
                result['visual'] = {'state': 'FAILED',
                                    'diagnostic': 'Pixel processing failed after source publication: ' + str(error)}
        return result
    except Exception as error:
        dump(output/'failure.json',{'state':'FAILED','exception':type(error).__name__,
                                   'error':str(error),'input':before,
                                   'incomplete_directory':str(stage)})
        raise


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path);p.add_argument('--output',type=Path)
    p.add_argument('--revision',type=Path,help='Existing completed source-index.json')
    p.add_argument('--visual-request',type=Path)
    p.add_argument('--visual-output',type=Path)
    p.add_argument('--component-job',type=Path,
                   help='Publish a compact linked job sidecar for this visual observation')
    args=p.parse_args(argv)
    try:
        if bool(args.visual_request or args.component_job) != bool(args.visual_output):
            raise ValueError('--visual-output requires --visual-request or --component-job and vice versa')
        request = parse_json(args.visual_request.read_text(encoding='utf-8')) if args.visual_request else None
        if args.visual_request and not isinstance(request, dict):
            raise ValueError('Visual request must be a JSON object')
        if args.revision:
            if args.input or args.output or not args.visual_output:
                raise ValueError('--revision requires visual request/output and excludes --input/--output')
            job_hash = None
            if not args.visual_request:
                request, job_hash = _job_request(args.component_job)
            result = process_visual(args.revision, args.visual_output, request)
            if args.component_job and result['state'] in ('COMPLETE', 'PARTIAL'):
                try:
                    result['component_job'] = publish_component_job(
                        args.component_job, result['required_observation'], args.visual_output,
                        expected_job_sha256=job_hash)
                except (OSError, ValueError, KeyError, TypeError) as error:
                    result['component_job'] = {'state': 'FAILED', 'diagnostic': str(error)}
            print(json.dumps(result,ensure_ascii=False))
            return 0 if result['state']=='COMPLETE' and result.get('component_job', {}).get('state') != 'FAILED' else 2
        if not args.input or not args.output:
            raise ValueError('--input and --output are required for new intake')
        result = run(args.input,args.output,request,args.visual_output,args.component_job)
        print(json.dumps(result,ensure_ascii=False));return 0
    except (SourceConflict,RecordError) as error:
        print(json.dumps({'state':'FAILED','error':str(error)}));return 1
    except (OSError,ValueError,KeyError,TypeError) as error:
        print(json.dumps({'state':'FAILED','error':str(error)}));return 2


if __name__=='__main__':sys.exit(main())
