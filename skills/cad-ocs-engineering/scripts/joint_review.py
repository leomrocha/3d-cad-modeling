"""Measure prismatic cuts and fitted member ends in a declared millimetre frame."""

from itertools import combinations
import math

from sculta_ifc_recipe import label, positive, vector


def _prism(spec):
    """Build one straight extrusion from its origin, x direction and normal."""
    import cadquery as cq
    plane = cq.Plane(tuple(vector(spec['origin_mm'], 3)), tuple(vector(spec['x_direction'], 3)),
                     tuple(vector(spec['axis'], 3)))
    points = [tuple(vector(p, 2)) for p in spec['profile_mm']]
    if len(points) < 3 or len(set(points)) != len(points):
        raise ValueError('Specify at least three distinct profile points without repeating the first')
    part = cq.Workplane(plane).polyline(points).close().extrude(positive(spec['length_mm'])).val()
    return _solid(part)


def _solid(part):
    solids = part.Solids()
    if not part.isValid() or len(solids) != 1 or solids[0].Volume() <= 0:
        raise ValueError('Expected one valid solid with positive volume')
    return solids[0]


def _volume(part):
    if not part.isValid():
        raise ValueError('Invalid solid intersection')
    return math.fsum(solid.Volume() for solid in part.Solids())


def _pairs(parts):
    return [dict(pair=[left, right], overlap_mm3=_volume(a.intersect(b)),
                 gap_mm=a.distance(b)) for (left, a), (right, b) in combinations(parts.items(), 2)]


def _sections(part, stations_mm):
    import cadquery as cq
    rows = []
    for z in stations_mm:
        plane = cq.Face.makePlane(basePnt=(0, 0, z))
        row = dict(z_mm=z, areas_mm2=[])
        for solid in part.Solids():
            row['areas_mm2'].extend(face.Area() for face in solid.intersect(plane).Faces())
        rows.append(row)
    return rows


def receiving_cuts(*, receiver, cutters, stations_mm):
    """Check all simultaneous cuts in receiver space and the residual world-Z sections."""
    if len(cutters) < 2:
        raise ValueError('Supply two or more incoming cutters')
    host = _prism(receiver)
    tools, distances = {}, {}
    for name, spec in cutters.items():
        tool = _prism(spec)
        tools[label(name)] = host.intersect(tool)
        if not tools[name].Solids():
            raise ValueError(f'Cutter misses receiver: {name}')
        distances[name] = [dict(face_center_mm=face.Center().toTuple(), distance_mm=tool.distance(face))
                           for face in host.Faces()]
    remaining = host.cut(*tools.values())
    return dict(cuts=_pairs(tools), remaining_volume_mm3=_volume(remaining),
                connected_solids=len(remaining.Solids()), exterior=distances,
                sections=_sections(remaining, vector(stations_mm, len(stations_mm))))


def _trim(part, plane):
    import cadquery as cq
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace
    from OCP.gp import gp_Pnt

    base, normal, inside = [vector(plane[key], 3) for key in ('origin_mm', 'normal', 'keep_mm')]
    if not sum((v - p) * n for v, p, n in zip(inside, base, normal)):
        raise ValueError('Keep point must be strictly on one side of the separation plane')
    face = cq.Face.makePlane(basePnt=tuple(base), dir=tuple(normal))
    half = cq.Shape.cast(BRepPrimAPI_MakeHalfSpace(face.wrapped, gp_Pnt(*inside)).Solid())
    return _solid(part.intersect(half))


def fit_solids(receiver, members):
    """Return closed solids for use by a CAD writer. Keep receiver geometry intact."""
    host = _prism(receiver)
    fitted = {}
    for name, spec in members.items():
        solid = _prism(spec)
        for plane in spec.get('separation_planes', []):
            solid = _trim(solid, plane)
        fitted[label(name)] = _solid(solid.cut(host))
    return host, fitted


def _patches(part, host):
    return [dict(center_mm=patch.Center().toTuple(), area_mm2=patch.Area())
            for face in part.Faces() for support in host.Faces()
            for patch in face.intersect(support).Faces()]


def fit_ends(*, receiver, members):
    """Measure geometric bearing patches independently of allowable fit or load."""
    if not members:
        raise ValueError('Supply incoming members')
    host, fitted = fit_solids(receiver, members)
    rows = {}
    for name, part in fitted.items():
        patches = _patches(part, host)
        rows[name] = dict(volume_mm3=part.Volume(), bearing=patches, gap_mm=part.distance(host),
                          overlap_mm3=_volume(part.intersect(host)), has_bearing=bool(patches))
    return dict(members=rows, pairs=_pairs(fitted))


def _read_step(pin):
    from batch_creation import load_solid
    from operation_catalogue import file_digest

    path = pin['path']
    if file_digest(path) != pin['sha256']:
        raise ValueError('STEP digest differs from the requested revision')
    shape = load_solid(path)
    if file_digest(path) != pin['sha256']:
        raise ValueError('STEP changed during inspection')
    return shape


def _wall_layer(shape, window):
    """Measure an XY opening and the obstruction inside the requested rectangular prism."""
    import cadquery as cq
    from batch_creation import TOL

    x, y, width, height = vector(window, 4)
    positive(width)
    positive(height)
    box = shape.BoundingBox()
    probe = cq.Solid.makeBox(width, height, box.zlen, (x, y, box.zmin))
    rims = []
    for z in (box.zmin, box.zmax):
        point = cq.Vertex.makeVertex(x + width / 2, y + height / 2, z)
        regions = [cq.Face.makeFromWires(wire)
                   for face in shape.Faces()
                   if face.geomType() == 'PLANE' and
                   all(abs(v.Z - z) <= TOL for v in face.Vertices())
                   for wire in face.innerWires()]
        rims.append([f.Area() for f in regions if f.distance(point) <= TOL])
    return dict(extent_z_mm=[box.zmin, box.zmax], thickness_mm=box.zlen,
                inner_loops_mm2=rims, obstruction_mm3=_volume(shape.intersect(probe)))


def _step_property(pins, property_name, window_xy_mm):
    solids = {label(name): _read_step(pin) for name, pin in pins.items()}
    if property_name == 'bores' and len(solids) == 1:
        from batch_modification import retained_bores
        # Each revision supplies its own observed diameters. Reusing the first
        # revision's nominal would hide permissible changes to an actual bore.
        shape, = solids.values()
        bores = [row['before'] for row in retained_bores(shape, shape, [])]
        return dict(bores=sorted(bores, key=lambda row: row['entry']))
    if property_name == 'opening' and solids:
        layers = {name: _wall_layer(part, window_xy_mm) for name, part in solids.items()}
        return dict(layers=layers, obstruction_mm3=math.fsum(r['obstruction_mm3'] for r in layers.values()))
    if property_name == 'contact' and len(solids) == 2:
        left, right = solids.values()
        patches = _patches(left, right)
        return dict(patches=patches, common_face_area_mm2=math.fsum(p['area_mm2'] for p in patches),
                    overlap_mm3=_volume(left.intersect(right)), gap_mm=left.distance(right))
    raise ValueError('Supply one bore host, one or more wall layers or two contact members')


def step_comparison(*, baseline, candidate, property_name, window_xy_mm=None):
    """Reopen both STEP outputs and read the same property in a common mm frame."""
    if not baseline or set(baseline) != set(candidate):
        raise ValueError('Supply matching STEP occurrence names for each route')
    results = dict(property_name=property_name, stage='STEP readback', unit='mm', issues={})
    for name, pins in [('baseline', baseline), ('candidate', candidate)]:
        try:
            results[name] = dict(sha256={k: p['sha256'] for k, p in pins.items()},
                                 **_step_property(pins, property_name, window_xy_mm))
        except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
            results['issues'][name] = str(error)
    if 'baseline' in results and 'candidate' in results:
        first, second = results['baseline'], results['candidate']
        if property_name == 'bores':
            results['count_change'] = len(second['bores']) - len(first['bores'])
        else:
            keys = ('obstruction_mm3',) if property_name == 'opening' else (
                'gap_mm', 'overlap_mm3', 'common_face_area_mm2')
            results['change'] = {key: second[key] - first[key] for key in keys}
    return results


def solid_section(shape, *, origin, normal, x_direction, chord_error_mm, include_circles=False):
    """Read material and void loops from a cross-section of a CAD solid in mm."""
    import cadquery as cq
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.Precision import Precision
    from OCP.TopoDS import TopoDS

    chord_error = float(positive(chord_error_mm))
    plane = cq.Plane(tuple(vector(origin, 3)), tuple(vector(x_direction, 3)),
                     tuple(vector(normal, 3)))
    faces = cq.Workplane(plane).newObject([shape]).section().val().Faces()
    rows = []
    for face in faces:
        for role, wire in [('material', face.outerWire()),
                           *(('void', inner) for inner in face.innerWires())]:
            edges = BRepTools_WireExplorer(wire.wrapped)
            points = []
            while edges.More():
                edge = cq.Edge(edges.Current())
                start = cq.Vertex(TopoDS.Vertex_s(edges.CurrentVertex())).Center()
                samples, _ = edge.sample(chord_error)
                if edge.IsClosed():
                    points.extend(plane.toLocalCoords(point).toTuple()[:2] for point in samples)
                else:
                    if (start - samples[-1]).Length < (start - samples[0]).Length:
                        samples.reverse()
                    points.extend(plane.toLocalCoords(point).toTuple()[:2] for point in samples[:-1])
                edges.Next()
            row = dict(role=role, points=points)
            if include_circles and role == 'void':
                circle_edges = wire.Edges()
                if circle_edges and all(edge.geomType() == 'CIRCLE' for edge in circle_edges):
                    center = circle_edges[0].arcCenter()
                    radius = circle_edges[0].radius()
                    precision = Precision.Confusion_s()
                    if all((edge.arcCenter() - center).Length <= precision
                           and abs(edge.radius() - radius) <= precision
                           for edge in circle_edges[1:]):
                        row['circle'] = (center.toTuple()[:2], radius)
            rows.append(row)
    return rows


def step_section(*, pin, **plane):
    """Reopen a pinned STEP solid and measure its section directly."""
    return solid_section(_read_step(pin), **plane)
