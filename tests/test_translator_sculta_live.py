"""Optional acceptance tests for the published Sculta MCP 0.4.6 server.

Set SCULTA_MCP_ENTRY to the local published entry point. Run with an existing
Python interpreter providing CadQuery, OCP, NumPy, trimesh, NetworkX, Pillow
and Shapely. Optionally set
SCULTA_TEST_EVIDENCE to a directory for retaining job-owned run files.
"""
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures/sculta'
TRANSLATOR = ROOT / 'skills/cad-mcp-translator/scripts/translator.py'
SELECTION = ['--application', 'sculta', '--bridge', 'wrong-nebula/sculta',
             '--operation', 'model-edit-export']
TOOLS = {'eval', 'inspect', 'tx', 'export'}
LOFT_CORNERS = {(-7.5, -4.5, 9.0), (7.5, -4.5, 9.0),
                (-7.5, 4.5, 9.0), (7.5, 4.5, 9.0)}
LOFT_MISSING = {(-7.5, 4.5, 9.0), (7.5, -4.5, 9.0)}
LOFT_HEIGHTS = (.001, 4.5, 9, 13.5, 17.999)
MOVE_MARKER = 'marker = marker | move(0,0,9)'


def fixture(name):
    return (FIXTURES / f'{name}.pipe').read_text()


def loft_control():
    return fixture('tapered-loft').rstrip().removesuffix(')') + ', segs=16)\n'


def dump(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


class ScultaPlanner(unittest.TestCase):
    def test_exact_offline_selector_and_documented_status(self):
        command = [sys.executable, '-B', str(TRANSLATOR)]
        run = subprocess.run([*command, *SELECTION], capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 0, run.stderr)
        plan = json.loads(run.stdout)
        self.assertEqual(plan['status'], 'DOCUMENTED')
        self.assertEqual({step['tool'] for step in plan['steps']}, TOOLS)
        self.assertNotIn('binding_sha256', plan)
        for index, wrong in ((1, 'other'), (3, 'sculta'), (5, 'export')):
            with self.subTest(selector=SELECTION[index - 1]):
                args = SELECTION.copy()
                args[index] = wrong
                run = subprocess.run([*command, *args], capture_output=True, text=True, timeout=15)
                self.assertNotEqual(run.returncode, 0, run.stdout)

    def test_source_derivatives_change_only_the_declared_parameters(self):
        baseline = fixture('plate-08')
        self.assertEqual(baseline.count('bore_radius = 4'), 1)
        self.assertEqual(fixture('plate-10'), baseline.replace('bore_radius = 4', 'bore_radius = 5'))
        self.assertTrue(loft_control().endswith(', segs=16)\n'))
        self.assertEqual(loft_control().removesuffix(', segs=16)\n') + ')\n', fixture('tapered-loft'))


class StdioSession:
    """Test transport for the server's newline-delimited JSON-RPC endpoint."""

    def __init__(self, path, entry):
        self.path = path
        path.mkdir()
        (path / 'exports').mkdir()
        runtime = entry.parents[3]
        launch = ['node', '--permission', f'--allow-fs-read={runtime}',
                  f'--allow-fs-read={path}', f'--allow-fs-write={path}', str(entry)]
        env = dict(os.environ)
        for key in ('NODE_OPTIONS', 'SCULTA_MCP_LOG'):
            env.pop(key, None)
        self.node_version = subprocess.check_output(['node', '--version'], text=True).strip()
        dump(path / 'launch.json', dict(argv=launch, node=self.node_version))
        with (path / 'server.stderr').open('w') as stderr:
            self.process = subprocess.Popen(launch, cwd=path, env=env, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=stderr, text=True)
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.process.stdout, selectors.EVENT_READ)
        self.events = []
        self.request_id = 0

    def send(self, **fields):
        message = dict(jsonrpc='2.0', **fields)
        self.events.append({'client': message})
        self.process.stdin.write(json.dumps(message) + '\n')
        self.process.stdin.flush()

    def send_request(self, method, params):
        self.request_id += 1
        self.send(id=self.request_id, method=method, params=params)

    def wait_readable(self, method):
        if not self.selector.select(timeout=15):
            raise TimeoutError(f'{method} request {self.request_id}')

    def request(self, method, params):
        self.send_request(method, params)
        self.wait_readable(method)
        reply = json.loads(self.process.stdout.readline())
        self.events.append({'server': reply})
        if reply.get('id') != self.request_id or 'result' not in reply:
            raise AssertionError(reply)
        return reply['result']

    def abandon_response(self, method, params):
        self.send_request(method, params)
        self.wait_readable(method)
        self.events.append({'client_read_abandoned': self.request_id})
        return self.close()

    def close(self):
        if self.process.stdin.closed:
            return self.process.returncode
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=10)
            raise
        finally:
            self.selector.close()
            self.process.stdout.close()
            self.events.append({'process_exit': self.process.returncode})
            dump(self.path / 'transcript.json', self.events)
        return self.process.returncode


@unittest.skipUnless(os.environ.get('SCULTA_MCP_ENTRY'), 'Set SCULTA_MCP_ENTRY for published MCP tests')
class ScultaMcpAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import cadquery
        import numpy
        import OCP
        import trimesh

        cls.cq, cls.np, cls.trimesh = cadquery, numpy, trimesh
        cls.entry = Path(os.environ['SCULTA_MCP_ENTRY']).absolute()
        if cls.entry.parts[-4:] != ('node_modules', 'sculta-3d', 'bin', 'sculta-mcp.mjs'):
            raise ValueError('SCULTA_MCP_ENTRY must name the published npm entry point')
        if not shutil.which('node'):
            raise FileNotFoundError('node with --permission is required')
        evidence = os.environ.get('SCULTA_TEST_EVIDENCE')
        if evidence:
            destination = Path(evidence).absolute()
            destination.mkdir(parents=True, exist_ok=True)
            cls.run_dir = Path(tempfile.mkdtemp(prefix='run-', dir=destination))
        else:
            folder = tempfile.TemporaryDirectory(prefix='sculta-tests-')
            cls.addClassCleanup(folder.cleanup)
            cls.run_dir = Path(folder.name)
        dump(cls.run_dir / 'readers.json', dict(cadquery=cadquery.__version__, occt=OCP.__version__,
                                               numpy=numpy.__version__, trimesh=trimesh.__version__))

    def open_session(self, name):
        session = StdioSession(self.run_dir / name, self.entry)
        self.addCleanup(self.close_session, session)
        info = session.request('initialize', dict(protocolVersion='2024-11-05', capabilities={},
                               clientInfo=dict(name='3dmodeling-test', version='1')))
        self.assertEqual(info['serverInfo'], {'name': 'sculta-mcp', 'version': '0.4.6'})
        self.assertEqual(info['protocolVersion'], '2024-11-05')
        session.send(method='notifications/initialized')
        inventory = session.request('tools/list', {})
        self.assertEqual({item['name'] for item in inventory['tools']}, TOOLS)
        connection = f'{self.run_dir.name}-{name}'
        snapshot = dict(application='sculta', bridge='wrong-nebula/sculta', connection=connection,
                        workspace='test fixture', session=name, document='owned in-memory scene',
                        privileges='Node fixture-only file writes', settings='strict evaluation',
                        protocol=info['protocolVersion'], transport='stdio', generation=connection,
                        host_version=session.node_version, bridge_version=info['serverInfo']['version'],
                        changed=False, pages=[dict(generation=connection, cursor=None, **inventory)])
        command = [sys.executable, '-B', str(TRANSLATOR), *SELECTION,
                   '--connection', connection, '--snapshot', str(session.path / 'snapshot.json')]
        captured = subprocess.run([*command, '--capture-snapshot'], input=json.dumps(snapshot),
                                  capture_output=True, text=True, timeout=15)
        self.assertEqual(captured.returncode, 0, captured.stderr + captured.stdout)
        replay = subprocess.run(command, capture_output=True, text=True, timeout=15)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertEqual(replay.stdout, captured.stdout)
        plan = json.loads(captured.stdout)
        dump(session.path / 'plan.json', plan)
        self.assertEqual(plan['status'], 'SCHEMA_OBSERVED')
        self.assertEqual(plan['missing_tools'], [])
        self.assertEqual({step['tool'] for step in plan['steps']}, TOOLS)
        session.schemas = plan['schemas']
        return session

    def close_session(self, session):
        self.assertEqual(session.close(), 0)
        self.assertEqual((session.path / 'server.stderr').read_text(), '')

    def call_content(self, session, tool, error=False, **args):
        schema = session.schemas[tool]
        self.assertLessEqual(set(args), set(schema['inputSchema']['properties']))
        self.assertLessEqual(set(schema['inputSchema'].get('required', [])), set(args))
        result = session.request('tools/call', dict(name=schema['name'], arguments=args))
        self.assertIs(result['isError'], error, result)
        return result['content']

    def call(self, session, tool, error=False, **args):
        return self.call_content(session, tool, error, **args)[0]['text']

    def evaluate(self, session, name, source=None):
        code = fixture(name) if source is None else source
        (session.path / f'{name}.pipe').write_text(code)
        return self.call(session, 'eval', code=code, strict=True)

    def glb(self, path):
        scene = self.trimesh.load(path, force='scene')
        meshes = {}
        for node in scene.graph.nodes_geometry:
            transform, geometry = scene.graph[node]
            mesh = scene.geometry[geometry].copy().apply_transform(transform)
            x, y, z = (mesh.vertices * 1000).T
            mesh.vertices = self.np.column_stack((x, -z, y))
            # GLB render seams duplicate positions for vertex normals and UVs.
            mesh.merge_vertices(merge_norm=True, merge_tex=True, digits_vertex=5)
            self.assertTrue(self.np.isfinite(mesh.vertices).all(), node)
            self.assertTrue(mesh.is_watertight, node)
            self.assertTrue(mesh.is_winding_consistent, node)
            self.assertGreater(mesh.volume, 0, node)
            self.assertEqual(len(mesh.split(only_watertight=False)), 1, node)
            meshes[node] = mesh
        return meshes

    def export(self, session, stem, *, part=None):
        scope = {'part': part} if part is not None else {'scene': True}
        paths = {ext: session.path / 'exports' / f'{stem}.{ext}' for ext in ('step', 'glb')}
        for path in paths.values():
            self.assertFalse(path.exists(), path)
            self.call(session, 'export', path=path.relative_to(session.path).as_posix(), **scope)
        step = self.cq.importers.importStep(str(paths['step']))
        self.assertTrue(step.solids().vals())
        self.assertTrue(all(solid.isValid() for solid in step.solids().vals()))
        meshes = self.glb(paths['glb'])
        dump(session.path / f'{stem}-readback.json', dict(
            solids=[dict(bounds=self.bounds(solid), volume_mm3=solid.Volume()) for solid in step.solids().vals()],
            meshes={node: dict(bounds=mesh.bounds.tolist(), volume_mm3=mesh.volume,
                               euler_number=mesh.euler_number) for node, mesh in meshes.items()},
            files={ext: dict(size=path.stat().st_size, sha256=sha256(path.read_bytes()).hexdigest())
                   for ext, path in paths.items()}))
        return step, meshes

    @staticmethod
    def bounds(solid):
        box = solid.BoundingBox()
        return [[box.xmin, box.ymin, box.zmin], [box.xmax, box.ymax, box.zmax]]

    def near(self, actual, expected, tolerance=.01):
        self.np.testing.assert_allclose(actual, expected, rtol=0, atol=tolerance)

    def step_vertices(self, solid):
        return frozenset(tuple(round(c, 5) for c in v.toTuple()) for v in solid.Vertices())

    def mesh_vertices(self, mesh):
        return frozenset(tuple(v) for v in self.np.round(mesh.vertices, 5))

    def assert_same_scene(self, actual, expected):
        actual_step, actual_meshes = actual
        expected_step, expected_meshes = expected
        a = {self.step_vertices(solid): solid for solid in actual_step.solids().vals()}
        b = {self.step_vertices(solid): solid for solid in expected_step.solids().vals()}
        self.assertEqual(len(actual_step.solids().vals()), len(expected_step.solids().vals()))
        self.assertEqual(a.keys(), b.keys())
        for key in a:
            self.near(self.bounds(a[key]), self.bounds(b[key]))
            self.near(a[key].Volume(), b[key].Volume())
            self.assertCountEqual([face.geomType() for face in a[key].Faces()],
                                  [face.geomType() for face in b[key].Faces()])
        self.assertEqual(actual_meshes.keys(), expected_meshes.keys())
        for name, mesh in actual_meshes.items():
            other = expected_meshes[name]
            self.assertEqual(self.mesh_vertices(mesh), self.mesh_vertices(other))
            self.assertEqual(mesh.euler_number, other.euler_number)
            self.near(mesh.volume, other.volume)

    def single(self, session, part, bounds=None, volume=None, mesh_volume=None):
        inspected = self.call(session, 'inspect', part=part)
        self.assertIn(f'- {part}:', inspected)
        self.assertIn('WT=ok', inspected)
        step, meshes = self.export(session, part, part=part)
        self.assertEqual(len(step.solids().vals()), 1)
        self.assertEqual(set(meshes), {part})
        solid, = step.solids().vals()
        mesh = meshes[part]
        if bounds is not None:
            self.near(self.bounds(solid), bounds)
            self.near(mesh.bounds, bounds, .05)
        if volume is not None:
            self.near(solid.Volume(), volume, .1)
            self.near(mesh.volume, volume if mesh_volume is None else mesh_volume, .1)
        return step, mesh, inspected

    def test_primitives_and_named_scope(self):
        session = self.open_session('primitives')
        self.evaluate(session, 'primitives')
        self.single(session, 'block', [[-6, -4, 0], [6, 4, 6]], 576)
        pin_area = 32 * 3**2 * math.sin(math.tau / 64)
        self.single(session, 'pin', [[15, -3, 1], [21, 3, 11]], math.pi * 90, pin_area * 10)
        step, meshes = self.export(session, 'whole-scene')
        self.assertEqual(len(step.solids().vals()), 2)
        self.assertEqual(set(meshes), {'block', 'pin'})

    def test_bore_revisions_and_selected_or_scene_export(self):
        from OCP.BRepAdaptor import BRepAdaptor_Surface

        for radius in (4, 5):
            with self.subTest(radius_mm=radius):
                name = f'plate-{2 * radius:02d}'
                session = self.open_session(name)
                self.evaluate(session, name)
                step, mesh, _ = self.single(session, 'plate', [[-20, -12, 0], [20, 12, 6]])
                wall, = [face for face in step.faces().vals() if face.geomType() == 'CYLINDER']
                cylinder = BRepAdaptor_Surface(wall.wrapped).Cylinder()
                self.near(cylinder.Radius(), radius)
                self.near(cylinder.Location().Coord()[:2], [0, 0])
                self.near(cylinder.Axis().Direction().Coord(), [0, 0, 1])
                self.near([wall.BoundingBox().zmin, wall.BoundingBox().zmax], [0, 6])
                self.assertEqual(mesh.euler_number, 0)
                for z in (0, 6):
                    vertices = mesh.vertices[self.np.isclose(mesh.vertices[:, 2], z), :2]
                    radii = self.np.linalg.norm(vertices, axis=1)
                    rim = radii[radii < 6]
                    self.assertGreaterEqual(rim.size, 32)
                    self.near(rim, radius, .05)
                self.assertIn('- marker:', self.call(session, 'inspect', part='marker'))
                scene, meshes = self.export(session, 'whole-scene')
                self.assertEqual(len(scene.solids().vals()), 2)
                self.assertEqual(set(meshes), {'plate', 'marker'})
                marker_bounds = [[-5.5, -3.5, 13], [5.5, 3.5, 16]]
                scene_plate, scene_marker = sorted(scene.solids().vals(),
                                                   key=lambda solid: solid.BoundingBox().zmin)
                self.assert_same_scene((scene.newObject([scene_plate]), {'plate': meshes['plate']}),
                                       (step, {'plate': mesh}))
                self.near(self.bounds(scene_marker), marker_bounds)
                self.near(scene_marker.Volume(), 231)
                self.near(meshes['marker'].bounds, marker_bounds, .05)
                self.near(meshes['marker'].volume, 231, .1)
                self.close_session(session)

    def test_stepped_bracket_holes_and_blind_pocket(self):
        session = self.open_session('bracket')
        self.evaluate(session, 'stepped-bracket')
        polygon_area_factor = 32 * math.sin(math.tau / 64)
        prismatic_volume = 40 * 24 * 6 + 16 * 24 * 6 - 8 * 10 * 3
        step, mesh, _ = self.single(session, 'bracket', [[-20, -12, 0], [20, 12, 12]],
                                    prismatic_volume - 48 * math.pi,
                                    prismatic_volume - 48 * polygon_area_factor)
        self.assertEqual(mesh.euler_number, -2)
        for z, area, wire_count in ((1, 960 - 8 * math.pi, 3), (5, 960 - 8 * math.pi, 3),
                                    (8, 384, 1), (10, 304, 2)):
            face, = step.section(z).faces().vals()
            self.near(face.Area(), area)
            self.assertEqual(len(face.Wires()), wire_count)
        pocket_floor, = [face for face in step.faces().vals()
                         if math.isclose(face.Center().z, 9.0, abs_tol=.01)
                         and math.isclose(face.Area(), 80.0, abs_tol=.01)]
        self.near(self.bounds(pocket_floor), [[8, -5, 9], [16, 5, 9]])

    def test_flange_and_tube_share_a_through_bore(self):
        session = self.open_session('tube-flange')
        self.evaluate(session, 'tube-flange')
        polygon_area_factor = 32 * math.sin(math.tau / 64)
        radius_integral = (14**2 - 6**2) * 4 + (9**2 - 6**2) * 16
        step, mesh, _ = self.single(session, 'tube_flange', [[-14, -14, 0], [14, 14, 20]],
                                    math.pi * radius_integral, polygon_area_factor * radius_integral)
        self.assertEqual(mesh.euler_number, 0)
        for z, outer_radius in ((2, 14), (12, 9), (19, 9)):
            face, = step.section(z).faces().vals()
            self.near(face.Area(), math.pi * (outer_radius**2 - 6**2))
            self.assertEqual(len(face.Wires()), 2)
            self.near(sorted(wire.Length() for wire in face.Wires()), [math.tau * 6, math.tau * outer_radius])

    def test_revolved_stepped_shaft(self):
        session = self.open_session('shaft')
        self.evaluate(session, 'revolved-shaft')
        area_factor = 32 * math.sin(math.tau / 64)
        profile_integral = 36 * 8 + 16 * 16
        step, _, _ = self.single(session, 'shaft', [[-6, -6, 0], [6, 6, 24]],
                                 math.pi * profile_integral, area_factor * profile_integral)
        self.assertEqual(len([face for face in step.faces().vals() if face.geomType() == 'CYLINDER']), 2)
        for z, radius in ((4, 6), (12, 4), (23, 4)):
            face, = step.section(z).faces().vals()
            self.near(face.Area(), math.pi * radius**2)

    def test_swept_elbow(self):
        session = self.open_session('elbow')
        self.evaluate(session, 'swept-elbow')
        step, _, _ = self.single(session, 'elbow', [[-2, -2, 0], [20, 2, 22]], 640)
        vertical_leg, = step.section(10).faces().vals()
        horizontal_leg, = self.cq.Workplane('YZ').newObject(step.vals()).section(10).faces().vals()
        self.near(vertical_leg.Area(), 16)
        self.near(vertical_leg.Center().toTuple(), [0, 0, 10])
        self.near(horizontal_leg.Area(), 16)
        self.near(horizontal_leg.Center().toTuple(), [10, 0, 20])

    def test_straight_sweep_and_bevel_sections(self):
        session = self.open_session('sweep-bevel')
        self.evaluate(session, 'sweep-bevel')
        rail, _, _ = self.single(session, 'rail', [[-3, -3, 0], [3, 3, 18]], 648)
        for z in (3, 9, 15):
            face, = rail.section(z).faces().vals()
            self.near(face.Area(), 36)
        block, _, _ = self.single(session, 'beveled', [[14, -5, 0], [26, 5, 8]], 944)
        face, = block.section(4).faces().vals()
        self.near(face.Area(), 118)
        self.assertEqual(len(face.Vertices()), 8)

    def measure_rectangular_loft(self, name, source=None):
        from shapely.geometry import Polygon

        session = self.open_session(name)
        self.evaluate(session, name, source)
        step, mesh, inspection = self.single(session, 'taper', [[-10, -6, 0], [10, 6, 18]])
        face, = step.section(9).faces().vals()
        solid, = step.solids().vals()
        vertices = {tuple(round(value, 5) for value in v.toTuple()) for v in face.Vertices()}
        missing = LOFT_CORNERS - vertices
        inspected_volume = float(re.search(r'\bvol=([\d.]+)', inspection)[1])
        values = [inspected_volume, solid.Volume(), mesh.volume, face.Area()]
        self.assertEqual(mesh.euler_number, 2)
        self.assertEqual(len(solid.Shells()), 1)
        # Independent readback of the released 0.4.6 default, with collinear samples simplified.
        signature = json.loads((FIXTURES / 'tapered-loft-0.4.6-sections.json').read_text())
        outlines = {}
        for z in LOFT_HEIGHTS:
            section, = step.section(z).faces().vals()
            self.assertEqual(len(section.Wires()), 1)
            self.assertTrue(all(edge.geomType() == 'LINE' for edge in section.Edges()))
            step_xy = [(v.X, v.Y) for v in section.outerWire().Vertices()]
            loop, = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1]).discrete
            self.near(loop[0], loop[-1])
            a, b = [axis * (1 - z / 36) for axis in (10, 6)]
            nominal = Polygon([(-a, -b), (a, -b), (a, b), (-a, b)])
            for fmt, xy in (('step', step_xy), ('glb', loop[:, :2].tolist())):
                outline = Polygon(xy)
                self.assertTrue(outline.is_valid and outline.area > 0, (fmt, z, xy))
                recorded = Polygon(signature[fmt][str(z)])
                outlines.setdefault(fmt, {})[z] = dict(
                    xy_mm=xy, area_mm2=outline.area,
                    nominal_difference_mm2=outline.symmetric_difference(nominal).area,
                    signature_difference_mm2=outline.symmetric_difference(recorded).area,
                    nominal_boundary_distance_mm=outline.boundary.hausdorff_distance(nominal.boundary),
                    signature_boundary_distance_mm=outline.boundary.hausdorff_distance(recorded.boundary))
        return session, values, missing, outlines

    def assert_loft_outline(self, outlines, reference):
        for fmt, sections in outlines.items():
            for z, data in sections.items():
                self.assertLess(data[f'{reference}_difference_mm2'], .002, (fmt, z, data))
                self.assertLess(data[f'{reference}_boundary_distance_mm'], .002, (fmt, z, data))

    def test_rectangular_loft_explicit_segments_control(self):
        session, values, missing, outlines = self.measure_rectangular_loft('tapered-loft-segs16', loft_control())
        dump(session.path / 'S06-control.json', dict(values=values, outlines=outlines))
        self.near(values, [2520, 2520, 2520, 135])
        self.assertEqual(missing, set())
        self.assert_loft_outline(outlines, 'nominal')

    def test_rectangular_loft_default_segments_provider_signature(self):
        session, values, missing, outlines = self.measure_rectangular_loft('tapered-loft')
        nominal = [2520, 2520, 2520, 135]
        report = session.path / 'S06-geometry.json'
        evidence = dict(values=values, missing_corners_mm=sorted(missing),
                        nominal_values=nominal, outlines=outlines)
        dump(report, dict(geometry_status='FAIL', **evidence))
        if not missing and self.np.allclose(values, nominal, atol=.01, rtol=0):
            self.assert_loft_outline(outlines, 'nominal')
            dump(report, dict(geometry_status='PASS', **evidence))
            return
        self.near(values, [2501.333, 2501.3333296, 2501.3331851, 133.9999999])
        self.assertEqual(missing, LOFT_MISSING)
        self.assert_loft_outline(outlines, 'signature')
        dump(report, dict(geometry_status='FAIL', signature_status='PASS', version='0.4.6', **evidence))

    def test_shifted_three_section_loft(self):
        session = self.open_session('shifted-loft')
        self.evaluate(session, 'loft-shifted-square')
        step, _, _ = self.single(session, 'lofted', [[-4, -5, 0], [9, 5, 14]], 896)
        for z, x, y in ((3, 1, .5), (10, 3.5, 0)):
            face, = step.section(z).faces().vals()
            self.near(face.Area(), 64)
            self.near(face.Center().toTuple(), [x, y, z])

    def test_repeated_asymmetric_parts_and_pose(self):
        session = self.open_session('poses')
        self.evaluate(session, 'repeated-instances')
        step, meshes = self.export(session, 'whole-scene')
        self.assertEqual(set(meshes), {'first', 'second', 'third'})
        raw_scene = self.trimesh.load_scene(session.path / 'exports/whole-scene.glb')
        self.assertEqual(len({raw_scene.graph[node][1] for node in raw_scene.graph.nodes_geometry}), 1)
        profile = [(0, 0), (8, 0), (8, 2), (3, 2), (3, 5), (0, 5)]
        expected = set()
        for name, rotation, shift in (
            ('first', [[1, 0], [0, 1]], [-10, 2, 1]),
            ('second', [[0, -1], [1, 0]], [18, -7, 4]),
            ('third', [[-1, 0], [0, -1]], [10, 18, -2]),
        ):
            self.assertIn(f'- {name}:', self.call(session, 'inspect', part=name))
            xy = self.np.array(profile) @ self.np.array(rotation).T + shift[:2]
            vertices = frozenset((x, y, z) for x, y in xy for z in (shift[2], shift[2] + 4))
            expected.add(vertices)
            self.assertEqual(self.mesh_vertices(meshes[name]), vertices)
            self.near(meshes[name].volume, 100, .1)
            named_step, named_meshes = self.export(session, name, part=name)
            named_solid, = named_step.solids().vals()
            self.assertEqual(self.step_vertices(named_solid), vertices)
            self.near(named_solid.Volume(), 100)
            self.assertEqual(set(named_meshes), {name})
            self.assertEqual(self.mesh_vertices(named_meshes[name]), vertices)
            self.near(named_meshes[name].volume, 100, .1)
        self.assertEqual(len(step.solids().vals()), 3)
        self.assertEqual({self.step_vertices(solid) for solid in step.solids().vals()}, expected)

    def test_unit_exports_reopen_at_physical_scale(self):
        bounds = [[-7.62, -13.97, 2.54], [17.78, -1.27, 8.89]]
        volume = 25.4 * 12.7 * 6.35
        for unit, name, scale, declaration in (
            ('mm', 'millimeter', 1, '.MILLI.'), ('cm', 'centimeter', 10, '.CENTI.'),
            ('m', 'meter', 1000, 'SI_UNIT($,.METRE.)'), ('in', 'inch', 25.4, "'INCH'"),
        ):
            with self.subTest(unit=unit):
                session = self.open_session(f'units-{unit}')
                self.evaluate(session, f'units-{unit}')
                self.single(session, 'unit_block', bounds, volume)
                raw_step = (session.path / 'exports/unit_block.step').read_text()
                assigned, = re.findall(r'GLOBAL_UNIT_ASSIGNED_CONTEXT\(\(([^)]+)\)\)', raw_step)
                units = set(assigned.split(','))
                length_unit, = [line for line in raw_step.splitlines() if 'LENGTH_UNIT()' in line
                                and line.split('=', 1)[0] in units]
                self.assertIn(declaration, length_unit)
                for fmt in ('3mf', 'stl', 'obj'):
                    rel_path = f'exports/unit_block.{fmt}'
                    self.call(session, 'export', path=rel_path, part='unit_block')
                    path = session.path / rel_path
                    if fmt == '3mf':
                        with ZipFile(path) as archive:
                            model_path, = [p for p in archive.namelist() if p.endswith('.model')]
                            model = ElementTree.fromstring(archive.read(model_path))
                        self.assertEqual(model.attrib['unit'], name)
                        vertices = self.np.array([[float(v.attrib[axis]) for axis in 'xyz']
                                                  for v in model.findall('.//{*}vertex')])
                        native_bounds = [vertices.min(axis=0), vertices.max(axis=0)]
                    else:
                        mesh = self.trimesh.load_mesh(path)
                        self.assertTrue(mesh.is_watertight)
                        native_bounds = mesh.bounds
                    scaled = self.np.array(native_bounds) * scale
                    self.near(scaled, bounds, .05)
                    dump(session.path / f'{fmt}-readback.json', dict(
                        bounds_mm=scaled.tolist(), sha256=sha256(path.read_bytes()).hexdigest()))

    def test_selected_svg_and_png_readback(self):
        from PIL import Image

        session = self.open_session('visual-exports')
        self.evaluate(session, 'plate-08')
        self.call(session, 'export', path='exports/plate.svg', part='plate')
        svg_path = session.path / 'exports/plate.svg'
        svg = ElementTree.parse(svg_path).getroot()
        self.assertEqual(svg.tag, '{http://www.w3.org/2000/svg}svg')
        self.assertEqual(svg.attrib['viewBox'], '0 0 1200 900')
        lines = svg.findall('.//{*}line')
        self.assertGreater(len(lines), 4)
        self.assertTrue(all(math.isfinite(float(line.attrib[key]))
                            for line in lines for key in ('x1', 'y1', 'x2', 'y2')))

        content = self.call_content(session, 'export', path='exports/plate.png',
                                    part='plate', size=320, view='top')
        inline, = [block for block in content if block['type'] == 'image']
        self.assertEqual(inline['mimeType'], 'image/png')
        data = b64decode(inline['data'], validate=True)
        self.assertEqual(data, (session.path / 'exports/plate.png').read_bytes())
        with Image.open(BytesIO(data), formats=('PNG',)) as image:
            image.load()
            self.assertEqual(image.size, (320, 320))
            self.assertEqual(image.mode, 'RGB')
            self.assertTrue(any(low != high for low, high in image.getextrema()))
        dump(session.path / 'visual-readback.json', dict(
            svg=dict(viewbox=svg.attrib['viewBox'], lines=len(lines),
                     sha256=sha256(svg_path.read_bytes()).hexdigest()),
            png=dict(size_px=[320, 320], mode='RGB', inline_matches_disk=True,
                     sha256=sha256(data).hexdigest())))

    def test_relative_mesh_import_and_editable_equivalent(self):
        from OCP.BRepAdaptor import BRepAdaptor_Surface

        bounds = [[0, 0, 0], [60, 40, 10]]
        source = FIXTURES / 'imported-plate.stl'
        session = self.open_session('imported-mesh')
        shutil.copyfile(source, session.path / source.name)
        original = self.trimesh.load_mesh(source)
        expected_volume = 24000 - 10 * 48 * 5**2 * math.sin(math.tau / 96)
        self.assertTrue(original.is_watertight)
        self.near(original.volume, expected_volume, .1)
        self.evaluate(session, 'imported-mesh')
        selected, mesh, _ = self.single(session, 'imported_plate', bounds, expected_volume)
        scene, meshes = self.export(session, 'whole-scene')
        self.assert_same_scene((scene, meshes), (selected, {'imported_plate': mesh}))
        editable = self.open_session('editable-plate')
        self.evaluate(editable, 'package-plate-equivalent')
        editable_step, editable_mesh, _ = self.single(
            editable, 'plate', bounds, 24000 - 250 * math.pi, expected_volume)
        cylinder_wall, = [f for f in editable_step.faces().vals() if f.geomType() == 'CYLINDER']
        cylinder = BRepAdaptor_Surface(cylinder_wall.wrapped).Cylinder()
        self.near(cylinder.Location().Coord()[:2], [17, 23])
        self.near(cylinder.Radius(), 5)
        self.near([cylinder_wall.BoundingBox().zmin, cylinder_wall.BoundingBox().zmax], [0, 10])

        solid, = selected.solids().vals()
        vertices, faces = solid.tessellate(.005)
        imported_step_mesh = self.trimesh.Trimesh(vertices=[v.toTuple() for v in vertices], faces=faces)
        for model in (original, mesh, imported_step_mesh, editable_mesh):
            self.assertTrue(model.is_watertight)
            self.assertEqual(model.euler_number, 0)
            self.near(model.bounds, bounds)
            for z in (.01, 2, 5, 8, 9.99):
                section = model.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
                outer, bore = sorted(section.discrete, key=lambda loop: self.np.ptp(loop[:, 0]), reverse=True)
                self.near([outer[:, :2].min(axis=0), outer[:, :2].max(axis=0)], [[0, 0], [60, 40]])
                self.near([bore[:, :2].min(axis=0), bore[:, :2].max(axis=0)], [[12, 18], [22, 28]])
                radii = self.np.linalg.norm(bore[:, :2] - [17, 23], axis=1)
                self.assertGreaterEqual(radii.size, 96)
                self.near(radii, 5, .01)

        missing = self.open_session('missing-mesh')
        refusal = self.call(missing, 'eval', error=True,
                            code='imported_plate = load("absent-live-mesh.stl")', strict=True)
        self.assertIn('absent-live-mesh.stl', refusal)
        self.assertIn('parts=0', self.call(missing, 'inspect'))

    def test_transaction_failure_undo_rollback_and_reset(self):
        session = self.open_session('transaction')
        self.evaluate(session, 'plate-08')
        before = self.export(session, 'baseline')
        self.call(session, 'tx', action='checkpoint', tag='baseline')
        invalid = self.call(session, 'eval', error=True, code=fixture('rollback-failure'), strict=True)
        self.assertIn("unknown pipeline op 'unsupported_sculta_operation'", invalid)
        self.assertIn("unknown part 'bad'", self.call(session, 'inspect', error=True, part='bad'))
        self.assertIn('parts=2 unit=mm', self.call(session, 'inspect'))
        self.assert_same_scene(self.export(session, 'after-failure'), before)
        self.evaluate(session, 'rollback-scalar-probe')
        self.single(session, 'rollback_scalar_probe', [[-2, -1, -1], [2, 1, 1]], 16)
        before_move = self.export(session, 'with-scalar-probe')
        self.call(session, 'eval', code=MOVE_MARKER, strict=True)
        self.near(self.export(session, 'moved')[1]['marker'].bounds[:, 2], [22, 25])
        self.call(session, 'tx', action='undo')
        self.assert_same_scene(self.export(session, 'after-undo'), before_move)
        self.call(session, 'tx', action='rollback', tag='baseline')
        self.assert_same_scene(self.export(session, 'after-rollback'), before)
        self.call(session, 'tx', action='reset')
        self.assertIn('parts=0', self.call(session, 'inspect'))
        missing_scalar = self.call(session, 'eval', error=True, code=fixture('rollback-scalar-probe'),
                                   strict=True)
        self.assertIn("unknown identifier 'bore_radius'", missing_scalar)
        missing_checkpoint = self.call(session, 'tx', error=True, action='rollback', tag='baseline')
        self.assertIn("unknown checkpoint 'baseline'", missing_checkpoint)
        self.assertIn('parts=0', self.call(session, 'inspect'))

    def test_abandoned_response_disconnect_and_explicit_replay(self):
        original = self.open_session('replay-original')
        self.evaluate(original, 'plate-08')
        pre = self.export(original, 'pre-edit')
        self.call(original, 'eval', code=MOVE_MARKER, strict=True)
        post = self.export(original, 'post-edit')
        self.near(pre[1]['marker'].bounds[:, 2], [13, 16])
        self.near(post[1]['marker'].bounds[:, 2], [22, 25])
        for scene, marker_z in ((pre[0], [13, 16]), (post[0], [22, 25])):
            plate, marker = sorted(scene.solids().vals(), key=lambda solid: solid.BoundingBox().zmin)
            self.near(self.np.array(self.bounds(plate))[:, 2], [0, 6])
            self.near(self.np.array(self.bounds(marker))[:, 2], marker_z)
        self.close_session(original)

        discarded = self.open_session('replay-disconnect')
        self.evaluate(discarded, 'plate-08')
        self.assert_same_scene(self.export(discarded, 'pre-edit'), pre)
        self.assertEqual(discarded.abandon_response('tools/call', dict(
            name=discarded.schemas['eval']['name'], arguments=dict(code=MOVE_MARKER, strict=True))), 0)
        self.assertEqual(discarded.events[-2:], [
            {'client_read_abandoned': discarded.request_id}, {'process_exit': 0}])

        replay = self.open_session('replay-fresh')
        self.assertIn('parts=0', self.call(replay, 'inspect'))
        self.evaluate(replay, 'plate-08')
        self.assert_same_scene(self.export(replay, 'pre-edit'), pre)
        self.call(replay, 'eval', code=MOVE_MARKER, strict=True)
        self.assert_same_scene(self.export(replay, 'post-edit'), post)

    def test_partial_export_isolation_and_checkpoint_recovery(self):
        session = self.open_session('partial-export')
        self.evaluate(session, 'plate-08')
        self.call(session, 'tx', action='checkpoint', tag='baseline')
        baseline = self.export(session, 'baseline')
        forbidden = self.run_dir / 'outside.glb'
        denied = self.call(session, 'export', error=True, path=str(forbidden), part='plate')
        self.assertIn('Access to this API has been restricted. Use --allow-fs-write', denied)
        self.assertFalse(forbidden.exists())
        self.assertEqual(session.request('ping', {}), {})
        missing = self.call(session, 'inspect', error=True, part='missing')
        self.assertIn("unknown part 'missing'", missing)
        unsupported = self.call(session, 'export', error=True, path='exports/refused.invalid', part='plate')
        self.assertIn("unsupported export extension '.invalid'", unsupported)
        self.assertFalse((session.path / 'exports/refused.invalid').exists())
        self.assert_same_scene(self.export(session, 'after-refusals'), baseline)
        first = 'exports/partial.glb'
        second = f'{first}/output.glb'
        failed = self.call(session, 'eval', error=True, code='plate = plate | move(0,0,30)',
                           strict=True, out=[first, second], part='plate')
        self.assertRegex(failed, r'failed after eval succeeded.*?r2')
        self.assertIn('EEXIST', failed)
        self.assertIn(second, failed)
        self.assertIn('rev=r2', self.call(session, 'inspect', part='plate'))
        output = session.path / first
        self.assertTrue(output.is_file())
        self.assertFalse((session.path / second).exists())
        digest = sha256(output.read_bytes()).hexdigest()
        self.near(self.glb(output)['plate'].bounds[:, 2], [30, 36], .05)
        moved_step, moved = self.export(session, 'moved')
        marker, plate = sorted(moved_step.solids().vals(), key=lambda solid: solid.BoundingBox().zmin)
        self.near(self.np.array(self.bounds(marker))[:, 2], [13, 16])
        self.near(self.np.array(self.bounds(plate))[:, 2], [30, 36])
        self.near(moved['plate'].bounds[:, 2], [30, 36], .05)
        self.near(moved['marker'].bounds[:, 2], [13, 16], .05)
        self.call(session, 'tx', action='rollback', tag='baseline')
        self.assert_same_scene(self.export(session, 'restored'), baseline)
        self.assertEqual(sha256(output.read_bytes()).hexdigest(), digest)
        dump(session.path / 'partial-readback.json', dict(
            first=first, sha256=digest, bounds_mm=self.glb(output)['plate'].bounds.tolist(),
            second=second, second_exists=False))
