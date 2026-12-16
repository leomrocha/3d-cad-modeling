"""Package registration lifecycle and mandatory completion-gate regression checks."""
import importlib.util
import tomllib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import shutil
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('skill_package_builder', ROOT / 'scripts/build_skill_packages.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class CurrentPackages(unittest.TestCase):
    def test_current_distribution_is_synchronised(self):
        # Runs in ordinary final unittest discovery, without optional CLI inputs.
        self.assertEqual(builder.build(check=True)['result'], 'PASS')

    @unittest.skipUnless(shutil.which("uv"), "uv export requires the local uv executable")
    def test_native_projects_match_uv_export(self):
        exported = subprocess.check_output(
            ["uv", "export", "--offline", "--locked", "--only-group", "native",
             "--no-hashes", "--no-header", "--no-annotate"], cwd=ROOT, text=True)
        for name in ('cad-ocs-engineering', 'cad-drawing-inspection'):
            project = tomllib.loads((ROOT / 'skills' / name / 'pyproject.toml').read_text())
            self.assertEqual(sorted(project['project']['dependencies']), sorted(exported.splitlines()))

    def test_navigation_and_repair_are_independent(self):
        for name, args in (
            ('cad-model-repair', ['repair_blend.py', '--', 'assign-material', '--help']),
            ('cad-model-navigation', ['verify_navigation.py', '--help']),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                dest = Path(directory) / 'copy'
                shutil.copytree(ROOT / 'skills' / name, dest, ignore=shutil.ignore_patterns('__pycache__'))
                for command in (args, ['operation_catalogue.py', '--help']):
                    result = subprocess.run([sys.executable, '-I', '-B', '-S', str(dest / 'scripts' / command[0]),
                                             *command[1:]], cwd=directory, text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('usage:', result.stdout)

    def test_catalogues_cover_current_tools(self):
        self.assertEqual(builder.check_registrations()['result'], 'PASS')

    def test_material_catalogue_contains_only_its_own_workflow(self):
        package = ROOT / 'skills/material-catalogue'
        files = json.loads((package / 'package-manifest.json').read_text())['files']
        self.assertLessEqual({
            'scripts/material_catalogue.py',
            'scripts/material_catalogue_cli.py',
            'scripts/material_catalogue_download.py',
            'scripts/material_catalogue_store.py',
            'scripts/package_check.py',
        }, files.keys())
        for helper in ('operation_catalogue.py', 'batch_request.py', 'batch_dxf_lines.py'):
            with self.subTest(helper=helper):
                self.assertNotIn(f'scripts/{helper}', files)
                self.assertFalse((package / 'scripts' / helper).exists())


class PackageLifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='package-lifecycle-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.patch = patch.object(builder, 'ROOT', self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        for relative, content in {
            'docs/modeling-operation-selection.md': 'Fixture routing procedure\n',
            'LICENSE': 'Fixture license\n',
            'pyproject.toml': '[project]\nname = "fixture"\n[dependency-groups]\nnative = ["ezdxf==1.4.5"]\n',
            'uv.lock': """[[package]]
name = "fixture"
[package.dev-dependencies]
native = [{ name = "ezdxf" }]
[package.metadata.requires-dev]
native = [{ name = "ezdxf", specifier = "==1.4.5" }]
[[package]]
name = "ezdxf"
version = "1.4.5"
""",
            'scripts/cadtools/NOTICE.md': 'Fixture attribution\n',
            'scripts/cadtools/__init__.py': '',
            'scripts/component_records.py': 'VALUE = 1\n',
            'scripts/part_index.py': 'VALUE = 1\n',
            'scripts/package_check.py': 'VALUE = 1\n',
            'scripts/operation_catalogue.py': 'VALUE = 1\n',
            'scripts/opencv_probe.py': 'VALUE = 1\n',
            'scripts/mesh_topology.py': 'VALUE = 1\n',
            'scripts/source_intake.py': 'VALUE = 1\n',
            'scripts/dxf_inspect.py': 'VALUE = 1\n',
            'scripts/raster_text.py': 'VALUE = 1\n',
            'scripts/shape_sketch.py': 'VALUE = 1\n',
            'scripts/vision_provider.py': 'VALUE = 1\n',
            'scripts/vision_provider_sam2.py': 'VALUE = 1\n',
            'scripts/sam_mask.py': 'VALUE = 1\n',
            'scripts/raster_features.py': 'VALUE = 1\n',
            'scripts/image_observations.py': 'VALUE = 1\n',
            'skills/cad-opencv-setup/SKILL.md': 'fixture\n',
            'skills/cad-opencv-setup/scripts/opencv_env.py': 'pass\n',
        }.items():
            self.write(relative, content)
        for skill, assets in builder.EXTRA.items():
            for asset in ('SKILL.md', *assets):
                self.write('skills/' + skill + '/' + asset, 'fixture\n')
        for name in builder.TRANSLATOR_MODULES:
            self.write('translator/' + name, 'VALUE = 1\n')
        for asset in builder.CAD_EXAMPLE_ASSETS:
            self.write('skills/cad-ocs-engineering/' + asset, 'fixture\n')
        for asset in builder.TRANSLATOR_ASSETS:
            self.write('skills/' + builder.TRANSLATOR + '/' + asset, 'fixture\n')
        for name in builder.FORMAT_MODULES:
            self.write('format_translation/' + name, 'VALUE = 1\n')
        for asset in builder.FORMAT_ASSETS:
            self.write('skills/' + builder.FORMAT + '/' + asset, 'fixture\n')
        for asset in builder.MATERIAL_CATALOGUE_ASSETS:
            self.write('skills/' + builder.MATERIAL_CATALOGUE + '/' + asset, 'fixture\n')
        self.cli = self.root / 'cli'
        self.reader = self.root / 'reader'
        self.write('cli/bin/cli.mjs', '// fixture\n')
        (self.reader / 'ezdxf').mkdir(parents=True)

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def register_fixture(self):
        paths = [p for p in builder.source_paths() if Path(p).name != '__init__.py']
        paths += ['translator/' + name for name in builder.TRANSLATOR_MODULES]
        paths += ['format_translation/' + name for name in builder.FORMAT_MODULES]
        paths += ['skills/' + builder.MATERIAL_CATALOGUE + '/' + module
                  for module in builder.MATERIAL_CATALOGUE_MODULES]
        self.write('docs/tools.md', '\n'.join('[tool](../' + p + ')' for p in paths))
        refs = ['skills/' + builder.TRANSLATOR + '/' + asset for asset in builder.TRANSLATOR_ASSETS
                if asset.startswith('references/')]
        refs.append('skills/' + builder.FORMAT + '/references/conversion.md')
        refs.append('skills/' + builder.MATERIAL_CATALOGUE + '/SKILL.md')
        self.write('skills/README.md', '\n'.join('[ref](../' + p + ')' for p in refs))
        self.write('skills/cad-ocs-engineering/SKILL.md', '# Fixture skill\n')

    def test_translator_owns_new_sources_and_closed_assets(self):
        builder.build()
        original = {name: (self.root / 'skills' / name / 'package-manifest.json').read_bytes()
                    for name in builder.SKILLS if name != builder.TRANSLATOR}
        self.write('translator/state.py', 'VALUE = 2\n')
        builder.build()
        self.assertEqual(builder.build(check=True)['result'], 'PASS')
        for name, manifest in original.items():
            self.assertEqual((self.root / 'skills' / name / 'package-manifest.json').read_bytes(), manifest)
        package = self.root / 'skills' / builder.TRANSLATOR
        self.assertEqual((package / 'scripts/state.py').read_text(), 'VALUE = 2\n')
        (package / 'mappings/extra.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Unregistered asset for cad-mcp-translator'):
            builder.build(check=True)

    def test_completion_rejects_skipped_translator_suite(self):
        self.register_fixture()
        builder.build()

        def run(command, **kwargs):
            report = "Ran 1 test in 0.001s\nOK\n"
            if 'test_translator_install.py' in command:
                report = "Ran 1 test in 0.001s\nOK (skipped=1)\n"
            return subprocess.CompletedProcess(command, 0, '', report)

        with patch.object(builder.subprocess, 'run', side_effect=run):
            with self.assertRaisesRegex(ValueError, 'Mandatory translator tests missing or skipped'):
                builder.complete(cli_root=self.cli, reader_root=self.reader)

    def test_stale_native_group_fails_before_writes(self):
        project = self.root / 'pyproject.toml'
        project.write_text(project.read_text().replace('1.4.5', '2.0.0'))
        with self.assertRaisesRegex(ValueError, 'uv.lock'):
            builder.build()
        self.assertFalse((self.root / 'skills/cad-ocs-engineering/pyproject.toml').exists())

    def test_noop_preserves_file_identity_and_timestamp(self):
        builder.build()
        paths = [p for p in (self.root / 'skills').rglob('*') if p.is_file()]
        def snapshot():
            return [(p.stat().st_ino, p.stat().st_mtime_ns) for p in paths]
        first = snapshot()
        builder.build()
        self.assertEqual(snapshot(), first)

    def test_creation_modification_deletion_and_transitive_registration(self):
        builder.build()
        self.write('scripts/new_helper.py', 'from cadtools import extra\nVALUE = extra.VALUE\n')
        self.write('scripts/cadtools/extra.py', 'VALUE = 2\n')
        self.write('scripts/source_intake.py', 'import new_helper\n')
        with self.assertRaisesRegex(ValueError, 'differs from canonical'):
            builder.build(check=True)
        builder.build()
        for name in ('cad-ocs-engineering', 'cad-source-intake'):
            package = self.root / 'skills' / name
            manifest = json.loads((package / 'package-manifest.json').read_text())
            for relative in ('scripts/new_helper.py', 'scripts/cadtools/extra.py', 'scripts/cadtools/__init__.py'):
                self.assertIn(relative, manifest['files'])
                self.assertTrue((package / relative).is_file())
        self.assertFalse((self.root / 'skills/cad-drawing-inspection/scripts/new_helper.py').exists())
        self.write('scripts/cadtools/extra.py', 'VALUE = 3\n')
        with self.assertRaisesRegex(ValueError, 'differs from canonical'):
            builder.build(check=True)
        builder.build()
        self.assertEqual((self.root / 'skills/cad-source-intake/scripts/cadtools/extra.py').read_text(), 'VALUE = 3\n')
        self.write('scripts/source_intake.py', 'VALUE = 1\n')
        (self.root / 'scripts/new_helper.py').unlink()
        (self.root / 'scripts/cadtools/extra.py').unlink()
        with self.assertRaisesRegex(ValueError, 'stale'):
            builder.build(check=True)
        builder.build()
        for name in builder.SKILLS:
            self.assertFalse((self.root / 'skills' / name / 'scripts/new_helper.py').exists())
            self.assertFalse((self.root / 'skills' / name / 'scripts/cadtools/extra.py').exists())
        self.assertEqual(builder.build(check=True)['result'], 'PASS')

    def test_unassigned_build_tool_import_fails_before_generation(self):
        self.write('scripts/build_skill_packages.py', 'VALUE = 1\n')
        self.write('scripts/source_intake.py', 'import build_skill_packages\n')
        with self.assertRaisesRegex(ValueError, 'Unassigned'):
            builder.build()
        self.assertFalse((self.root / 'skills/cad-ocs-engineering/package-manifest.json').exists())

    def test_namespace_relative_imports_include_local_dependencies(self):
        self.write('scripts/source_intake.py', 'from . import local_helper\n')
        self.write('scripts/local_helper.py', 'VALUE = 1\n')
        builder.build()
        self.assertTrue((self.root / 'skills/cad-source-intake/scripts/local_helper.py').is_file())

    def test_invalid_new_helper_fails_before_generation(self):
        self.write('scripts/new_helper.py', 'def broken(\n')
        with self.assertRaisesRegex(ValueError, 'Invalid reusable script'):
            builder.build()
        self.assertFalse((self.root / 'skills/cad-ocs-engineering/package-manifest.json').exists())

    def test_unregistered_installed_script_is_preserved_and_reported(self):
        builder.build()
        orphan = self.write('skills/cad-source-intake/scripts/orphan.py', 'VALUE = 1\n')
        with self.assertRaisesRegex(ValueError, 'Unassigned packaged script'):
            builder.build()
        self.assertEqual(orphan.read_text(), 'VALUE = 1\n')

    def test_completion_requires_inputs_before_generation(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, 'Completion requires'):
                builder.complete(regenerate=True)
        self.assertFalse((self.root / 'skills/cad-ocs-engineering/package-manifest.json').exists())

    def test_verify_detects_skipped_synchronisation_before_tests(self):
        builder.build()
        self.write('scripts/new_helper.py', 'VALUE = 1\n')
        with patch.object(builder.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'differs from canonical'):
                builder.complete(cli_root=self.cli, reader_root=self.reader)
            run.assert_not_called()

    def test_finalize_propagates_installation_check_failure(self):
        self.register_fixture()
        failed = subprocess.CompletedProcess([], 1, '', 'installation fixture failed')
        with patch.object(builder.subprocess, 'run', return_value=failed):
            with self.assertRaisesRegex(ValueError, 'completion checks failed'):
                builder.complete(regenerate=True, cli_root=self.cli, reader_root=self.reader)
        self.assertEqual(builder.build(check=True)['result'], 'PASS')

    def test_source_change_during_checks_prevents_completion(self):
        self.register_fixture()
        def mutate(command, **kwargs):
            self.write('scripts/new_helper.py', 'VALUE = 1\n')
            return subprocess.CompletedProcess(command, 0, '', 'Ran 1 test in 0s\nOK\n')
        with patch.object(builder.subprocess, 'run', side_effect=mutate):
            with self.assertRaisesRegex(ValueError, 'differs from canonical'):
                builder.complete(regenerate=True, cli_root=self.cli, reader_root=self.reader)

    def test_catalogue_requires_tool_entry_without_a_historical_register(self):
        self.register_fixture()
        self.write('scripts/new_helper.py', 'VALUE = 1\n')
        with self.assertRaisesRegex(ValueError, 'Tool catalogue entry missing'):
            builder.check_registrations()
        self.write('docs/tools.md', (self.root / 'docs/tools.md').read_text() + '\n[new](../scripts/new_helper.py)\n')
        self.assertEqual(builder.check_registrations()['result'], 'PASS')
        self.assertFalse((self.root / 'research').exists())

    def test_missing_procedure_index_entry_is_reported(self):
        self.register_fixture()
        self.write('skills/cad-ocs-engineering/references/new.md', '# Fixture procedure\n')
        self.write('skills/cad-ocs-engineering/SKILL.md', '[procedure](references/new.md)\n')
        with self.assertRaisesRegex(ValueError, 'Skill procedure index entry missing'):
            builder.check_registrations()

    def test_previous_manifest_cannot_delete_outside_package(self):
        builder.build()
        manifest = self.root / 'skills/cad-ocs-engineering/package-manifest.json'
        data = json.loads(manifest.read_text())
        data['files']['../../outside.py'] = {'source': 'fixture', 'sha256': 'fixture'}
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'Manifest path outside'):
            builder.build()


if __name__ == '__main__':
    unittest.main()
