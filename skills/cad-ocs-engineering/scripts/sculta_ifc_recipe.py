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
                'volume_tolerance_mm3', 'sections'))
        if type(body['closed']) is not bool:
            raise ValueError(f'{name}: closed must be a boolean')
        bounds = body['bounds_mm']
        if (not isinstance(bounds, list) or len(bounds) != 2 or
                any(low > high for low, high in zip(vector(bounds[0], 3), vector(bounds[1], 3)))):
            raise ValueError(f'{name}: expected ordered world-space XYZ bounds in mm')
        for field in ('ifc_class', 'global_id'):
            if field in body:
                label(body[field])
        solid_checks = {'shell_euler', 'signed_volume_mm3', 'volume_tolerance_mm3', 'sections'}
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
        fields(row, size, ('source', 'parameters', 'checks'))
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


def preview_size(raw_recipe, raw_template, size):
    version, family, rows = recipe_rows(raw_recipe)
    if size not in rows:
        raise ValueError(f'Unsupported size {size!r}. Available sizes: {", ".join(rows)}')
    row = rows[size]
    source = render(raw_template.decode('utf-8'), row['parameters'])
    preview = dict(schema_version=version, family=family, size=size, source_reference=row['source'],
                   parameters=row['parameters'], checks=row['checks'], sculta_source=source,
                   template_sha256=hashlib.sha256(raw_template).hexdigest(),
                   recipe_sha256=hashlib.sha256(raw_recipe).hexdigest())
    encoded = json.dumps(preview, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return dict(preview, preview_sha256=hashlib.sha256(encoded).hexdigest())
