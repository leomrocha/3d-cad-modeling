"""Recover an axis-aligned prismatic mesh as editable planar profiles in mm."""

import argparse
import hashlib
import json
import math
from pathlib import Path


def load_mesh(path, unit):
    import numpy as np
    import open3d as o3d

    factor = {"mm": 1.0, "m": 1000.0, "inch": 25.4}[unit]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    mesh = o3d.io.read_triangle_mesh(str(path))
    if not mesh.has_triangles() or not np.isfinite(np.asarray(mesh.vertices)).all():
        raise ValueError("A finite triangle mesh is required")
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("Input mesh changed during reading")
    mesh.remove_duplicated_vertices()
    mesh.scale(factor, [0, 0, 0])
    return mesh, digest


def classify_ring(coords, tolerance):
    import numpy as np
    from shapely.geometry import Polygon

    points = np.array(coords[:-1])
    ring = {"kind": "polygon", "points_mm": points.tolist()}
    if len(points) < 8:
        return ring
    # Compare with the actual faceted circle that OpenSCAD will regenerate.
    mean = points.mean(axis=0)
    delta = points - mean
    design = np.column_stack([2 * delta, np.ones(len(points))])
    fit, _, rank, _ = np.linalg.lstsq(design, np.sum(delta**2, axis=1), rcond=None)
    if rank != 3:
        return ring
    centre = mean + fit[:2]
    delta = points - centre
    radius = np.linalg.norm(delta, axis=1).mean()
    angle = math.atan2(delta[0, 1], delta[0, 0])
    theta = angle + np.arange(len(points)) * (2 * math.pi / len(points))
    predicted = centre + radius * np.column_stack([np.cos(theta), np.sin(theta)])
    residual = Polygon(predicted).boundary.hausdorff_distance(Polygon(points).boundary)
    if residual > tolerance:
        return ring
    return dict(
        kind="faceted-circle",
        center_mm=centre.tolist(),
        diameter_mm=2 * radius,
        facets=len(points),
        start_angle_deg=math.degrees(angle),
        fit_error_mm=residual,
    )


def recover(path, unit, axis, tolerance):
    import numpy as np
    from shapely.geometry import LineString, Polygon
    from shapely.ops import unary_union
    from mesh_checks import triangle_mesh_check

    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("A positive finite surface tolerance in mm is required")
    mesh, digest = load_mesh(path, unit)
    if not mesh.is_watertight():
        raise ValueError("A watertight non-intersecting solid is required")
    vertices = np.asarray(mesh.vertices)
    faces = np.asarray(mesh.triangles)
    check = triangle_mesh_check(
        vertices.tolist(), faces.tolist(), minimum_area=0, require_closed=True
    )
    if check["result"] != "PASS":
        raise ValueError(
            "Mesh contains degenerate, duplicate or inconsistently oriented faces"
        )
    # Each cyclic permutation preserves handedness: local (u,v,w) -> mesh (x,y,z).
    axes = {"x": [1, 2, 0], "y": [2, 0, 1], "z": [0, 1, 2]}[axis]
    local = vertices[:, axes]
    low, high = local[:, 2].min(), local[:, 2].max()
    if high - low <= 2 * tolerance:
        raise ValueError("Extrusion thickness cannot be resolved at this tolerance")
    bottom = abs(local[:, 2] - low) <= tolerance
    top = abs(local[:, 2] - high) <= tolerance
    if not (bottom | top).all():
        raise ValueError("Intermediate levels require a different feature model")
    caps = []
    for side in (bottom, top):
        cap_faces = faces[side[faces].all(axis=1)]
        polygons = [Polygon(local[face, :2]) for face in cap_faces]
        cap = unary_union(polygons)
        if cap.geom_type != "Polygon" or cap.is_empty or not cap.is_valid:
            raise ValueError("Each cap must be a single connected profile")
        caps.append(cap)
    lower, upper = caps
    error = lower.boundary.hausdorff_distance(upper.boundary)
    if len(lower.interiors) != len(upper.interiors) or error > tolerance:
        raise ValueError("End profiles differ beyond the modeling tolerance")
    # A twist or crossed pairing may share cap profiles but have oblique walls.
    wall_band = lower.boundary.buffer(tolerance)
    wall_faces = faces[~(bottom[faces].all(axis=1) | top[faces].all(axis=1))]
    for face in wall_faces:
        xy = local[face, :2]
        if not wall_band.covers(LineString([*xy, xy[0]])):
            raise ValueError("Side facets do not follow the extruded cap boundary")
    rings = [
        classify_ring(r.coords, tolerance) for r in [lower.exterior, *lower.interiors]
    ]
    return dict(
        source_sha256=digest,
        unit="mm",
        input_unit=unit,
        extrusion_axis=axis,
        uvw_axes=["xyz"[i] for i in axes],
        base_mm=low,
        thickness_mm=high - low,
        cap_boundary_error_mm=error,
        tolerance_mm=tolerance,
        profiles=rings,
    )


def scad_source(features):
    # OpenSCAD apply a proper rotation from the recovered local axes to the mesh frame.
    # Matrix explicitly assigns each column of local (u,v,w) to its source axis.
    axes = features["uvw_axes"]
    matrix = [[int(name == axis) for name in axes] + [0] for axis in "xyz"] + [
        [0, 0, 0, 1]
    ]

    def compact(value):
        return json.dumps(value, allow_nan=False, separators=(",", ":"))

    lines = [f"thickness = {features['thickness_mm']};"]
    for i, ring in enumerate(features["profiles"]):
        if ring["kind"] == "faceted-circle":
            lines.extend(
                [
                    f"center_{i} = {compact(ring['center_mm'])};",
                    f"diameter_{i} = {ring['diameter_mm']};",
                ]
            )
        else:
            lines.append(f"points_{i} = {compact(ring['points_mm'])};")
    lines += [
        f"multmatrix({compact(matrix)}) translate([0,0,{features['base_mm']}])",
        "    linear_extrude(height=thickness) difference() {",
    ]
    for i, ring in enumerate(features["profiles"]):
        if ring["kind"] == "faceted-circle":
            lines.append(
                f"        translate(center_{i}) rotate({ring['start_angle_deg']}) "
                f"circle(d=diameter_{i}, $fn={ring['facets']});"
            )
        else:
            lines.append(f"        polygon(points_{i});")
    return "\n".join(lines + ["    }", ""])


def _profile_wire(points, bulges):
    import cadquery as cq
    from plate_reference import validate_outline

    points, bulges = validate_outline(points, bulges)
    path = cq.Workplane('XY').moveTo(*points[0])
    for index, (a, b) in enumerate(zip(points, points[1:] + points[:1])):
        bulge = bulges.get(index, 0)
        if bulge:
            dx, dy = b[0] - a[0], b[1] - a[1]
            middle = ((a[0] + b[0] + dy * bulge) / 2,
                      (a[1] + b[1] - dx * bulge) / 2)
            path = path.threePointArc(middle, b)
        else:
            path = path.lineTo(*b)
    return path.wire()


def _section_loops(mesh, plane, plane_precision):
    from drawing_review import section
    from shapely.geometry import Polygon

    result = section(meshes={'feature': mesh}, unit='mm', plane_precision=plane_precision, **plane)
    if result['issues']:
        raise ValueError(result['issues']['feature'])
    loops = result['sections']['feature']['loops']
    polygons = [Polygon(loop) for loop in loops]
    if any(not polygon.is_valid for polygon in polygons):
        raise ValueError('Section has an invalid loop')
    return [dict(points=points, role='void' if sum(
        other is not polygon and other.contains(polygon) for other in polygons) % 2 else 'material')
            for points, polygon in zip(loops, polygons)]


def assess_local_feature(*, family, primary, independent, exchange, limits):
    """Validate editable measurements in two registered sections and their exchange readback.

    All coordinates and limits use mm. The independent section must have a
    separate acquisition reference and a different plane from the primary.
    The input measurements and experiment output remain in the caller's job.
    """
    import cadquery as cq
    from cadtools.geometry import finite, positive
    from drawing_review import (compare_section_boundaries, match_section_boundaries,
                                registration)
    from hollow_sweeps import planar_hollow_sweep
    from joint_review import _read_step, solid_section
    from mounting_pattern import measure_pattern
    from planar_profiles import round_ended_slot_profile

    if (primary['view'] == independent['view'] or
            primary['acquisition'] == independent['acquisition']):
        raise ValueError('Supply an independent acquisition and view ID')
    if any(not row[key] for row in (primary, independent)
           for key in ('view', 'acquisition', 'source_revision', 'reference_axes')):
        raise ValueError('Supply source provenance for both sections')
    if primary['reference_axes'] != independent['reference_axes']:
        raise ValueError('Sections must use a common coordinate frame')
    first, second = [cq.Plane(tuple(row['plane']['origin']), tuple(row['plane']['x_direction']),
                             tuple(row['plane']['normal'])) for row in (primary, independent)]
    if (first.zDir.cross(second.zDir).Length <= finite(limits['parallel_tolerance']) and
            abs((first.origin - second.origin).dot(first.zDir)) <= finite(limits['plane_precision_mm'])):
        raise ValueError('Supply a separate section plane')
    if (limits['plane_precision_mm'] < 0 or limits['parallel_tolerance'] < 0
            or limits['parallel_tolerance'] >= 1):
        raise ValueError('Supply nonnegative plane precision and a parallel tolerance in [0, 1)')
    measurements = primary['measurements']
    parameters = {}
    output = dict(family=family, unit='mm', source_measurements=primary,
                  independent_measurements=independent, parameters=parameters, sections=[], issues={})
    registrations = [registration(unit='mm', **row['registration']) for row in (primary, independent)]
    output['registration_checks'] = registrations
    if any(row['result'] != 'PASS' for row in registrations):
        return dict(output, result='FAIL')

    expected = None
    if family == 'slot':
        width, first_end, last_end = [measurements[key] for key in ('width', 'first', 'last')]
        points, bulges = round_ended_slot_profile(width, first_end, last_end)
        length = positive(measurements['thickness'])
        z_base = finite(measurements['base_z'])
        expected = _profile_wire(points, bulges).extrude(length).val().translate((0, 0, z_base))
        parameters.update(width=width, first=first_end, last=last_end, thickness=length,
                          base_z=z_base, points=points, bulges=bulges)
    elif family == 'revolution':
        points = measurements['radial_section']
        bulges = {int(index): value for index, value in measurements.get('bulges', {}).items()}
        if min(point[0] for point in points) < 0:
            raise ValueError('Radial section must lie on one side of the Y axis')
        expected = _profile_wire(points, bulges).revolve(
            360, (0, 0, 0), (0, 1, 0)).val()
        parameters.update(radial_section=points, bulges=bulges, axis='y')
    elif family == 'pattern':
        circles = measurements['circles']
        checks = measure_pattern(reference=circles, observed=independent['measurements']['circles'],
                                 center_tolerance=limits['center_mm'], radius_tolerance=limits['radius_mm'])
        output['pattern_check'] = checks
        parameters.update(circles=circles, axis='z')
    elif family == 'hollow_sweep':
        stations = measurements['stations']
        normal, sides = measurements['plane_normal'], measurements['sides']
        sweep = planar_hollow_sweep(stations, plane_normal=normal, sides=sides)
        expected = dict(points=[list(point) for point in sweep['vertices']], faces=sweep['faces'])
        parameters.update(stations=stations, plane_normal=normal, sides=sides)
    else:
        raise ValueError('Select slot, pattern, revolution or hollow_sweep')

    try:
        if family == 'hollow_sweep':
            from io import BytesIO
            import trimesh
            from mesh_checks import triangle_mesh_check

            path = Path(exchange['path'])
            source_bytes = path.read_bytes()
            if hashlib.sha256(source_bytes).hexdigest() != exchange['sha256']:
                raise ValueError('Exchange mesh digest differs from the requested revision')
            if path.suffix.casefold() != '.obj':
                raise ValueError('Hollow sweep exchange requires an indexed OBJ mesh in mm')
            mesh = trimesh.load_scene(BytesIO(source_bytes), file_type='obj', process=False)
            geometries = list(mesh.geometry.values())
            if len(geometries) != 1 or not isinstance(geometries[0], trimesh.Trimesh):
                raise ValueError('Select one triangle mesh in the OBJ exchange')
            part, = geometries
            actual = dict(points=part.vertices.tolist(), faces=part.faces.tolist())
            mesh_check = triangle_mesh_check(actual['points'], actual['faces'],
                                             minimum_area=0, require_closed=True)
            if not part.is_watertight or mesh_check['result'] != 'PASS':
                raise ValueError('Exchange mesh must contain closed, oriented geometry')
        else:
            actual = _read_step(exchange)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        output['issues']['exchange'] = str(error)
        return dict(output, result='FAIL')

    tolerance = positive(limits['boundary_mm'])
    if family != 'hollow_sweep':
        chord = positive(limits['chord_error_mm'])
        if chord >= tolerance:
            raise ValueError('Section chord error must be below the boundary limit')
        tolerance -= chord

    for source in (primary, independent):
        plane = source['plane']
        if family == 'hollow_sweep':
            reconstructed, readback = [_section_loops(mesh, plane, limits['plane_precision_mm'])
                                       for mesh in (expected, actual)]
        else:
            readback = solid_section(actual, chord_error_mm=chord, include_circles=family == 'pattern', **plane)
            if family == 'pattern':
                if any(plane['normal'][i] != 0 for i in (0, 1)):
                    raise ValueError('Pattern sections must be transverse to Z')
                frame = cq.Plane(tuple(plane['origin']), tuple(plane['x_direction']),
                                 tuple(plane['normal']))
                pattern_boundaries = {}
                for name, ((x, y), radius) in circles.items():
                    center = frame.toLocalCoords(cq.Vector(x, y, plane['origin'][2]))
                    circle = cq.Edge.makeCircle(positive(radius), (center.x, center.y, 0))
                    points, _ = circle.sample(float(chord))
                    pattern_boundaries[name] = dict(role='void', points=[point.toTuple()[:2] for point in points])
                reconstructed = list(pattern_boundaries.values())
                readback = [row for row in readback if row['role'] == 'void']
            else:
                reconstructed = solid_section(expected, chord_error_mm=chord, **plane)
        reference = source['boundaries']
        comparisons = {
            name: compare_section_boundaries(
                source=reference, model=match_section_boundaries(reference, loops), tolerance=tolerance,
                obscured=source.get('obscured', []), unobserved=source.get('unobserved', []))
            for name, loops in [('reconstruction', reconstructed), ('readback', readback)]
        }
        if family == 'pattern':
            matched_bores = match_section_boundaries(pattern_boundaries, readback)
            comparisons['readback_pattern'] = measure_pattern(
                reference=source['measurements']['circles'],
                observed={name: row['circle'] for name, row in matched_bores.items() if 'circle' in row},
                center_tolerance=limits['center_mm'], radius_tolerance=limits['radius_mm'])
        output['sections'].append(dict(view=source['view'], **comparisons))

    states = [row[name]['result'] for row in output['sections']
              for name in ('reconstruction', 'readback')]
    if family == 'pattern':
        states.append(checks['result'])
        states.extend(row['readback_pattern']['result'] for row in output['sections'])
    return dict(output, exchange_sha256=exchange['sha256'],
                result='FAIL' if 'FAIL' in states else 'OPEN' if 'OPEN' in states else 'PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feature-request", type=Path)
    parser.add_argument("mesh", type=Path, nargs="?")
    parser.add_argument("new_output", type=Path, nargs="?")
    parser.add_argument("--unit", choices=["mm", "inch", "m"])
    parser.add_argument("--axis", choices=["x", "y", "z"])
    parser.add_argument("--tolerance-mm", type=float)
    args = parser.parse_args()
    prism_args = (args.mesh, args.new_output, args.unit, args.axis, args.tolerance_mm)
    if args.feature_request:
        if any(value is not None for value in prism_args):
            parser.error("--feature-request accepts only a section assessment JSON file")
        request = json.loads(args.feature_request.read_text())
        exchange = request["exchange"]
        exchange["path"] = str(args.feature_request.parent / exchange["path"])
        print(json.dumps(assess_local_feature(**request), allow_nan=False))
        return
    if any(value is None for value in prism_args):
        parser.error("supply mesh, new_output, --unit, --axis and --tolerance-mm")
    features = recover(args.mesh, args.unit, args.axis, args.tolerance_mm)
    code = scad_source(features)
    args.new_output.mkdir()
    (args.new_output / "profile.scad").write_text(code)
    (args.new_output / "features.json").write_text(
        json.dumps(features, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    main()
