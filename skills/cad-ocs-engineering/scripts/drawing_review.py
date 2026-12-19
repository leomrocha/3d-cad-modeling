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
