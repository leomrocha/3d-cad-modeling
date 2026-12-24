#!/usr/bin/env python3
"""Source-readiness checks and append-only component action occurrences.

Data/output paths belong to the caller's component project. This module never
imports a CAD client, connects to a session or chooses a missing geometry value.
"""
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import subprocess
import tempfile

try:
    from .part_index import read_json
    from .job_paths import parse_roots, rooted_path, selected_roots
except ImportError:
    from part_index import read_json
    from job_paths import parse_roots, rooted_path, selected_roots


class RecordError(ValueError):
    pass


class AssessmentCache:
    """Validated scalar results scoped to one trusted planning batch."""

    def __init__(self):
        self.results = {}


def resolve_source_locator(locator, root_map=None, *, base=None):
    """Resolve a source path from its record and configured origins."""
    try:
        return rooted_path(locator, selected_roots() if root_map is None else root_map, base)
    except ValueError as error:
        raise RecordError(str(error)) from error


def validate_geometry_requirement(job, root_map=None, *, base=None):
    """Validate explicit non-geometric scope; return its observed source pin."""
    requirement = job.get('geometry_requirement')
    if requirement is None:
        return None
    if not isinstance(requirement, dict) or set(requirement) != {'kind', 'cad_required', 'source'}:
        raise RecordError('geometry_requirement must contain exactly kind, cad_required and source')
    if requirement.get('kind') != 'non_geometric_consumable':
        raise RecordError('Unsupported geometry_requirement kind')
    if requirement.get('cad_required') is not False:
        raise RecordError('non_geometric_consumable requires cad_required=false')
    if job.get('geometry_required') is True or job.get('geometry_role'):
        raise RecordError('Non-geometric classification conflicts with an explicit geometry declaration')
    source = requirement.get('source')
    if not isinstance(source, dict) or set(source) != {'path', 'sha256', 'location'}:
        raise RecordError('Non-geometric classification needs exact source path, sha256 and location')
    digest = source.get('sha256')
    if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', digest):
        raise RecordError('Non-geometric source needs a SHA-256 digest')
    location = source.get('location')
    if not isinstance(location, str) or not location.strip():
        raise RecordError('Non-geometric source needs a readable location')
    path = resolve_source_locator(source.get('path'), root_map, base=base)
    observation = observe_file(path)
    if observation['sha256'].casefold() != digest.casefold():
        raise RecordError('Non-geometric source revision changed')
    return {'kind': requirement['kind'], 'cad_required': False,
            'source': {'sha256': digest.casefold(), 'location': location.strip(),
                       'bytes': observation['bytes']}}


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RecordError('Finite numeric value required')
    return value


def observe_file(path):
    path = Path(path).resolve()
    before = path.stat()
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    after = path.stat()
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
    if any(getattr(before, k) != getattr(after, k) for k in fields):
        raise RecordError('Source changed during capture: ' + str(path))
    return {'path': str(path), 'sha256': digest.hexdigest(), 'bytes': after.st_size}


def readiness(job, root_map=None, *, job_path=None, active_features=None):
    for key in ('job_id', 'part_id', 'part_name', 'representation', 'units', 'frame'):
        if not job.get(key):
            raise RecordError('Missing job field: ' + key)
    base = Path(job_path).resolve().parent if job_path is not None else None
    root_map = selected_roots(root_map, job=job_path)
    geometry_requirement = validate_geometry_requirement(job, root_map, base=base)
    if geometry_requirement is not None:
        return {'job_id': job['job_id'], 'part_id': job['part_id'],
                'part_name': job['part_name'], 'state': 'SOURCE_READY_NON_GEOMETRIC',
                'questions': [], 'source_observations': [],
                'geometry_requirement': geometry_requirement,
                'meaning': 'Pinned source explicitly classifies this task as requiring no CAD geometry.'}
    if not isinstance(job.get('features'), list) or not job['features']:
        raise RecordError('Nonempty feature requirements are required')
    if not any(f.get('required') is True for f in job['features'] if isinstance(f, dict)):
        raise RecordError('At least one required feature is needed')
    seen, observations, questions = set(), [], []
    observed = {}
    active = None if active_features is None else set(active_features)
    for feature in job['features']:
        if not isinstance(feature, dict):
            raise RecordError('Feature records must be objects')
        name = feature.get('name')
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise RecordError('Unique readable feature names are required')
        seen.add(name)
        if type(feature.get('required')) is not bool:
            raise RecordError('Feature required flag must be explicit: ' + name)
        if active is not None and feature.get('id', name) not in active:
            continue
        source = feature.get('source')
        expected_hash = feature.get('source_sha256')
        value = feature.get('value')
        if value is None:
            if active is not None or feature['required']:
                question = feature.get('question')
                if not isinstance(question, str) or not question.strip():
                    raise RecordError('Required feature needs its exact input question: ' + name)
                questions.append({'feature': name, 'question': question})
            continue
        if not feature.get('unit') or not feature.get('evidence_status') or not feature.get('source_location'):
            raise RecordError('Value needs units, source location and evidence status: ' + name)
        if isinstance(value, (float, int)):
            finite(value)
        if not source or not expected_hash:
            raise RecordError('Supplied value needs a source file and expected digest: ' + name)
        path = resolve_source_locator(source, root_map, base=base)
        if path not in observed:
            observed[path] = observe_file(path)
        obs = observed[path]
        if obs['sha256'] != expected_hash:
            raise RecordError('Source revision changed for ' + name)
        observations.append({'feature': name, **obs})
    if active is not None:
        known = {feature.get('id', feature['name']) for feature in job['features']}
        questions.extend(dict(feature=feature, question='Supply the source for ' + feature)
                         for feature in sorted(active - known))
    return {'job_id': job['job_id'], 'part_id': job['part_id'],
            'part_name': job['part_name'], 'state': 'NEEDS_INPUT' if questions else 'SOURCE_READY',
            'questions': questions, 'source_observations': observations,
            'meaning': 'Required input coverage and source revision checks; geometry construction and measurement have separate results.'}


def require_ready(job, root_map=None, *, job_path=None):
    result = readiness(job, root_map, job_path=job_path)
    if result['state'] != 'SOURCE_READY':
        if result['state'] == 'SOURCE_READY_NON_GEOMETRIC':
            raise RecordError('CAD geometry is not required for this source-bound job; CAD construction is prohibited')
        raise RecordError('Input required: ' + '; '.join(x['question'] for x in result['questions']))
    return result


def required_visual_observations(job, *, job_path=None):
    """Verify required saved visual evidence named by a component job.

    Job records use `required_observations` IDs and `visual_observations` rows
    containing the matching evidence receipt path/hash and intended use.
    """
    required = job.get('required_observations', [])
    rows = job.get('visual_observations', [])
    if not isinstance(required, list) or any(not isinstance(value, str) or not value for value in required):
        raise RecordError('required_observations must be a list of IDs')
    if not isinstance(rows, list):
        raise RecordError('visual_observations must be a list')
    indexed = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or row['id'] in indexed:
            raise RecordError('Visual observation rows need unique IDs')
        indexed[row['id']] = row
    if len(set(required)) != len(required):
        raise RecordError('required_observations contains duplicate IDs')
    resolved = []
    for ident in required:
        row = indexed.get(ident)
        if row is None:
            raise RecordError('Required visual observation is missing: ' + ident)
        for field in ('record_path', 'record_sha256', 'permitted_use', 'units'):
            if not isinstance(row.get(field), str) or not row[field]:
                raise RecordError('Required visual observation needs ' + field + ': ' + ident)
        receipt_path = Path(row['record_path'])
        if not receipt_path.is_absolute() and job_path is not None:
            receipt_path = Path(job_path).resolve().parent / receipt_path
        try:
            raw = receipt_path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != row['record_sha256']:
                raise RecordError('Visual observation receipt changed: ' + ident)
            receipt = json.loads(raw)
            artifact = Path(receipt['path'])
            if not artifact.is_absolute():
                artifact = receipt_path.parent / artifact
            if (receipt.get('id') != ident or receipt.get('permitted_use') != row['permitted_use']
                    or receipt.get('units') != row['units']):
                raise RecordError('Visual observation use or identity differs: ' + ident)
            if row.get('require_complete_boundary') is True and not receipt.get('boundary_complete'):
                raise RecordError('Visual observation boundary is partial: ' + ident)
            artifact_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()
            if artifact_hash != receipt.get('sha256'):
                raise RecordError('Visual observation artifact changed: ' + ident)
            estimate = {}
            if row.get('require_calibrated_estimate') is True:
                pointer = row.get('estimate')
                if not isinstance(pointer, dict):
                    raise RecordError('Required calibrated estimate unavailable: ' + ident)
                controls = pointer.get('controls_sha256')
                if (not isinstance(controls, str) or len(controls) != 24
                        or any(c not in '0123456789abcdef' for c in controls)
                        or pointer.get('artifact') != 'estimates/' + controls + '/estimates.json'):
                    raise RecordError('Invalid calibrated estimate reference: ' + ident)
                location = receipt_path.parent / pointer['artifact']
                if location.resolve() != receipt_path.resolve().parent / pointer['artifact']:
                    raise RecordError('Invalid calibrated estimate location: ' + ident)
                data = location.read_bytes()
                if hashlib.sha256(data).hexdigest() != pointer.get('sha256'):
                    raise RecordError('Calibrated estimate changed: ' + ident)
                saved = json.loads(data)
                if (not isinstance(saved, dict) or saved.get('source_features_sha256') != artifact_hash
                        or saved.get('controls_sha256') != controls
                        or saved.get('units') != 'mm' or pointer.get('units') != 'mm'):
                    raise RecordError('Calibrated estimate scope differs: ' + ident)
                estimate['estimate'] = dict(pointer, artifact=str(location))
            resolved.append(dict(id=ident, path=str(artifact), sha256=artifact_hash, **estimate,
                                 units=receipt['units'], permitted_use=receipt['permitted_use'],
                                 dependencies=receipt.get('dependencies', [])))
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise RecordError('Visual observation unavailable: ' + ident + ': ' + str(error)) from error
    return resolved


def load_component_job(path):
    """Load a component job or a digest-bound visual-observation sidecar."""
    locator = Path(path).resolve()
    record = read_json(locator)
    if record.get('record_type') != 'component_visual_observation_link':
        return record, locator
    base = Path(record.get('component_job_path', ''))
    if not base.is_absolute():
        base = locator.parent / base
    base = base.resolve()
    try:
        raw = base.read_bytes()
    except OSError as error:
        raise RecordError('Linked component job unavailable: ' + str(error)) from error
    if hashlib.sha256(raw).hexdigest() != record.get('component_job_sha256'):
        raise RecordError('Linked component job revision changed')
    job = json.loads(raw)
    required = list(job.get('required_observations', []))
    refs = list(job.get('visual_observations', []))
    for ident in record.get('required_observations', []):
        if ident not in required:
            required.append(ident)
    for row in record.get('visual_observations', []):
        existing = [old for old in refs if isinstance(old, dict) and old.get('id') == row.get('id')]
        if existing and existing != [row]:
            raise RecordError('Linked visual observation conflicts with component job')
        if not existing:
            refs.append(row)
    job['required_observations'] = required
    job['visual_observations'] = refs
    return job, base


REQUIRED_ACTION_FIELDS = ('occurrence_id', 'job_id', 'part_id', 'part_name', 'action_id',
                         'action_name', 'inputs', 'outputs', 'prerequisites', 'software',
                         'agent', 'representation', 'units', 'frame', 'preserved',
                         'changed_or_inferred', 'alternatives', 'downstream', 'checks',
                         'result', 'evidence')


def append_occurrence(path, occurrence):
    for field in REQUIRED_ACTION_FIELDS:
        if field not in occurrence or occurrence[field] is None or occurrence[field] == '':
            raise RecordError('Action occurrence needs ' + field)
    for field in ('occurrence_id','job_id','part_id','part_name','action_id','action_name','representation','units','frame','result'):
        if not isinstance(occurrence[field], str) or not occurrence[field].strip():
            raise RecordError('Readable nonempty string required for ' + field)
    if occurrence['result'] not in {'PASS', 'FAIL', 'NEEDS_INPUT', 'UNKNOWN'}:
        raise RecordError('Unknown occurrence result')
    # Check serialisability before opening or appending the journal.
    line = json.dumps(occurrence, ensure_ascii=False, allow_nan=False, sort_keys=True) + '\n'
    path = Path(path)
    with path.open('a+', encoding='utf-8') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        for old in stream:
            record = json.loads(old)
            if record['occurrence_id'] == occurrence['occurrence_id']:
                raise RecordError('Occurrence already recorded; use a new identity for a new result')
        stream.write(line)
        stream.flush()
        os.fsync(stream.fileno())
    return occurrence['occurrence_id']


def _tolerance_result(feature, spec, receipt, *, evidence=None, cache=None):
    """Repeat the configured scalar assessment and compare its full receipt."""
    record = spec['tolerance_record']
    if (not isinstance(record, dict) or not isinstance(receipt, dict)
            or receipt.get('record') != record):
        return 'OPEN'
    selection = record.get('selection', record)
    if (not isinstance(selection, dict) or selection.get('feature') != feature
            or record.get('feature', feature) != feature):
        return 'OPEN'
    configured = os.environ.get('FEATURE_TOLERANCES_ASSESSOR')
    assessor = Path(configured) if configured else None
    if not assessor or not assessor.is_absolute() or not assessor.is_file():
        return 'OPEN'
    rules_present = 'tolerance_rules' in spec
    rules = spec.get('tolerance_rules')
    try:
        assessor_digest = None
        cache_key = None
        if cache is not None:
            assessor_digest = hashlib.sha256(assessor.read_bytes()).hexdigest()
            cache_key = hashlib.sha256(json.dumps(
                [feature, record, rules_present, rules, str(assessor.resolve()), assessor_digest,
                 receipt, evidence],
                sort_keys=True, allow_nan=False,
            ).encode()).hexdigest()
            if cache_key in cache.results:
                return cache.results[cache_key]
        with tempfile.TemporaryDirectory() as temporary:
            record_path = Path(temporary) / 'record.json'
            record_path.write_text(json.dumps(record, allow_nan=False))
            command = [sys.executable, '-B', str(assessor), str(record_path)]
            if rules_present:
                rules_path = Path(temporary) / 'rules.json'
                rules_path.write_text(json.dumps(rules, allow_nan=False))
                command.extend(['--rules', str(rules_path)])
            run = subprocess.run(command, cwd=temporary, capture_output=True, text=True, timeout=15)
            if run.returncode != 0 or json.loads(run.stdout) != receipt:
                return 'OPEN'
        if cache is not None and hashlib.sha256(assessor.read_bytes()).hexdigest() != assessor_digest:
            return 'OPEN'
    except (OSError, ValueError, subprocess.SubprocessError):
        return 'OPEN'
    comparison = receipt.get('comparison')
    assessment = receipt.get('assessment')
    if isinstance(assessment, dict) and assessment.get('resolved') is True:
        comparison = assessment.get('status')
    if comparison not in ('WITHIN', 'OUTSIDE'):
        return 'OPEN'
    if isinstance(cache, AssessmentCache):
        cache.results[cache_key] = comparison
    return comparison


def scoped_features(inventory, purpose, feature_ids=None, *, prerequisite_ids=(), occurrence=None, allow_empty=False):
    """Derive the requested dependency boundary from source feature records."""
    if not isinstance(inventory, dict) or (not inventory and not allow_empty):
        raise RecordError('Supply the source feature inventory')
    if purpose not in ('spatial', 'interface', 'exact'):
        raise RecordError('Specify spatial, interface or exact purpose')
    if feature_ids is not None and (
        purpose != 'interface' or not isinstance(feature_ids, list)
        or not feature_ids or any(not isinstance(key, str) or key not in inventory for key in feature_ids)
        or len(set(feature_ids)) != len(feature_ids)
    ):
        raise RecordError('Supply unique source feature IDs for the interface')
    active, omitted = {}, {}
    for key, spec in sorted(inventory.items()):
        if not isinstance(spec, dict):
            raise RecordError('Source feature records must be objects')
        purposes = spec.get('purposes', [])
        if not isinstance(purposes, list) or any(entry not in ('spatial', 'interface', 'exact') for entry in purposes):
            raise RecordError('Invalid feature purposes for ' + key)
        if purpose == 'exact' or (key in feature_ids if feature_ids is not None else purpose in purposes):
            active[key] = spec
        else:
            omitted[key] = dict(
                reason=spec.get('omission_reason', 'Source inventory places this feature outside the requested decision'),
                reopen_when=spec.get('reopen_when', 'A later request depends on this feature'),
            )
    path = occurrence.split('/') if occurrence is not None else None

    def local_prerequisites(spec):
        return [
            ref['feature'] for ref in spec.get('prerequisites', [])
            if ref['occurrence_path'] == path and ref['feature'] in inventory
        ]

    pending = list(prerequisite_ids)
    for spec in active.values():
        pending.extend(local_prerequisites(spec))
    while pending:
        key = pending.pop()
        if key in active:
            continue
        active[key] = inventory[key]
        omitted.pop(key)
        pending.extend(local_prerequisites(active[key]))
    if not active and not allow_empty:
        raise RecordError('The requested purpose requires at least one source feature')
    return active, omitted


def _assessment_kind(spec):
    kind = spec.get('assessment_kind')
    if kind in ('stack', 'geometric_zone'):
        return kind
    if 'characteristic' in spec or 'tolerance_record' in spec or spec.get('requires_tolerance'):
        return 'scalar'
    return kind or 'categorical'


def _scoped_assessment_gap(spec, row):
    """Check applicability and defer observations spanning a limit to the discipline."""
    kind = _assessment_kind(spec)
    if kind == 'categorical':
        return None
    observation = spec.get('next_observation')
    if kind in ('stack', 'geometric_zone'):
        procedure = spec.get('discipline_procedure')
        if (isinstance(procedure, dict) and isinstance(procedure.get('operation'), str)
                and procedure['operation'].strip() and isinstance(procedure.get('covers'), list)
                and isinstance(spec.get('characteristic'), str) and spec['characteristic'].strip()
                and spec['characteristic'] in procedure['covers']):
            row['discipline_procedure'] = procedure['operation']
        return 'requires a discipline assessment of the stack or geometric zone'
    if kind != 'scalar':
        raise RecordError('Unknown feature assessment kind: ' + str(kind))
    record = spec.get('tolerance_record')
    if not isinstance(record, dict):
        return 'missing applicable tolerance record'
    scope = record.get('selection', record)
    for key in ('characteristic', 'unit'):
        if not isinstance(scope, dict) or not spec.get(key) or spec[key] != scope.get(key):
            return 'tolerance characteristic or unit differs from the source inventory'
    for key in ('datum', 'source_revision', 'direction', 'axis'):
        if key in spec and record.get(key) != spec[key]:
            return 'tolerance ' + key + ' differs from the source inventory'
    if spec.get('uncertainty_spans_limit'):
        row['next_observation'] = observation or 'Measure the characteristic with a decision rule that resolves the limit'
        return 'measurement uncertainty spans the limit'
    basis = spec.get('dimension_basis')
    dimensions = spec.get('dimension_records')
    if dimensions:
        if (not isinstance(dimensions, dict) or set(dimensions) - {'nominal', 'surveyed'} or
                basis not in dimensions or record.get('dimension_basis') != basis):
            return 'select the applicable nominal or surveyed dimension'
        if record.get('observation', record.get('measurement')) != dimensions[basis]:
            return 'tolerance observation differs from the selected dimension record'
    return None

def feature_state(rows):
    states = {row['state'] for row in rows.values()}
    return 'FAIL' if 'FAIL' in states else ('OPEN' if not states or 'OPEN' in states else 'PASS')


def purpose_review(*, occurrence, domain, placement, representation, revisions, checks,
                   requirements=None, inventory=None, purpose=None, feature_ids=None,
                   prerequisite_ids=(), component_identity=None, allow_empty=False,
                   assessment_cache=None):
    """Assess only the feature inventory declared by this occurrence's discipline.

    A per-check input digest binds the feature, purpose, source, pose and every
    geometry dependency. First call with empty checks to obtain the pending pins.
    """
    def named(value):
        if not isinstance(value, str) or not value.strip():
            raise RecordError('Expected a nonempty identifier')
        return value

    if not isinstance(assessment_cache, AssessmentCache):
        assessment_cache = None
    scoped = inventory is not None
    occurrence = named(occurrence)
    omitted = {}
    if scoped:
        if requirements is not None:
            raise RecordError('Source inventory supplies the purpose requirements')
        active, omitted = scoped_features(
            inventory, purpose, feature_ids, prerequisite_ids=prerequisite_ids,
            occurrence=occurrence, allow_empty=allow_empty,
        )
        requirements = {purpose: active}
    if not placement or not requirements:
        raise RecordError('Supply placement and feature inventory')
    if representation not in ('envelope', 'partial', 'detailed'):
        raise RecordError('Unknown representation')
    result = dict(occurrence=occurrence, domain=named(domain), placement=placement,
                  representation=representation, purposes={})
    for purpose, required in requirements.items():
        if purpose not in ('spatial', 'interface', 'exact') or not isinstance(required, dict) or (not required and not allow_empty):
            raise RecordError('Supply a spatial, interface or exact feature inventory')
        rows = {}
        for feature, spec in required.items():
            dependencies = spec['dependencies']
            if not isinstance(dependencies, list) or not dependencies:
                raise RecordError('Supply geometry and interface dependencies')
            pins = {named(k): revisions.get(k) for k in dependencies}
            contract = [occurrence, domain, placement, purpose, named(feature), spec, pins]
            if component_identity is not None:
                contract.append(component_identity)
            digest = hashlib.sha256(json.dumps(contract, sort_keys=True, allow_nan=False).encode()).hexdigest()
            check = checks.get(purpose, {}).get(feature, {})
            row = dict(input_sha256=digest, revisions=pins, state='OPEN')
            gap = _scoped_assessment_gap(spec, row) if (
                scoped or {'assessment_kind', 'characteristic', 'requires_tolerance'} & spec.keys()
            ) else None
            if 'dimension_records' in spec:
                row['dimension_records'] = spec['dimension_records']
            if spec.get('missing_inventory_entry'):
                row['reason'] = 'required job feature missing from occurrence inventory'
            elif purpose == 'exact' and representation != 'detailed':
                row['reason'] = 'incomplete representation'
            elif not spec.get('source') or not all(pins.values()):
                row['reason'] = 'missing source or dependency'
            elif gap:
                row['reason'] = gap
            elif check.get('input_sha256') != digest or not check.get('evidence'):
                row['reason'] = 'missing or stale check'
            elif scoped and purpose == 'exact' and check.get('independent') is not True:
                row['reason'] = 'missing independent comparison with the source feature'
            elif spec.get('tolerance_record') is not None:
                # Consume the feature-tolerances assessor output verbatim. Its
                # exit code alone says nothing about the measured interval.
                receipt = check.get('assessor', {})
                comparison = _tolerance_result(
                    feature, spec, receipt, evidence=check.get('evidence'), cache=assessment_cache,
                )
                row.update(comparison=comparison,
                           state={'WITHIN': 'PASS', 'OUTSIDE': 'FAIL'}.get(comparison, 'OPEN'))
                if comparison == 'WITHIN':
                    row['geometry_action'] = 'RETAIN'
                elif comparison == 'OPEN':
                    row['reason'] = 'open assessment or missing or mismatched tolerance evidence'
            elif purpose == 'interface' and not check.get('measurement'):
                row['reason'] = 'missing interface measurement'
            else:
                row['state'] = check.get('result') if check.get('result') in ('PASS', 'FAIL') else 'OPEN'
            if check and (not scoped or row['state'] in ('PASS', 'FAIL')):
                row['check'] = check
            rows[feature] = row
        result['purposes'][purpose] = dict(state=feature_state(rows), features=rows)
    if scoped:
        result['omitted_features'] = omitted
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('job', type=Path)
    p.add_argument('--project-root', type=Path, help='Project containing a saved project-relative input')
    p.add_argument('--root', action='append', default=[], help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    try:
        roots = selected_roots(parse_roots(args.root), job=args.job, project=args.project_root)
        result = readiness(read_json(args.job), roots, job_path=args.job)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0 if result['state'] in {'SOURCE_READY', 'SOURCE_READY_NON_GEOMETRIC'} else 1
    except (OSError, ValueError, TypeError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


def completion_check(job_id, *, model, evidence, root_map=None, job_path=None,
                     project_root=None):
    """Return DONE only for source-bound final evidence and an applied improvement.

    Pins are {path: named-root or absolute runtime locator, sha256: digest}.
    Evidence rows bind job_id/model_sha256 and result=PASS. Improvement evidence
    adds applied=true, nonempty changed_files pins and passing verification rows.
    Checkpoints remain caller-owned regardless of the returned completion state.
    """
    if not isinstance(job_id,str) or not job_id.strip(): raise RecordError('Readable job identity required')
    roots = selected_roots(root_map, job=job_path, project=project_root)
    base = Path(job_path).resolve().parent if job_path is not None else None
    def pin_ok(pin):
        if not isinstance(pin,dict) or not re.fullmatch('[0-9a-f]{64}',str(pin.get('sha256',''))): return False
        try: return observe_file(resolve_source_locator(pin['path'],roots,base=base))['sha256']==pin['sha256']
        except (OSError,ValueError,KeyError): return False
    digest=model.get('sha256');checks=[{'name':'saved model hash','result':'PASS' if pin_ok(model) else 'FAIL'}]
    for name in ('source_geometry','metadata','persistence','cleanup','reusable_improvement'):
        row=evidence.get(name,{})
        passed=row.get('result')=='PASS' and row.get('job_id')==job_id and row.get('model_sha256')==digest
        if name=='reusable_improvement':
            files=row.get('changed_files',[]); tests=row.get('verification',[])
            passed=passed and row.get('applied') is True and bool(files) and all(pin_ok(p) for p in files) and bool(tests) and all(t.get('result')=='PASS' and t.get('name') for t in tests)
        checks.append({'name':name,'result':'PASS' if passed else 'FAIL'})
    return {'job_id':job_id,'state':'DONE' if all(c['result']=='PASS' for c in checks) else 'IN_PROGRESS',
            'checks':checks,'model_sha256':digest}


if __name__ == '__main__':
    sys.exit(main())
