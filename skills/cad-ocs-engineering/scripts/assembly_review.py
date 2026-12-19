"""Read-only comparison of assembly geometry, task order and access evidence."""

from hashlib import sha256
from pathlib import Path
import json
import math

from part_index import parse_json
from sculta_ifc_recipe import label, number, vector
from service_clearance import translation_box_contact, static_box_contact_dimension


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


def sequence(*, unit, occurrences, initial, tasks, joints, checkpoint=None, stop_after=None):
    """Replay translations of identified boxes and check causal lock dependencies.

    A blocking candidate describes the prescribed trial path. Preserve the rest
    of the nominal sequence for diagnosis without certifying physical motion.
    """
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
