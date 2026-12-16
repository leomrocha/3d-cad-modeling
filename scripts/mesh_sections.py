"""Measure Cartesian sections through an indexed triangular mesh."""

from collections import defaultdict
import math

from feature_checks import comparison


def section_loops(vertices, faces, *, axis, station, plane_tolerance=1e-8):
    """Return closed 2D loops in ascending transverse axis order.

    Intersections use the input mesh's shared edge indices. Choose a plane
    clear of mesh vertices. The caller supplies one coordinate unit.
    """
    offsets = [vertex[axis] - station for vertex in vertices]
    if any(abs(offset) <= plane_tolerance for offset in offsets):
        raise ValueError('Section plane crosses a mesh vertex. Select an interior station between mesh vertices')
    transverse = [i for i in range(3) if i != axis]
    neighbours = defaultdict(set)
    points = {}
    for face in faces:
        crossings = []
        for a, b in zip(face, (*face[1:], face[0])):
            if (offsets[a] < 0) == (offsets[b] < 0):
                continue
            edge = tuple(sorted((a, b)))
            if edge not in points:
                fraction = offsets[a] / (offsets[a] - offsets[b])
                points[edge] = tuple(vertices[a][i] + fraction * (vertices[b][i] - vertices[a][i])
                                     for i in transverse)
            crossings.append(edge)
        if crossings:
            first, second = crossings
            neighbours[first].add(second)
            neighbours[second].add(first)
    if not points or any(len(neighbours[edge]) != 2 for edge in points):
        raise ValueError('Section intersections must form closed, unbranched loops')

    loops = []
    remaining = set(points)
    for start in points:
        if start not in remaining:
            continue
        loop = []
        prev, edge = None, start
        while edge in remaining:
            remaining.remove(edge)
            loop.append(points[edge])
            next_edge = min(neighbours[edge] - {prev})
            prev, edge = edge, next_edge
        if edge != start or len(loop) < 3:
            raise ValueError('Section loop cannot be traced')
        loops.append(loop)
    return loops


def radial_limits(loop, center):
    """Find radial extrema along complete polygon segments about one centre."""
    points = [(x - center[0], y - center[1]) for x, y in loop]
    nearest = math.inf
    angles = []
    for (x, y), (a, b) in zip(points, points[1:] + points[:1]):
        dx, dy = a - x, b - y
        length_squared = dx * dx + dy * dy
        if length_squared == 0:
            raise ValueError('Section contains a zero-length edge')
        fraction = min(1.0, max(0.0, -(x * dx + y * dy) / length_squared))
        nearest = min(nearest, math.hypot(x + fraction * dx, y + fraction * dy))
        angles.append(math.atan2(x * b - y * a, x * a + y * b))
    if nearest == 0 or not math.isclose(abs(math.fsum(angles)), math.tau, abs_tol=1e-9):
        raise ValueError('Section loop must enclose the declared centre once')
    return nearest, max(math.hypot(*p) for p in points)


def concentric_tube_section(vertices, faces, section):
    """Compare the boundaries of one circular bore and its outside wall."""
    axis = 'xyz'.index(section['axis'])
    station = section['station_mm']
    loops = section_loops(vertices, faces, axis=axis, station=station)
    if len(loops) != 2:
        raise ValueError(f'Tube section at {station:g} mm must contain exactly two closed loops')
    inner, outer = sorted(radial_limits(loop, section['center_mm']) for loop in loops)
    if inner[1] >= outer[0]:
        raise ValueError(f'Tube section at {station:g} mm has overlapping radial ranges')
    outer_diameter = section['outside_diameter_mm']
    bore_diameter = section['bore_diameter_mm']
    wall = (outer_diameter - bore_diameter) / 2
    tolerance = section['tolerance_mm']
    metrics = (
        ('outside diameter range', [2 * radius for radius in outer], outer_diameter),
        ('bore diameter range', [2 * radius for radius in inner], bore_diameter),
        ('radial wall bounds', [outer[0] - inner[1], outer[1] - inner[0]], wall),
    )
    observations = [comparison(name, actual, [target, target], tolerance,
                               method='IFC Body mesh section') for name, actual, target in metrics]
    for result in observations:
        if result['result'] != 'PASS':
            raise ValueError(f"Tube section at {station:g} mm: {result['check']} measured "
                             f"{result['observed']} mm, expected {result['expected']} mm "
                             f"within {tolerance:g} mm")
    return dict(type='concentric_tube', axis=section['axis'], station_mm=station,
                center_mm=section['center_mm'], measurements=observations)
