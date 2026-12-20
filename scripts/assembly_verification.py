"""Offline, geometry-bound assembly occurrence and world-vertex verification.

Inputs share caller-declared XYZ frames/length units. Matrix linear tolerances
are dimensionless; translation and point tolerances use the length unit.
"""
from fractions import Fraction
import hashlib
import json
import math
from itertools import combinations
from bisect import bisect_left, bisect_right
from collections import defaultdict
from copy import deepcopy
from cadtools.geometry import finite,vector
from solid_transfer import verify_solid_transfer
from step_placements import apply, classify_hand, solid_instances


def _tolerance(value):
    if finite(value)<=0:raise ValueError('Positive numerical tolerance required')
    return value


def _bijection(candidates,target_count):
    """Bounded augmenting paths preserve repeated coincident instances."""
    source_match={};target_match={}
    for start in range(len(candidates)):
        queue=[start];seen={start};parent_target={};free=None
        for source in queue:
            for target in candidates[source]:
                if target in parent_target:continue
                parent_target[target]=source
                if target not in target_match:free=target;break
                other=target_match[target]
                if other not in seen:seen.add(other);queue.append(other)
            if free is not None:break
        if free is None:continue
        while free is not None:
            source=parent_target[free];previous=source_match.get(source)
            source_match[source]=free;target_match[free]=source;free=previous
    passed=len(source_match)==len(candidates)==target_count
    return dict(result='PASS' if passed else 'FAIL',matching=source_match,
                unmatched_source=[i for i in range(len(candidates)) if i not in source_match],
                unmatched_target=[i for i in range(target_count) if i not in target_match])


def _matrix(m):
    if len(m)!=4 or any(len(r)!=4 for r in m):raise ValueError('4x4 placement required')
    for row in m:
        for v in row:finite(v)
    if list(m[3])!=[0,0,0,1]:raise ValueError('Affine placement last row required')
    return m


def compare_native_occurrence_revisions(previous, current):
    """Classify geometry and placement changes by stable native occurrence path.

    The caller binds both complete inventories to the same model lineage and
    frame. Each geometry digest identifies the complete source body payload.
    A reused path can carry a new shape or placement.
    """
    def index(records):
        indexed = {}
        for record in records:
            path = record["path"]
            if not isinstance(path, (tuple, list)) or not path or any(
                    not isinstance(handle, str) or not handle for handle in path):
                raise ValueError("Nonempty native occurrence path required")
            key = tuple(path)
            shape = record["native_shape_sha256"]
            if not isinstance(shape, str) or len(shape) != 64 or any(
                    digit not in "0123456789abcdef" for digit in shape):
                raise ValueError("Lowercase SHA-256 geometry digest required")
            if key in indexed:
                raise ValueError("Duplicate native occurrence path")
            matrix = tuple(tuple(row) for row in _matrix(record["world_matrix"]))
            indexed[key] = (shape, matrix)
        if not indexed:
            raise ValueError("Nonempty native occurrence inventory required")
        return indexed

    before, after = map(index, (previous, current))
    retained = before.keys() & after.keys()
    reshaped = {path for path in retained if before[path][0] != after[path][0]}
    moved = {path for path in retained if before[path][1] != after[path][1]}
    return dict(unchanged=sorted(retained - reshaped - moved),
                reshaped=sorted(reshaped), moved=sorted(moved),
                added=sorted(after.keys() - before.keys()),
                removed=sorted(before.keys() - after.keys()))


def _revision_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _current_check(row, digest):
    if not isinstance(row, dict) or row.get("status") != "CHECKED" or row.get("input_sha256") != digest:
        return False
    try:
        return row.get("result") is not None and row.get("result_sha256") == _revision_digest(row["result"])
    except (ValueError, TypeError):
        return False


def _world_bounds(bounds):
    lo, hi = [vector(row, 3) for row in bounds]
    if any(a > b for a, b in zip(lo, hi)):
        raise ValueError("Bounds require ordered minimum and maximum XYZ coordinates")
    return [lo, hi]


def _overlap(left, right, margin):
    return all(a <= d + margin and c <= b + margin
               for a, b, c, d in zip(*left, *right))


def _swept_box(old, current):
    if "swept_bounds" in current:
        swept = _world_bounds(current["swept_bounds"])
        if any(swept[side][axis] > bound[side][axis] if side == 0
               else swept[side][axis] < bound[side][axis]
               for bound in (old["bounds"], current["bounds"]) for side in range(2) for axis in range(3)):
            raise ValueError("Swept bounds must contain both endpoint bounds")
        return swept
    before, after = old["world_matrix"], current["world_matrix"]
    if any(a[:3] != b[:3] for a, b in zip(before, after)):
        return None  # The endpoint boxes alone cannot bound rotation.
    return [
        [combine(a, b) for a, b in zip(old["bounds"][side], current["bounds"][side])]
        for side, combine in enumerate((min, max))
    ]


def revision_checks(scene, observe, *, previous=None):
    """Reuse independently pinned local, placement, pair, visibility and decision observations.

    The caller supplies conservative world bounds, named check procedures and
    their revisions. An intersecting bound requests a geometric check.
    """
    unit, method = scene["unit"], scene["method_revision"]
    if not isinstance(unit, str) or not unit.strip() or not isinstance(method, str) or not method.strip():
        raise ValueError("Supply the scene units and observation method revision")
    margin = finite(scene["interaction_margin"])
    if margin < 0:
        raise ValueError("Interaction margin must be nonnegative")
    current = {}
    records = deepcopy(scene["occurrences"])
    compare_native_occurrence_revisions(records, records)
    for row in records:
        path = tuple(row["path"])
        current[path] = dict(row, bounds=_world_bounds(row["bounds"]),
                             hand=classify_hand(row["world_matrix"]))
    prior = previous or {}
    if prior and prior.get("unit") != unit:
        raise ValueError("Compare assembly scene revisions in the same unit")
    old = {tuple(row["path"]): row for row in prior.get("occurrences", [])}
    old_cache = prior.get("checks", {})
    checks, transient_checks, pairs = {}, {}, []
    local_cache = {row["input_sha256"]: row for key, row in old_cache.items()
                   if key.startswith('["measurement", ') and isinstance(row, dict)
                   and isinstance(row.get("input_sha256"), str) and row.get("status") == "CHECKED"}
    counts = dict(observed={}, reused={})

    def pins(spec):
        return {key: scene["revisions"].get(key) for key in spec.get("dependencies", [])}

    def submit(kind, identity, data, *, unavailable=None):
        transient = kind.startswith("swept_")
        destination = transient_checks if transient else checks
        cache = prior.get("transient_checks", {}) if transient else old_cache
        key = json.dumps([kind, identity], sort_keys=True)
        if key in destination:
            raise ValueError("Duplicate observation identity")
        digest = _revision_digest([unit, method, kind, None if kind == "measurement" else identity, data])
        retained = local_cache.get(digest, {}) if kind == "measurement" else cache.get(key, {})
        if (unavailable or any(value is None for value in data.get("dependencies", {}).values())
                or (kind == "decision" and any(row["status"] != "CHECKED" for row in data["evidence"].values()))):
            destination[key] = dict(status="OPEN", input_sha256=digest,
                                    reason=unavailable or "unresolved decision evidence")
            return key
        if _current_check(retained, digest):
            counter = counts["reused"]
            destination[key] = deepcopy(retained)
        else:
            counter = counts["observed"]
            try:
                observation = deepcopy(observe(kind.removeprefix("swept_"), data))
                if observation is None:
                    raise ValueError("Observation procedure supplied no result")
                destination[key] = dict(status="CHECKED", input_sha256=digest, result=observation,
                                        result_sha256=_revision_digest(observation))
            except (ValueError, OSError, RuntimeError) as error:
                destination[key] = dict(status="OPEN", input_sha256=digest, reason=str(error))
        counter[kind] = counter.get(kind, 0) + 1
        if kind == "measurement" and checks[key]["status"] == "CHECKED":
            local_cache[digest] = checks[key]
        return key

    sweep = {path: _swept_box(old[path], row) if path in old else row["bounds"]
             for path, row in current.items()}
    moving = {
        path for path in current.keys() & old.keys()
        if (sweep[path] != current[path]["bounds"]
            or old[path]["world_matrix"] != current[path]["world_matrix"])
    }
    for path, row in sorted(current.items()):
        submit("placement", path, dict(
            matrix=row["world_matrix"], handedness=row["hand"], dependencies=pins(row),
        ))
    for name, spec in sorted(scene.get("measurements", {}).items()):
        row = current.get(tuple(spec["path"]))
        if row is None:
            submit("measurement", name, spec,
                   unavailable="missing measurement occurrence: " + "/".join(spec["path"]))
            continue
        revision = row.get("local_features", {}).get(spec["feature"], row["native_shape_sha256"])
        submit("measurement", name, dict(feature=spec["feature"], revision=revision,
                                         dependencies=pins(spec), observation=spec["observation"]))
    for first, second in combinations(sorted(current.keys() | old.keys()), 2):
        before = first in old and second in old and _overlap(old[first]["bounds"], old[second]["bounds"], margin)
        present = first in current and second in current
        now = present and _overlap(current[first]["bounds"], current[second]["bounds"], margin)
        swept = present and (sweep[first] is None or sweep[second] is None or _overlap(sweep[first], sweep[second], margin))
        pairs.append(dict(paths=[list(first), list(second)], before=before, current=now, swept=swept))
        motion_check = present and (before or swept) and bool(moving.intersection((first, second)))
        if not (now or motion_check):
            continue
        rows = [current[path] for path in (first, second)]
        scope = [dict(path=row["path"], bounds=row["bounds"], matrix=row["world_matrix"],
                      revision=row.get("interaction_sha256", row["native_shape_sha256"]), mates=row.get("mates", []))
                 for row in rows]
        if now:
            submit("interaction", [first, second], dict(occurrences=scope, motion_bounds=None, margin=margin))
        if motion_check:
            submit("swept_interaction", [first, second], dict(
                occurrences=scope, motion_bounds=[sweep[first], sweep[second]], margin=margin,
                previous_matrices=[old.get(path, current[path])["world_matrix"] for path in (first, second)],
            ))
    for name, spec in sorted(scene.get("cameras", {}).items()):
        bounds = _world_bounds(spec["bounds"])
        visible, swept_visible = [], []
        for path, row in sorted(current.items()):
            item = dict(path=list(path), matrix=row["world_matrix"],
                        revision=row.get("visibility_sha256", row["native_shape_sha256"]))
            if _overlap(row["bounds"], bounds, 0):
                visible.append(item)
            if sweep[path] is None or _overlap(sweep[path], bounds, 0):
                swept_visible.append(dict(item, motion_bounds=sweep[path],
                                          previous_matrix=old.get(path, row)["world_matrix"]))
        submit("visibility", name, dict(camera=spec["observation"], bounds=bounds,
                                        dependencies=pins(spec), occurrences=visible))
        if any(tuple(item["path"]) in moving for item in swept_visible):
            submit("swept_visibility", name, dict(camera=spec["observation"], bounds=bounds,
                                                   dependencies=pins(spec), occurrences=swept_visible))
    for name, spec in sorted(scene.get("decisions", {}).items()):
        evidence = {
            key: checks.get(key, transient_checks.get(key, {"status": "OPEN"}))
            for key in sorted(json.dumps([row["kind"], row["id"]], sort_keys=True) for row in spec["checks"])
        }
        submit("decision", name, dict(requirement=spec["requirement"], evidence=evidence, dependencies=pins(spec)))
    return dict(unit=unit, occurrences=list(current.values()), checks=checks,
                transient_checks=transient_checks, pairs=pairs, counts=counts)


def check_axis_aligned_placement(local_bounds, target_bounds, matrix, *, length_tolerance):
    """Check corner-to-corner bounds for a signed axis permutation and translation."""
    tolerance = _tolerance(length_tolerance)
    matrix = _matrix(matrix)
    basis = [list(row[:3]) for row in matrix[:3]]
    if (any(value not in (-1, 0, 1) for row in basis for value in row)
            or any(sum(abs(value) for value in row) != 1 for row in basis)
            or any(sum(abs(value) for value in column) != 1
                   for column in zip(*basis))):
        raise ValueError('Exact signed axis permutation required')
    boxes = []
    for bounds in (local_bounds, target_bounds):
        if len(bounds) != 2:
            raise ValueError('Lower and upper three-dimensional bounds required')
        low, high = (vector(point) for point in bounds)
        if any(a >= b for a, b in zip(low, high)):
            raise ValueError('Positive box extents required')
        boxes.append((low, high))
    (low, high), target = boxes
    corners = [apply(matrix, [x, y, z]) for x in (low[0], high[0])
               for y in (low[1], high[1]) for z in (low[2], high[2])]
    observed = [[fn(point[i] for point in corners) for i in range(3)] for fn in (min, max)]
    errors = [[observed[i][j] - target[i][j] for j in range(3)] for i in range(2)]
    return dict(result='PASS' if all(abs(error) <= tolerance for row in errors for error in row) else 'FAIL',
                observed_bounds=observed, target_bounds=target, coordinate_errors=errors)


def compare_occurrence_matrices(source,target,bindings,*,translation_tolerance,linear_tolerance):
    lt,at=_tolerance(translation_tolerance),_tolerance(linear_tolerance)
    mapping={};target_handles=set()
    for row in bindings:
        a,b=row['source_handle'],row['target_handle']
        if a in mapping or b in target_handles:raise ValueError('Bijective geometry definition bindings required')
        mapping[a]=b;target_handles.add(b)
    if not source or not target or not mapping:raise ValueError('Nonempty occurrences and bindings required')
    for rows in (source,target):
        paths=set()
        for row in rows:
            path=tuple(row['path'])
            if not path or path in paths:raise ValueError('Unique nonempty occurrence paths required')
            paths.add(path);_matrix(row['matrix'])
    if {r['handle'] for r in source}!=set(mapping) or {r['handle'] for r in target}!=target_handles:
        return dict(result='FAIL',reason='Occurrence geometry bindings do not cover the requested scope')
    candidates=[]
    for row in source:
        options=[]
        for j,other in enumerate(target):
            if mapping[row['handle']]!=other['handle']:continue
            a,b=row['matrix'],other['matrix']
            if all(abs(a[i][j]-b[i][j])<=at for i in range(3) for j in range(3)) and all(abs(a[i][3]-b[i][3])<=lt for i in range(3)):
                options.append(j)
        candidates.append(options)
    proof=_bijection(candidates,len(target))
    proof.update(method='geometry-bound one-to-one nested matrix matching',translation_tolerance=lt,linear_tolerance=at)
    return proof


def check_index_translation(before, after, moving_ids, *, offset_mm,
                            length_tolerance, linear_tolerance):
    """Compare named occurrence world matrices at two settings of a sliding assembly."""
    moving = set(moving_ids)
    names = set(before)
    if not names or not moving or not moving <= names or names != set(after):
        raise ValueError('Both inventories must cover the same named occurrences and all moving IDs')
    if any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError('Readable occurrence IDs required')
    offset = vector(offset_mm)
    if not any(offset):
        raise ValueError('Two distinct index positions required')
    squared_limit = Fraction(str(_tolerance(length_tolerance))) ** 2
    linear_limit = _tolerance(linear_tolerance)
    requested = [Fraction(str(value)) for value in offset]
    checks = []
    for name in sorted(names):
        source, saved = _matrix(before[name]), _matrix(after[name])
        measured = [Fraction(str(saved[i][3])) - Fraction(str(source[i][3])) for i in range(3)]
        shift = requested if name in moving else (0, 0, 0)
        residual = [actual - target for actual, target in zip(measured, shift)]
        squared_error = sum(component ** 2 for component in residual)
        linear_error = max(abs(saved[i][j] - source[i][j]) for i in range(3) for j in range(3))
        passed = squared_error <= squared_limit and linear_error <= linear_limit
        checks.append(dict(occurrence=name, measured_displacement_mm=list(map(float, measured)),
                           position_error_mm=math.hypot(*residual), linear_error=linear_error,
                           result='PASS' if passed else 'FAIL', passed=passed))
    return dict(result='PASS' if all(row['passed'] for row in checks) else 'FAIL', checks=checks)


def directed_axial_span(points, *, origin, direction):
    """Measure the signed axial span of observed points in a declared unit direction."""
    origin = vector(origin)
    direction = vector(direction)
    if not math.isclose(math.hypot(*direction),1,rel_tol=0,abs_tol=1e-9):
        raise ValueError('Unit axial direction required')
    stations = []
    for point in points:
        point = vector(point)
        stations.append(finite(sum((p-o)*d for p,o,d in zip(point,origin,direction,strict=True))))
    if not stations:
        raise ValueError('Observed axial points required')
    return [min(stations),max(stations)]


def compare_axial_occurrences(before, after, *, length_tolerance):
    """Match named, Z-aligned occurrences by role, XY axis and finite Z span."""
    tolerance = _tolerance(length_tolerance)

    def index(rows):
        indexed = {}
        for row in rows:
            name, role = row['occurrence'], row['role']
            if not isinstance(name, str) or not name.strip() or name in indexed:
                raise ValueError('Unique nonempty occurrence names required')
            if not isinstance(role, str) or not role.strip():
                raise ValueError('Named occurrence role required')
            axis = tuple(row['axis_xy_mm'])
            span = tuple(row['span_z_mm'])
            if len(axis)!=2 or len(span)!=2:
                raise ValueError('Expected two XY coordinates and two Z limits')
            for value in (*axis, *span):
                finite(value)
            if span[0] >= span[1]:
                raise ValueError('Expected ordered axial span with positive length')
            indexed[name] = (role, axis, span)
        if not indexed:
            raise ValueError('Nonempty occurrence records required')
        return indexed

    expected, observed = index(before), index(after)
    checks = []
    for name in sorted(expected.keys() & observed.keys()):
        role, axis, span = expected[name]
        found_role, found_axis, found_span = observed[name]
        axis_error = math.dist(axis, found_axis)
        span_error = math.dist(span, found_span)
        checks.append(dict(occurrence=name, axis_error_mm=axis_error, span_error_mm=span_error,
                           role_matches=role==found_role,
                           passed=role==found_role and max(axis_error, span_error)<=tolerance))
    missing = sorted(expected.keys()-observed.keys())
    added = sorted(observed.keys()-expected.keys())
    passed = not missing and not added and all(row['passed'] for row in checks)
    return dict(result='PASS' if passed else 'FAIL', length_tolerance_mm=tolerance,
                missing_occurrences=missing, added_occurrences=added, checks=checks)


def verify_nested_placements(source_records,source_blocks,source_roots,
                             target_records,target_blocks,target_roots,bindings,*,
                             translation_tolerance,linear_tolerance,
                             allow_unit_reflection=False,allow_uniform_scale=False,
                             max_instances=10000,added_metadata_apps=()):
    options=dict(max_instances=max_instances,allow_unit_reflection=allow_unit_reflection,allow_uniform_scale=allow_uniform_scale)
    source=solid_instances(source_records,source_blocks,source_roots,**options)
    target=solid_instances(target_records,target_blocks,target_roots,**options)
    sh={r['handle'] for r in source};th={r['handle'] for r in target}
    geometry=verify_solid_transfer([r for r in source_records if r['handle'] in sh],
        [r for r in target_records if r['handle'] in th],bindings,added_metadata_apps=added_metadata_apps)
    placements=compare_occurrence_matrices(source,target,bindings,translation_tolerance=translation_tolerance,linear_tolerance=linear_tolerance)
    return dict(result='PASS' if geometry['result']==placements['result']=='PASS' else 'FAIL',
                source_instances=len(source),target_instances=len(target),geometry=geometry,placements=placements)


def _bounds(points):
    return [[min(p[i] for p in points),max(p[i] for p in points)] for i in range(3)]


def _window(rows, x, tolerance):
    # Round outwards. The final Euclidean distance test decides inclusion.
    radius = math.nextafter(tolerance, math.inf)
    lo = bisect_left(rows, (math.nextafter(x - radius, -math.inf),))
    hi = bisect_right(rows, (math.nextafter(x + radius, math.inf), math.inf))
    return rows[lo:hi]


def _directed_error(points, target, tolerance):
    if not points:
        return 0
    if len(points) * len(target) < 4096:
        return max(min(math.dist(p, q) for q in target) for p in points)
    axis = max(range(3), key=lambda i: max(q[i] for q in target) - min(q[i] for q in target))
    ordered = sorted((q[axis], j, q) for j, q in enumerate(target))
    error = 0
    for p in points:
        candidates = _window(ordered, p[axis], tolerance)
        nearest = min((math.dist(p, q) for _, _, q in candidates), default=math.inf)
        if nearest > tolerance:
            return math.inf
        error = max(error, nearest)
    return error


def _match_world_observations(source, target, *, signature, scope, length_tolerance,
                              max_instances, require_unique_source):
    if type(require_unique_source) is not bool:
        raise ValueError("Expected a boolean source attribution option")
    tolerance = _tolerance(length_tolerance)
    if type(max_instances) is not int or max_instances < 1 or max(len(source), len(target)) > max_instances:
        raise ValueError("Positive instance bound exceeded")
    if not source or not target:
        raise ValueError("Nonempty world-geometry observations required")

    prepared = []
    for rows in (source, target):
        seen, observations = set(), []
        for row in rows:
            name = row.get("id")
            if not isinstance(name, str) or not name or name in seen:
                raise ValueError("Unique readable occurrence identities required")
            seen.add(name)
            points = {tuple(vector(point)) for point in row["points"]}
            if not points:
                raise ValueError("Nonempty observation points required")
            observations.append((signature(row), points, _bounds(points)))
        prepared.append(observations)

    candidates, residuals = [], {}
    groups = defaultdict(list)
    for j, (signature_key, _, target_bounds) in enumerate(prepared[1]):
        if signature_key is not None:
            groups[signature_key].append((target_bounds[0][0], j))
    for group in groups.values():
        group.sort()
    for i, (key, a, bounds) in enumerate(prepared[0]):
        hits = []
        for j in sorted(j for _, j in _window(groups[key], bounds[0][0], tolerance)):
            _, b, other_bounds = prepared[1][j]
            if any(abs(x-y) > tolerance for pair, other in zip(bounds, other_bounds)
                   for x, y in zip(pair, other)):
                continue
            # Shared samples already have zero nearest-neighbour distance.
            error = _directed_error(a-b, b, tolerance)
            if error <= tolerance:
                error = max(error, _directed_error(b-a, a, tolerance))
            if error <= tolerance:
                hits.append(j)
                residuals[i, j] = error
        candidates.append(hits)

    proof = _bijection(candidates, len(target))
    if require_unique_source:
        alternatives = {row["id"]: [] for row in target}
        for i, hits in enumerate(candidates):
            for j in hits:
                alternatives[target[j]["id"]].append(source[i]["id"])
        ambiguous = {key: ids for key, ids in alternatives.items() if len(ids) != 1}
        proof["unresolved_source_candidates"] = ambiguous
        if ambiguous:
            proof.update(result="FAIL", reason="Target occurrences require unique geometric source identities")
            proof["matching"] = {}
    proof.update(scope=scope, length_tolerance=tolerance,
                 matches=[dict(source_id=source[i]["id"], target_id=target[j]["id"], residual=residuals[i, j])
                          for i, j in proof["matching"].items()])
    return proof


def match_world_vertices(source, target, *, length_tolerance, max_instances=10000,
                         require_unique_source=False):
    """Match point sets, face counts and closed flags with repeated-instance multiplicity."""
    def topology(row):
        faces, closed = row.get("face_count"), row.get("closed")
        if type(faces) is not int or faces < 1 or type(closed) is not bool:
            raise ValueError("Positive face count and explicit closed flag required")
        return faces if closed else None

    return _match_world_observations(
        source, target, signature=topology, scope="world vertex sets, face counts and closed-topology observations",
        length_tolerance=length_tolerance, max_instances=max_instances, require_unique_source=require_unique_source)


def match_world_boundary_samples(source, target, *, length_tolerance, max_instances=10000,
                                 require_unique_source=False):
    """Match each visible occurrence by sampled boundary, effective RGB and layer.

    Supply id, world points, effective rgb (three byte values) and layer per
    occurrence. Compare identical sampling policies in one declared frame and
    length unit. The result covers those observations. Face topology, curved
    extrema and portions between samples require their own checks.
    """
    def display(row):
        layer, rgb = row.get("layer"), row.get("rgb")
        if not isinstance(layer, str) or not layer.strip():
            raise ValueError("Named effective layer required")
        if (not isinstance(rgb, (list, tuple)) or len(rgb) != 3
                or any(type(value) is not int or not 0 <= value <= 255 for value in rgb)):
            raise ValueError("Effective RGB requires three byte values")
        return layer, tuple(rgb)

    return _match_world_observations(
        source, target, signature=display, scope="world boundary samples, effective RGB and effective layer",
        length_tolerance=length_tolerance, max_instances=max_instances, require_unique_source=require_unique_source)


def check_world_envelope(points,allowed_bounds,*,length_tolerance):
    """Report caller-defined source-envelope conditions; never delete/classify a part."""
    tolerance=_tolerance(length_tolerance);points=[vector(p) for p in points]
    if not points or len(allowed_bounds)!=3:raise ValueError('Points and three explicit bounds required')
    bounds=[vector(v,2) for v in allowed_bounds]
    if any(a>b for a,b in bounds):raise ValueError('Ordered source-envelope bounds required')
    actual=_bounds(points)
    contained=all(a>=lo-tolerance and b<=hi+tolerance for (a,b),(lo,hi) in zip(actual,bounds))
    disjoint=any(b<lo-tolerance or a>hi+tolerance for (a,b),(lo,hi) in zip(actual,bounds))
    return dict(result='PASS' if contained else 'SOURCE_REVIEW_REQUIRED',actual_bounds=actual,
                allowed_bounds=bounds,disjoint=disjoint,action='Preserve source geometry and record caller review')


def indexed_feature_heights(settings, height_at, *, target_mm, tolerance_mm):
    """Measure the signed height at each allowed setting in a single frame."""
    finite(target_mm)
    if finite(tolerance_mm) < 0:
        raise ValueError("Height tolerance must be nonnegative")
    rows = []
    for setting in settings:
        height = finite(height_at(setting))
        error = height - target_mm
        rows.append(dict(setting=setting, height_mm=height, error_mm=error,
                         within_tolerance=abs(error) <= tolerance_mm))
    if not rows:
        raise ValueError("At least one indexed setting is required")
    return rows


def solve_feature_height(limits, height_at, *, target_mm, tolerance_mm):
    """Bisect a caller-established continuous monotonic branch in setting units."""
    low, high = map(finite, limits)
    if low >= high:
        raise ValueError("Expected increasing setting limits")
    ends = indexed_feature_heights((low, high), height_at, target_mm=target_mm,
                                  tolerance_mm=tolerance_mm)
    for row in ends:
        if row["within_tolerance"]:
            return dict(result="PASS", **row)
    increasing = ends[0]["height_mm"] < ends[1]["height_mm"]
    if (ends[0]["error_mm"] < 0) == (ends[1]["error_mm"] < 0):
        return dict(result="UNREACHABLE", endpoints=ends)
    while True:
        mid = low / 2 + high / 2
        if not low < mid < high:
            return dict(result="RESOLUTION_LIMIT", endpoints=ends)
        row, = indexed_feature_heights((mid,), height_at, target_mm=target_mm,
                                      tolerance_mm=tolerance_mm)
        if row["within_tolerance"]:
            return dict(result="PASS", **row)
        if (row["error_mm"] < 0) == increasing:
            low, ends[0] = mid, row
        else:
            high, ends[1] = mid, row
