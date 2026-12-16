"""Validate and preview caller-owned Sculta component recipes."""

import hashlib
import json
import math
import string

from part_index import parse_json


def read_json(path):
    return parse_json(path.read_text(encoding='utf-8'))


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f'Expected a finite number, got {value!r}')
    return value


def positive(value):
    if number(value) <= 0:
        raise ValueError(f'Expected a positive number, got {value!r}')
    return value


def fields(value, name, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError(f'{name} must be an object')
    missing = set(required) - value.keys()
    unknown = value.keys() - set(required) - set(optional)
    if missing or unknown:
        raise ValueError(f'{name}: missing fields {sorted(missing)}, unknown fields {sorted(unknown)}')


def label(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Expected a nonempty text value')
    return value


def vector(value, size):
    if not isinstance(value, list) or len(value) != size:
        raise ValueError(f'Expected {size} coordinates')
    return [number(coordinate) for coordinate in value]


def bore_dimensions(spec):
    fields(spec, 'bore pattern', ('axis', 'centers_mm', 'entry_mm', 'end_mm', 'diameter_mm',
                                  'counterbore_mm', 'depth_mm', 'tolerance_mm', 'blind'))
    axis = 'xyz'.index(spec['axis']) if spec['axis'] in ('x', 'y', 'z') else None
    centers = [vector(p, 2) for p in spec['centers_mm']]
    entry, end = number(spec['entry_mm']), number(spec['end_mm'])
    diameter = positive(spec['diameter_mm'])
    mouth = positive(spec['counterbore_mm'])
    depth = positive(spec['depth_mm'])
    tol = positive(spec['tolerance_mm'])
    if (axis is None or not centers or type(spec['blind']) is not bool or
            mouth <= diameter + 2*tol or min(depth, abs(end-entry)-depth) <= 2*tol):
        raise ValueError('Invalid stepped bore dimensions or axis')
    if len(set(map(tuple,centers))) != len(centers):
        raise ValueError('Duplicate bore centre')
    return axis, centers, entry, end, diameter, mouth, depth, tol


def validate_checks(checks):
    fields(checks, 'IFC checks', ('products', 'length_unit_m', 'tolerance_mm'))
    positive(checks['length_unit_m'])
    positive(checks['tolerance_mm'])
    products = checks['products']
    if not isinstance(products, dict) or not products:
        raise ValueError('Specify at least one named IFC Body in products')
    for name, body in products.items():
        label(name)
        fields(body, name, ('bounds_mm', 'closed'),
               ('ifc_class', 'global_id', 'shell_euler', 'signed_volume_mm3',
                'volume_tolerance_mm3', 'sections', 'bore_pattern', 'layer_stack'))
        if type(body['closed']) is not bool:
            raise ValueError(f'{name}: closed must be a boolean')
        bounds = body['bounds_mm']
        if (not isinstance(bounds, list) or len(bounds) != 2 or
                any(low > high for low, high in zip(vector(bounds[0], 3), vector(bounds[1], 3)))):
            raise ValueError(f'{name}: expected ordered world-space XYZ bounds in mm')
        for field in ('ifc_class', 'global_id'):
            if field in body:
                label(body[field])
        solid_checks = {'shell_euler', 'signed_volume_mm3', 'volume_tolerance_mm3', 'sections', 'bore_pattern', 'layer_stack'}
        if not body['closed'] and solid_checks & body.keys():
            raise ValueError(f'{name}: shell Euler, signed volume and section checks require a closed Body')
        if 'shell_euler' in body:
            euler = body['shell_euler']
            if not isinstance(euler, list) or not euler or any(type(value) is not int for value in euler):
                raise ValueError(f'{name}: shell_euler must contain integer Euler characteristics')
        if ('signed_volume_mm3' in body) != ('volume_tolerance_mm3' in body):
            raise ValueError(f'{name}: signed volume and its tolerance must appear together')
        if 'signed_volume_mm3' in body:
            number(body['signed_volume_mm3'])
            positive(body['volume_tolerance_mm3'])
        if 'bore_pattern' in body:
            bore_dimensions(body['bore_pattern'])
        if 'layer_stack' in body:
            stack = body['layer_stack']
            fields(stack, 'layer stack', ('axis','layers'))
            if stack['axis'] not in ('x','y','z') or not isinstance(stack['layers'],list) or not stack['layers']:
                raise ValueError('Provide a thickness axis and an ordered layer list')
            for layer in stack['layers']:
                fields(layer, 'material layer', ('material','thickness_mm'), ('identity',))
                if 'identity' in layer:
                    identity = layer['identity']
                    names = ('source_id','resource_id','release','source_record_id')
                    fields(identity, 'layer identity', (*names,'revision'))
                    for field in names:
                        label(identity[field])
                    if type(identity['revision']) is not int or identity['revision'] < 1:
                        raise ValueError('Expected positive material revision')
                if layer['material'] is not None:
                    label(layer['material'])
                if number(layer['thickness_mm']) < 0:
                    raise ValueError('Negative layer thickness')
        if 'sections' in body:
            validate_sections(name, body['sections'], bounds)


def validate_sections(name, sections, bounds):
    if not isinstance(sections, list) or not sections:
        raise ValueError(f'{name}: sections must be a nonempty list')
    seen = set()
    for section in sections:
        fields(section, f'{name} section',
               ('type', 'axis', 'station_mm', 'center_mm', 'outside_diameter_mm',
                'bore_diameter_mm', 'tolerance_mm'))
        if section['type'] != 'concentric_tube' or section['axis'] not in ('x', 'y', 'z'):
            raise ValueError(f'{name}: expected concentric_tube section on an x, y or z axis')
        axis = 'xyz'.index(section['axis'])
        station = number(section['station_mm'])
        if not bounds[0][axis] < station < bounds[1][axis] or (axis, station) in seen:
            raise ValueError(f'{name}: section stations must be distinct and inside expected bounds')
        seen.add((axis, station))
        vector(section['center_mm'], 2)
        if positive(section['bore_diameter_mm']) >= positive(section['outside_diameter_mm']):
            raise ValueError(f'{name}: bore diameter must be smaller than outside diameter')
        positive(section['tolerance_mm'])


def recipe_rows(raw):
    recipe = parse_json(raw.decode('utf-8'))
    fields(recipe, 'recipe', ('sizes',), ('schema_version', 'family'))
    version = recipe.get('schema_version', 0)
    if 'schema_version' in recipe or 'family' in recipe:
        if type(version) is not int or version != 1:
            raise ValueError('Supported recipe schema_version is 1')
        label(recipe.get('family'))
    rows = recipe['sizes']
    if not isinstance(rows, dict) or not rows:
        raise ValueError('Recipe sizes must contain at least one named variant')
    for size, row in rows.items():
        label(size)
        fields(row, size, ('source', 'parameters', 'checks'), ('representation', 'provenance', 'geometry'))
        if 'representation' in row:
            label(row['representation'])
        if 'geometry' in row and row['geometry'] != 'circular_sweep_v1':
            raise ValueError('Unknown geometry helper')
        label(row['source'])
        if not isinstance(row['parameters'], dict):
            raise ValueError(f'{size}: parameters must be an object')
        for param, value in row['parameters'].items():
            label(param)
            number(value)
        validate_checks(row['checks'])
    return version, recipe.get('family'), rows


def render(template, parameters):
    """Substitute only finite numeric values into an explicitly selected template."""
    source = string.Template(template)
    names = set(source.get_identifiers())
    if not source.is_valid() or names != parameters.keys():
        raise ValueError(f'Template parameters differ: expected {sorted(names)}, got {sorted(parameters)}')
    return source.substitute({key: json.dumps(number(value)) for key, value in parameters.items()})


def preview_size(raw_recipe, raw_template, size, *, base=None, assets=None, parsed=None):
    version, family, rows = parsed or recipe_rows(raw_recipe)
    if size not in rows:
        raise ValueError(f'Unsupported size {size!r}. Available sizes: {", ".join(rows)}')
    row = rows[size]
    evidence = source_evidence(row, base)
    extra = {}
    if evidence:
        extra['provenance'] = evidence
    if 'representation' in row:
        extra['representation'] = row['representation']
    if 'geometry' in row:
        obj, hashes = sweep_asset(row['parameters'])
        source = render(raw_template.decode('utf-8'), {})
        if 'load("profile.obj")' not in source:
            raise ValueError('Sweep template must load profile.obj')
        extra.update(geometry=row['geometry'], helper_sha256=hashes,
                     generated_obj_sha256=hashlib.sha256(obj).hexdigest())
        if assets is not None:
            assets['profile.obj'] = obj
    else:
        source = render(raw_template.decode('utf-8'), row['parameters'])
    preview = dict(**extra, schema_version=version, family=family, size=size, source_reference=row['source'],
                   parameters=row['parameters'], checks=row['checks'], sculta_source=source,
                   template_sha256=hashlib.sha256(raw_template).hexdigest(),
                   recipe_sha256=hashlib.sha256(raw_recipe).hexdigest())
    encoded = json.dumps(preview, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return dict(preview, preview_sha256=hashlib.sha256(encoded).hexdigest())


def source_evidence(row, base):
    from component_records import observe_file
    from pathlib import Path

    evidence = row.get('provenance', [])
    if not isinstance(evidence, list):
        raise ValueError('Expected dimension source groups')
    seen = set()
    observed = {}
    for group in evidence:
        fields(group, 'dimension group', ('parameters', 'source', 'source_sha256',
                                         'source_location', 'unit', 'evidence_status'))
        for key in ('source_location', 'unit', 'evidence_status'):
            label(group[key])
        path = Path(label(group['source']))
        if path.is_absolute() or base is None:
            raise ValueError('Expected a recipe-relative source')
        if path not in observed:
            observed[path] = observe_file(base / path)['sha256']
        if observed[path] != group['source_sha256']:
            raise ValueError(f'Check the recipe-relative source revision for {path}')
        if not isinstance(group['parameters'], list) or not group['parameters']:
            raise ValueError('A source group needs parameter names')
        for key in group['parameters']:
            if key not in row['parameters'] or key in seen:
                raise ValueError(f'Unknown or repeated parameter reference {key}')
            seen.add(key)
    if 'provenance' in row and seen != row['parameters'].keys():
        raise ValueError('Each parameter requires exactly one source group')
    return evidence


def sweep_asset(parameters):
    import hollow_sweeps
    from pathlib import Path

    fields(parameters, 'circular sweep', ('angle_deg', 'bend_radius_mm', 'outer_radius_mm',
                                          'inner_radius_mm', 'sides', 'intervals'))
    bend = positive(parameters['bend_radius_mm'])
    angle = positive(parameters['angle_deg'])
    intervals, sides = parameters['intervals'], parameters['sides']
    if (angle > 180 or positive(parameters['outer_radius_mm']) >= bend or
            type(intervals) is not int or type(sides) is not int or intervals < 2 or
            sides < 3 or sides * intervals > 200000):
        raise ValueError('Invalid circular sweep radius, angle or sampling')
    stations = []
    for i in range(intervals + 1):
        t = math.radians(angle*i/intervals)
        stations.append(dict(center=(bend*math.sin(t), bend*(1-math.cos(t)), 0),
                             tangent=(math.cos(t), math.sin(t), 0),
                             inner_radius=parameters['inner_radius_mm'],
                             outer_radius=parameters['outer_radius_mm']))
    mesh = hollow_sweeps.planar_hollow_sweep(stations, plane_normal=(0,0,1), sides=sides)
    obj = hollow_sweeps.mesh_obj(mesh['vertices'], mesh['faces']).encode('ascii')
    return obj, {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in (Path(__file__), Path(hollow_sweeps.__file__))}
