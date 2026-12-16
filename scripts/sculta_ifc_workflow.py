"""Plan serial Sculta qualification and describe a verified IFC handoff."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from urllib.parse import quote

from sculta_ifc_recipe import fields, label, positive, preview_size, read_json


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def json_result(value):
    return json.dumps(value, indent=2, allow_nan=False)


def qualification_plan(manifest):
    definition = read_json(manifest)
    fields(definition, 'qualification manifest', ('schema_version', 'template', 'recipe', 'cases'))
    if type(definition['schema_version']) is not int or definition['schema_version'] != 1:
        raise ValueError('Supported qualification schema_version is 1')
    template = relative_file(manifest.parent, definition['template'])
    recipe = relative_file(manifest.parent, definition['recipe'])
    raw_template, raw_recipe = template.read_bytes(), recipe.read_bytes()
    cases = definition['cases']
    if not isinstance(cases, list) or not cases:
        raise ValueError('Specify at least one qualification case')
    resolved = []
    sizes = set()
    for case in cases:
        fields(case, 'qualification case', ('size', 'reason'), ('baseline', 'match_vertices'))
        size, reason = label(case['size']), label(case['reason'])
        if size in sizes:
            raise ValueError(f'Duplicate qualification size {size!r}')
        sizes.add(size)
        selected = preview_size(raw_recipe, raw_template, size, base=recipe.parent)
        match = case.get('match_vertices', False)
        if type(match) is not bool or (match and 'baseline' not in case):
            raise ValueError('match_vertices requires a baseline and a boolean value')
        baseline = baseline_hash = None
        if 'baseline' in case:
            fields(case['baseline'], 'regression baseline', ('ifc', 'sha256'))
            baseline = relative_file(manifest.parent, case['baseline']['ifc'])
            baseline_hash = case['baseline']['sha256']
            if digest(baseline) != baseline_hash:
                raise ValueError(f'Baseline IFC hash differs for {size}')
        resolved.append((selected, reason, baseline, baseline_hash, match))
    return template, recipe, resolved


def relative_file(base, reference):
    path = Path(label(reference))
    if path.is_absolute():
        raise ValueError('Use paths relative to the owning manifest or job')
    path = (base / path).resolve(strict=True)
    if not path.is_file():
        raise ValueError(f'Expected a file at {reference}')
    return path


def qualify(args, runner):
    manifest = args.manifest.resolve(strict=True)
    manifest_hash = digest(manifest)
    template, recipe, cases = qualification_plan(manifest)
    if digest(manifest) != manifest_hash:
        raise ValueError('Qualification manifest changed during planning')
    if args.exporter is None:
        raise ValueError('Select an existing executable for --exporter')
    exporter = args.exporter.resolve(strict=True)
    if not exporter.is_file() or not os.access(exporter, os.X_OK):
        raise ValueError('Select an existing executable for --exporter')
    for limit in (args.max_mib, args.reserve_mib, args.timeout_seconds):
        positive(limit)
    exporter_hash = digest(exporter)
    args.job.mkdir()
    prefix = [sys.executable, '-B', str(runner), '--exporter', str(exporter),
              '--max-mib', str(args.max_mib), '--reserve-mib', str(args.reserve_mib),
              '--timeout-seconds', str(args.timeout_seconds)]
    results = []
    report_path = args.job / 'qualification.json'
    staged_report = report_path.with_suffix('.tmp')

    def save_report(state):
        report = dict(result=state, manifest_sha256=manifest_hash, exporter_sha256=exporter_hash,
                      case_count=len(cases), cases=results)
        staged_report.write_text(json_result(report) + '\n', encoding='utf-8')
        staged_report.replace(report_path)
        return report

    save_report('RUNNING')
    for index, (selected, reason, baseline, baseline_hash, match) in enumerate(cases, start=1):
        variant = args.job / f'case-{index:04d}'
        row = dict(size=selected['size'], reason=reason, job=variant.name,
                   preview_sha256=selected['preview_sha256'], result='FAIL')
        command = [*prefix, 'generate', str(template), str(recipe), selected['size'],
                   str(variant), '--preview-sha256', selected['preview_sha256']]
        generated = subprocess.run(command, capture_output=True, text=True)
        if generated.returncode:
            row.update(stage='generate', error=generated.stderr.strip())
        else:
            report = json.loads(generated.stdout)
            row.update(result='PASS', output_sha256=report['output_sha256'])
            if report['exporter_sha256'] != exporter_hash:
                row.update(result='FAIL', stage='generate', error='Exporter changed after qualification started')
            elif baseline is not None:
                command = [*prefix, 'compare', str(baseline), str(variant / 'model.ifc'),
                           str(variant / 'checks.json')]
                if match:
                    command.append('--match-vertices')
                compared = subprocess.run(command, capture_output=True, text=True)
                if compared.returncode:
                    row.update(result='FAIL', stage='regression', error=compared.stderr.strip())
                else:
                    row['regression'] = json.loads(compared.stdout)
                    if row['regression']['baseline_sha256'] != baseline_hash:
                        row.update(result='FAIL', stage='regression', error='Baseline IFC changed')
        results.append(row)
        save_report('RUNNING')
    return save_report('PASS' if all(row['result'] == 'PASS' for row in results) else 'FAIL')


def markdown_text(value):
    return (' '.join(str(value).split()).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('[', r'\[').replace(']', r'\]'))


def companion(job, preview):
    """Read the receipt and verify the referenced bytes before producing Markdown."""
    receipt = read_json(job / 'receipt.json')
    if receipt['result'] != 'PASS':
        raise ValueError('The job receipt must record PASS')
    model = relative_file(job, receipt['output'])
    check_path = job / 'checks.json'
    if digest(model) != receipt['output_sha256'] or digest(check_path) != receipt['checks_sha256']:
        raise ValueError('The model or checks differ from the job receipt')
    regeneration = receipt.get('regeneration')
    if regeneration is None:
        # Older generated jobs already retain the rendered source and checks.
        if receipt['assets_sha256'] or not (job / 'model.sculta').is_file():
            raise ValueError('The receipt needs regeneration paths to describe this export')
        regeneration = dict(source='model.sculta', argv=['export', 'model.sculta', 'checks.json'])
    source = relative_file(job, regeneration['source'])
    if digest(source) != receipt['source_sha256']:
        raise ValueError('The regeneration source differs from the job receipt')
    for asset, expected in receipt['assets_sha256'].items():
        if digest(relative_file(source.parent, asset)) != expected:
            raise ValueError(f'The regeneration asset differs from the job receipt: {asset}')
    title = markdown_text(receipt.get('family') or 'Sculta IFC model')
    lines = [f'# {title}', '', f"[IFC model]({quote(receipt['output'])}) · "
             '[Checks](checks.json) · [Receipt](receipt.json)', '',
             f"IFC SHA-256 `{receipt['output_sha256']}`.", '']
    if receipt.get('size'):
        lines.extend([f"Size `{markdown_text(receipt['size'])}`.", '',
                      markdown_text(receipt['source_reference']), ''])
        for key, value in receipt['parameters'].items():
            lines.append(f'- `{markdown_text(key)}` = `{value}`')
        lines.append('')
    if 'representation' in receipt:
        lines.extend([markdown_text(receipt['representation']), ''])
    for group in receipt.get('provenance', []):
        keys = ', '.join(group['parameters'])
        lines.append(markdown_text(f"{keys} ({group['unit']}) — {group['evidence_status']}, "
                                   f"{group['source']} {group['source_location']}, SHA-256 {group['source_sha256']}"))
        lines.append('')
    for name, row in receipt['products'].items():
        lines.append(f"- {markdown_text(name)}. {row['ifc_class']}, {row['representation']}. "
                     f"World bounds in mm `{row['bounds_mm']}`.")
    lines.extend(['', '## Regenerate the IFC', '',
                  'Run from the original job directory. Set the Python, runner, exporter, and new job paths. '
                  'Use the exporter SHA-256 in the receipt to identify the original executable.', '',
                  '```sh', '"$SELECTED_PYTHON" "$SCULTA_IFC_RUNNER" --exporter "$SCULTA_IFC" '
                  + shlex.join(regeneration['argv']) + ' "$NEW_JOB_DIR"', '```', ''])
    if preview is not None:
        view = read_json(preview)
        fields(view, 'preview record', ('image', 'image_sha256', 'model_sha256', 'view', 'renderer'))
        if view['model_sha256'] != receipt['output_sha256']:
            raise ValueError('The preview record identifies a different model revision')
        image = relative_file(job, view['image'])
        if digest(image) != view['image_sha256']:
            raise ValueError('The preview image differs from its recorded hash')
        lines.extend(['## Preview', '',
                      f"[{markdown_text(label(view['view']))}]({quote(view['image'])}) "
                      f"from {markdown_text(label(view['renderer']))}. SHA-256 `{view['image_sha256']}`.", ''])
    return '\n'.join(lines)
