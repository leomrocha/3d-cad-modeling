#!/usr/bin/env python3
"""Generate or export a Sculta-Pipe model and check the reopened IFC body geometry."""

import argparse
from itertools import batched
import json
import math
import os
from pathlib import Path
import resource
import shutil
import subprocess
import tempfile

from ifc_interfaces import bore_pattern, layer_stack, profile_gap
from mesh_checks import shell_components, triangle_mesh_check
from mesh_sections import concentric_tube_section
from sculta_ifc_recipe import fields, positive, preview_size, read_json, recipe_rows, source_evidence, validate_checks
from sculta_ifc_workflow import companion, digest, qualify

MIB = 1024 ** 2
SCHEMA = 'IFC4X3_ADD2'


def body_representation(product):
    if product.Representation is None:
        return None
    bodies = [rep for rep in product.Representation.Representations
              if rep.RepresentationIdentifier == 'Body']
    if len(bodies) > 1:
        raise ValueError(f'{product.Name}: multiple Body representations')
    return bodies[0] if bodies else None


def check_ifc(path, checks, *, world_vertices=None):
    """Read body placements and geometry independently with IfcOpenShell."""
    validate_checks(checks)
    import ifcopenshell
    import ifcopenshell.geom
    from ifcopenshell.util.unit import calculate_unit_scale

    expected_products = checks['products']
    length_tolerance = checks['tolerance_mm']
    try:
        model = ifcopenshell.open(str(path))
    except ifcopenshell.Error as error:
        raise ValueError(f'Cannot reopen exported IFC: {error}') from error
    if model.schema_identifier != SCHEMA:
        raise ValueError(f'IFC schema {model.schema_identifier} differs from {SCHEMA}')
    projects = model.by_type('IfcProject')
    if len(projects) != 1 or projects[0].UnitsInContext is None:
        raise ValueError('Expected one IFC project with assigned units')
    length_units = [unit for unit in projects[0].UnitsInContext.Units
                    if getattr(unit, 'UnitType', None) == 'LENGTHUNIT']
    scale = calculate_unit_scale(model)
    if len(length_units) != 1 or not math.isclose(scale, checks['length_unit_m'], rel_tol=1e-12):
        raise ValueError(f'IFC project length unit differs from expectation: {scale:g} m per unit')

    settings = ifcopenshell.geom.settings()
    settings.set('use-world-coords', True)
    settings.set('convert-back-units', False)
    settings.set('weld-vertices', True)
    products = {}
    for product in model.by_type('IfcProduct'):
        body = body_representation(product)
        if body is None:
            continue
        if not product.Name or product.Name in products:
            raise ValueError(f'IFC Body names must be distinct and nonempty: {product.Name!r}')
        products[product.Name] = product, body
    if products.keys() != expected_products.keys():
        raise ValueError(f'Expected IFC Body names {sorted(expected_products)}, got {sorted(products)}')

    observed = {}
    for name, expected in expected_products.items():
        product, body = products[name]
        for field, actual in (('ifc_class', product.is_a()), ('global_id', product.GlobalId)):
            if field in expected and expected[field] != actual:
                raise ValueError(f'{name}: expected {field} {expected[field]!r}, got {actual!r}')
        # Keep the shape owner alive while reading its geometry buffers.
        shape = ifcopenshell.geom.create_shape(settings, product, body)
        coords = shape.geometry.verts
        vertices = [tuple(value * 1000 for value in point) for point in batched(coords, 3)]
        faces = list(batched(shape.geometry.faces, 3))
        closed = expected['closed']
        gate = triangle_mesh_check(vertices, faces, minimum_area=0, require_closed=closed)
        if gate['result'] != 'PASS' or gate['oriented_edge_closed'] != closed:
            raise ValueError(f'{name}: triangle or closure check failed: {gate}')
        bounds = [list(extreme(axis) for axis in zip(*vertices)) for extreme in (min, max)]
        target = expected['bounds_mm']
        if any(not math.isclose(a, b, rel_tol=0, abs_tol=length_tolerance)
               for aa, bb in zip(bounds, target) for a, b in zip(aa, bb)):
            raise ValueError(f'{name}: world bounds {bounds} mm differ from {target} mm')
        row = dict(ifc_class=product.is_a(), global_id=product.GlobalId, bounds_mm=bounds,
                   representation=body.RepresentationType, closed=closed,
                   vertices=gate['vertices'], triangles=gate['triangles'])
        if closed:
            shells = shell_components(vertices, faces)['components']
            if any(not shell['closed_manifold'] or shell['winding'] == 'ZERO' for shell in shells):
                raise ValueError(f'{name}: closed manifold or nonzero shell volume check failed')
            euler = sorted(shell['euler_characteristic'] for shell in shells)
            volume = math.fsum(shell['signed_volume'] for shell in shells)
            if 'shell_euler' in expected and sorted(expected['shell_euler']) != euler:
                raise ValueError(f'{name}: shell Euler characteristics {euler} differ from expectation')
            if 'signed_volume_mm3' in expected:
                if not math.isclose(volume, expected['signed_volume_mm3'],
                                    abs_tol=expected['volume_tolerance_mm3'], rel_tol=0):
                    raise ValueError(f'{name}: signed volume {volume:g} mm³ differs from expectation')
            row.update(shell_euler=euler, signed_volume_mm3=volume,
                       shell_signed_volumes_mm3=[shell['signed_volume'] for shell in shells])
        if 'sections' in expected:
            row['sections'] = [concentric_tube_section(vertices, faces, section)
                               for section in expected['sections']]
        if 'bore_pattern' in expected:
            row['bore_pattern'] = bore_pattern(vertices, faces, expected['bore_pattern'])
        if 'layer_stack' in expected:
            row['layer_stack'] = layer_stack(product, expected['layer_stack'], bounds, scale, length_tolerance)
        observed[name] = row
        if world_vertices is not None:
            world_vertices[name] = dict(id=name, points=vertices, faces=faces, face_count=len(faces), closed=closed)
    return dict(schema=SCHEMA, reader=f'IfcOpenShell/{ifcopenshell.version}',
                length_unit_m=scale, products=observed)


def checked_file(path, checks, world_vertices=None):
    model_hash = digest(path)
    observed = check_ifc(path, checks, world_vertices=world_vertices)
    if digest(path) != model_hash:
        raise ValueError(f'IFC changed during verification: {path}')
    return model_hash, observed


def compare_ifc(baseline, candidate, checks_path, match_vertices):
    checks_hash = digest(checks_path)
    checks = read_json(checks_path)
    reference_points = {} if match_vertices else None
    candidate_points = {} if match_vertices else None
    baseline_hash, before = checked_file(baseline, checks, reference_points)
    candidate_hash, after = checked_file(candidate, checks, candidate_points)
    if digest(checks_path) != checks_hash:
        raise ValueError('Check file changed during regression comparison')
    matches = {}
    if match_vertices:
        from assembly_verification import match_world_vertices

        for name, reference in reference_points.items():
            result = match_world_vertices([reference], [candidate_points[name]],
                                          length_tolerance=checks['tolerance_mm'])
            if result['result'] != 'PASS':
                raise ValueError(f'{name}: baseline and candidate world vertex observations differ')
            matches[name] = result['matches'][0]['residual']
    return dict(result='PASS', baseline_sha256=baseline_hash, candidate_sha256=candidate_hash,
                checks_sha256=checks_hash, baseline=before, candidate=after,
                world_vertex_residual_mm=matches)


def export(source, output, exporter, *, maximum_bytes, reserve_bytes, timeout, log):
    free = shutil.disk_usage(output.parent).free
    if free < reserve_bytes + 2 * maximum_bytes:
        raise OSError(f'Export space: {free} bytes free, {reserve_bytes + 2 * maximum_bytes} required')

    def limit_file_size():
        _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
        limit = maximum_bytes if hard == resource.RLIM_INFINITY else min(maximum_bytes, hard)
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, hard))

    with log.open('wb') as stream:
        process = subprocess.run([exporter, 'export', '--script', source, '--out', output],
                                 cwd=source.parent, stdout=stream, stderr=subprocess.STDOUT,
                                 env={**os.environ, 'TMPDIR': str(output.parent)},
                                 preexec_fn=limit_file_size, timeout=timeout, check=False)
    if process.returncode:
        raise RuntimeError(f'Sculta IFC exited with status {process.returncode}. See {log}')
    if not output.is_file() or not 0 < output.stat().st_size <= maximum_bytes:
        raise ValueError('Sculta IFC produced no file within the export size limit')
    if shutil.disk_usage(output.parent).free < reserve_bytes:
        raise OSError('Export dropped below the requested free space reserve')


def measure_gap(request):
    spec = read_json(request)
    meshes = []
    for key in ('first', 'second'):
        item = spec[key]
        fields(item, key, ('ifc', 'sha256', 'checks', 'body', 'matrix', 'side'), ('loop',))
        inventory = {}
        path = request.parent / item['ifc']
        checks = read_json(request.parent / item['checks'])
        actual, _ = checked_file(path, checks, inventory)
        if actual != item['sha256']:
            raise ValueError(f'{key}: model hash mismatch')
        meshes.append(inventory[item['body']])
    return profile_gap(*meshes, spec)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exporter', type=Path, help='Existing Sculta IFC executable for generate or export')
    parser.add_argument('--max-mib', type=int, default=128, help='Maximum size per exporter file')
    parser.add_argument('--reserve-mib', type=int, default=1024, help='Free space reserve')
    parser.add_argument('--timeout-seconds', type=int, default=120)
    commands = parser.add_subparsers(dest='command', required=True)
    gap = commands.add_parser('gap', help='Measure a signed section gap between two posed IFCs')
    gap.add_argument('request', type=Path)
    listing = commands.add_parser('list', help='List reviewed sizes and parameters')
    listing.add_argument('recipe', type=Path)
    preview = commands.add_parser('preview', help='Resolve one reviewed size without exporting')
    verify = commands.add_parser('verify', help='Check a saved IFC against independent expectations')
    verify.add_argument('ifc', type=Path)
    verify.add_argument('checks', type=Path)
    compare = commands.add_parser('compare', help='Check a baseline and candidate against the same expectations')
    compare.add_argument('baseline', type=Path)
    compare.add_argument('candidate', type=Path)
    compare.add_argument('checks', type=Path)
    compare.add_argument('--match-vertices', action='store_true',
                         help='Also compare named closed Body world points and face counts')
    qualification = commands.add_parser('qualify', help='Generate and check reviewed variants serially')
    qualification.add_argument('--resume', action='store_true', help='Verify previous cases and retry incomplete work')
    qualification.add_argument('manifest', type=Path)
    qualification.add_argument('job', type=Path)
    handoff = commands.add_parser('companion', help='Write a verified model companion to stdout')
    handoff.add_argument('job', type=Path)
    handoff.add_argument('--preview-record', type=Path)
    generate = commands.add_parser('generate', help='Render one reviewed size row and export it')
    for command in (preview, generate):
        command.add_argument('template', type=Path)
        command.add_argument('recipe', type=Path)
        command.add_argument('size')
    generate.add_argument('--preview-sha256', help='Require the digest printed by preview')
    direct = commands.add_parser('export', help='Export existing Sculta-Pipe, including relative assets')
    direct.add_argument('source', type=Path)
    direct.add_argument('checks', type=Path)
    direct.add_argument('--asset', action='append', type=Path, default=[],
                        help='Source-relative asset path to record and check. Repeat for each asset.')
    for command in (generate, direct):
        command.add_argument('job', type=Path, help='New directory for model.ifc and receipt.json')
    args = parser.parse_args()
    try:
        if args.command == 'gap':
            print(json.dumps(measure_gap(args.request), indent=2, allow_nan=False))
            return
        if args.command == 'list':
            version, family, rows = recipe_rows(args.recipe.read_bytes())
            sizes = {size: dict(source=row['source'], parameters=row['parameters'])
                     for size, row in rows.items()}
            print(json.dumps(dict(schema_version=version, family=family, sizes=sizes), indent=2))
            return
        if args.command in ('preview', 'generate'):
            generated = {}
            selected = preview_size(args.recipe.read_bytes(), args.template.read_bytes(), args.size,
                                    base=args.recipe.parent, assets=generated)
            if args.command == 'preview':
                print(json.dumps(selected, indent=2))
                return
            if args.preview_sha256 is not None and args.preview_sha256 != selected['preview_sha256']:
                raise ValueError('Recipe, template or size differs from the selected preview')
        if args.command == 'verify':
            checks_hash = digest(args.checks)
            checks = read_json(args.checks)
            output_hash, observed = checked_file(args.ifc, checks)
            if digest(args.checks) != checks_hash:
                raise ValueError('Check file changed during verification')
            print(json.dumps(dict(result='PASS', output_sha256=output_hash,
                                  checks_sha256=checks_hash, **observed), indent=2))
            return
        if args.command == 'compare':
            print(json.dumps(compare_ifc(args.baseline, args.candidate, args.checks, args.match_vertices), indent=2))
            return
        if args.command == 'companion':
            print(companion(args.job, args.preview_record))
            return
        if args.command == 'qualify':
            report = qualify(args, Path(__file__).resolve())
            print(json.dumps(report, indent=2))
            if report['result'] != 'PASS':
                parser.exit(2)
            return
        if args.exporter is None:
            raise ValueError('Select an existing executable for --exporter')
        job = args.job.absolute()
        exporter = args.exporter.resolve(strict=True)
        if not exporter.is_file() or not os.access(exporter, os.X_OK):
            raise ValueError('Select an existing executable for --exporter')
        maximum = positive(args.max_mib) * MIB
        reserve = positive(args.reserve_mib) * MIB
        timeout = positive(args.timeout_seconds)
        evidence = {'exporter_sha256': digest(exporter)}
        assets = {}
        if args.command == 'generate':
            source_text = selected.pop('sculta_source')
            checks = selected.pop('checks')
            evidence.update(selected)
            source = job / 'model.sculta'
        else:
            source = args.source.resolve(strict=True)
            checks = read_json(args.checks)
            validate_checks(checks)
            for asset in args.asset:
                target = (source.parent / asset).resolve(strict=True)
                if asset.is_absolute() or not target.is_relative_to(source.parent):
                    raise ValueError(f'Asset must resolve inside the source directory: {asset}')
                assets[asset.as_posix()] = digest(target)
        job.mkdir()
        if args.command == 'generate':
            source.write_text(source_text, encoding='utf-8')
            for name, content in generated.items():
                (job / name).write_bytes(content)
                assets[name] = evidence['generated_obj_sha256']
        source_hash = digest(source)
        check_path = job / 'checks.json'
        check_path.write_text(json.dumps(checks, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        evidence.update(checks_sha256=digest(check_path), assets_sha256=assets)
        relative_source = os.path.relpath(source, job)
        replay = ['--max-mib', str(args.max_mib), '--reserve-mib', str(args.reserve_mib),
                  '--timeout-seconds', str(args.timeout_seconds), 'export', relative_source, 'checks.json']
        for asset in assets:
            replay.extend(('--asset', asset))
        evidence['regeneration'] = dict(source=relative_source, argv=replay)
        with tempfile.TemporaryDirectory(prefix='.export-', dir=job) as temporary:
            staged = Path(temporary) / 'model.ifc'
            export(source, staged, exporter, maximum_bytes=maximum, reserve_bytes=reserve,
                   timeout=timeout, log=job / 'export.log')
            observations = check_ifc(staged, checks)
            if 'provenance' in evidence:
                source_evidence(evidence, args.recipe.parent)
            if digest(source) != source_hash or digest(exporter) != evidence['exporter_sha256']:
                raise ValueError('The Sculta source or exporter changed during verification')
            for asset, expected_hash in assets.items():
                if digest(source.parent / asset) != expected_hash:
                    raise ValueError(f'Sculta asset changed during verification: {asset}')
            receipt = dict(result='PASS', source_sha256=source_hash, output_sha256=digest(staged),
                           output='model.ifc', **evidence, **observations)
            report = json.dumps(receipt, indent=2, allow_nan=False)
            (job / 'model.ifc').hardlink_to(staged)
            (job / 'receipt.json').write_text(report + '\n', encoding='utf-8')
        print(report)
    except (ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError,
            subprocess.SubprocessError) as error:
        parser.exit(2, f'Sculta IFC job failed: {error}\n')


if __name__ == '__main__':
    main()
