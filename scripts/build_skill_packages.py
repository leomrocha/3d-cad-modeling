#!/usr/bin/env python3
"""Generate independently installable skills from the canonical reusable code."""
import argparse
import functools
import tempfile
import tomllib
import importlib.metadata
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import re
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
TRANSLATOR = 'cad-mcp-translator'
FORMAT = 'cad-format-translator'
MATERIAL_CATALOGUE = 'material-catalogue'
MATERIAL_CATALOGUE_MODULES = (
    'scripts/material_catalogue.py', 'scripts/material_catalogue_download.py',
    'scripts/material_catalogue_cli.py', 'scripts/material_catalogue_store.py',
    'scripts/material_validation.py', 'scripts/material_recovery.py',
    'scripts/material_catalogue_adapters/hannover.py', 'scripts/material_catalogue_adapters/modelica.py',
)
MATERIAL_CATALOGUE_ASSETS = (
    'SKILL.md', 'NOTICE.md', *MATERIAL_CATALOGUE_MODULES,
    'scripts/material_catalogue_adapters/__init__.py',
    'references/materials-catalogue-sources.md', 'references/material-source-download.md',
)
INDEPENDENT_SKILLS = (TRANSLATOR, FORMAT, 'cad-opencv-setup', MATERIAL_CATALOGUE)
FORMAT_MODULES = ('blend_exchange.py', 'convert.py', 'fusion_exchange.py', 'ifc_architecture.py', 'ifc_materials.py', 'ifc_zones.py', 'ifc_dxf.py', 'ifc_dxf_sweep.py', 'routes.py', 'scad_source.py')
FORMAT_ASSETS = ('SKILL.md', 'references/conversion.md', 'fixtures/plate.scad', 'fixtures/inventory.json')
SKILLS = ('cad-ocs-engineering', 'cad-drawing-inspection', 'cad-source-intake', *INDEPENDENT_SKILLS)
TRANSLATOR_MODULES = ('translator.py', 'state.py', 'bore_check.py', 'package_check.py')
TRANSLATOR_ASSETS = (
    'SKILL.md', 'references/operations.md', 'references/contributing.md', 'references/solidworks.md',
    'mappings/openscad.json', 'mappings/freecad.json', 'mappings/fusion.json',
    'mappings/sculta.json', 'mappings/solidworks.json',
    'fixtures/plate.scad', 'fixtures/sculta-plate.pipe', 'examples/EditPartDimension.bas',
)
TRANSLATOR_SUITES = (
    'test_translator.py', 'test_translator_state.py', 'test_translator_bore.py',
    'test_translator_install.py', 'test_opencv_install.py', 'test_format_translation.py', 'test_format_install.py',
)
ROUTE_SOURCE = 'docs/modeling-operation-selection.md'
ROUTE_REFERENCE = 'references/modeling-operation-selection.md'
CAD_EXAMPLE_ASSETS = (
    'examples/sculta-plate.sculta', 'examples/sculta-plate.json',
    'examples/sculta-tube.sculta', 'examples/sculta-tube.json',
    'examples/sculta-tube-qualification.json',
    'examples/sculta-bends.sculta', 'examples/sculta-bends.json',
    'examples/sculta-bends-source.json', 'examples/sculta-bends-qualification.json',
)
HOST_ONLY = {'scripts/build_skill_packages.py'}
AVAILABILITY = ('scripts/operation_catalogue.py', 'scripts/opencv_probe.py')


def local_links(document):
    targets = set()
    for target in re.findall(r'\]\(([^)]+)\)', document.read_text()):
        parsed = urlsplit(target)
        if not parsed.scheme and parsed.path:
            targets.add((document.parent / unquote(parsed.path)).resolve())
    return targets


def check_registrations():
    """Require the current helper and procedure indexes used by maintainers."""
    tool_index = ROOT / 'docs/tools.md'
    skill_index = ROOT / 'skills/README.md'
    tools, procedures = local_links(tool_index), local_links(skill_index)
    failures = []
    required = {ROOT / relative for relative in source_paths() if Path(relative).name != '__init__.py'}
    required.update(ROOT / 'translator' / name for name in TRANSLATOR_MODULES)
    required.update(ROOT / 'format_translation' / name for name in FORMAT_MODULES)
    material_catalogue = ROOT / 'skills' / MATERIAL_CATALOGUE
    required.update(material_catalogue / module for module in MATERIAL_CATALOGUE_MODULES)
    for path in required:
        if path.resolve() not in tools:
            failures.append('Tool catalogue entry missing: ' + str(path.relative_to(ROOT)))
    main = ROOT / 'skills/cad-ocs-engineering/SKILL.md'
    references = {path for path in local_links(main)
                  if path.is_relative_to(main.parent / 'references')}
    references.update(ROOT / 'skills' / TRANSLATOR / asset for asset in TRANSLATOR_ASSETS
                      if asset.startswith('references/'))
    references.add(ROOT / 'skills' / FORMAT / 'references/conversion.md')
    references.add(material_catalogue / 'SKILL.md')
    for path in references:
        if path not in procedures:
            failures.append('Skill procedure index entry missing: ' + str(path.relative_to(ROOT)))
    if failures:
        raise ValueError('\n'.join(sorted(failures)))
    return {'result': 'PASS', 'tool_entries': len(required), 'procedure_entries': len(references)}


def source_paths(committed=False):
    if committed:
        paths = subprocess.check_output(
            ['git', 'ls-tree', '-r', '--name-only', 'HEAD', '--', 'scripts'],
            cwd=ROOT, text=True).splitlines()
        return sorted(p for p in paths if p.endswith('.py') and '__pycache__' not in Path(p).parts)
    paths = sorted(p for p in (ROOT / 'scripts').rglob('*.py') if '__pycache__' not in p.parts)
    for path in paths:
        if not path.resolve().is_relative_to((ROOT / 'scripts').resolve()):
            raise ValueError('Reusable script points outside this repository: ' + str(path.relative_to(ROOT)))
    return [str(p.relative_to(ROOT)) for p in paths]


def module_name(relative):
    parts = list(Path(relative).relative_to('scripts').with_suffix('').parts)
    if parts[-1] == '__init__':
        parts.pop()
    return '.'.join(parts)


@functools.lru_cache(maxsize=256)
def imports(path, data):
    return tuple(node for node in ast.walk(ast.parse(data, filename=path))
                 if isinstance(node, (ast.Import, ast.ImportFrom)))


def dependency_closure(seeds, paths, committed=False):
    """Include local Python imports and their package initializers transitively."""
    modules = {module_name(p): p for p in paths}
    selected, pending = set(), list(seeds)
    while pending:
        relative = pending.pop()
        if relative in selected:
            continue
        if relative not in paths or relative in HOST_ONLY:
            raise ValueError('Unassigned or missing runtime dependency: ' + relative)
        selected.add(relative)
        try:
            tree = imports(relative, source_bytes(relative, committed))
        except SyntaxError as error:
            raise ValueError('Invalid reusable script: ' + relative + ': ' + error.msg) from error
        name = module_name(relative)
        package = name if Path(relative).name == '__init__.py' else name.rpartition('.')[0]
        imported = [package] if package else []
        for node in tree:
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ''
                if node.level:
                    parts = package.split('.') if package else []
                    # scripts/ also works as the enclosing namespace package.
                    if node.level > len(parts) + 1:
                        raise ValueError('Relative import outside script package: ' + relative)
                    base = '.'.join(parts[:len(parts) - node.level + 1] + ([base] if base else []))
                imported.append(base)
                imported.extend(base + '.' + alias.name if base else alias.name for alias in node.names)
        for imported_name in imported:
            parts = imported_name.split('.')
            for index in range(1, len(parts) + 1):
                dependency = modules.get('.'.join(parts[:index]))
                if dependency and dependency not in selected:
                    pending.append(dependency)
    return sorted(selected)


def inputs(name, committed=False):
    if name not in SKILLS:
        raise ValueError('Unknown skill package: ' + name)
    if name == MATERIAL_CATALOGUE:
        return ['scripts/package_check.py']
    paths = source_paths(committed)
    common = [*AVAILABILITY, 'scripts/component_records.py', 'scripts/part_index.py', 'scripts/package_check.py']
    availability = dependency_closure(AVAILABILITY, paths, committed)
    if name == 'cad-opencv-setup':
        return availability
    if name == FORMAT:
        return ['format_translation/' + module for module in FORMAT_MODULES] + ['scripts/mesh_topology.py', 'scripts/package_check.py', *availability]
    if name == TRANSLATOR:
        return ['translator/' + module for module in TRANSLATOR_MODULES] + availability
    if name == 'cad-source-intake':
        return dependency_closure(common + ['scripts/source_intake.py', 'scripts/image_observations.py', 'scripts/sam_mask.py', 'scripts/vision_provider.py', 'scripts/vision_provider_sam2.py'], paths, committed)
    if name == 'cad-drawing-inspection':
        return dependency_closure(common + ['scripts/dxf_inspect.py', 'scripts/raster_features.py', 'scripts/image_observations.py', 'scripts/raster_text.py', 'scripts/shape_sketch.py'], paths, committed)
    # All reusable scripts have a default owner: the complete CAD runtime.
    # The builder itself belongs to the repository's build tooling.
    return dependency_closure([p for p in paths if p not in HOST_ONLY], paths, committed)


def source_bytes(relative, committed=False):
    key = (relative, committed)
    if _snapshot is None:
        return _read(*key)
    if key not in _snapshot:
        _snapshot[key] = _read(*key)
    return _snapshot[key]


_snapshot = None


def _read(relative, committed):
    if committed:
        return subprocess.check_output(["git", "show", "HEAD:" + relative], cwd=ROOT)
    return (ROOT / relative).read_bytes()


def native_versions(committed=False):
    """Project the single-version native dependency group from the uv snapshot."""
    project = tomllib.loads(source_bytes('pyproject.toml', committed).decode())
    lock = tomllib.loads(source_bytes('uv.lock', committed).decode())
    packages = {}
    for package in lock['package']:
        packages.setdefault(package['name'], []).append(package)
    root, = packages[project['project']['name']]
    pending = list(root['dev-dependencies']['native'])
    declared = sorted(project['dependency-groups']['native'])
    locked = sorted(row['name'] + row.get('specifier', '')
                    for row in root['metadata']['requires-dev']['native'])
    if declared != locked or not pending:
        raise ValueError('Refresh the native dependency group in uv.lock')
    versions = {}
    while pending:
        edge = pending.pop()
        name = edge['name']
        if set(edge) != {'name'} or len(packages.get(name, [])) != 1:
            raise ValueError('Expected one unconditional native dependency in uv.lock: ' + name)
        if name not in versions:
            package, = packages[name]
            versions[name] = package['version']
            pending.extend(package.get('dependencies', []))
    return dict(sorted(versions.items()))


def native_project(name, committed):
    dependencies = ''.join(f'    "{key}=={value}",\n'
                           for key, value in native_versions(committed).items())
    return (f'# Generated from the native group in the repository uv.lock.\n'
            f'[project]\nname = "{name}"\nversion = "0.0.0"\n'
            'requires-python = "==3.12.*"\ndependencies = [\n'
            + dependencies + ']\n\n[tool.uv]\npackage = false\n').encode()


def independent_expected(name, committed):
    """Build a closed distribution from an independent skill's selected assets."""
    package = Path('skills') / name
    assets = TRANSLATOR_ASSETS if name == TRANSLATOR else FORMAT_ASSETS
    if name == 'cad-opencv-setup':
        assets = ('SKILL.md', 'scripts/opencv_env.py')
    if name == MATERIAL_CATALOGUE:
        assets = MATERIAL_CATALOGUE_ASSETS
    sources = {asset: (package / asset).as_posix() for asset in assets}
    sources.update({'scripts/' + Path(path).name: path for path in inputs(name, committed)})
    sources['LICENSE'] = 'LICENSE'
    if name != MATERIAL_CATALOGUE:
        sources[ROUTE_REFERENCE] = ROUTE_SOURCE
    result = {}
    for dest, source in sources.items():
        if not committed and (not (ROOT / source).is_file() or
                              (ROOT / source).resolve() != ROOT.resolve() / source):
            raise ValueError('Missing or redirected source for ' + name + ': ' + source)
        result[dest] = source_bytes(source, committed)
    return with_manifest(name, result)


def expected(name, committed=False):
    if name in INDEPENDENT_SKILLS:
        return independent_expected(name, committed)
    files = {str(Path(p).relative_to('scripts')): p for p in inputs(name, committed)}
    result = {'scripts/' + target: source_bytes(source, committed) for target, source in files.items()}
    result['LICENSE'] = source_bytes('LICENSE', committed)
    result['NOTICE.md'] = source_bytes('scripts/cadtools/NOTICE.md', committed)
    if name != 'cad-source-intake':
        result['pyproject.toml'] = native_project(name, committed)
    # Installed metadata refers only to bundled files. Canonical provenance is
    # registered by the source repository, separately from this distribution.
    package=ROOT/'skills'/name
    if committed:
        prefix=str(package.relative_to(ROOT))
        names=subprocess.check_output(['git','ls-tree','-r','--name-only','HEAD','--',prefix],cwd=ROOT,text=True).splitlines()
        docs=[ROOT/p for p in names if p==prefix+'/SKILL.md' or p.startswith(prefix+'/references/') and p.endswith('.md') or p.startswith(prefix+'/agents/') and p.endswith('.yaml')]
    else:docs=[package/'SKILL.md']+list((package/'references').rglob('*.md'))+list((package/'agents').rglob('*.yaml'))
    if name == 'cad-ocs-engineering':
        result['scripts/conversion_routes.py'] = source_bytes('format_translation/routes.py', committed)
        if 'cad_review.py' in files:
            contract = 'scripts/cad_review_contracts.json'
            result[contract] = source_bytes(contract, committed)
        for relative in CAD_EXAMPLE_ASSETS:
            source = (package / relative).relative_to(ROOT).as_posix()
            if not committed or source in names:
                result[relative] = source_bytes(source, committed)
    for path in docs:
        if path.is_file():result[str(path.relative_to(package))]=source_bytes(str(path.relative_to(ROOT)),committed)
    result[ROUTE_REFERENCE] = source_bytes(ROUTE_SOURCE, committed)
    guide = 'references/job-planning.md'
    if name == 'cad-ocs-engineering' and guide in result:
        tree = ast.parse(source_bytes('scripts/model_plan.py', committed))
        routes, = [ast.literal_eval(node.value) for node in tree.body
                   if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'ROUTES']
        marker = '\n## Operation results\n'
        table = '| Action | Next step |\n| --- | --- |\n'
        table += ''.join(f'| {key} | {value} |\n' for key, value in routes.items())
        prefix, _, suffix = result[guide].decode().partition(marker)
        remaining = re.sub(r'^\s*(?:\|[^\n]*\|\n)+', '', suffix)
        result[guide] = (prefix.rstrip() + '\n' + marker + '\n' + table + remaining).encode()
    return with_manifest(name, result)


def with_manifest(name, result):
    manifest = {'skill': name, 'generated_by': 'self-contained skill distribution',
                'files': {target: {'source': target,
                           'sha256': hashlib.sha256(data).hexdigest()}
                          for target, data in sorted(result.items())}}
    result['package-manifest.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    return result


EXTRA = {
    'cad-model-navigation': ('scripts/check_recording.py', 'scripts/dxf_styles.py',
                             'scripts/verify_navigation.py', 'references/assembly-validation.md',
                             'references/floor-assignment.md', 'references/object-tags.md',
                             'references/thermal-zones.md'),
    'cad-model-repair': ('scripts/repair_blend.py',),
}


def build(check=False, committed=False):
    global _snapshot
    _snapshot = {}
    try:
        return _build(check, committed)
    finally:
        _snapshot = None
        imports.cache_clear()


def _build(check, committed):
    failures = []
    # Preflight every package before changing any generated files.
    plans = []
    for name in SKILLS:
        target = ROOT / 'skills' / name
        files = expected(name, committed)
        if name in INDEPENDENT_SKILLS:
            for path in target.rglob('*'):
                if path.is_symlink():
                    raise ValueError('Redirected asset for ' + name + ': ' + str(path.relative_to(target)))
                if path.is_dir():
                    continue
                relative = path.relative_to(target)
                if (relative.parts[0] == 'scripts' and relative.parent.name == '__pycache__'
                        and relative.suffix == '.pyc'):
                    continue
                if relative.as_posix() not in files:
                    raise ValueError('Unregistered asset for ' + name + ': ' + str(path.relative_to(target)))
        old = target / 'package-manifest.json'
        previous = json.loads(old.read_text())['files'] if old.exists() else {}
        for relative in set(previous) | set(files):
            if not (target / relative).resolve().is_relative_to(target.resolve()):
                raise ValueError('Manifest path outside skill package: ' + relative)
        for path in (target / 'scripts').rglob('*.py'):
            if '__pycache__' in path.parts:
                continue
            relative = str(path.relative_to(target))
            if relative not in previous and relative not in files:
                raise ValueError('Unassigned packaged script; register canonical source first: ' + name + '/' + relative)
        plans.append((name, target, files, previous))
    # Navigation and repair share the catalogue runtime and its local import closure.
    availability = dependency_closure(AVAILABILITY, source_paths(committed), committed)
    for name, assets in EXTRA.items():
        target = ROOT / 'skills' / name
        for relative in (*availability, ROUTE_REFERENCE):
            if not (target / relative).resolve().is_relative_to(target.resolve()):
                raise ValueError('Shared file outside skill: ' + name + '/' + relative)
        files = {relative: source_bytes(relative, committed) for relative in availability}
        files[ROUTE_REFERENCE] = source_bytes(ROUTE_SOURCE, committed)
        for asset in ('SKILL.md', *assets):
            if (target / asset).resolve() != target.resolve() / asset:
                raise ValueError('Redirected asset: ' + asset)
            files[asset] = source_bytes('skills/' + name + '/' + asset, committed)
        files['LICENSE'] = source_bytes('LICENSE', committed)
        with_manifest(name, files)
        for path in target.rglob('*'):
            if path.is_symlink():
                raise ValueError('Redirected asset: ' + str(path.relative_to(ROOT)))
            if path.is_file() and '__pycache__' not in path.parts and path.relative_to(target).as_posix() not in files:
                raise ValueError('Unregistered skill asset: ' + str(path.relative_to(ROOT)))
        plans.append((name, target, files, {}))
    for name, target, files, previous in plans:
        for stale in sorted(set(previous) - set(files)):
            if check:
                failures.append(name + '/' + stale + ' is stale')
            else:
                (target / stale).unlink(missing_ok=True)
        for relative, data in files.items():
            path = target / relative
            if check:
                if not path.is_file() or path.read_bytes() != data:
                    failures.append(name + '/' + relative + ' differs from canonical source')
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.is_file() and path.read_bytes() == data:
                    continue
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                    pending = Path(handle.name)
                    handle.write(data)
                try:
                    pending.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o644)
                    pending.replace(path)
                finally:
                    pending.unlink(missing_ok=True)
    if failures:
        raise ValueError('\n'.join(failures))
    return {'result': 'PASS', 'mode': 'check' if check else 'generate', 'skills': [*SKILLS, *EXTRA], 'source': 'committed HEAD' if committed else 'worktree'}


def prerequisites(cli_root=None, reader_root=None):
    cli = cli_root or os.environ.get('SKILLS_CLI_ROOT')
    reader = reader_root or os.environ.get('NATIVE_READER_ROOT')
    installed = {}
    if reader:
        for dist in importlib.metadata.distributions(path=[str(reader)]):
            if dist.name:
                installed[dist.name.lower().replace('_', '-')] = dist.version
    issues = []
    for name, required in native_versions().items():
        actual = installed.get(name.lower().replace('_','-'))
        if actual != required:
            issues.append(dict(package=name, actual=actual, required=required))
    exporter = os.environ.get('SCULTA_IFC_EXPORTER')
    return dict(python=sys.version.split()[0], python_supported=sys.version_info[:2] == (3,12),
                cli=bool(cli and (Path(cli)/'bin/cli.mjs').is_file()),
                optional_exporter=bool(exporter and Path(exporter).is_file() and os.access(exporter, os.X_OK)),
                affected_suite='test_skill_packages.py', reader_issues=issues,
                remedy='Select Python 3.12, an existing skills CLI and a reader root matching the native group in uv.lock')


def complete(regenerate=False, cli_root=None, reader_root=None):
    """Require source sync and actual isolated installation tests before completion."""
    cli_root = cli_root or os.environ.get('SKILLS_CLI_ROOT')
    reader_root = reader_root or os.environ.get('NATIVE_READER_ROOT')
    if not cli_root or not reader_root:
        raise ValueError('Completion requires SKILLS_CLI_ROOT and NATIVE_READER_ROOT '
                         '(or --cli-root and --reader-root); installation checks must run.')
    cli_root, reader_root = Path(cli_root).resolve(), Path(reader_root).resolve()
    if not (cli_root / 'bin/cli.mjs').is_file() or not (reader_root / 'ezdxf').is_dir():
        raise ValueError('Completion requires an existing skills CLI and native-reader dependency directory.')
    print(json.dumps(prerequisites(cli_root, reader_root)), file=sys.stderr)
    failures = []
    if regenerate:
        build()
    build(check=True)
    check_registrations()
    env = dict(os.environ, SKILLS_CLI_ROOT=str(cli_root), NATIVE_READER_ROOT=str(reader_root),
               PYTHONDONTWRITEBYTECODE='1', DISABLE_TELEMETRY='1', DO_NOT_TRACK='1')
    for pattern in ('test_skill_package_build.py', 'test_skill_portability.py', 'test_model_automation.py', 'test_sculta_ifc_job.py',
                    'test_sculta_family_workflow.py', 'test_sculta_interfaces.py', 'test_skill_packages.py',
                    *TRANSLATOR_SUITES):
        process = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover',
                                  '-s', 'tests', '-p', pattern, '-v'], cwd=ROOT, env=env,
                                 text=True, capture_output=True)
        if process.returncode:
            failures.append('Package completion checks failed (' + pattern + '):\n' + process.stdout + process.stderr)
        report = process.stdout + process.stderr
        if pattern in ('test_model_automation.py', 'test_skill_portability.py') and not re.search(r'^OK$', report, re.M):
            failures.append('Mandatory workflow checks missing or skipped: ' + pattern)
        if pattern in TRANSLATOR_SUITES and (not re.search(r'^Ran [1-9][0-9]* tests? in ', report, re.M)
                                             or not re.search(r'^OK$', report, re.M)):
            failures.append('Mandatory translator tests missing or skipped: ' + pattern + '\n' + report)
        print(report, file=sys.stderr, end='')
    # Catch helpers changed or created during validation.
    build(check=True)
    check_registrations()
    if failures:
        raise ValueError('\n'.join(failures))
    return {'result': 'PASS', 'mode': 'finalize' if regenerate else 'verify',
            'skills': [*SKILLS, *EXTRA], 'synchronisation': 'PASS', 'registrations': 'PASS',
            'isolated_installation_checks': 'PASS',
            'telemetry': 'disabled', 'live_ocs': 'caller-selected descriptor required; optional state check'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--preflight', action='store_true')
    modes.add_argument('--check', action='store_true')
    modes.add_argument('--finalize', action='store_true', help='Regenerate, verify synchronisation and require isolated install checks')
    modes.add_argument('--verify', action='store_true', help='Require synchronisation and isolated install checks without regeneration')
    parser.add_argument('--committed', action='store_true', help='Read canonical bytes from local HEAD; preserve concurrent uncommitted implementations')
    parser.add_argument('--cli-root', help='Existing skills CLI package directory')
    parser.add_argument('--reader-root', help='Existing pinned Python dependency directory')
    args = parser.parse_args()
    if args.committed and (args.finalize or args.verify):
        parser.error('Completion checks use current sources; --committed cannot be combined with --finalize or --verify')
    try:
        if args.preflight:
            report = prerequisites(args.cli_root, args.reader_root)
            print(json.dumps(report, indent=2))
            sys.exit(int(bool(report['reader_issues']) or not report['cli'] or not report['python_supported']))
        result = complete(args.finalize, args.cli_root, args.reader_root) if args.finalize or args.verify else build(args.check, args.committed)
        print(json.dumps(result))
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + '\n')
