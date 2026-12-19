"""Independent local CLI installs; explicit cached CLI and dependency inputs only.

Run with SKILLS_CLI_ROOT and NATIVE_READER_ROOT set to existing software locations.
Set PACKAGING_CHECK_OUTPUT to retain a portable JSON result outside the test tempdir.
"""
import hashlib
import importlib.metadata
import tomllib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote, urlsplit
import venv

ROOT = Path(__file__).resolve().parents[1]
NAMES = ('cad-ocs-engineering', 'cad-drawing-inspection', 'cad-source-intake', 'material-catalogue')


@unittest.skipUnless(os.environ.get('SKILLS_CLI_ROOT') and os.environ.get('NATIVE_READER_ROOT'),
                     'Requires explicit cached skills CLI and pinned reader dependencies')
class IndependentSkills(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='independent-skills-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.base = Path(cls.temp.name)
        cls.home = cls.base / 'home'
        cls.home.mkdir()
        env_path = cls.base / 'python-env'
        venv.EnvBuilder(with_pip=False).create(env_path)
        cls.python = env_path / 'bin/python'
        site = next((env_path / 'lib').glob('python*/site-packages'))
        deps = Path(os.environ['NATIVE_READER_ROOT']).resolve()
        # Expose only the native uv group so development tools cannot mask missing imports.
        project = tomllib.loads((ROOT / 'skills/cad-ocs-engineering/pyproject.toml').read_text())
        wanted = {item.split('==')[0] for item in project['project']['dependencies']}
        for dist in importlib.metadata.distributions(path=[str(deps)]):
            if not dist.name or dist.name.lower().replace('_', '-') not in wanted:
                continue
            for entry in dist.files or ():
                if entry.is_absolute() or '..' in entry.parts or '__pycache__' in entry.parts:
                    continue
                source = deps / entry
                if source.is_file() and source.resolve().is_relative_to(deps):
                    (site / entry).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, site / entry)
        cls.env = {key: value for key, value in os.environ.items()
                   if key not in {'PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'NODE_OPTIONS',
                                  'CODEX_HOME', 'NATIVE_READER_ROOT', 'SKILLS_CLI_ROOT'}}
        cls.env.update(HOME=str(cls.home), XDG_CONFIG_HOME=str(cls.home / '.config'),
                       MPLCONFIGDIR=str(cls.home / '.cache/matplotlib'),
                       DISABLE_TELEMETRY='1', DO_NOT_TRACK='1', CI='1',
                       PYTHONDONTWRITEBYTECODE='1')
        cls.cli = Path(os.environ['SKILLS_CLI_ROOT']).resolve() / 'bin/cli.mjs'
        cls.source = cls.base / 'local-source'
        (cls.source / 'skills').mkdir(parents=True)
        for name in NAMES:
            shutil.copytree(ROOT / 'skills' / name, cls.source / 'skills' / name,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        cls.results = {'cli': '1.8.1', 'telemetry': 'disabled', 'source': 'local copied skills',
                       'isolation': 'temporary virtualenv; copied declared software dependencies; cleared Python path; separate HOME and cwd',
                       'skills': {}}
        cls.installed = {}
        for name in NAMES:
            cwd = cls.base / name
            cwd.mkdir()
            listed = subprocess.run(['node', str(cls.cli), 'add', str(cls.source), '--list'],
                                    cwd=cwd, env=cls.env, text=True, capture_output=True)
            if listed.returncode or not all(n in listed.stdout for n in NAMES):
                raise AssertionError('CLI discovery failed: ' + listed.stdout + listed.stderr)
            install = subprocess.run(['node', str(cls.cli), 'add', str(cls.source), '--skill', name,
                                      '--agent', 'codex', '--copy', '--yes'], cwd=cwd,
                                     env=cls.env, text=True, capture_output=True)
            if install.returncode:
                raise AssertionError('Local CLI installation failed: ' + install.stdout + install.stderr)
            found = list(cwd.rglob('SKILL.md'))
            matches = [p.parent for p in found if p.parent.name == name]
            if len(matches) != 1:
                raise AssertionError('Expected exactly one copied installed skill: ' + str(matches))
            cls.installed[name] = matches[0]
            cls.results['skills'][name] = {'cli_discovery': 'PASS', 'individual_copy_install': 'PASS'}
        # Execution cannot fall back to the temporary CLI source directory.
        shutil.rmtree(cls.source)

    def run_python(self, name, code, *args):
        package = self.installed[name]
        process = subprocess.run([str(self.python), '-I', '-B', '-c',
                                  'import sys;sys.path.insert(0,sys.argv[1]);\n' + code,
                                  str(package / 'scripts'), *map(str, args)],
                                 cwd=self.base, env=self.env, text=True, capture_output=True)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        return json.loads(process.stdout)

    def test_each_package_links_imports_and_command_entrypoints(self):
        for name in NAMES:
            with self.subTest(skill=name):
                package = self.installed[name]
                links = 0
                for doc in package.rglob('*.md'):
                    for target in re.findall(r'\[[^\]]*\]\(([^)]+)\)', doc.read_text()):
                        parsed = urlsplit(target)
                        if parsed.scheme or target.startswith('#'):
                            continue
                        dest = (doc.parent / unquote(parsed.path)).resolve()
                        self.assertTrue(dest.is_relative_to(package), (doc, target))
                        self.assertTrue(dest.exists(), (doc, target))
                        links += 1
                result = self.run_python(name, "from package_check import check; import json; from pathlib import Path; print(json.dumps(check(Path(sys.argv[1]).parent)))")
                self.assertEqual(result['result'], 'PASS')
                self.results['skills'][name].update(local_links=links, package_check=result)
                if name == 'cad-ocs-engineering':
                    self.assertIn('$cad-ocs-engineering', (package / 'agents/openai.yaml').read_text())
                    for reference in ['ocs-control.md', 'model-contract.md', 'computational-engineering.md', 'sources-and-capabilities.md']:
                        self.assertTrue((package / 'references' / reference).is_file())
                    main = (package / 'SKILL.md').read_text()
                    self.assertIn('## Establish the modeling contract', main)
                    self.assertIn('### Execute and improve component jobs', main)
                    self.results['skills'][name]['full_original_and_component_instructions'] = 'PASS'
                if name == 'material-catalogue':
                    self.assertEqual(result['dependencies'], {})
                    self.assertEqual(result['imported_modules'], [
                        'material_catalogue', 'material_catalogue_cli', 'material_catalogue_download',
                        'material_catalogue_store', 'material_recovery', 'material_validation',
                    ])
                    imports = self.run_python(name, """import importlib, json
from pathlib import Path
scripts = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(scripts.parent))
for prefix in ('', 'scripts.'):
    for name in ('material_catalogue_store', 'material_catalogue_adapters',
                 'material_catalogue_adapters.hannover', 'material_catalogue_adapters.modelica'):
        module = importlib.import_module(prefix + name)
        assert Path(module.__file__).resolve().is_relative_to(scripts), module.__file__
print(json.dumps({'result': 'PASS'}))
""")
                    self.assertEqual(imports, {'result': 'PASS'})
                    entry = package / 'scripts/material_catalogue_cli.py'
                    process = subprocess.run([str(self.python), '-E', '-s', '-B', str(entry), '--help'],
                                             cwd=self.base, env=self.env, text=True, capture_output=True)
                    self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
                    for command in ('fetch', 'register', 'extract', 'validate', 'review', 'find-materials',
                                    'inspect-values', 'recover-index'):
                        self.assertRegex(process.stdout, rf'(?m)^    {command}\s')
                    self.results['skills'][name]['command_help_entries'] = [entry.stem]
                    continue
                entries = ['source_intake', 'part_index', 'component_records'] if name == 'cad-source-intake' else \
                          ['dxf_inspect', 'part_index', 'component_records'] if name == 'cad-drawing-inspection' else \
                          ['envelope_job_runner', 'rounded_tube', 'model_inventory', 'retained_artifacts', 'ocs_control', 'check_contract']
                for entry in entries:
                    process = subprocess.run([str(self.python), '-E', '-s', '-B', str(package / 'scripts' / (entry + '.py')), '--help'],
                                             cwd=self.base, env=self.env, text=True, capture_output=True)
                    self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
                self.results['skills'][name]['command_help_entries'] = entries

    def test_installed_projection_reuses_request(self):
        script = self.installed['cad-ocs-engineering'] / 'scripts/cad_review.py'
        fixture = ROOT / 'tests/fixtures/cad_review_projection.json'
        outputs = []
        for _ in range(2):
            run = subprocess.run([str(self.python), '-E', '-s', '-B', str(script), str(fixture)],
                                 cwd=self.base, env=self.env, text=True, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            outputs.append(json.loads(run.stdout))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0]['request_sha256'], hashlib.sha256(fixture.read_bytes()).hexdigest())
        self.assertEqual(outputs[0]['result']['features']['rim']['occluded_by'], ['post'])

    def test_native_group_reads_and_renders_in_isolation(self):
        result = self.run_python('cad-ocs-engineering', """import io, json
from ezdxf.acis.sab import parse_sab, SabDataLoader
from matplotlib.figure import Figure
from PIL import Image
figure = Figure(figsize=(1, 1), dpi=32)
figure.subplots().plot([0, 1], [1, 0])
buffer = io.BytesIO()
figure.savefig(buffer, format="png")
buffer.seek(0)
with Image.open(buffer) as image:
    print(json.dumps(list(image.size)))
""")
        self.assertEqual(result, [32, 32])

    def test_cad_history_and_geometric_evidence_from_installed_package(self):
        code = """import json, tempfile
from pathlib import Path
from finite_solid_contact import finite_solid_contact
from job_history_archive import create, inventory
from mesh_checks import shell_components
from mounting_pattern import screen_assignments
from photo_constraints import direction_intervals
from source_trim_loop import prepare_trim_loop
with tempfile.TemporaryDirectory() as folder:
    parent = Path(folder)
    history = parent / 'revision'
    history.mkdir()
    raw = history / 'debug.jsonl'
    raw.write_bytes(b'{}\\n')
    target = parent / 'history.tar.bz2'
    manifest = create(history, target, 'fixture', 'one')
    assert inventory(target) == manifest
    assert manifest['files'][0]['size'] == raw.stat().st_size
assert screen_assignments([((0, 0), 0)], [((1, 1), 1)], tolerance=0)['tested'] == 1
assert direction_intervals((0, 0), [(1, 1)], 0)
assert all(callable(f) for f in [shell_components, finite_solid_contact, prepare_trim_loop])
print(json.dumps({'result': 'PASS'}))"""
        result = self.run_python('cad-ocs-engineering', code)
        self.assertEqual(result, {'result': 'PASS'})

    def test_material_catalogue_search_from_installed_package(self):
        code = """import json
from material_catalogue import IndexState, load_catalogue

catalogue = load_catalogue()
assert len(catalogue.sources) == 48
result = catalogue.search(material="roofing tiles", grade="Creaton Visio", property="BRDF")
assert [match.source.id for match in result.sources] == ["001"]
assert result.sources[0].index_state == IndexState.UNINDEXED
assert result.index_state == IndexState.UNINDEXED
assert result.records == ()
print(json.dumps({"result": "PASS", "sources": len(catalogue.sources), "index_state": result.index_state}))
"""
        result = self.run_python('material-catalogue', code)
        self.assertEqual(result, {'result': 'PASS', 'sources': 48, 'index_state': 'unindexed'})
        self.results['skills']['material-catalogue']['source_lookup'] = result

    def test_material_source_acquisition_from_installed_package(self):
        code = """import contextlib, hashlib, io, json, runpy, tempfile
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from material_catalogue import load_catalogue
from material_catalogue_download import AcquisitionStatus, read_manifest, register_original

payload = b'fixture material,conductivity\\nTest Ceramic,0.42\\n'
sha256 = hashlib.sha256(payload).hexdigest()
catalogue = load_catalogue()
manual = catalogue.get_resource("003", "ibu-data")
direct = catalogue.get_resource("005", "database-tutorial")

def command(*args):
    argv = [str(Path(sys.argv[1]) / 'material_catalogue_cli.py'), *map(str, args)]
    with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()) as output:
        try:
            runpy.run_path(argv[0], run_name="__main__")
        except SystemExit as result:
            return result.code, output.getvalue()
    raise AssertionError("Expected standalone command exit")

class FixtureResponse(io.BytesIO):
    status = 200

    def __init__(self, data, url):
        super().__init__(data)
        self.url = url
        self.headers = Message()
        self.headers['Content-Length'] = str(len(data))
        self.headers['Content-Type'] = 'text/csv'

    def geturl(self):
        return self.url

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    original = root / 'fixture data.csv'
    original.write_bytes(payload)
    destination = root / 'catalogue'
    with patch('material_catalogue_download.build_opener', side_effect=AssertionError('network opened')):
        registered = register_original(
            source_id="003", release=manual.release, resource=manual,
            destination=destination, file=original,
        )
        replay, output = command(
            'register', '--source', '003', '--resource', manual.id, '--release', 'UNKNOWN',
            '--destination', destination, '--file', registered.path,
        )
    assert replay == 0
    assert str(registered.manifest_path) in output
    assert registered.status == AcquisitionStatus.REGISTERED
    assert registered.path.read_bytes() == original.read_bytes() == payload
    assert registered.path.name == original.name
    local = read_manifest(destination=destination, source_id="003", resource_id=manual.id, sha256=sha256)
    assert local.publisher_url == manual.url
    assert local.acquisition == 'registered'
    assert local.original_filename == original.name

    response = FixtureResponse(payload, direct.url)
    with patch('material_catalogue_download.build_opener') as opener:
        send = opener.return_value.open
        send.return_value = response
        fetched, output = command(
            'fetch', '--source', '005', '--resource', direct.id, '--release', 'UNKNOWN',
            '--destination', destination,
        )
        send.assert_called_once()
        assert send.call_args.args[0].full_url == direct.url
        assert send.call_args.args[0].get_header('Accept-encoding') == 'identity'
    assert fetched == 0
    downloaded = read_manifest(destination=destination, source_id="005", resource_id=direct.id, sha256=sha256)
    assert downloaded.response_url == direct.url
    assert downloaded.response_headers['Content-Type'] == 'text/csv'
    assert downloaded.acquisition == 'downloaded'
    assert not Path(downloaded.local_path).is_absolute()
    assert (destination / downloaded.local_path).read_bytes() == payload
    assert sha256 in output
    assert set(p.name for p in (destination / '.catalogue' / 'manifests').iterdir()) == {'003', '005'}

    metadata = catalogue.get_resource("001", "materials")
    readings = catalogue.get_resource("001", "brdf-am15g")
    supplied = root / 'supplied-materials.csv'
    # Pad the synthetic CSVs with blank lines to match the pinned byte counts.
    supplied.write_bytes(b'material_name,category,description,measurement_date\\n'
                         b'synthetic_tile,roof,Ceramic fixture,2026-01-15\\n'.ljust(metadata.size_bytes, b'\\n'))
    assert supplied.stat().st_size == metadata.size_bytes
    data = (b'material_name,theta_in,phi_in,theta_out,phi_out,brdf\\n'
            b'synthetic_tile,0,0,9,180,0.0412\\n').ljust(readings.size_bytes, b'\\n')
    local = ('--destination', destination)
    with patch('material_catalogue_download.build_opener', side_effect=AssertionError('network opened')):
        status, _ = command('register', '--source', '001', '--resource', metadata.id, '--release', '1.0',
                            '--file', supplied, *local)
    assert status == 0
    with patch('material_catalogue_download.build_opener') as opener:
        opener.return_value.open.return_value = FixtureResponse(data, readings.url)
        status, _ = command('fetch', '--source', '001', '--resource', readings.id, '--release', '1.0', *local)
        opener.return_value.open.assert_called_once()
    assert status == 0
    digest = hashlib.sha256(data).hexdigest()
    registered_manifest = read_manifest(destination=destination, source_id='001', resource_id=metadata.id,
                                        sha256=hashlib.sha256(supplied.read_bytes()).hexdigest())
    downloaded_manifest = read_manifest(destination=destination, source_id='001', resource_id=readings.id, sha256=digest)
    assert not Path(downloaded_manifest.local_path).is_absolute()
    assert downloaded_manifest.acquisition == 'downloaded'
    assert registered_manifest.acquisition == 'registered'
    def originals():
        return {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in
                (supplied, destination / registered_manifest.local_path, destination / downloaded_manifest.local_path,
                 *list((destination / '.catalogue' / 'manifests').rglob('*.json')))}

    before = originals()
    with patch('material_catalogue_download.build_opener', side_effect=AssertionError('network opened')):
        status, output = command('extract', '--source', '001', '--artifact', digest, *local)
        assert status == 0, output
        candidate = output.splitlines()[0].split()[-1]
        status, output = command('validate', '--candidate', candidate, *local)
        assert status == 0 and 'Validation status: passed' in output, output
        status, output = command('review', '--candidate', candidate, '--reason', 'Checked synthetic CSV', *local)
        assert status == 0 and 'Indexed material records: 1' in output, output
        status, output = command('find-materials', 'synthetic tile', '--property', 'BRDF', *local)
        assert status == 0 and 'Record synthetic_tile | Revision 1' in output, output
        status, output = command('inspect-values', '--source', '001', '--record', 'synthetic_tile',
                                 '--resource', 'brdf-am15g', '--revision', '1', *local)
        assert status == 0 and 'Original value: 0.0412' in output and 'Original unit: sr⁻¹' in output, output
        assert 'Normalized value: 0.0412 sr⁻¹' in output and 'phi_out (°): 180' in output, output
        assert f'Original SHA-256: {digest}' in output and 'Source locator: line 2' in output, output
        assert registered_manifest.sha256 in output
    assert originals() == before
print(json.dumps({'result': 'PASS', 'local_registration': True, 'standalone_fetch': True, 'local_review': True}))
"""
        result = self.run_python('material-catalogue', code)
        self.assertEqual(result, {'result': 'PASS', 'local_registration': True, 'standalone_fetch': True, 'local_review': True})
        self.results['skills']['material-catalogue']['source_acquisition'] = result

    def test_source_intake_fixture(self):
        code = '''import hashlib,json,tempfile
from datetime import date
from pathlib import Path
from source_intake import run,verify_revision
with tempfile.TemporaryDirectory() as folder:
 root=Path(folder); source=root/'source.txt'; source.write_bytes(b'original fixture\\n')
 spec={'job_name':'Isolated package fixture','revision_id':'r1','model':'synthetic fixture','request':{'text':'Register fixture only.','location':'packaging test'},'scope':{'statement':'Register the supplied local fixture.','requested_output':'source index','authorized_paths':[str(root)]},'sources':[{'id':'fixture','title':'Local fixture','summary':'Exact fixture bytes.','kind':'file','locator':str(source),'observed_at':date.today().isoformat()}]}
 path=root/'input.json';path.write_text(json.dumps(spec));result=run(path,root/'output');index=verify_revision(Path(result['revision'])/'source-index.json')
 assert source.read_bytes()==b'original fixture\\n'
 assert index['sources'][0]['observed_at']==spec['sources'][0]['observed_at']
 assert index['sources'][0]['observation']['sha256']==hashlib.sha256(source.read_bytes()).hexdigest()
 print(json.dumps({'result':'PASS','source_preserved':True,'receipt_verified':True}))'''
        self.results['skills']['cad-source-intake']['fixture'] = self.run_python('cad-source-intake', code)

    def test_dxf_fixture(self):
        code = '''import json,tempfile,hashlib
from pathlib import Path
import ezdxf
from dxf_inspect import inspect
with tempfile.TemporaryDirectory() as folder:
 source=Path(folder)/'drawing.dxf';doc=ezdxf.new();doc.units=4;doc.modelspace().add_circle((5,6),2);doc.saveas(source)
 before=hashlib.sha256(source.read_bytes()).hexdigest();result=inspect(source)
 assert result['units']['label']=='mm'
 assert result['counts']['by_type']=={'CIRCLE':1}
 assert before==hashlib.sha256(source.read_bytes()).hexdigest()
 print(json.dumps({'result':'PASS','units':'mm','circle_count':1,'source_preserved':True}))'''
        self.results['skills']['cad-drawing-inspection']['fixture'] = self.run_python('cad-drawing-inspection', code)

    def test_ocs_coordinate_contract_fixture(self):
        code = """import json
from check_contract import run
contract={'length_unit':'mm','tolerance':{'length':0.001,'angle_deg':0.01},'observations':{'point':{'kind':'point','origin':[0,0,0]},'plane':{'kind':'plane','origin':[0,0,0],'normal':[0,0,1]}},'checks':[{'id':'point-on-plane','kind':'on_plane','point':'point','plane':'plane'}],'evidence':{'kind':'synthetic_fixture','source':'isolated OCS merge fixture'}}
assert run(contract)['all_passed'] is True
contract['observations']['point']['origin']=[0,0,1]
assert run(contract)['all_passed'] is False
print(json.dumps({'result':'PASS','passing_and_failing_coordinates_checked':True,'native_mutations':0}))"""
        self.results['skills']['cad-ocs-engineering']['coordinate_contract_fixture'] = self.run_python('cad-ocs-engineering', code)

    def test_reusable_integration_inside_installed_copy(self):
        code='''import json,tempfile,hashlib,math
from pathlib import Path
from feature_checks import cylinder_pattern
from assembly_occurrences import expand_occurrences
from planar_profiles import clip_circular_openings
from cadtools.checkpoints import write_stage_checkpoint
from source_vector_paths import parse_path
from native_views import render_views
f={'cylinders':[{'radius':2,'axis':[0,0,1],'origin':[1e-10,8,0]},{'radius':2,'axis':[0,0,1],'origin':[-1e-10,-8,0]}]}
assert cylinder_pattern('order',f,4,2,[[0,-8],[0,8]],1e-6)['result']=='PASS'
loops=clip_circular_openings([[-5,-5],[5,-5],[5,5],[-5,5]],[[0,0]],2,tolerance=1e-8)
assert abs(sum(l['signed_area_mm2'] for l in loops)-(100-4*math.pi))<1e-8
groups={'root':{'sha256':'b'*64,'children':[{'name':'part','source':'part','source_sha256':'a'*64,'yscale':-1}]}}
assert expand_occurrences('root',groups)['quantities'][0]['hand']=='MIRRORED'
assert parse_path(3,'M0 0 L1 0 L1 1 Z')[0]['closed']
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp)/'checkpoint.json';write_stage_checkpoint(p,'fixture','pre_save',{'result':'PASS'})
 assert json.loads(p.read_text())['job_id']=='fixture'
 views=render_views([{'points':[[0,0,0],[1,2,3]],'endpoints_only':False}],tmp,stem='native',title='Synthetic native boundary',formats=('svg','png'))
 assert len(views)==8
 for row in views:assert hashlib.sha256(Path(row['path']).read_bytes()).hexdigest()==row['sha256']
print(json.dumps({'result':'PASS','matcher':'PASS','profile_area':'PASS','quantities':'PASS','checkpoint':'PASS','vector_parser':'PASS','svg_png_views':'PASS','native_mutations':0}))'''
        self.results['skills']['cad-ocs-engineering']['reusable_integration']=self.run_python('cad-ocs-engineering',code)

    def test_partial_work_checks_inside_installed_copy(self):
        code = """import json,tempfile,hashlib
from pathlib import Path
from exact_profiles import signed_extrusion,compare_loops
from source_solid_checks import outward_normal,bilinear_patch_check,halfspace_check
from component_records import completion_check
from cadtools.captures import verify_capture
assert signed_extrusion([0,0,-1],[0,0,2],angular_tolerance=1e-10)==-2
assert outward_normal([0,0,1],True)==[0,0,-1]
points=[[0,0],[2,0],[2,1],[0,1]]
loop={'role':'outer','edges':[{'kind':'Line','start':a,'end':b} for a,b in zip(points,points[1:]+points[:1])]}
assert compare_loops([loop],[loop],length_tolerance=1e-8,parameter_tolerance=1e-10)['result']=='PASS'
a=[[[0,0,0],[0,1,0]],[[2,0,0],[2,1,0]]]
assert bilinear_patch_check(a,a,plane_origin=[0,0,0],plane_normal=[0,0,1],length_tolerance=1e-8,jacobian_tolerance=1e-10)['result']=='PASS'
assert halfspace_check([[0,0,-1]],[{'id':'plane','origin':[0,0,0],'normal':[0,0,1],'retained_sign':1}],tolerance=1e-8)['result']=='FAIL'
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp)/'model.dwg';p.write_bytes(b'synthetic fixture')
 pin={'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
 assert completion_check('partial',model=pin,evidence={})['state']=='IN_PROGRESS'
print(json.dumps({'result':'PASS','exact_profiles':'PASS','face_orientation':'PASS','halfspaces':'PASS','ruled_patch':'PASS','partial_completion':'PASS','native_mutations':0}))"""
        self.results['skills']['cad-ocs-engineering']['partial_work_checks']=self.run_python('cad-ocs-engineering',code)

    def test_repeat_integration_inside_installed_copy(self):
        code = """import json
from exact_profiles import straight_bezier_certificate
from profile_conditioning import conditioning_point,conditioning_depth
from solid_transfer import verify_solid_transfer
curve=dict(kind='NURBS',degree=3,control_points=[[0,0],[1,0],[2,0],[3,0]],weights=[1]*4,knots=[0]*4+[1]*4,periodic=False,fit_points=[])
assert straight_bezier_certificate(curve)['result']=='PASS'
curve['control_points'][1][1]=1e-15
assert straight_bezier_certificate(curve)['result']=='FAIL'
p=conditioning_point([2,3],anchor=[1,1],scale=10)
assert conditioning_point(p,anchor=[1,1],scale=10,inverse=True)==[2,3]
assert conditioning_depth(.5,10)==5
source=dict(handle='A',type='Solid3D',record_type='Solid3D',properties=dict(acis_data={'version':1,'sat_data':'synthetic','sab_data':[]}))
target=dict(source,handle='B')
assert verify_solid_transfer([source],[target],[dict(source_handle='A',target_handle='B')])['result']=='PASS'
print(json.dumps({'result':'PASS','exact_straight_cubic':'PASS','conditioning':'PASS','solid_transfer':'PASS','native_operations':0}))"""
        self.results['skills']['cad-ocs-engineering']['repeat_integration']=self.run_python('cad-ocs-engineering',code)

    def test_insertion_resume_verification_inside_installed_copy(self):
        code = """import json,tempfile,hashlib
from pathlib import Path
from insert_recovery import insert_default_contract
from assembly_verification import match_world_vertices,check_world_envelope
from cadtools.checkpoints import verify_resume_checkpoint
s=dict(ok=True,document_id=2,revision=0,geometry_revision=3,command=dict(name='-INSERT',accepts=['enter'],prompt='Enter X scale factor <1>:'),modal=None,operation=None)
assert insert_default_contract(s,stage='xscale',planned_value=1)['value']=='1'
def row(name,x):return dict(id=name,points=[[x,0,0],[x+1,0,0],[x,1,0],[x,0,1]],face_count=4,closed=True)
r=match_world_vertices([row('A',.04),row('B',0)],[row('X',0),row('Y',.08)],length_tolerance=.05)
assert r['result']=='PASS' and r['matching']=={0:1,1:0}
assert check_world_envelope([[100,100,0]],[[0,10],[0,10],[-1,1]],length_tolerance=1e-8)['result']=='SOURCE_REVIEW_REQUIRED'
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp)/'model.dwg';p.write_bytes(b'fixture')
 receipt=dict(result='PASS',state='IN_PROGRESS',job_id='job',document_id=2,geometry_revision=3,saved_path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),source_pins=[])
 s['command']=None
 assert verify_resume_checkpoint(receipt,job_id='job',source_pins=[],state=s)['result']=='PASS'
print(json.dumps({'result':'PASS','guarded_default':'PASS','repeated_matching':'PASS','source_envelope':'PASS','resume':'PASS','native_operations':0}))"""
        self.results['skills']['cad-ocs-engineering']['insertion_resume_verification']=self.run_python('cad-ocs-engineering',code)

    def test_service_clearance_inside_installed_copy(self):
        code = """import json
from service_clearance import translation_box_window
r=translation_box_window([[0,0,0],[1,1,1]],[[0,0,2],[1,1,3]],[0,0,4])
assert r=={'result':'CANDIDATE','candidate_fraction':['1/4','3/4']}
print(json.dumps({'result':'PASS','candidate_fraction':r['candidate_fraction']}))"""
        self.results['skills']['cad-ocs-engineering']['service_clearance']=self.run_python('cad-ocs-engineering',code)

    def test_surface_mesh_methods_inside_installed_copy(self):
        code = """import json
from rational_surface import evaluate_rational_surface
from mesh_checks import triangle_mesh_check
from mesh_dxf import mesh_signature
from step_placements import eye
from insert_recovery import verify_cancelled_insert
s=dict(control_points=[[[0,0,0],[0,1,0]],[[1,0,0],[1,1,0]]],weights=[[1,1],[1,1]],degree_u=1,degree_v=1,knots_u=[0,0,1,1],knots_v=[0,0,1,1])
assert evaluate_rational_surface(s,[.25,.5],transform=eye(),precisions=(65,100))['point']==[.25,.5,0]
assert triangle_mesh_check([[0,0,0],[1,0,0],[0,1,0]],[[0,1,2]],minimum_area=0)['result']=='PASS'
import ezdxf
d=ezdxf.new('R2018');m=d.modelspace().add_mesh()
with m.edit_data() as data:data.vertices=[[0,0,0],[1,0,0],[0,1,0]];data.faces=[[0,1,2]]
assert len(mesh_signature(d))==1
print(json.dumps({'result':'PASS','rational_surface':'PASS','triangle_gate':'PASS','mesh_tags':'PASS','native_requests':0}))"""
        self.results['skills']['cad-ocs-engineering']['surface_mesh_methods']=self.run_python('cad-ocs-engineering',code)

    def test_component_defaults_use_bundled_code_and_read_only_transport(self):
        code = '''import json
from pathlib import Path
from unittest.mock import patch
import ocs_control,envelope_job_runner,rounded_tube
from cadtools.runtime import load_helper,Client,Journal,CadError
from cadtools.geometry import Geometry
from cadtools.verification import save_reopen
scripts=Path(sys.argv[1]); helper=load_helper(scripts/'ocs_control.py')
assert Path(helper.__file__).parent==scripts
for module in [envelope_job_runner,rounded_tube]:
 captured=[]
 def parse(parser,*args,**kwargs):
  captured.append(parser);raise RuntimeError('argument capture')
 try:
  with patch('argparse.ArgumentParser.parse_args',parse):module.main()
 except RuntimeError as e:assert str(e)=='argument capture'
 defaults=captured[0].parse_args(['--help']) if False else {a.dest:a.default for a in captured[0]._actions}
 assert Path(defaults['control']).parent==scripts
 if 'cadtools_root' in defaults:assert defaults['cadtools_root']==scripts
class BlockSocket:
 def __init__(self,*args,**kwargs):raise AssertionError('Unexpected network')
with patch('socket.socket',BlockSocket):
 p=envelope_job_runner.sab_reader_preflight()
 assert p['result']=='PASS'
print(json.dumps({'result':'PASS','runtime':'bundled','runner_defaults':'bundled','dependency_preflight':'PASS','native_mutations':0}))'''
        self.results['skills']['cad-ocs-engineering']['defaults'] = self.run_python('cad-ocs-engineering', code)

    @unittest.skipUnless(os.environ.get('OCS_DESCRIPTOR'), 'Requires caller-selected running OCS descriptor')
    def test_read_only_ocs_connection(self):
        code = "from package_check import check; import json; from pathlib import Path; print(json.dumps(check(Path(sys.argv[1]).parent, descriptor=sys.argv[2])))"
        result = self.run_python('cad-ocs-engineering', code, os.environ['OCS_DESCRIPTOR'])
        self.assertEqual(result['ocs']['result'], 'PASS')
        self.assertEqual(result['ocs']['mutations'], 0)
        self.results['skills']['cad-ocs-engineering']['read_only_ocs'] = result['ocs']

    @classmethod
    def tearDownClass(cls):
        output = os.environ.get('PACKAGING_CHECK_OUTPUT')
        if output:
            Path(output).write_text(json.dumps(cls.results, indent=2) + '\n')


if __name__ == '__main__':
    unittest.main()
