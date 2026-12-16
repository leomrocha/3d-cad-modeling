"""Offline, geometry-bound assembly occurrence and world-vertex verification.

Inputs share caller-declared XYZ frames/length units. Matrix linear tolerances
are dimensionless; translation and point tolerances use the length unit.
"""
from fractions import Fraction
import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from cadtools.geometry import finite,vector
from solid_transfer import verify_solid_transfer
from step_placements import apply, solid_instances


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
