"""Recognize an exact straight sweep in a supported native SAB shell."""

from dataclasses import dataclass
import math


class SweepError(ValueError):
    """The native geometry does not establish a constant circular sweep."""


@dataclass(frozen=True)
class Circle:
    centre: tuple
    radius: float


@dataclass(frozen=True)
class Sweep:
    origin: tuple
    direction: tuple
    reference_direction: tuple
    depth: float
    outer: tuple | Circle
    holes: tuple


def _precision(data):
    from ezdxf.acis.sab import Decoder

    decoder = Decoder(data)
    decoder.read_header()
    # The reader consumes these two tagged doubles without retaining them.
    decoder.index -= 18
    resolution, normal = decoder.read_double_tag(), decoder.read_double_tag()
    if not math.isfinite(resolution) or resolution <= 0 or not 0 < normal < 1:
        raise SweepError("The SAB source needs positive finite modelling precision")
    return resolution, normal


def _edges(face):
    return [edge for loop in face["loops"] for edge in loop["edges"]]


def _ends(edge):
    points = edge["endpoints"]
    return points[::-1] if edge["coedge_sense"] else points


def _pairs(points):
    return zip(points, points[1:] + points[:1])


def _caps(faces, axis, resolution, normal):
    from ezdxf.math import Vec3

    parallel = [face for face in faces if face["surface_type"] == "plane-surface"
                and Vec3(face["outward_normal"]).cross(axis).magnitude <= normal]
    if not parallel:
        raise SweepError("The native sweep needs two opposing planar caps")
    reference = Vec3(parallel[0]["support"]["origin"])
    stations = [(Vec3(face["support"]["origin"]) - reference).dot(axis) for face in parallel]
    bottom, top = min(stations), max(stations)
    depth = top - bottom
    if depth <= 2 * resolution:
        raise SweepError("The native sweep needs distinct cap planes")
    groups = {}
    for face, position in zip(parallel, stations, strict=True):
        if abs(position - bottom) <= resolution:
            station, outward = 0, -axis
        elif abs(position - top) <= resolution:
            station, outward = 1, axis
        else:
            raise SweepError("The native sweep has an intermediate cap plane")
        if (Vec3(face["outward_normal"]) - outward).magnitude > normal:
            raise SweepError("The native sweep has inconsistent cap orientation")
        groups[face["face_index"]] = station
    return groups, reference + axis * bottom, depth


def _check_edge(edge, resolution, normal):
    from ezdxf.math import Vec3

    begin, end = edge["start_parameter"], edge["end_parameter"]
    if edge["curve_type"] == "straight-curve":
        location = Vec3(edge["line"]["origin"])
        direction = Vec3(edge["line"]["direction"])
        if begin >= end or direction.magnitude == 0:
            raise SweepError("The native line has an invalid trim")
        trimmed = [location + direction * parameter for parameter in (begin, end)]
    elif edge["curve_type"] == "ellipse-curve" and edge["ellipse"]["minor_to_major_ratio"] == 1:
        curve = edge["ellipse"]
        centre, axis, major = map(Vec3, (curve["center"], curve["normal"], curve["major_axis"]))
        minor = axis.cross(major)
        if not 0 < end - begin <= math.tau + normal:
            raise SweepError("The native circle has an invalid trim")
        if abs(axis.magnitude - 1) > normal or abs(axis.dot(major.normalize())) > normal:
            raise SweepError("The native circle has an invalid support frame")
        trimmed = [centre + major * math.cos(parameter) + minor * math.sin(parameter)
                   for parameter in (begin, end)]
    else:
        raise SweepError("The native sweep needs straight or circular boundary curves")
    if any(point.distance(other) > resolution
           for point, other in zip(trimmed, edge["endpoints"], strict=True)):
        raise SweepError("The native curve trims disagree with their linked vertices")


def _circle(edges, axis, resolution, normal):
    from ezdxf.math import Vec3

    first = edges[0]["ellipse"]
    centre, radius = Vec3(first["center"]), first["major_radius"]
    angles = []
    for edge in edges:
        curve = edge["ellipse"]
        direction = Vec3(curve["normal"])
        inclination = direction.cross(axis).magnitude
        if (inclination > normal or inclination * radius > resolution
                or centre.distance(curve["center"]) > resolution
                or abs(curve["major_radius"] - radius) > resolution):
            raise SweepError("The native cap loop does not follow one circular support")
        angle = edge["parameter_span"] * (1 if direction.dot(axis) > 0 else -1)
        angles.append(-angle if edge["coedge_sense"] else angle)
    total = math.fsum(angles)
    gap = abs(abs(total) - math.tau)
    if radius <= resolution or gap > normal or gap * radius > resolution or any(angle * total <= 0 for angle in angles):
        raise SweepError("The native circular boundary does not complete one revolution")
    return centre, radius, total > 0


def _wall_edges(face, caps, point, depth, resolution):
    edges = _edges(face)
    if len(face["loops"]) != 1:
        raise SweepError("The native sweep needs one boundary per lateral face")
    bases = [[], []]
    axial = []
    for edge in edges:
        station = caps.get(edge["partner_face_index"])
        start, end = map(point, _ends(edge))
        if station is not None:
            if max(abs(start.z - station * depth), abs(end.z - station * depth)) > resolution:
                raise SweepError("A lateral boundary disagrees with its linked cap")
            bases[station].append(edge)
        elif (edge["curve_type"] != "straight-curve" or start.vec2.distance(end.vec2) > resolution
              or abs(min(start.z, end.z)) > resolution or abs(max(start.z, end.z) - depth) > resolution):
            raise SweepError("The lateral boundary does not span the two cap planes")
        else:
            axial.append(edge)
    if not all(bases) or len(axial) != 2:
        raise SweepError("The native lateral face does not cover a full sweep")
    return bases, axial


def _check_wall(face, caps, axis, point, depth, resolution, normal):
    from ezdxf.math import Vec3

    bases, axial = _wall_edges(face, caps, point, depth, resolution)
    support = face["support"]
    if face["surface_type"] == "cone-surface":
        surface_axis, radius_vector = Vec3(support["axis"]), Vec3(support["major_axis"])
        if (axial[0]["edge_id"] != axial[1]["edge_id"]
                or axial[0]["partner_face_index"] != face["face_index"]
                or abs(surface_axis.magnitude - 1) > normal
                or surface_axis.cross(axis).magnitude > normal
                or abs(surface_axis.dot(radius_vector.normalize())) > normal
                or abs(radius_vector.magnitude - support["recorded_radius"]) > resolution):
            raise SweepError("The native cylindrical wall needs a full axial seam")
        support_origin = Vec3(support["origin"])
        local_origin = point(support_origin)
        height_direction = surface_axis.dot(axis)
        for station, edges in enumerate(bases):
            if any(edge["curve_type"] != "ellipse-curve" for edge in edges):
                raise SweepError("The native cylinder requires circular cap edges")
            centre, radius, forward = _circle(edges, axis, resolution, normal)
            local = point(centre)
            axial_position = (station * depth - local_origin.z) / height_direction
            expected_centre = point(support_origin + surface_axis * axial_position).vec2
            if (local.vec2.distance(expected_centre) > resolution or abs(local.z - station * depth) > resolution
                    or abs(radius - support["radius"]) > resolution or forward == (face["reversed"] != bool(station))):
                raise SweepError("The cylinder support disagrees with a linked circular cap")
        for endpoint in map(Vec3, _ends(axial[0])):
            offset = endpoint - support_origin
            radial = offset - surface_axis * offset.dot(surface_axis)
            if abs(radial.magnitude - support["radius"]) > resolution:
                raise SweepError("The axial seam lies outside its cylinder support")
        return

    outward = Vec3(face["outward_normal"])
    plane_origin = Vec3(support["origin"])
    if abs(outward.magnitude - 1) > normal or abs(outward.dot(axis)) > normal:
        raise SweepError("The lateral plane is not parallel to the sweep")
    start, end = [point(_ends(edge)[0]).vec2 for edge in axial]
    width = start.distance(end)
    if width <= resolution:
        raise SweepError("The lateral plane has coincident axial edges")
    line = (end - start) / width
    directions = []
    for edges in bases:
        spans = []
        for edge in edges:
            if edge["curve_type"] != "straight-curve":
                raise SweepError("The lateral plane needs straight cap edges")
            first, last = map(Vec3, _ends(edge))
            endpoints = [point(vertex).vec2 - start for vertex in (first, last)]
            if any(abs((vertex - plane_origin).dot(outward)) > resolution for vertex in (first, last)):
                raise SweepError("The lateral boundary differs from its plane")
            if any(abs(offset.det(line)) > resolution
                   or not -resolution <= offset.dot(line) <= width + resolution for offset in endpoints):
                raise SweepError("The lateral cap boundary is not one straight segment")
            span = (endpoints[1] - endpoints[0]).dot(line)
            spans.append(span)
        total = math.fsum(spans)
        if abs(abs(total) - width) > resolution or any(span * total <= 0 for span in spans):
            raise SweepError("The lateral cap boundary does not cover its complete segment")
        directions.append(total > 0)
    world_line = Vec3(_ends(axial[1])[0]) - Vec3(_ends(axial[0])[0])
    world_line = (world_line - axis * world_line.dot(axis)).normalize()
    upper_direction = world_line if directions[1] else -world_line
    if directions[0] == directions[1] or (upper_direction.cross(axis) + outward).magnitude > normal:
        raise SweepError("The lateral plane has inconsistent boundary orientation")


def _cap_loops(faces, caps, axis, point, depth, resolution, normal):
    from ezdxf.math import Vec3

    station_edges = [[], []]
    for face in faces:
        station = caps.get(face["face_index"])
        if station is None:
            continue
        plane_origin = Vec3(face["support"]["origin"])
        outward = Vec3(face["outward_normal"])
        for edge in _edges(face):
            if any(abs(point(vertex).z - station * depth) > resolution
                   or abs((Vec3(vertex) - plane_origin).dot(outward)) > resolution for vertex in _ends(edge)):
                raise SweepError("The native cap boundary differs from its plane")
            neighbor = caps.get(edge["partner_face_index"])
            if neighbor is None:
                station_edges[station].append(edge)
            elif neighbor != station:
                raise SweepError("An edge joins opposite cap planes")
    groups = []
    for edges in station_edges:
        outgoing = {}
        for edge in edges:
            start, end = edge["vertex_ids"][::-1] if edge["coedge_sense"] else edge["vertex_ids"]
            if start in outgoing:
                raise SweepError("The cap has a branching boundary")
            outgoing[start] = edge, end
        loops = []
        while outgoing:
            start = current = next(iter(outgoing))
            ring = []
            while current in outgoing:
                edge, current = outgoing.pop(current)
                ring.append(edge)
            if current != start:
                raise SweepError("The cap has an open boundary")
            types = {edge["curve_type"] for edge in ring}
            if types == {"ellipse-curve"}:
                centre, radius, forward = _circle(ring, axis, resolution, normal)
                outline = Circle(tuple(point(centre).vec2), radius)
            elif types == {"straight-curve"} and len(ring) >= 3:
                points = [point(_ends(edge)[0]).vec2 for edge in ring]
                area = math.fsum((first - points[0]).det(last - points[0]) for first, last in _pairs(points))
                if not area:
                    raise SweepError("The cap has a zero-area polygon")
                forward = area > 0
                outline = tuple(tuple(vertex) for vertex in points)
            else:
                raise SweepError("The native cap needs polygon or full circular bounds")
            walls = frozenset(edge["partner_face_index"] for edge in ring)
            loops.append((forward, walls, outline))
        groups.append(loops)
    return groups


def _distance_to_segment(point, first, last):
    displacement = last - first
    along = max(0.0, min(1.0, displacement.dot(point - first) / displacement.dot(displacement)))
    return point.distance(first + displacement * along)


def _check_profile(outer, holes, resolution):
    from itertools import combinations
    from ezdxf.math import Vec2, intersection_line_line_2d, is_point_in_polygon_2d

    def edges(ring):
        return list(_pairs(ring)) if isinstance(ring, list) else []

    def segment_contact(first, second):
        return (intersection_line_line_2d(first, second, virtual=False, abs_tol=0.0) is not None
                or min(_distance_to_segment(vertex, *boundary)
                       for edge, boundary in ((first, second), (second, first))
                       for vertex in edge) <= resolution)

    def boundary_contact(first, second):
        if isinstance(first, Circle):
            centre = Vec2(first.centre)
            if isinstance(second, Circle):
                distance = centre.distance(second.centre)
                return abs(first.radius - second.radius) - resolution <= distance <= first.radius + second.radius + resolution
            return any(abs(centre.distance(a) - first.radius) <= resolution
                       or (_distance_to_segment(centre, a, b) <= first.radius + resolution
                           and max(centre.distance(a), centre.distance(b)) >= first.radius - resolution)
                       for a, b in edges(second))
        if isinstance(second, Circle):
            return boundary_contact(second, first)
        return any(segment_contact(a, b) for a in edges(first) for b in edges(second))

    def contains(ring, point):
        if isinstance(ring, Circle):
            return point.distance(ring.centre) < ring.radius - resolution
        return is_point_in_polygon_2d(point, ring + ring[:1], abs_tol=resolution) == 1

    def sample(ring):
        if isinstance(ring, Circle):
            return Vec2(ring.centre) + Vec2(ring.radius, 0)
        return ring[0]

    outer, *holes = [ring if isinstance(ring, Circle) else [Vec2(vertex) for vertex in ring]
                      for ring in (outer, *holes)]
    for ring in (outer, *holes):
        segments = edges(ring)
        if any(start.distance(end) <= resolution for start, end in segments):
            raise SweepError("A cap polygon has a degenerate segment")
        for i, first in enumerate(segments):
            if any(segment_contact(first, other) for other in segments[i + 2:len(segments) - (i == 0)]):
                raise SweepError("A cap polygon crosses itself")
    if any(not contains(outer, sample(hole)) for hole in holes):
        raise SweepError("A cap opening is outside its enclosing boundary")
    if any(boundary_contact(a, b) for a, b in combinations((outer, *holes), 2)):
        raise SweepError("Cap profile boundaries touch or intersect")
    if any(contains(first, sample(second)) or contains(second, sample(first))
           for first, second in combinations(holes, 2)):
        raise SweepError("Cap openings are nested")


def recognize(data):
    from ezdxf.math import Vec3
    from native_acis import sab_features

    resolution, normal = _precision(data)
    features = sab_features(data, allow_rigid=True, edge_policy="endpoints", require_closed_shell=True)
    faces = features["face_boundary_edges"]
    if not features["cylinders"]:
        raise SweepError("The native circular sweep needs a cylindrical surface")
    if any(not math.isfinite(value) for item in features["points"] for value in item):
        raise SweepError("The transformed native sweep has nonfinite coordinates")
    axis = Vec3(features["cylinders"][0]["axis"])
    if abs(axis.magnitude - 1) > normal:
        raise SweepError("The native cylinder has an invalid axis")
    axis = axis.normalize()
    scale = max(abs(value) for item in features["points"] for value in item)
    resolution = max(resolution, math.ulp(scale))
    caps, origin, depth = _caps(faces, axis, resolution, normal)
    basis = min((Vec3(1, 0, 0), Vec3(0, 1, 0), Vec3(0, 0, 1)), key=lambda vector: abs(vector.dot(axis)))
    horizontal = (basis - axis * basis.dot(axis)).normalize()
    vertical = axis.cross(horizontal)

    def point(source):
        relative = Vec3(source) - origin
        return Vec3(relative.dot(horizontal), relative.dot(vertical), relative.dot(axis))

    checked = set()
    for face in faces:
        for edge in _edges(face):
            if edge["edge_id"] not in checked:
                _check_edge(edge, resolution, normal)
                checked.add(edge["edge_id"])
        if face["face_index"] not in caps:
            _check_wall(face, caps, axis, point, depth, resolution, normal)
    lower, upper = _cap_loops(faces, caps, axis, point, depth, resolution, normal)
    if ({(forward, walls) for forward, walls, _ in lower}
            != {(not forward, walls) for forward, walls, _ in upper}
            or len(lower) != len(upper)):
        raise SweepError("Opposite cap boundaries do not have the same lateral faces")
    outside = [ring for forward, _, ring in lower if not forward]
    holes = [ring for forward, _, ring in lower if forward]
    if len(outside) != 1:
        raise SweepError("The native cap needs one enclosing profile")
    outer = outside[0]
    _check_profile(outer, holes, resolution)
    # The bottom cap faces outward along -axis. IFC uses the profile's +axis.
    def orient(ring):
        return ring[::-1] if isinstance(ring, tuple) else ring
    return Sweep(tuple(origin), tuple(axis), tuple(horizontal), depth, orient(outer),
                 tuple(orient(ring) for ring in holes))
