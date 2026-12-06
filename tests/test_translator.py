"""Exercise mapping scope and discovery without starting a CAD application."""
import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'skills/cad-mcp-translator'
spec = importlib.util.spec_from_file_location('cad_mapping', ROOT / 'translator/translator.py')
mapper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mapper)


class OfflineDiscovery(unittest.TestCase):
    def setUp(self):
        self.mapping = json.loads((PACKAGE / 'mappings/freecad.json').read_text())
        self.selection = ('freecad', self.mapping['bridge'], self.mapping['operation'])
        names = sorted({row['tool'] for row in self.mapping['steps']})
        self.snapshot = dict(application='freecad', bridge=self.selection[1], connection='fixture-A',
                             workspace='disposable', session='session-A', document='plate',
                             privileges='read', settings='mm', protocol='example', transport='http',
                             generation='epoch-1', changed=False, pages=[
                                 dict(cursor=None, generation='epoch-1', tools=[
                                     dict(name=n, inputSchema={'type': 'object'}) for n in names])])

    def observe(self, **kwargs):
        return mapper.plan(self.mapping, *self.selection, snapshot=self.snapshot,
                           connection='fixture-A', **kwargs)

    def test_offline_candidates(self):
        for path in (PACKAGE / 'mappings').glob('*.json'):
            mapping = json.loads(path.read_text())
            result = mapper.plan(mapping, mapping['application'], mapping['bridge'], mapping['operation'])
            self.assertIn(result['status'], ('DOCUMENTED', 'DISCOVERY_REQUIRED'))
            self.assertNotIn('binding_sha256', result)

    def test_scoped_selection(self):
        for selection in [('ocs', *self.selection[1:]), ('freecad', 'other', self.selection[2]),
                          ('freecad', self.selection[1], 'export')]:
            with self.assertRaises(ValueError):
                mapper.plan(self.mapping, *selection)
        self.snapshot['connection'] = 'fixture-B'
        with self.assertRaises(ValueError):
            self.observe()

    def test_missing_tools_and_version(self):
        self.assertTrue(self.observe()['session_only'])
        self.assertEqual(self.observe()['status'], 'SCHEMA_OBSERVED')
        self.snapshot['pages'][0]['tools'].pop()
        self.assertEqual(self.observe()['status'], 'DISCOVERY_REQUIRED')

    def test_stale_binding(self):
        first = self.observe()['binding_sha256']
        self.assertEqual(self.observe(previous=first)['status'], 'SCHEMA_OBSERVED')
        for key in ('privileges', 'workspace', 'settings', 'document', 'session', 'host_version'):
            with self.subTest(key=key):
                original = self.snapshot.copy()
                self.snapshot[key] = 'changed'
                self.assertEqual(self.observe(previous=first)['status'], 'STALE_BINDING')
                self.snapshot = original
        self.snapshot['pages'][0]['tools'][0]['inputSchema']['required'] = ['newField']
        self.assertEqual(self.observe(previous=first)['status'], 'STALE_BINDING')

    def test_interrupted_discovery(self):
        original = copy.deepcopy(self.snapshot)
        self.snapshot['changed'] = True
        with self.assertRaises(ValueError):
            self.observe()
        self.snapshot = original
        page = self.snapshot['pages'][0]
        page['nextCursor'] = 'page-2'
        with self.assertRaises(ValueError):
            self.observe()
        second = dict(cursor='page-2', generation='epoch-1', tools=[])
        self.snapshot['pages'].append(second)
        self.assertEqual(self.observe()['status'], 'SCHEMA_OBSERVED')
        second['nextCursor'] = 'page-2'
        with self.assertRaises(ValueError):
            self.observe()
        del second['nextCursor']
        second['generation'] = 'epoch-2'
        with self.assertRaises(ValueError):
            self.observe()

    def test_capture_cli_saves_complete_pages_and_reuses_local_snapshot(self):
        first_page = self.snapshot['pages'][0]
        first_page['nextCursor'] = 'page-2'
        self.snapshot['pages'].append(dict(cursor='page-2', generation='epoch-1',
                                           tools=[first_page['tools'].pop()]))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'inventory.json'
            command = [sys.executable, '-B', str(ROOT / 'translator/translator.py'),
                       '--application', self.selection[0], '--bridge', self.selection[1],
                       '--operation', self.selection[2], '--mapping', str(PACKAGE / 'mappings/freecad.json'),
                       '--connection', 'fixture-A', '--snapshot', str(path)]
            created = subprocess.run([*command, '--capture-snapshot'], input=json.dumps(self.snapshot),
                                     capture_output=True, text=True, check=True)
            original = path.read_bytes()
            self.assertEqual(json.loads(original), self.snapshot)
            self.assertEqual(json.loads(created.stdout)['status'], 'SCHEMA_OBSERVED')
            reused = subprocess.run([*command, '--capture-snapshot'], input='invalid JSON',
                                    capture_output=True, text=True, check=True)
            planned = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertEqual(reused.stdout, created.stdout)
            self.assertEqual(planned.stdout, created.stdout)
            self.assertEqual(path.read_bytes(), original)

    def test_capture_rejects_invalid_input_and_preserves_existing_snapshot(self):
        def make_plan(snapshot):
            return mapper.plan(self.mapping, *self.selection, snapshot=snapshot, connection='fixture-A')

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'inventory.json'
            for value in (None, dict(self.snapshot, changed=True), dict(self.snapshot, connection='other')):
                encoded = json.dumps(value)
                with self.subTest(snapshot=encoded):
                    with self.assertRaises(ValueError):
                        mapper.capture_snapshot(path, io.StringIO(encoded), make_plan)
                    self.assertFalse(path.exists())
                    path.write_text(encoded, encoding='utf-8')
                    capture = io.StringIO(json.dumps(self.snapshot))
                    with self.assertRaises(ValueError):
                        mapper.capture_snapshot(path, capture, make_plan)
                    self.assertEqual(capture.tell(), 0)
                    self.assertEqual(path.read_text(encoding='utf-8'), encoded)
                    path.unlink()

    def test_capture_does_not_replace_a_concurrently_saved_snapshot(self):
        def make_plan(snapshot):
            return mapper.plan(self.mapping, *self.selection, snapshot=snapshot, connection='fixture-A')

        other = json.dumps(dict(self.snapshot, document='other-document'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'inventory.json'

            def publish_first(staged, destination):
                destination.write_text(other, encoding='utf-8')
                raise FileExistsError(destination)

            with patch.object(mapper.os, 'link', side_effect=publish_first):
                with self.assertRaisesRegex(ValueError, 'during capture'):
                    mapper.capture_snapshot(path, io.StringIO(json.dumps(self.snapshot)), make_plan)
            self.assertEqual(path.read_text(encoding='utf-8'), other)
            self.assertEqual(list(path.parent.iterdir()), [path])


class ContributionChoices(unittest.TestCase):
    def test_opt_in_scope_change_and_partial_result(self):
        scope = dict(commit='fixture-commit', diff_sha256='fixture-digest', destination='fork',
                     source_branch='candidate', target_branch='base')
        calls = []
        for choice in (None, False):
            self.assertEqual(mapper.contribution_step(choice, None), 'KEEP_LOCAL')
        self.assertEqual(mapper.contribution_step(True, None), 'PREPARE_PREVIEW')
        self.assertEqual(mapper.contribution_step(True, scope), 'SHOW_FINAL_SCOPE')
        for field in scope:
            narrowed = dict(scope, **{field: 'changed'})
            self.assertEqual(mapper.contribution_step(True, narrowed, scope), 'SHOW_FINAL_SCOPE')
        if mapper.contribution_step(True, scope, scope.copy()) == 'SUBMIT_APPROVED_REVISION':
            calls.append(('push', 'ok'))
            calls.append(('open-pr', 'simulated failure'))
        self.assertEqual(calls, [('push', 'ok'), ('open-pr', 'simulated failure')])
