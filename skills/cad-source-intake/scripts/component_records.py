#!/usr/bin/env python3
"""Source-readiness checks and append-only component action occurrences.

Data/output paths belong to the caller's component project. This module never
imports a CAD client, connects to a session or chooses a missing geometry value.
"""
import argparse
from decimal import Decimal, InvalidOperation
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys

try:
    from .part_index import read_json
    from .job_paths import parse_roots, rooted_path, selected_roots
except ImportError:
    from part_index import read_json
    from job_paths import parse_roots, rooted_path, selected_roots


class RecordError(ValueError):
    pass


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


def readiness(job, root_map=None, *, job_path=None):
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
    for feature in job['features']:
        if not isinstance(feature, dict):
            raise RecordError('Feature records must be objects')
        name = feature.get('name')
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise RecordError('Unique readable feature names are required')
        seen.add(name)
        if type(feature.get('required')) is not bool:
            raise RecordError('Feature required flag must be explicit: ' + name)
        source = feature.get('source')
        expected_hash = feature.get('source_sha256')
        value = feature.get('value')
        if value is None:
            if feature['required']:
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


def _tolerance_result(spec, receipt):
    """Bind the existing assessor's decision to its scalar or selected rule evidence.

    Validate inputs and scope only. The assessor owns signed fit and interval
    decisions. The feature digest covers the applicable rule configuration.
    """
    def text(value):
        return isinstance(value, str) and bool(value.strip())

    def decimal(value):
        if text(value):
            try:
                n = Decimal(value)
                if n.is_finite():
                    return n
            except InvalidOperation:
                pass
        return None

    def interval(bounds):
        if not isinstance(bounds, dict) or not bounds or bounds.keys() - {'lower', 'upper'}:
            return False
        for end in bounds.values():
            if (not isinstance(end, dict) or decimal(end.get('value')) is None or
                    type(end.get('inclusive')) is not bool):
                return False
        if len(bounds) == 2:
            lo, hi = bounds['lower'], bounds['upper']
            a, b = decimal(lo['value']), decimal(hi['value'])
            return a < b or (a == b and lo['inclusive'] and hi['inclusive'])
        return True

    record = spec['tolerance_record']
    if not isinstance(record, dict) or not isinstance(receipt, dict) or receipt.get('record') != record:
        return 'OPEN'
    assessment = receipt.get('assessment')
    if 'comparison' in receipt:
        if 'assessment' in receipt:
            return 'OPEN'
        status = receipt['comparison']
    elif isinstance(assessment, dict) and assessment.get('resolved') is True:
        status = assessment.get('status')
    else:
        return 'OPEN'
    if status not in ('WITHIN', 'OUTSIDE'):
        return 'OPEN'
    req = record.get('requirement', {})
    if not isinstance(req, dict):
        return 'OPEN'
    if assessment is None or assessment.get('basis') == 'record.requirement':
        obs = record.get('observation')
        if (req.get('state') != 'SPECIFIED' or not text(req.get('source')) or
                not interval(req.get('range')) or not isinstance(obs, dict) or
                not text(obs.get('source')) or decimal(obs.get('value')) is None or
                not text(record.get('unit')) or obs.get('unit') != record['unit']):
            return 'OPEN'
        return status

    # A configured rule can fill an undefined limit. An inline specification
    # or a provisional requirement takes precedence over external rules.
    rules = spec.get('tolerance_rules')
    selection = record.get('selection')
    measurement = record.get('measurement')
    if (req.get('state') not in ('UNDEFINED', None) or not isinstance(rules, list) or
            not isinstance(selection, dict) or not isinstance(measurement, dict) or
            not all(text(selection.get(k)) for k in ('feature', 'characteristic', 'material',
                                                      'quality', 'purpose', 'scale', 'unit')) or
            measurement.get('unit') != selection['unit'] or not text(measurement.get('source')) or
            assessment.get('selection') != selection or not text(assessment.get('rule_id'))):
        return 'OPEN'
    fit = measurement.get('type') == 'mating_fit'
    if (measurement.get('type') not in ('mating_fit', 'scalar') or
            fit != (selection['characteristic'] == 'mating_fit')):
        return 'OPEN'
    if fit and (not text(measurement.get('axis')) or assessment.get('axis') != measurement['axis'] or
                decimal(measurement.get('male')) is None):
        return 'OPEN'
    size = decimal(measurement.get('opening' if fit else 'size'))
    if (size is None or size <= 0 or assessment.get('size') != dict(
            value=str(size), unit=selection['unit'], basis='opening' if fit else 'measurement.size')):
        return 'OPEN'
    matches = []
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get('selection'), dict):
            return 'OPEN'
        if any(selection.get(k) != v for k, v in rule['selection'].items()):
            continue
        scope = rule.get('size_interval')
        if not interval(scope) or len(scope) != 2:
            return 'OPEN'
        lower, upper = scope['lower'], scope['upper']
        if ((size > decimal(lower['value']) or (lower['inclusive'] and size == decimal(lower['value'])))
                and (size < decimal(upper['value']) or (upper['inclusive'] and size == decimal(upper['value'])))):
            matches.append(rule)
    if len(matches) != 1:
        return 'OPEN'
    rule = matches[0]
    source = rule.get('source')
    if (rule.get('state') != 'SPECIFIED' or rule.get('id') != assessment['rule_id'] or
            rule['selection'] != selection or not isinstance(source, dict) or
            not all(text(source.get(k)) for k in ('id', 'title', 'revision', 'locator')) or
            assessment.get('source') != source or not interval(rule.get('range')) or
            assessment.get('range') != rule['range']):
        return 'OPEN'
    return status


def purpose_review(*, occurrence, domain, placement, representation, requirements,
                   revisions, checks):
    """Assess only the feature inventory declared by this occurrence's discipline.

    A per-check input digest binds the feature, purpose, source, pose and every
    geometry dependency. First call with empty checks to obtain the pending pins.
    """
    def named(value):
        if not isinstance(value, str) or not value.strip():
            raise RecordError('Expected a nonempty identifier')
        return value

    if not placement or not requirements:
        raise RecordError('Supply placement and feature inventory')
    if representation not in ('envelope', 'partial', 'detailed'):
        raise RecordError('Unknown representation')
    result = dict(occurrence=named(occurrence), domain=named(domain), placement=placement,
                  representation=representation, purposes={})
    for purpose, required in requirements.items():
        if purpose not in ('spatial', 'exact') or not isinstance(required, dict) or not required:
            raise RecordError('Supply a spatial or exact feature inventory')
        rows = {}
        for feature, spec in required.items():
            dependencies = spec['dependencies']
            if not isinstance(dependencies, list) or not dependencies:
                raise RecordError('Supply geometry and interface dependencies')
            pins = {named(k): revisions.get(k) for k in dependencies}
            contract = [occurrence, domain, placement, purpose, named(feature), spec, pins]
            digest = hashlib.sha256(json.dumps(contract, sort_keys=True, allow_nan=False).encode()).hexdigest()
            check = checks.get(purpose, {}).get(feature, {})
            row = dict(input_sha256=digest, revisions=pins, state='OPEN')
            if purpose == 'exact' and representation != 'detailed':
                row['reason'] = 'incomplete representation'
            elif not spec.get('source') or not all(pins.values()):
                row['reason'] = 'missing source or dependency'
            elif check.get('input_sha256') != digest or not check.get('evidence'):
                row['reason'] = 'missing or stale check'
            elif spec.get('tolerance_record') is not None:
                # Consume the feature-tolerances assessor output verbatim. Its
                # exit code alone says nothing about the measured interval.
                receipt = check.get('assessor', {})
                comparison = _tolerance_result(spec, receipt)
                row.update(comparison=comparison,
                           state={'WITHIN': 'PASS', 'OUTSIDE': 'FAIL'}.get(comparison, 'OPEN'))
                if comparison == 'WITHIN':
                    row['geometry_action'] = 'RETAIN'
                elif comparison == 'OPEN':
                    row['reason'] = 'open assessment or missing or mismatched tolerance evidence'
            else:
                row['state'] = check.get('result') if check.get('result') in ('PASS', 'FAIL') else 'OPEN'
            if check:
                row['check'] = check
            rows[feature] = row
        states = {row['state'] for row in rows.values()}
        state = 'FAIL' if 'FAIL' in states else ('OPEN' if 'OPEN' in states else 'PASS')
        result['purposes'][purpose] = dict(state=state, features=rows)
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
