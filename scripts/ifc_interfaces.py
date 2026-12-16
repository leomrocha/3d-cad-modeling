"""Measure planar bore rims and directed gaps between posed IFC sections."""

from collections import Counter, defaultdict
import math

from mesh_sections import section_loops
from sculta_ifc_recipe import bore_dimensions, fields, number, vector
from step_placements import apply, cross, dot


def face_rims(vertices, faces, axis, level, tolerance):
    edges = Counter()
    for face in faces:
        if all(abs(vertices[i][axis] - level) <= tolerance for i in face):
            for i, j in zip(face, face[1:] + face[:1]):
                edges[tuple(sorted((i, j)))] += 1
    links = defaultdict(set)
    for (i, j), count in edges.items():
        if count == 1:
            links[i].add(j)
            links[j].add(i)
    if any(len(row) != 2 for row in links.values()):
        raise ValueError("Ambiguous planar boundary at bore station")
    while links:
        start = next(iter(links))
        previous, current = None, start
        loop = []
        while current in links:
            loop.append(vertices[current])
            following = min(links.pop(current) - {previous})
            previous, current = current, following
        if current != start:
            raise ValueError("Broken planar rim")
        yield loop


def measure_rim(vertices, faces, axis, level, center, diameter, tolerance):
    candidates = []
    for loop in face_rims(vertices, faces, axis, level, tolerance):
        points = [tuple(x for i, x in enumerate(p) if i != axis) for p in loop]
        if len(points) < 8:
            continue
        mid = [(min(values) + max(values)) / 2 for values in zip(*points)]
        radii = [math.dist(mid, p) for p in points]
        if (
            math.dist(mid, center) > tolerance
            or max(abs(2 * r - diameter) for r in radii) > tolerance
        ):
            continue
        angles = sorted(math.atan2(y - mid[1], x - mid[0]) for x, y in points)
        if (
            max(b - a for a, b in zip(angles, angles[1:] + [angles[0] + math.tau]))
            > math.pi / 3
        ):
            continue
        candidates.append(
            dict(
                center_mm=mid,
                diameter_mm=2 * math.fsum(radii) / len(radii),
                station_mm=math.fsum(p[axis] for p in loop) / len(loop),
            )
        )
    if len(candidates) != 1:
        raise ValueError(
            f"Expected one diameter {diameter} mm rim at {center}, station {level} mm"
        )
    return candidates[0]


def bore_pattern(vertices, faces, spec):
    axis, centers, entry, end, diameter, mouth, depth, tol = bore_dimensions(spec)
    shoulder = entry + math.copysign(depth, end - entry)
    rows = []
    for center in centers:
        rims = [
            measure_rim(vertices, faces, axis, z, center, d, tol)
            for z, d in (
                (entry, mouth),
                (shoulder, mouth),
                (shoulder, diameter),
                (end, diameter),
            )
        ]
        measured = abs(rims[0]["station_mm"] - rims[1]["station_mm"])
        if abs(measured - depth) > tol:
            raise ValueError("Counterbore depth mismatch")
        # An axial ray at the centre must reach the blind floor or pass the exit.
        levels = []
        for face in faces:
            points = [vertices[i] for i in face]
            a, b, c = [[x for j, x in enumerate(p) if j != axis] for p in points]
            det = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(det) < 1e-14:
                continue
            x, y = center[0] - c[0], center[1] - c[1]
            u = ((b[1] - c[1]) * x + (c[0] - b[0]) * y) / det
            v = ((c[1] - a[1]) * x + (a[0] - c[0]) * y) / det
            if min(u, v, 1 - u - v) >= -1e-10:
                levels.append(
                    sum(p[axis] * w for p, w in zip(points, (u, v, 1 - u - v)))
                )
        if any(
            min(entry, end) - tol <= z <= max(entry, end) + tol and abs(z - end) > tol
            for z in levels
        ):
            raise ValueError("Bore centreline is obstructed")
        if any(abs(z - end) <= tol for z in levels) != spec["blind"]:
            raise ValueError("Blind floor or through exit mismatch")
        rows.append(dict(rims=rims, depth_mm=measured, blind=spec["blind"]))
    positions = [row["rims"][0]["center_mm"] for row in rows]
    pitch = [math.dist(a, b) for a, b in zip(positions, positions[1:])]
    if any(
        p <= tol or abs(p - math.dist(a, b)) > tol
        for p, a, b in zip(pitch, centers, centers[1:])
    ):
        raise ValueError("Bore pitch mismatch")
    return dict(holes=rows, pitches_mm=pitch)


def posed_section(mesh, matrix, axis, station):
    rows = [vector(row, 4) for row in matrix]
    if len(rows) != 4 or rows[3] != [0, 0, 0, 1]:
        raise ValueError("Expected homogeneous 4 by 4 placement")
    x, y, z = [row[:3] for row in rows[:3]]
    if (
        any(abs(dot(v, v) - 1) > 1e-9 for v in (x, y, z))
        or abs(dot(x, y)) > 1e-9
        or math.dist(cross(x, y), z) > 1e-9
    ):
        raise ValueError("Expected a rigid right-handed placement")
    points = [apply(rows, p) for p in mesh["points"]]
    return section_loops(points, mesh["faces"], axis=axis, station=station)


def profile_gap(first, second, spec):
    """Compare selected facing boundaries along a positive Cartesian direction."""
    fields(
        spec,
        "section gap",
        ("axis", "station_mm", "direction", "span_mm", "first", "second"),
    )
    if (
        spec["axis"] not in ("x", "y", "z")
        or spec["direction"] not in ("x", "y", "z")
        or spec["axis"] == spec["direction"]
    ):
        raise ValueError("Specify distinct Cartesian plane and gap axes")
    axis = "xyz".index(spec["axis"])
    transverse = "xyz".replace(spec["axis"], "")
    gap_index = transverse.index(spec["direction"])
    low, high = vector(spec["span_mm"], 2)
    if high <= low:
        raise ValueError("Expected an increasing section span")
    profiles = []
    stations = {low, high}
    for key, mesh in zip(("first", "second"), (first, second)):
        item = spec[key]
        loops = posed_section(mesh, item["matrix"], axis, number(spec["station_mm"]))
        if "loop" in item:
            # Sort by absolute enclosed area so a tube bore precedes its outside wall.
            def area(loop):
                return abs(
                    math.fsum(
                        x * v - y * u
                        for (x, y), (u, v) in zip(loop, loop[1:] + loop[:1])
                    )
                )

            index = item["loop"]
            if type(index) is not int or not 0 <= index < len(loops):
                raise ValueError("Section loop index outside the measured set")
            loops = [sorted(loops, key=area)[index]]
        if item["side"] not in ("min", "max"):
            raise ValueError("Select min or max facing boundary")
        edges = []
        for loop in loops:
            points = [(p[1 - gap_index], p[gap_index]) for p in loop]
            for a, b in zip(points, points[1:] + points[:1]):
                (x, y), (u, v) = sorted((a, b))
                if u <= low or x >= high or u == x:
                    continue
                stations.update((max(low, x), min(high, u)))
                edges.append((x, y, u, v))
        profiles.append((edges, min if item["side"] == "min" else max))
    samples = []
    ordered = sorted(stations)
    for left, right in zip(ordered, ordered[1:]):
        values = []
        for edges, choose in profiles:
            active = [(x, y, u, v) for x, y, u, v in edges if x <= left and u >= right]
            if not active:
                raise ValueError("Section does not cover the requested span")
            values.append(
                [
                    choose(y + (v - y) * (s - x) / (u - x) for x, y, u, v in active)
                    for s in (left, right)
                ]
            )
        for s, a, b in zip((left, right), *values):
            samples.append((b - a, s))
    minimum, maximum = min(samples), max(samples)
    return dict(
        minimum_mm=minimum[0],
        minimum_at_mm=minimum[1],
        maximum_mm=maximum[0],
        maximum_at_mm=maximum[1],
        station_axis=transverse[1 - gap_index],
        pose=spec,
    )


def layer_stack(product, spec, bounds, scale, tolerance):
    from ifcopenshell.util.element import get_material

    fields(spec, "layer stack", ("axis", "layers"))
    if spec["axis"] not in ("x", "y", "z"):
        raise ValueError("Specify a Cartesian layer thickness axis")
    axis = "xyz".index(spec["axis"])
    material = get_material(product, should_skip_usage=True)
    if not material or not material.is_a("IfcMaterialLayerSet"):
        raise ValueError(f"{product.Name}: expected a material layer set")
    layers = []
    for layer, expected in zip(material.MaterialLayers, spec["layers"], strict=True):
        fields(expected, "material layer", ("material", "thickness_mm"), ("identity",))
        name = layer.Material.Name if layer.Material else None
        thickness = layer.LayerThickness * scale * 1000
        target = number(expected["thickness_mm"])
        if (
            name != expected["material"]
            or target < 0
            or abs(thickness - target) > tolerance
        ):
            raise ValueError(
                f"{product.Name}: layer {len(layers) + 1} observed {name}, {thickness:g} mm"
            )
        layers.append(dict(material=name, thickness_mm=thickness))
        if "identity" in expected:
            layers[-1]["requested_identity"] = expected["identity"]
    total = math.fsum(layer["thickness_mm"] for layer in layers)
    if not layers or abs(bounds[1][axis] - bounds[0][axis] - total) > tolerance:
        raise ValueError("Layer sum differs from the measured panel thickness")
    return dict(axis=spec["axis"], layers=layers, total_mm=total)
