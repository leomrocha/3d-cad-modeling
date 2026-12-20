"""Read-only comparison of assembly geometry, task order and access evidence."""

from fractions import Fraction
from hashlib import sha256
from itertools import combinations
from pathlib import Path
import json
import math

from part_index import parse_json
from sculta_ifc_recipe import label, number, vector
from service_clearance import _material_bounds, static_box_contact_dimension, translation_box_contact


ASSEMBLY_CHECK_REVISION = 3


def _nonnegative(value):
    if number(value) < 0:
        raise ValueError('Expected nonnegative measurement')
    return value


def _pair_inventory(directory):
    folder = Path(directory)
    data = (folder / 'static.json').read_bytes()
    report = parse_json(data.decode('utf-8'))
    digest = sha256((folder / 'assembly.ifc').read_bytes()).hexdigest()
    if digest != report['input_sha256']['assembly.ifc']:
        raise ValueError('Static report belongs to a different IFC revision')
    names = {label(item['global_id']): label(item['occurrence']) for item in report['bom']}
    size = len(names)
    if size != len(report['bom']) or size != report['occurrence_count'] or not size:
        raise ValueError('Incomplete or ambiguous occurrence inventory')
    pairs = {}
    for pair in report['pairs']:
        left, right = pair['left_id'], pair['right_id']
        key = tuple(sorted((left, right)))
        if left == right or key in pairs:
            raise ValueError('Invalid or duplicate occurrence pair')
        if names.get(left) != label(pair['left']) or names.get(right) != label(pair['right']):
            raise ValueError('Pair disagrees with occurrence identity')
        area = math.fsum(_nonnegative(face['area_mm2']) for face in pair['faces'])
        pairs[key] = (area, _nonnegative(pair['overlap_mm3']))
    if len(pairs) != report['pair_count'] or len(pairs) != size * (size - 1) // 2:
        raise ValueError('Incomplete pair coverage')
    pins = dict(ifc_sha256=digest, report_sha256=sha256(data).hexdigest(),
                occurrence_count=size, pair_count=len(pairs), issues=report['issues'],
                outcome=report['outcome'], geometry_basis=report.get('geometry_basis'),
                tolerance_mm=report.get('tolerance_mm'))
    return names, pairs, pins


def pair_changes(*, baseline, candidate, area_resolution_mm2, occurrence_map=None):
    """Use GlobalIds unless the caller supplies an explicit replacement mapping."""
    threshold = _nonnegative(area_resolution_mm2)
    before, old, a = _pair_inventory(baseline)
    after, new, b = _pair_inventory(candidate)
    if (a['geometry_basis'], a['tolerance_mm']) != (b['geometry_basis'], b['tolerance_mm']):
        raise ValueError('Different geometry basis or numerical settings')
    mapping = {} if occurrence_map is None else occurrence_map
    if not mapping.keys() <= before.keys() or not set(mapping.values()) <= after.keys():
        raise ValueError('Unknown mapped occurrence')
    ids = {gid: mapping.get(gid, gid) for gid in before}
    if len(set(ids.values())) != len(ids):
        raise ValueError('Ambiguous occurrence mapping')
    original = {tuple(sorted(ids[gid] for gid in key)): v for key, v in old.items()}
    changed, overlaps, lost = [], [], []
    for key in sorted(new):
        area, volume = new[key]
        if volume:
            overlaps.append(dict(pair=key, overlap_mm3=volume))
        if key in original:
            prior, old_volume = original[key]
            if abs(area - prior) > threshold or old_volume != volume:
                changed.append(dict(pair=key, before_mm2=prior, after_mm2=area,
                                    delta_mm2=area - prior, before_mm3=old_volume, after_mm3=volume))
            if prior > threshold >= area:
                lost.append(key)
    return dict(baseline=a, candidate=b, occurrence_map=ids, before=before, after=after,
                area_resolution_mm2=threshold, changed=changed, lost_contact=lost, overlaps=overlaps,
                missing_pairs=sorted(original.keys() - new.keys()),
                new_pairs=sorted(new.keys() - original.keys()))


def _ids(values):
    if not isinstance(values, list) or len({label(v) for v in values}) != len(values):
        raise ValueError('Supply unique IDs')
    return values


def _ancestors(tasks):
    ancestors = {}
    for task in tasks:
        name = label(task['id'])
        parents = set(_ids(task['after']))
        if name in ancestors or not parents <= ancestors.keys():
            raise ValueError(f'Provide unique tasks in dependency order at {name}')
        ancestors[name] = parents.union(*(ancestors[parent] for parent in parents))
    return ancestors


def sequence(*, unit, occurrences, initial, tasks, joints, checkpoint=None, stop_after=None, **physical):
    """Replay translations of identified boxes and check causal lock dependencies.

    A blocking candidate describes the prescribed trial path. Preserve the rest
    of the nominal sequence for diagnosis without certifying physical motion.
    """
    if physical:
        return _physical_sequence(unit=unit, occurrences=occurrences, initial=initial, tasks=tasks,
                                  joints=joints, checkpoint=checkpoint, stop_after=stop_after, **physical)
    if not tasks or not occurrences:
        raise ValueError('Supply a task sequence and occurrence inventory')
    ancestors = _ancestors(tasks)
    rows = {task['id']: task for task in tasks}
    if stop_after is not None and stop_after not in rows:
        raise ValueError('Unknown checkpoint task')
    job = [unit, occurrences, initial, tasks, joints]

    def fingerprint(value):
        return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()

    active = {part: occurrences[part]['bounds'] for part in _ids(initial)}
    permanent, temporary = set(), set()
    for part, spec in occurrences.items():
        kind = spec['kind']
        if kind not in ('permanent', 'aid', 'tool'):
            raise ValueError(f'Unknown role for {part}')
        (permanent if kind == 'permanent' else temporary).add(label(part))
        static_box_contact_dimension(spec['bounds'], spec['bounds'])
    issues, stages, history, placements, releases = [], [], {}, {}, {}

    def issue(task, reason, **details):
        issues.append(dict(task=task, reason=reason, **details))

    def depends(task, prior):
        if prior not in ancestors.get(task, set()):
            issue(task, 'missing prerequisite', prerequisite=prior)

    start = 0
    if checkpoint is not None:
        payload = checkpoint['state']
        if (checkpoint['sha256'] != fingerprint(payload) or
                payload['job_sha256'] != fingerprint(job)):
            raise ValueError('Changed checkpoint or task input')
        stages, issues = list(payload['stages']), list(payload['issues'])
        start = len(stages)
        if not start or [r['task'] for r in stages] != list(rows)[:start]:
            raise ValueError('Checkpoint is not a task prefix')
        placements, releases = dict(payload['placements']), dict(payload['releases'])
        history = {r['task']: set(r['active']) for r in stages}
        active = dict(stages[-1]['bounds'])
        if stop_after in history:
            raise ValueError('Checkpoint already passed the requested stop')
    # Derive the pose history from the original prefix, including tools that
    # started in the assembly. The release dependency must cover every work
    # operation on that tool even when a caller omits one from "requires".
    tool_ids = {name for name in temporary if occurrences[name]['kind'] == 'tool'}
    tool_work = {part: [row['id'] for row in tasks
                        if row.get('part') == part and row['action'] == 'work']
                 for part in tool_ids}
    last_motion = {}
    work_at_pose = {part: [] for part in tool_ids}
    for index, task in enumerate(tasks):
        key, action = task['id'], task['action']
        part = task.get('part')
        if part in tool_ids:
            if index >= start:
                # Placement dependencies are checked below for all occurrences.
                if action in ('work', 'move', 'withdraw') and part in last_motion:
                    depends(key, last_motion[part])
                if action == 'move':
                    for work in work_at_pose[part]:
                        depends(key, work)
                if action in ('release', 'withdraw'):
                    for work in tool_work[part]:
                        if action == 'release' and work in task['requires']:
                            continue  # the release check below already checks this edge
                        depends(key, work)
            if action == 'work':
                work_at_pose[part].append(key)
            if action in ('place', 'move'):
                work_at_pose[part].clear()
            if action == 'move':
                last_motion[part] = key
        if index < start:
            continue
        if action in ('place', 'move', 'withdraw'):
            if action == 'place':
                if part in active or part in placements:
                    raise ValueError(f'Duplicate placement at {key}')
                active[part] = occurrences[part]['bounds']
                placements[part] = key
            if part not in active:
                raise ValueError(f'Missing moving occurrence at {key}')
            if action != 'place' and part in placements:
                depends(key, placements[part])
            if action == 'withdraw':
                if part not in temporary:
                    raise ValueError('Only transient occurrences may leave')
                depends(key, releases.get(part))
            delta = vector(task['translation'], 3)
            permitted = set(_ids(task.get('allow_boundary', [])))
            if not permitted <= active.keys() - {part}:
                raise ValueError('Unknown boundary contact')
            for obstacle in sorted(active.keys() - {part}):
                hit = translation_box_contact(active[part], active[obstacle], delta)
                if hit['result'] == 'DISJOINT_BOUNDS':
                    continue
                if hit['result'] == 'BOUNDARY_ONLY' and obstacle in permitted:
                    continue
                issue(key, 'check swept candidate', moving=part, obstacle=obstacle, **hit)
            active[part] = [[x + dx for x, dx in zip(p, delta)] for p in active[part]]
            if action == 'withdraw':
                del active[part]
        elif action == 'release':
            if part not in active or part not in temporary or part in releases:
                raise ValueError('Invalid release')
            if part in placements:
                depends(key, placements[part])
            required = _ids(task['requires'])
            if not required:
                issue(key, 'missing release prerequisites')
            for prior in required:
                depends(key, prior)
            releases[part] = key
        elif action not in ('engage', 'lock', 'work', 'close'):
            raise ValueError(f'Unsupported task {action}')
        if action in ('work', 'engage', 'lock') and part is not None:
            if part not in active or part in releases:
                issue(key, 'part unavailable', part=part)
            if part in placements:
                depends(key, placements[part])
        for contact in task.get('contacts', []):
            left, right = contact['pair']
            if left == right or left not in active or right not in active:
                issue(key, 'missing contact participants', pair=contact['pair'])
                continue
            if type(contact['dimension']) is not int or contact['dimension'] not in (0, 1, 2):
                raise ValueError('Specify point, edge or face contact')
            dimension = static_box_contact_dimension(active[left], active[right])['dimension']
            if dimension != contact['dimension']:
                issue(key, 'contact mismatch', observed=dimension, expected=contact)
        history[key] = set(active)
        stages.append(dict(task=key, active=sorted(active), bounds=active.copy()))
        if key == stop_after:
            payload = dict(job_sha256=fingerprint(job), stages=stages, issues=issues,
                           placements=placements, releases=releases)
            return dict(unit=label(unit), checkpoint=dict(state=payload, sha256=fingerprint(payload)))

    unresolved = []
    for joint, spec in joints.items():
        engage, lock = spec['engage'], spec.get('lock')
        members = set(_ids(spec['participants']))
        prior = len(issues)
        if len(members) < 2 or not members <= permanent:
            issue(engage, 'joint participants', joint=joint)
        for task_id, action in [(engage, 'engage'), (lock, 'lock')]:
            row = rows.get(task_id, {})
            if (row.get('action') != action or row.get('joint') != joint or
                    set(_ids(row.get('participants', []))) != members or
                    not members <= history.get(task_id, set())):
                issue(task_id, 'missing joint operation', joint=joint)
        depends(lock, engage)
        for part in members:
            if part in placements:
                depends(engage, placements[part])
        restraint = spec.get('locking_part')
        if restraint is None:
            if not spec.get('integral_evidence') or rows.get(lock, {}).get('part') is not None:
                issue(lock, 'missing integral restraint evidence', joint=joint)
        elif (restraint not in permanent or restraint not in placements or
              rows.get(lock, {}).get('part') != restraint or restraint not in history.get(lock, set())):
            issue(lock, 'unrelated lock occurrence', joint=joint)
        else:
            depends(placements[restraint], engage)
            depends(lock, placements[restraint])
        for end in _ids(spec['closures']):
            if rows.get(end, {}).get('action') not in ('close', 'release'):
                issue(end, 'expected access closure or release')
            depends(end, lock)
            for exit_id in _ids(spec.get('withdrawals', [])):
                if rows.get(exit_id, {}).get('action') != 'withdraw':
                    issue(end, 'expected withdrawal', withdrawal=exit_id)
                depends(end, exit_id)
        if len(issues) != prior:
            unresolved.append(joint)
    return dict(unit=label(unit), stages=stages, issues=issues, unresolved_locks=unresolved,
                absent_permanent=sorted(permanent - active.keys()),
                remaining_transients=sorted(temporary & active.keys()))


def _combine(rows):
    states = {row['result'] for row in rows}
    return 'FAIL' if 'FAIL' in states else 'OPEN' if 'OPEN' in states else 'PASS'


def _pin(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _step_pins(unit, occurrences):
    """Check all STEP revisions before reusing earlier physical states."""
    from operation_catalogue import file_digest

    for name, row in occurrences.items():
        if row.get('geometry') != 'step':
            continue
        if unit != 'mm':
            return dict(result='OPEN', occurrence=name, reason='STEP readback requires millimetres')
        try:
            pin = row['step']
            if file_digest(pin['path']) != pin['sha256']:
                raise ValueError('STEP digest differs from its revision')
        except (KeyError, OSError, TypeError, ValueError) as error:
            return dict(result='OPEN', occurrence=name, reason=str(error))
    return None


def _box_geometry(occurrence, offset):
    boxes = occurrence.get('boxes', [])
    if occurrence.get('geometry') == 'boxes':
        for box in boxes:
            _material_bounds(box)
    return [[[a+b for a,b in zip(point, offset, strict=True)] for point in box] for box in boxes]


def _geometry_ready(occurrence):
    return bool(occurrence.get('revision') and occurrence.get('frame') and occurrence.get('source'))


def _geometry_inventory_issue(occurrences):
    if not occurrences:
        return dict(result='OPEN', reason='missing assembly geometry inventory')
    for name, row in occurrences.items():
        kind = row.get('geometry')
        if not (_geometry_ready(row) and (
                kind == 'step' or kind in ('boxes', 'enclosure') and row.get('boxes'))):
            return dict(result='OPEN', occurrence=name, reason='missing occurrence geometry evidence')
        if kind == 'boxes':
            try:
                for box in row['boxes']:
                    _material_bounds(box)
            except (TypeError, ValueError) as error:
                return dict(result='OPEN', occurrence=name, reason=str(error))
    return None


def _coverage_source(coverage):
    return isinstance(coverage, str) and bool(coverage.strip())


def _add_uncertainty(*values):
    total = sum(map(Fraction, values))
    rounded = float(total)
    return math.nextafter(rounded, math.inf) if rounded < total else rounded


def _translation_pair(occurrences, pair, offsets, relative, options, allow_boundary=False):
    from joint_review import _read_step
    from finite_solid_contact import translated_solid_clearance
    from service_clearance import bounded_translation

    main, other = pair
    first, second = occurrences[main], occurrences[other]
    common = dict(required_gap=options['required_gap'], uncertainty=options['uncertainty'])
    report = dict(pair=list(pair), source_revisions=[first.get('revision'), second.get('revision')],
                  relative_displacement=relative, **common)
    if (not all(map(_geometry_ready, (first, second))) or first['frame'] != second['frame']
            or any(row.get('geometry') not in ('boxes', 'enclosure', 'step') for row in (first, second))):
        return dict(report, result='OPEN', reason='missing geometry or common frame')

    preliminary = None
    try:
        boxes = [_box_geometry(row, offsets[name]) for row, name in ((first, main), (second, other))]
        exact = first['geometry'] == second['geometry'] == 'boxes'
        if all(boxes):
            preliminary = bounded_translation(*boxes, relative, exact=exact,
                                              allow_boundary=allow_boundary, **common)
            if preliminary['result'] != 'OPEN':
                return dict(report, **preliminary)
    except ValueError as error:
        return dict(report, result='OPEN', reason=str(error))
    if (first['geometry'] == second['geometry'] == 'step'
            and options.get('solid_controls') is not None and options.get('fractions') is not None):
        try:
            return dict(report, **translated_solid_clearance(
                _read_step(first['step']).wrapped, _read_step(second['step']).wrapped,
                displacement=relative, fractions=options['fractions'],
                controls=options['solid_controls'], moving_offset=offsets[main],
                fixed_offset=offsets[other], **common))
        except (ValueError, KeyError, OSError, RuntimeError, ImportError) as error:
            return dict(report, result='OPEN', reason=str(error))
    return dict(report, **(preliminary or dict(result='OPEN', reason='no compatible continuous method')))


def motion_review(*, unit, occurrences, motions, required_gap, uncertainty, coverage,
                  solid_controls=None, fractions=None, position_uncertainty=None):
    """Check declared states with conservative envelopes and relative travel bounds."""
    from itertools import combinations
    from service_clearance import sampled_rotation_clearance, swept_box_containment

    label(unit)
    if required_gap is None or uncertainty is None or not _coverage_source(coverage):
        return dict(unit=unit, coverage=coverage, result='OPEN', stages=[],
                    reason='missing gap, uncertainty or motion coverage source')
    _nonnegative(required_gap)
    _nonnegative(uncertainty)
    if not occurrences or not motions:
        raise ValueError('Supply occurrences and motion states')
    offsets = {name: vector(row.get('offset', [0, 0, 0]), 3) for name, row in occurrences.items()}
    errors = {name: _nonnegative((position_uncertainty or {}).get(name, 0)) for name in occurrences}
    options = dict(required_gap=required_gap, uncertainty=uncertainty,
                   solid_controls=solid_controls, fractions=fractions)
    records = []
    reservations = set()
    stale = _step_pins(unit, occurrences)
    if stale:
        return dict(stale, unit=unit, coverage=coverage, stages=[])
    for index, motion in enumerate(motions):
        name, kind = label(motion['id']), motion['kind']
        if name in reservations:
            raise ValueError('Supply unique motion IDs')
        reservations.add(name)
        rows = []
        if kind == 'translation':
            travel = {key: vector(value, 3) for key, value in motion['displacements'].items()}
            if not travel or not travel.keys() <= occurrences.keys():
                raise ValueError('Supply displacement for each moving occurrence')
            permitted = {frozenset(pair) for pair in motion.get('allow_boundary', [])}
            if any(len(pair) != 2 or not pair <= occurrences.keys() for pair in permitted):
                raise ValueError('Supply boundary-contact pairs from the motion inventory')
            for left, right in combinations(sorted(occurrences), 2):
                if left in travel or right in travel:
                    delta = [a-b for a,b in zip(travel.get(left, [0, 0, 0]),
                                                travel.get(right, [0, 0, 0]))]
                    working_error = _add_uncertainty(errors[left], errors[right], uncertainty)
                    row = _translation_pair(occurrences, (left,right), offsets, delta,
                                            dict(options, uncertainty=working_error),
                                            frozenset((left,right)) in permitted)
                    rows.append(row)
            for key, zone in motion.get('free_space', {}).items():
                if key not in travel:
                    raise ValueError('Free space requires a moving occurrence')
                occurrence = occurrences[key]
                try:
                    boxes = _box_geometry(occurrence, offsets[key])
                    if not (_geometry_ready(occurrence)
                            and occurrence.get('geometry') in ('boxes', 'enclosure', 'step')
                            and boxes and zone.get('source') and zone.get('revision')
                            and zone.get('frame') == occurrence['frame'] and zone.get('boxes')):
                        raise ValueError('free space evidence incomplete')
                    witness = swept_box_containment(
                        boxes, zone['boxes'], travel[key], required_gap=required_gap,
                        uncertainty=_add_uncertainty(errors[key], uncertainty))
                    rows.append(dict(occurrence=key, free_space_revision=zone['revision'], **witness))
                except ValueError as error:
                    rows.append(dict(occurrence=key, result='OPEN', reason=str(error)))
            for key, delta in travel.items():
                offsets[key] = [a+b for a,b in zip(offsets[key], delta)]
                errors[key] = _add_uncertainty(errors[key], uncertainty)
        elif kind == 'fixed-axis-rotation':
            moving, fixed = motion['pair']
            if (moving == fixed or moving not in occurrences or fixed not in occurrences):
                raise ValueError('Supply two different rotation occurrences')
            if (len(occurrences) == 2 and motion.get('source') and motion.get('fixed_obstacle') is True
                    and motion.get('pivot') is not None and motion.get('axis') is not None
                    and motion.get('radius_bound') is not None and motion.get('angle_limits_deg') is not None
                    and motion.get('sample_error_bound') is not None and motion.get('samples')
                    and all(_geometry_ready(occurrences[key]) for key in (moving, fixed))
                    and occurrences[moving]['frame'] == occurrences[fixed]['frame']):
                vector(motion['pivot'], 3)
                if math.hypot(*vector(motion['axis'], 3)) == 0:
                    raise ValueError('Supply a nonzero rotation axis')
                samples = motion['samples']
                if [samples[0][0], samples[-1][0]] != motion['angle_limits_deg']:
                    raise ValueError('Rotation samples must cover both supplied path limits')
                sample_error = _nonnegative(motion['sample_error_bound'])
                working_error = _add_uncertainty(errors[moving], errors[fixed], uncertainty, sample_error)
                rotation = sampled_rotation_clearance(
                    samples, radius_bound=motion['radius_bound'],
                    gap_error_bound=working_error, required_reserve=required_gap)
                violating = next((angle for angle, gap in samples
                                  if Fraction(gap) + Fraction(working_error)
                                  < Fraction(required_gap)), None)
                result = 'FAIL' if violating is not None else (
                    'PASS' if rotation['result'] == 'PASS_CONTINUOUS_RESERVE' else 'OPEN')
                rows.append(dict(pair=[moving, fixed], result=result, bound=rotation,
                                 limiting_angles_deg=[violating, violating] if violating is not None
                                 else rotation['limiting_angles_deg']))
            else:
                rows.append(dict(pair=[moving, fixed], result='OPEN',
                                 reason='missing fixed-axis or obstacle evidence'))
        else:
            rows.append(dict(result='OPEN', reason='motion requires a continuous relative bound', kind=kind))
        if not rows:
            rows.append(dict(result='OPEN', reason='missing motion or coverage evidence'))
        result = _combine(rows)
        records.append(dict(id=name, kind=kind, result=result, witnesses=rows))
        if result != 'PASS':
            break
        if kind != 'translation' and index + 1 < len(motions):
            records.append(dict(id=name, result='OPEN', witnesses=[
                dict(result='OPEN', reason='supply a separate reviewed pose after this motion')]))
            break
    return dict(unit=unit, coverage=coverage, result=_combine(records), stages=records)


def fit_review(*, unit, occurrences, required_gap, uncertainty, coverage,
               clash_list=False, solid_controls=None):
    """Stop a fit query at one proven obstruction or review every pair."""
    from itertools import combinations

    label(unit)
    _nonnegative(required_gap)
    _nonnegative(uncertainty)
    offsets = {name: vector(row.get('offset', [0, 0, 0]), 3) for name, row in occurrences.items()}
    settings = dict(required_gap=required_gap, uncertainty=uncertainty,
                    solid_controls=solid_controls, fractions=[0, 1])
    rows = []
    for pair in combinations(sorted(occurrences), 2):
        stale = _step_pins(unit, {name: occurrences[name] for name in pair})
        hit = dict(stale, pair=list(pair)) if stale else _translation_pair(
            occurrences, pair, offsets, [0, 0, 0], settings)
        rows.append(hit)
        if hit['result'] == 'FAIL' and not clash_list:
            break
    verdict = _combine(rows)
    if verdict == 'PASS' and (not _coverage_source(coverage) or not rows):
        verdict = 'OPEN'
    return dict(result=verdict, unit=unit, coverage=coverage, pairs=rows,
                checked_pairs=len(rows), full_order_trials=0)


def _task_graph(tasks):
    from graphlib import CycleError, TopologicalSorter

    ids = _ids([task['id'] for task in tasks])
    if not ids:
        raise ValueError('Supply one or more task definitions')
    rows = {task['id']: task for task in tasks}
    if any('after' not in task for task in tasks):
        return rows, {}, dict(result='OPEN', reason='missing task prerequisites')
    predecessors = {name: set(_ids(rows[name]['after'])) for name in ids}
    missing = sorted(set.union(*predecessors.values()) - rows.keys())
    if missing:
        return rows, predecessors, dict(result='OPEN', reason='unknown prerequisite tasks', tasks=missing)
    try:
        TopologicalSorter(predecessors).prepare()
    except CycleError as error:
        return rows, predecessors, dict(result='FAIL', reason='prerequisite cycle', cycle=error.args[1])
    return rows, predecessors, None


def _joint_evidence(joints, rows, occurrences):
    for key, task in rows.items():
        action = task.get('action')
        if action in ('engage', 'lock'):
            joint = task.get('joint')
            if joint not in joints or joints[joint].get(action) != key:
                return dict(result='OPEN', reason='task lacks matching joint evidence', task=key, joint=joint)
    for name, joint in joints.items():
        participants = set(_ids(joint.get('participants', [])))
        if len(participants) < 2 or not participants <= occurrences.keys():
            return dict(result='OPEN', reason='joint lacks verified participant identities', joint=name)
        for action in ('engage', 'lock'):
            task = rows.get(joint.get(action), {})
            if (task.get('action') != action or task.get('joint') != name
                    or set(_ids(task.get('participants', []))) != participants):
                return dict(result='OPEN', reason='joint task identity or participants differ', joint=name)
        if any(rows.get(key, {}).get('action') != 'withdraw'
               for key in _ids(joint.get('withdrawals', []))):
            return dict(result='OPEN', reason='missing or invalid withdrawal task', joint=name)
        if any(rows.get(key, {}).get('action') not in ('close', 'release', 'place')
               for key in _ids(joint.get('closures', []))):
            return dict(result='OPEN', reason='missing or invalid closure task', joint=name)
    return None


def _check_order_constraints(order, rows, predecessors, joints):
    if set(_ids(order)) != rows.keys():
        return dict(result='FAIL', reason='order must cover the selected tasks exactly once')
    rank = {key: i for i, key in enumerate(order)}
    for name in order:
        missing = sorted(key for key in predecessors[name] if rank[key] >= rank[name])
        if missing:
            return dict(result='FAIL', reason='prerequisite precedes task', task=name, prerequisites=missing)
    for name, joint in joints.items():
        engage, lock = joint['engage'], joint['lock']
        if rank[engage] >= rank[lock]:
            return dict(result='FAIL', reason='engagement precedes lock', joint=name)
        for closure in _ids(joint.get('closures', [])):
            entries = [lock, *joint.get('withdrawals', [])]
            if any(rank[key] >= rank[closure] for key in entries):
                return dict(result='FAIL', reason='closure precedes lock or withdrawal', joint=name)
    return None


def _task_duration(task, previous, objective):
    if objective != 'duration_s':
        return None
    value = task.get('duration_by_previous_s', {}).get(previous, task.get('duration_s'))
    return _nonnegative(value) if value is not None else None


def _task_constraints(task, occurrences):
    """Validate the evidence required before deciding access and support."""
    if not task.get('constraints_source') or any(
            field not in task for field in ('requires_active', 'requires_absent', 'tools', 'supports')):
        raise ValueError('task constraints evidence is incomplete')
    present = set(_ids(task['requires_active']))
    absent = set(_ids(task['requires_absent']))
    tools = set(_ids(task['tools']))
    support = task['supports']
    if ((present | tools) & absent or not (present | absent | tools) <= occurrences.keys()
            or any(occurrences[name].get('kind') != 'tool' for name in tools)):
        raise ValueError('task refers to an unknown or incompatible constraint')
    supports = set()
    for item in support:
        name = item['occurrence']
        if item.get('state') != 'fixed':
            raise ValueError(f'Support {name} requires the fixed state')
        if (name not in occurrences or not item.get('source')
                or item.get('revision') != occurrences[name].get('revision')
                or not _geometry_ready(occurrences[name]) or name in absent):
            raise ValueError('support state lacks current evidence')
        supports.add(name)
    return present | supports, absent, tools, supports


def _sequence_state(order, rows, occurrences, constraints, position_uncertainty):
    """Assess one task's prescribed geometry and prerequisite physical state."""
    unit, active, released, task, prefix = constraints
    key, action, occurrence = task['id'], task.get('action'), task.get('part')
    row = dict(task=key, action=action, order=order, prefix=prefix, occurrence=occurrence)
    try:
        present, absent, tools, supports = _task_constraints(task, occurrences)
    except (ValueError, KeyError, TypeError) as error:
        return dict(row, result='OPEN', reason=str(error))

    missing = sorted(((present | tools) - active.keys()) | ((tools | supports) & released))
    blocked = sorted(absent & active.keys())
    row.update(required_active=sorted(present), required_absent=sorted(absent),
               tools=sorted(tools), supports=task['supports'], constraints_source=task['constraints_source'])
    if missing or blocked:
        return dict(row, result='FAIL', reason='physical access or support constraint',
                    missing=missing, blocked=blocked)
    if action not in ('place', 'move', 'seat', 'withdraw', 'release', 'engage', 'lock', 'work', 'close'):
        return dict(row, result='OPEN', reason='unsupported operation')
    needs_part = action in ('place', 'move', 'seat', 'withdraw', 'release')
    if (needs_part or occurrence is not None) and occurrence not in occurrences:
        return dict(row, result='OPEN', reason='missing task occurrence')
    if occurrence is not None and occurrence not in active and action != 'place':
        return dict(row, result='FAIL', reason='task occurrence unavailable')
    if action == 'place' and occurrence in active:
        return dict(row, result='FAIL', reason='occurrence already placed')
    if action == 'withdraw' and occurrence not in released:
        return dict(row, result='FAIL', reason='withdrawal requires release')
    if action == 'release':
        if occurrences[occurrence].get('kind') not in ('tool', 'aid') or occurrence in released:
            return dict(row, result='FAIL', reason='release requires one active transient')
        if any((rows[name].get('part') == occurrence and rows[name].get('action') == 'work')
               or occurrence in rows[name].get('tools', []) for name in order[len(prefix):]):
            return dict(row, result='FAIL', reason='tool still has scheduled work')
    elif occurrence in released and action != 'withdraw':
        return dict(row, result='FAIL', reason='released occurrence cannot perform work')

    moving = action in ('place', 'move', 'seat', 'withdraw')
    motion = task.get('motion')
    if moving or motion is not None:
        if not motion or any(field not in motion for field in ('required_gap', 'uncertainty', 'coverage')):
            return dict(row, result='OPEN', reason='task requires a motion and clearance evidence')
        if motion.get('kind') != 'translation':
            return dict(row, result='OPEN', reason='sequence requires a verified terminal pose for this motion')
        params = dict(motion)
        required = {field: params.pop(field) for field in ('required_gap', 'uncertainty', 'coverage')}
        for field in ('solid_controls', 'fractions'):
            if field in params:
                required[field] = params.pop(field)
        displacements = params.get('displacements', {})
        current = dict(active)
        if action == 'place':
            current[occurrence] = occurrences[occurrence]
        if (moving and occurrence not in displacements or not displacements
                or not displacements.keys() <= current.keys()):
            return dict(row, result='OPEN', reason='task motion omits its moving occurrence or initial pose')
        displacements = {name: vector(delta, 3) for name, delta in displacements.items()}
        if action == 'withdraw' and not any(displacements[occurrence]):
            return dict(row, result='FAIL', reason='withdrawal requires a nonzero translation')
        moving_supports = sorted(name for name in supports if any(displacements.get(name, [])))
        if moving_supports:
            return dict(row, result='FAIL', reason='fixed support moves during task', moving_supports=moving_supports)
        check = motion_review(unit=unit, occurrences=current, motions=[dict(params, id=key)],
                              position_uncertainty=position_uncertainty, **required)
        row['motion'] = check['stages'][0] if check['stages'] else check
        if check['result'] != 'PASS':
            return dict(row, result=check['result'], reason='task motion clearance')
        if len(current) == 1 and not params.get('free_space'):
            return dict(row, result='OPEN', reason='standalone motion needs reviewed free space')

    if action == 'seat':
        seating = task.get('seat_contact')
        if not seating or not seating.get('source') or seating.get('dimension') not in (0, 1, 2):
            return dict(row, result='OPEN', reason='missing seating contact evidence')
        fixed = seating['with']
        if fixed not in active or fixed == occurrence:
            return dict(row, result='FAIL', reason='seat contact occurrence unavailable')
        if any(active[item].get('geometry') != 'boxes' for item in (occurrence, fixed)):
            return dict(row, result='OPEN', reason='seating contact requires verified contact geometry')
        if (motion['uncertainty'] != 0 or position_uncertainty.get(occurrence, 0)
                or position_uncertainty.get(fixed, 0)):
            return dict(row, result='OPEN', reason='seating contact dimension unresolved under uncertainty')
        positions = {}
        for item in (occurrence, fixed):
            offset = active[item].get('offset', [0, 0, 0])
            total = [a+b for a,b in zip(offset, motion['displacements'].get(item, [0, 0, 0]))]
            positions[item] = _box_geometry(active[item], total)
        dimensions = [static_box_contact_dimension(left, right)['dimension']
                      for left in positions[occurrence] for right in positions[fixed]]
        actual = max((value for value in dimensions if value is not None), default=None)
        row['seat_contact'] = dict(seating, observed_dimension=actual)
        if actual != seating['dimension']:
            return dict(row, result='FAIL', reason='seating contact dimension differs')
    return dict(row, result='PASS')


def _physical_sequence(*, unit, occurrences, initial, tasks, joints, order, coverage,
                       checkpoint=None, stop_after=None, objective=None):
    """Replay one order and stop before the first unverified state transition."""
    label(unit)
    if objective not in (None, 'duration_s'):
        raise ValueError('Use the duration_s objective for comparable task durations')
    job = _pin(dict(unit=unit, occurrences=occurrences, initial=initial, tasks=tasks,
                    joints=joints, order=order, coverage=coverage, objective=objective,
                    check_revision=ASSEMBLY_CHECK_REVISION))
    if checkpoint is not None:
        state = checkpoint['state']
        if checkpoint['sha256'] != _pin(state) or state['job_sha256'] != job:
            raise ValueError('Changed checkpoint, job or order')
    rows, predecessors, fault = _task_graph(tasks)
    envelope = dict(unit=unit, order=order, coverage=coverage, stages=[])
    if fault:
        return dict(envelope, **fault)
    stale = _step_pins(unit, occurrences)
    if stale:
        if checkpoint is not None:
            raise ValueError(f'Cannot resume physical sequence with stale geometry: {stale["occurrence"]}')
        return dict(envelope, **stale)
    problem = (_joint_evidence(joints, rows, occurrences)
               or _check_order_constraints(order, rows, predecessors, joints))
    if problem:
        return dict(envelope, **problem)
    if not _coverage_source(coverage):
        return dict(envelope, result='OPEN', reason='missing assembly coverage source')
    geometry_issue = _geometry_inventory_issue(occurrences)
    if geometry_issue:
        return dict(envelope, **geometry_issue)
    if any(row.get('kind') not in ('permanent', 'aid', 'tool') for row in occurrences.values()):
        return dict(envelope, result='OPEN', reason='missing occurrence role')
    if stop_after is not None and stop_after not in rows:
        raise ValueError('Unknown checkpoint task')
    if not set(_ids(initial)) <= occurrences.keys():
        raise ValueError('Initial occurrences must be present in the inventory')

    active = {name: occurrences[name] for name in initial}
    released, stages = set(), []
    position_uncertainty = {}
    if checkpoint is not None:
        prefix = state['prefix']
        if (not prefix or prefix != order[:len(prefix)] or stop_after in prefix
                or [stage['task'] for stage in state['stages']] != prefix
                or any(stage['result'] != 'PASS' for stage in state['stages'])):
            raise ValueError('Invalid verified task prefix')
        stages = list(state['stages'])
        active = {name: dict(occurrences[name], offset=offset)
                  for name, offset in state['offsets'].items()}
        released = set(state['released'])
        position_uncertainty = dict(state['position_uncertainty'])
        initial_checks = state['initial_checks']
    else:
        offsets = {name: vector(row.get('offset', [0, 0, 0]), 3) for name, row in active.items()}
        first_motion = rows[order[0]].get('motion') or {}
        settings = dict(required_gap=0, uncertainty=0, solid_controls=first_motion.get('solid_controls'),
                        fractions=[0, 1])
        initial_checks = [_translation_pair(active, pair, offsets, [0, 0, 0], settings, allow_boundary=True)
                          for pair in combinations(sorted(active), 2)]
    envelope['initial_checks'] = initial_checks
    initial_verdict = _combine(initial_checks)
    if initial_verdict != 'PASS':
        return dict(envelope, result=initial_verdict, reason='initial assembly geometry')

    for index in range(len(stages), len(order)):
        name = order[index]
        task = rows[name]
        action, occurrence = task.get('action'), task.get('part')
        prefix = order[:index+1]
        stage = _sequence_state(order, rows, occurrences,
                                (unit, active, released, task, prefix), position_uncertainty)
        stages.append(stage)
        if stage['result'] != 'PASS':
            witness = next((row for row in stage.get('motion', {}).get('witnesses', [])
                            if row['result'] == stage['result']), None)
            limit = dict(limiting_witness=witness) if witness is not None else {}
            return dict(envelope, stages=stages, result=stage['result'], limiting_task=name, **limit)
        if action == 'place':
            active[occurrence] = occurrences[occurrence]
        if task.get('motion'):
            for item, delta in task['motion']['displacements'].items():
                offset = active[item].get('offset', [0, 0, 0])
                active[item] = dict(active[item], offset=[a+b for a,b in zip(offset, delta)])
                position_uncertainty[item] = _add_uncertainty(
                    position_uncertainty.get(item, 0), task['motion']['uncertainty'])
        if action == 'release':
            released.add(occurrence)
        if action == 'withdraw':
            del active[occurrence]
            position_uncertainty.pop(occurrence, None)
        stage['active_after'] = sorted(active)
        stage['released'] = sorted(released)
        stage['position_uncertainty_after'] = dict(position_uncertainty)
        for joint, spec in joints.items():
            if name not in (spec['engage'], spec['lock']):
                continue
            participants = set(_ids(spec['participants']))
            if not participants <= active.keys() or len(participants) < 2:
                stage.update(result='FAIL', reason='joint participants unavailable', joint=joint)
            restraint = spec.get('locking_part')
            if name == spec['lock'] and restraint is not None and (
                    restraint not in active or active[restraint]['kind'] != 'permanent' or task.get('part') != restraint):
                stage.update(result='FAIL', reason='locking part unavailable', joint=joint)
            if name == spec['lock'] and restraint is None and not spec.get('integral_evidence'):
                stage.update(result='OPEN', reason='missing locking restraint evidence', joint=joint)
            if stage['result'] != 'PASS':
                return dict(envelope, stages=stages, result=stage['result'], limiting_task=name)
        if name == stop_after:
            state = dict(job_sha256=job, prefix=prefix, stages=stages, released=sorted(released),
                         initial_checks=initial_checks, position_uncertainty=position_uncertainty,
                         offsets={item: row.get('offset', [0, 0, 0]) for item,row in active.items()})
            return dict(envelope, result='OPEN', stages=stages,
                        checkpoint=dict(state=state, sha256=_pin(state)))
    missing = sorted(name for name, row in occurrences.items()
                     if row['kind'] == 'permanent' and name not in active)
    transient = sorted(name for name in active if occurrences[name]['kind'] != 'permanent')
    if missing or transient:
        return dict(envelope, stages=stages, result='OPEN', absent=missing, remaining_transients=transient)
    durations = [_task_duration(rows[name], previous, objective)
                 for previous,name in zip(['START', *order], order)]
    total = sum(map(Fraction, durations)) if all(value is not None for value in durations) else None
    return dict(envelope, stages=stages, result='PASS',
                duration_s=float(total) if total is not None else None,
                duration_exact_s=str(total) if total is not None else None)


def search_orders(*, job, budget, candidate=None, objective=None, checkpoint=None):
    """Enumerate prerequisite-ready task prefixes in ID order within a work budget."""
    if type(budget) is not int or budget < 1:
        raise ValueError('Supply a positive prefix and trial budget')
    if objective not in (None, 'duration_s'):
        raise ValueError('Use the duration_s objective for comparable task durations')
    job_pin = _pin(dict(job=job, objective=objective, candidate=candidate,
                        check_revision=ASSEMBLY_CHECK_REVISION))
    if checkpoint is not None:
        state = checkpoint['state']
        if checkpoint['sha256'] != _pin(state) or state['job_sha256'] != job_pin:
            raise ValueError('Changed search checkpoint, job or candidate order')
    rows, predecessors, graph_issue = _task_graph(job['tasks'])
    if graph_issue:
        return dict(graph_issue, full_order_trials=0)
    if not _coverage_source(job.get('coverage')):
        return dict(result='OPEN', reason='missing assembly coverage source', full_order_trials=0)
    geometry_issue = _geometry_inventory_issue(job.get('occurrences'))
    if geometry_issue:
        return dict(geometry_issue, full_order_trials=0)
    problem = _joint_evidence(job['joints'], rows, job['occurrences'])
    if problem:
        return dict(problem, full_order_trials=0)
    stale = _step_pins(job['unit'], job['occurrences'])
    if stale:
        if checkpoint is not None:
            raise ValueError(f'Cannot resume order search with stale geometry: {stale["occurrence"]}')
        return dict(stale, full_order_trials=0)
    if candidate is not None:
        _ids(candidate)
    frontier, trials, pruned, best, unresolved, unknown_duration, candidate_pending = (
        [[]], [], [], None, False, False, candidate is not None)
    if checkpoint is not None:
        frontier, trials, pruned = [list(state[field]) for field in ('frontier', 'trials', 'pruned')]
        best, unresolved, unknown_duration = [state[field] for field in ('best', 'unresolved', 'unknown_duration')]
        candidate_pending = state['candidate_pending']

    def record(order):
        nonlocal best, unresolved, unknown_duration
        verdict = sequence(**dict(job, order=order, objective=objective))
        trials.append(verdict)
        if verdict['result'] == 'PASS':
            duration = verdict['duration_exact_s']
            unknown_duration |= bool(objective and duration is None)
            if best is None or (duration is not None and
                                (best['duration_exact_s'] is None
                                 or Fraction(duration) < Fraction(best['duration_exact_s']))):
                best = verdict
        elif verdict['result'] == 'OPEN':
            unresolved = True

    work = 0
    if candidate_pending:
        record(candidate)
        candidate_pending = False
        work += 1

    while frontier and work < budget and (objective or best is None):
        prefix = frontier.pop()
        work += 1
        used = set(prefix)
        if len(prefix) == len(rows):
            if prefix != candidate:
                record(prefix)
            continue
        ready = sorted(name for name, needs in predecessors.items() if name not in used and needs <= used)
        # Exclude only a prefix blocked by an explicitly declared access state.
        active = set(job['initial'])
        for name in prefix:
            task = rows[name]
            part = task.get('part')
            if task.get('action') == 'place' and part in job['occurrences']:
                active.add(part)
            elif task.get('action') == 'withdraw':
                active.discard(part)
        for name in reversed(ready):
            task = rows[name]
            try:
                _, required_absent, _, _ = _task_constraints(task, job['occurrences'])
            except (ValueError, KeyError, TypeError):
                frontier.append([*prefix, name])
                continue
            conflict = sorted(active & required_absent)
            if conflict:
                pruned.append(dict(prefix=[*prefix, name], result='FAIL',
                                   reason='access requires absent occurrences', occurrences=conflict))
            else:
                frontier.append([*prefix, name])

    output = dict(objective=objective, trials=trials, pruned=pruned, best=best,
                  full_order_trials=len(trials), work_this_run=work,
                  search_exhausted=not frontier and not candidate_pending, optimal=False)
    if best is not None and not objective:
        return dict(output, result='PASS')
    if frontier or candidate_pending:
        state = dict(job_sha256=job_pin, frontier=frontier, trials=trials, pruned=pruned, best=best,
                     unresolved=unresolved, unknown_duration=unknown_duration, candidate_pending=candidate_pending)
        return dict(output, result='OPEN', reason='search budget exhausted',
                    checkpoint=dict(state=state, sha256=_pin(state)))
    if unresolved or unknown_duration:
        return dict(output, result='OPEN', reason='unresolved trial or objective evidence')
    if best is not None:
        return dict(output, result='PASS', optimal=bool(objective))
    return dict(output, result='FAIL', reason='all prescribed paths excluded')
