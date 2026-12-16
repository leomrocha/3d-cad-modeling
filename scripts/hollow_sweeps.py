"""Construct indexed annular meshes along reviewed planar sweep stations."""

import math

from cadtools.geometry import positive, vector
from mesh_checks import shell_components


def dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b))


def cross(a, b):
    x, y, z = a
    u, v, w = b
    return y * w - z * v, z * u - x * w, x * v - y * u


def unit(values):
    direction = vector(values)
    length = positive(math.hypot(*direction))
    return [value / length for value in direction]


def planar_hollow_sweep(stations, *, plane_normal, sides):
    """Join circular rings at ordered stations in a single declared plane.

    Each station supplies a centre, forward tangent and positive inner and
    outer radii in one length unit. The annular end faces close the material.
    """
    if len(stations) < 2 or type(sides) is not int or sides < 3:
        raise ValueError('A sweep requires two stations and at least three ring sides')
    normal = unit(plane_normal)
    vertices = []
    centers = []
    tangents = []
    for station in stations:
        center = vector(station['center'])
        tangent = unit(station['tangent'])
        inner = positive(station['inner_radius'])
        outer = positive(station['outer_radius'])
        if inner >= outer or abs(dot(tangent, normal)) > 1e-10:
            raise ValueError('Rings require increasing radii and an in-plane tangent')
        if centers:
            delta = [a - b for a, b in zip(center, centers[-1])]
            direction = unit(delta)
            if (abs(dot(direction, normal)) > 1e-10 or
                    min(dot(direction, tangent), dot(direction, tangents[-1])) <= 0):
                raise ValueError('Stations must advance along both tangents in the sweep plane')
        centers.append(center)
        tangents.append(tangent)
        radial = cross(normal, tangent)
        for radius in (outer, inner):
            for index in range(sides):
                angle = math.tau * index / sides
                vertices.append(tuple(p + radius * (math.cos(angle) * r + math.sin(angle) * n)
                                      for p, r, n in zip(center, radial, normal)))

    faces = []

    def quad(a, b, c, d):
        faces.extend(((a, b, c), (a, c, d)))

    stride = 2 * sides
    last = (len(stations) - 1) * stride
    for j in range(sides):
        k = (j + 1) % sides
        quad(j, j + sides, k + sides, k)
        for base in range(0, last, stride):
            a, b = base + j, base + k
            quad(a, b, b + stride, a + stride)
            a, b = a + sides, b + sides
            quad(a, a + stride, b + stride, b)
        quad(last + j, last + k, last + k + sides, last + j + sides)

    shells = shell_components(vertices, faces)['components']
    if (len(shells) != 1 or not shells[0]['closed_manifold'] or
            shells[0]['euler_characteristic'] != 0 or shells[0]['winding'] != 'POSITIVE'):
        raise ValueError('Sweep mesh must enclose one oriented material shell with a through-bore')
    return dict(vertices=vertices, faces=faces, shell=shells[0])


def mesh_obj(vertices, faces):
    """Serialize indexed rings as OBJ with full Python float precision."""
    vertices_text = ('v ' + ' '.join(map(str, point)) for point in vertices)
    faces_text = ('f ' + ' '.join(str(index + 1) for index in face) for face in faces)
    return '\n'.join((*vertices_text, *faces_text)) + '\n'
