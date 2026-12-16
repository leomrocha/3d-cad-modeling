"""Construct constant-thickness strip outlines from bend-line geometry."""

import math

from cadtools.geometry import positive, vector
from planar_profiles import add, cross, scale, sub
from profile_reference import validate_profile


def formed_strip_profile(centerline, thickness, inside_radii, *, max_chord_error):
    """Return a sampled closed XY outline and exact bend dimensions.

    Centerline points mark intersections of straight mid-thickness runs.
    Supply one positive inside radius per interior point. All dimensions
    use one length unit. Sampling limits the circular arc chord deviation.
    """
    wall = positive(thickness)
    error = positive(max_chord_error)
    points = [vector(point, 2) for point in centerline]
    radii = [positive(radius) for radius in inside_radii]
    if len(points) < 2 or len(radii) != len(points) - 2:
        raise ValueError('Supply one inside radius per interior centreline point')
    segments = [sub(b, a) for a, b in zip(points, points[1:])]
    lengths = [positive(math.hypot(*segment)) for segment in segments]
    units = [scale(segment, 1 / length) for segment, length in zip(segments, lengths)]
    normals = [(-y, x) for x, y in units]
    bends = []
    setbacks = [0]
    for index, inner in enumerate(radii, start=1):
        incoming, outgoing = units[index - 1:index + 1]
        turn = math.atan2(cross(incoming, outgoing), math.fsum(a * b for a, b in zip(incoming, outgoing)))
        if not 1e-10 < abs(turn) < math.pi - 1e-10:
            raise ValueError('Interior centreline directions must form a bend smaller than 180 degrees')
        direction = math.copysign(1, turn)
        middle_radius = inner + wall / 2
        setback = middle_radius * math.tan(abs(turn) / 2)
        incoming_tangent = sub(points[index], scale(incoming, setback))
        center = add(incoming_tangent, scale(normals[index - 1], direction * middle_radius))
        start_angle = math.atan2(incoming_tangent[1] - center[1], incoming_tangent[0] - center[0])
        bends.append(dict(center=center, start_angle=start_angle, turn=turn, inside_radius=inner,
                          outside_radius=inner + wall))
        setbacks.append(setback)
    setbacks.append(0)
    if any(a + b >= length for a, b, length in zip(setbacks, setbacks[1:], lengths)):
        raise ValueError('Adjacent bend tangent setbacks exhaust a straight run')

    sides = []
    for side in (-1, 1):
        boundary = [add(points[0], scale(normals[0], side * wall / 2))]
        for bend in bends:
            radius = bend['inside_radius'] if side * bend['turn'] > 0 else bend['outside_radius']
            step = 4 * math.asin(math.sqrt(min(1, error / (2 * radius))))
            samples = max(1, math.ceil(abs(bend['turn']) / step))
            if samples > 4096:
                raise ValueError('Bend exceeds the section sampling limit')
            cx, cy = bend['center']
            for index in range(samples + 1):
                angle = bend['start_angle'] + bend['turn'] * index / samples
                boundary.append([cx + radius * math.cos(angle), cy + radius * math.sin(angle)])
        boundary.append(add(points[-1], scale(normals[-1], side * wall / 2)))
        sides.append(boundary)
    outline = validate_profile(sides[0] + sides[1][::-1])
    return dict(outline=outline, thickness=wall, bends=bends, max_chord_error=error)
