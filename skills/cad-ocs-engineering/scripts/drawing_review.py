"""Measure registered mesh views, section loops and dependent drawing spans."""

import math

from mesh_sections import section_loops
from sculta_ifc_recipe import label, number, positive, vector


def _direction(values):
    import numpy as np
    axis = np.array(vector(values, 3), dtype=float)
    return axis / positive(math.hypot(*axis))


def _mesh(mesh):
    points = [vector(p, 3) for p in mesh['points']]
    faces = mesh['faces']
    if not points or not faces or any(
        len(f) != 3 or len(set(f)) != 3 or
        any(type(i) is not int or i < 0 or i >= len(points) for i in f)
        for f in faces
    ):
        raise ValueError('Expected indexed triangles')
    return points, faces


def section(*, meshes, origin, normal, x_direction, unit, plane_precision, pixels=None):
    """Use a right-handed local basis. Preserve independent occurrence results."""
    import numpy as np
    origin = np.array(vector(origin, 3))
    n = _direction(normal)
    y = _direction(np.cross(n, _direction(x_direction)).tolist())
    basis = np.array([np.cross(y, n), y, n])
    if not meshes or number(plane_precision) < 0:
        raise ValueError('Supply occurrences and nonnegative plane precision')
    result = dict(unit=label(unit), origin=origin.tolist(), basis=basis.tolist(),
                  plane_precision=plane_precision, sections={}, issues={})
    if pixels is not None:
        matrix = np.array([vector(row, 3) for row in pixels])
        if matrix.shape != (2, 3) or np.linalg.matrix_rank(matrix[:, :2]) != 2:
            raise ValueError('Supply a full-rank two-row section-to-pixel transform')
        result['pixels'] = pixels
    for name, mesh in meshes.items():
        try:
            points, faces = _mesh(mesh)
            local = (np.array(points) - origin) @ basis.T
            if local[:, 2].min() > plane_precision or local[:, 2].max() < -plane_precision:
                loops = []
            else:
                loops = section_loops(local.tolist(), faces, axis=2, station=0,
                                      plane_tolerance=plane_precision)
            row = dict(loops=loops)
            if pixels is not None:
                row['pixel_loops'] = [(np.array(loop) @ matrix[:, :2].T + matrix[:, 2]).tolist()
                                      for loop in loops]
            result['sections'][label(name)] = row
        except (ValueError, KeyError, TypeError) as error:
            result['issues'][name] = str(error)
    return result


def _hidden_by(pixel, depth, triangles, distance):
    """Interpolate signed depth along the actual ray for a single source pick."""
    import numpy as np
    blocked = []
    for name, faces in triangles.items():
        for xy, z, w in faces:
            try:
                uv = np.linalg.solve((xy[1:] - xy[0]).T, pixel - xy[0])
            except np.linalg.LinAlgError:
                continue  # edge-on triangle
            barycentric = np.array([1 - uv.sum(), *uv])
            if min(barycentric) >= 0:
                weights = barycentric if distance is None else barycentric / w
                if weights @ z / weights.sum() < depth:
                    blocked.append(name)
                    break
    return blocked


def projection(*, source, model, unit, pixel_origin, direction, distance, controls,
               withheld, features, occluders, local_shift_px=None, oblique=False):
    """Fit transverse image axes at a supplied viewpoint with independent controls.

    The view direction points away from the viewer. Distance is the camera-to-origin
    depth in model units. A null distance selects parallel rays. Observations use
    full source pixels. The optional local translation never changes the fit.
    """
    import numpy as np
    n = _direction(direction)
    u = _direction(np.cross(np.eye(3)[np.argmin(abs(n))], n).tolist())
    basis = np.array([u, np.cross(n, u)])
    if type(oblique) is not bool:
        raise ValueError('Specify oblique as true or false')
    offset = np.array(vector(pixel_origin, 2))
    if distance is not None:
        positive(distance)

    def coordinates(xyz):
        depth = xyz @ n
        w = np.ones(len(xyz)) if distance is None else 1 + depth / distance
        if any(w <= 0):
            raise ValueError('Point on or behind camera plane')
        columns = xyz if oblique else xyz @ basis.T
        return np.column_stack((columns, np.ones(len(xyz)))) / w[:, None], depth, w

    if not controls or not withheld or not features:
        raise ValueError('Supply controls, independent withheld points and features')
    if set(controls).intersection(withheld):
        raise ValueError('Withheld control appears in fit')
    xyz = np.array([vector(p, 3) for p, _ in controls.values()])
    observations = np.array([vector(p, 2) for _, p in controls.values()])
    projected, _, weights = coordinates(xyz)
    if oblique:
        projected = projected * weights[:, None]
        targets = (observations - offset) * weights[:, None]
    else:
        targets = observations - offset
    fit, _, rank, _ = np.linalg.lstsq(projected, targets, rcond=None)
    if rank != projected.shape[1] or np.linalg.matrix_rank(basis @ fit[:3] if oblique else fit[:2]) != 2:
        raise ValueError('Controls cannot establish this registration')
    triangles = {}
    for name, mesh in occluders.items():
        points, faces = _mesh(mesh)
        plane, depth, w = coordinates(np.array(points))
        xy = plane @ fit + offset
        triangles[label(name)] = [(xy[f], depth[f], w[f]) for f in faces]

    def measure(group, independent=False):
        rows = {}
        for name, (point, pick) in group.items():
            pos = vector(point, 3)
            if independent and any(pos == control for control in xyz.tolist()):
                raise ValueError('Withheld coordinates appear in fit')
            plane, z, _ = coordinates(np.array([pos]))
            projected = plane[0] @ fit + offset
            error = projected - vector(pick, 2)
            blockers = _hidden_by(projected, z[0], triangles, distance)
            row = dict(point=pos, pick_px=pick, projected_px=projected.tolist(),
                       residual_px=error.tolist(), distance_px=math.hypot(*error),
                       occluded_by=blockers, visible_among_supplied=not blockers)
            if local_shift_px is not None:
                row['local_residual_px'] = (error + vector(local_shift_px, 2)).tolist()
            rows[label(name)] = row
        return rows

    controls_result = measure(controls)
    held_result = measure(withheld, True)
    residuals = [row['distance_px'] for group in (controls_result, held_result) for row in group.values()]
    return dict(source=label(source), model=label(model), unit=label(unit), oblique=oblique,
                pixel_origin=pixel_origin, direction=n.tolist(), distance=distance,
                transverse_basis=basis.tolist(), affine=fit.tolist(), local_shift_px=local_shift_px,
                controls=controls_result, withheld=held_result,
                combined_rms_px=math.hypot(*residuals) / math.sqrt(len(residuals)),
                features=measure(features))


def dimensions(*, view, axis, picks, baseline, candidate, spans, pick_uncertainty_px):
    """Compare every declared span in one source frame without fitting a local datum."""
    if axis not in ('x', 'y') or not spans:
        raise ValueError('Supply x or y and a span inventory')
    if pick_uncertainty_px is not None and number(pick_uncertainty_px) < 0:
        raise ValueError('Negative picking uncertainty')
    results = {}
    for name, (start, end) in spans.items():
        if start == end:
            raise ValueError('A span requires distinct endpoints')
        row = dict(edges=[label(start), label(end)])
        for key, edges in [('source', picks), ('baseline', baseline), ('candidate', candidate)]:
            if edges.get(start) is None or edges.get(end) is None:
                row[key] = None
                continue
            row[key] = number(edges[end]) - number(edges[start])
            if key != 'source' and row['source'] is not None:
                row[key + '_error_px'] = row[key] - row['source']
        if 'candidate_error_px' in row and 'baseline_error_px' in row:
            row['error_growth_px'] = abs(row['candidate_error_px']) - abs(row['baseline_error_px'])
        results[label(name)] = row
    return dict(view=label(view), axis=axis, unit='px', spans=results,
                pick_uncertainty_px=pick_uncertainty_px)


def ifc_section(*, ifc, sha256, global_ids, **plane):
    """Read selected physical occurrences directly in the IFC world frame, mm."""
    from hashlib import sha256 as digest
    from pathlib import Path
    import ifcopenshell
    import ifcopenshell.geom

    if not global_ids or len(set(global_ids)) != len(global_ids):
        raise ValueError('Select unique IFC GlobalIds')
    path = Path(ifc)
    if digest(path.read_bytes()).hexdigest() != sha256:
        raise ValueError('IFC revision mismatch')
    model = ifcopenshell.open(str(path))
    settings = ifcopenshell.geom.settings()
    settings.set('use-world-coords', True)
    settings.set('convert-back-units', False)
    meshes, issues = {}, {}
    products = {}
    for product in model.by_type('IfcProduct'):
        if product.GlobalId in global_ids:
            products.setdefault(product.GlobalId, []).append(product)
    for gid in global_ids:
        if len(products.get(gid, [])) != 1:
            issues[gid] = 'Missing or ambiguous IFC occurrence'
            continue
        try:
            shape = ifcopenshell.geom.create_shape(settings, products[gid][0])
            coordinates = shape.geometry.verts
            triangles = shape.geometry.faces
            meshes[gid] = dict(points=[[x * 1000 for x in coordinates[i:i+3]]
                                       for i in range(0, len(coordinates), 3)],
                               faces=[list(triangles[i:i+3]) for i in range(0, len(triangles), 3)])
        except (RuntimeError, ValueError, AttributeError) as error:
            issues[gid] = str(error)
    if digest(path.read_bytes()).hexdigest() != sha256:
        raise ValueError('IFC changed during inspection')
    out = section(meshes=meshes, unit='mm', **plane) if meshes else dict(
        sections={}, issues={}, unit='mm')
    out['issues'].update(issues)
    return dict(out, ifc_sha256=sha256)


def registration(*, landmarks, scale, unit, position_tolerance, scale_tolerance):
    """Check withheld noncoplanar landmarks in a shared pose, without fitting."""
    import numpy as np

    source_scale, reference_scale = [positive(value) for value in scale]
    if number(position_tolerance) < 0 or number(scale_tolerance) < 0:
        raise ValueError('Supply nonnegative landmark and scale tolerances')
    if len(landmarks) != 4:
        raise ValueError('Supply four named independent landmarks')
    source, reference = (np.array([vector(row[k], 3) for row in landmarks.values()])
                         for k in ('source', 'reference'))
    deltas = [points[1:] - points[0] for points in (source, reference)]
    if any(np.linalg.matrix_rank(delta) != 3 for delta in deltas):
        raise ValueError('Independent landmarks must establish three axes')
    handedness = bool(np.linalg.slogdet(deltas[0])[0] == np.linalg.slogdet(deltas[1])[0])
    distances = {name: math.dist(a, b) for name, a, b in zip(landmarks, source, reference)}
    scale_error = abs(source_scale - reference_scale)
    return dict(unit=label(unit), handedness_matches=handedness, pose_errors=distances,
                scale_error=scale_error,
                result='PASS' if handedness and max(distances.values()) <= position_tolerance
                and scale_error <= scale_tolerance else 'FAIL')


def select_observation(*, boundaries, candidates, unit):
    """Rank the views that can expose required boundaries in a verified frame."""
    required = {label(boundary) for boundary in boundaries}
    if not required or not candidates:
        raise ValueError('Supply unresolved boundaries and candidate observations')
    ids, efforts, options, report = set(), set(), [], []
    for candidate in candidates:
        raw_view = candidate.get('view') if isinstance(candidate, dict) else None
        view = raw_view if isinstance(raw_view, str) and raw_view.strip() else '<invalid:' + repr(raw_view) + '>'
        try:
            if not isinstance(candidate, dict):
                raise ValueError('Candidate must be an object')
            if candidate.get('_selection_error'):
                raise ValueError(candidate['_selection_error'])
            view = label(candidate['view'])
            if view in ids:
                raise ValueError('Duplicate view ID')
            ids.add(view)
            if candidate['kind'] not in ('view', 'section'):
                raise ValueError('Require a view or section kind')
            label(candidate['source_revision'])
            effort = number(candidate['effort']['value'])
            effort_unit = label(candidate['effort']['unit'])
            if effort < 0:
                raise ValueError('Require nonnegative measured effort')
            if label(candidate['unit']) != unit:
                raise ValueError('Candidate length unit is incompatible with the requested unit')
            visibility = candidate['visibility']
            if not isinstance(visibility, dict):
                raise ValueError('Visibility must be an object')
            if any(state not in ('visible', 'obscured', 'unobserved') for state in visibility.values()):
                raise ValueError('Unknown observation visibility')
            states = {boundary: visibility.get(boundary, 'unobserved') for boundary in sorted(required)}
            visible = sorted(boundary for boundary, state in states.items() if state == 'visible')
            for field in ('visibility_evidence', 'reference_axes', 'independent_reference'):
                label(candidate[field])
            alignment = registration(unit=unit, **candidate['registration'])
            row = dict(candidate, visibility=states, resolves=visible, registration_check=alignment)
            report.append(row)
            if (visible and alignment['result'] == 'PASS'
                    and not (candidate.get('observed_occluded') or candidate.get('previously_assessed'))):
                efforts.add(effort_unit)
                options.append((-len(visible), effort, view, row))
        except (ValueError, KeyError, TypeError, OverflowError) as error:
            report.append(dict(candidate if isinstance(candidate, dict) else {}, view=view,
                               rejection_reason=str(error)))
    if len(efforts) > 1:
        raise ValueError('Compare measured effort in common units')
    return dict(boundaries=sorted(required), candidates=sorted(report, key=lambda row: row['view']),
                selected=min(options)[-1] if options else None)


def compare_section_boundaries(*, source, model, tolerance, obscured=(), unobserved=()):
    """Compare visible closed loops by ID and role in both directions in one frame.

    Explicit visibility omissions yield OPEN unless a visible mismatch yields FAIL.
    A loop record has a material/void role and ordered points in the section plane.
    """
    from shapely.geometry import LinearRing

    if number(tolerance) < 0 or not source:
        raise ValueError('Supply a source section and nonnegative boundary tolerance')
    hidden, unknown = set(obscured), set(unobserved)
    if hidden & unknown:
        raise ValueError('A boundary requires one visibility classification')
    unavailable = hidden | unknown
    observed = (source.keys() | model.keys()) - unavailable
    missing, extra = [], []

    def boundary(row):
        if row['role'] not in ('material', 'void'):
            raise ValueError('Require material or void boundary role')
        line = LinearRing([vector(list(point), 2) for point in row['points']])
        if line.is_empty or not line.is_valid or not line.is_simple:
            raise ValueError('Require a simple closed boundary')
        return line

    for name in sorted(observed):
        first = boundary(source[name]) if name in source else None
        second = boundary(model[name]) if name in model else None
        if first is None:
            extra.append(name)
        elif second is None:
            missing.append(name)
        elif source[name]['role'] != model[name]['role']:
            missing.append(name)
            extra.append(name)
        else:
            if not (second.buffer(tolerance) if tolerance else second).covers(first):
                missing.append(name)
            if not (first.buffer(tolerance) if tolerance else first).covers(second):
                extra.append(name)
    return dict(missing=missing, extra=extra, obscured=sorted(hidden), unobserved=sorted(unknown),
                result='FAIL' if missing or extra else 'OPEN' if unavailable else 'PASS')


def match_section_boundaries(source, observed):
    """Associate unnamed measured loops to named source loops without a pose fit."""
    from scipy.optimize import linear_sum_assignment
    from shapely.geometry import LinearRing

    associated = {}
    for role in ('material', 'void'):
        expected = {name: LinearRing(row['points']) for name, row in sorted(source.items())
                    if row['role'] == role}
        actual = [row for row in observed if row['role'] == role]
        curves = [LinearRing(row['points']) for row in actual]
        matched = set()
        if expected and actual:
            names = list(expected)
            costs = [[edge.hausdorff_distance(curve) for curve in curves] for edge in expected.values()]
            left, right = linear_sum_assignment(costs)
            for i, j in zip(left, right):
                associated[names[i]] = actual[j]
                matched.add(j)
        for i, row in enumerate(actual):
            if i not in matched:
                name = f'extra-{role}-{i}'
                while name in source:
                    name = '_' + name
                associated[name] = row
    return associated
