#!/usr/bin/env python3
"""Audit tracked paths, text, links, and generated packages in one Git snapshot."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import sys
import tempfile
import tomllib
from urllib.parse import unquote, urlsplit


YEAR = r'[12][0-9]{3}'
MONTH = (r'Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|'
         r'Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?')
DATE = re.compile(
    rf'(?<![0-9A-Za-z])(?:{YEAR}[-_/.]\d{{1,2}}[-_/.]\d{{1,2}}|'
    rf'\d{{1,2}}[-_/.]\d{{1,2}}[-_/.]{YEAR}|'
    rf'\d{{1,2}}[ _-]+(?:{MONTH})[ _-]+{YEAR}|'
    rf'(?:{MONTH})[ _-]+\d{{1,2}},?[ _-]+{YEAR})(?!\d)', re.IGNORECASE)
COMPACT_DATE = re.compile(r'(?<![0-9A-Za-z])([12]\d{3})(\d{2})(\d{2})(?![0-9A-Za-z])')
COPYRIGHT_YEAR = re.compile(rf'\bcopyright\s*(?:\(c\)|©)?\s*({YEAR}(?:\s*[-–,]\s*{YEAR})*)\b', re.I)
STANDARD_EDITION = re.compile(rf'\b(?:ISO(?:/IEC)?|IEC|DIN|EN|ASTM)\s+[A-Z]*\d+(?:-\d+)?:({YEAR})\b')
PROTOCOL_DATE = re.compile(
    rf'(?:"(?:protocolVersion|protocol_version)"\s*:\s*"|'
    rf'https://modelcontextprotocol\.io/specification/)({YEAR}-\d{{2}}-\d{{2}})')
PRIVATE_REFERENCE = re.compile(
    r'(?<![a-z0-9])fer' r'me(?![a-z0-9])|/(?:home|Users)/[^/\s`"\']+/(?:projects/|\.[\w.-]+/)|'
    r'\$\{[A-Z_]*RAW_ROOT\}|\b(?:private|personal)[ -]+(?:research[ -]+)?archive\b',
    re.I)
HISTORICAL_PROSE = re.compile(
    r'\bin (?:this|the previous) (?:chat|session)\b|\binitial live evidence\b|'
    r'\brepository [\w-]+ training trial\b', re.I)

ASSET_EXTENSIONS = frozenset({
    '.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.bmp', '.ico', '.tif', '.tiff',
    '.mp4', '.mov', '.webm', '.mp3', '.ogg', '.wav', '.pdf', '.zip', '.npz',
    '.step', '.stp', '.stl', '.obj', '.sat', '.sab', '.iges', '.igs', '.dxf',
    '.dwg', '.brep', '.ifc', '.blend', '.fcstd', '.f3d', '.3mf',
})
MARKDOWN_LINK = re.compile(
    r'\]\(\s*(?:<([^>\n]+)>|((?:\\[()]|[^\s()]|\([^()]*\))+))'
    r'(?:\s+(?:"[^"]*"|\'[^\']*\'))?\s*\)')
MARKDOWN_REFERENCE = re.compile(r'^\s{0,3}\[(?!\^)[^\]]+\]:\s*(?:<([^>]+)>|(\S+))')
HTML_LINK = re.compile(r'''\b(?:href|src|poster)\s*=\s*(["'])(.*?)\1''', re.I)
INLINE_CODE = re.compile(r'(`+).*?\1')
FENCE = re.compile(r'^\s*(`{3,}|~{3,})')
JEKYLL_LINK = re.compile(r"^{{\s*['\"]([^'\"]+)['\"]\s*\|\s*relative_url\s*}}$")
BUILDER = 'scripts/build_skill_packages.py'


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    match: str
    blocking: bool = True

    def __str__(self):
        level = 'ERROR' if self.blocking else 'REVIEW'
        return f'{self.path}:{self.line}: {level} {self.rule}: {self.match!r}'


def git(*args):
    return subprocess.check_output(['git', *args])


def snapshot(commit):
    """Read paths, modes, and object IDs solely from the selected Git tree or index."""
    if commit is not None:
        tree = git('rev-parse', '--verify', '--end-of-options', commit + '^{commit}').strip().decode()
        rows = git('ls-tree', '-rz', tree)
    else:
        rows = git('ls-files', '--stage', '-z')

    entries = {}
    for row in rows.split(b'\0'):
        if not row:
            continue
        metadata, raw_path = row.split(b'\t', 1)
        mode, second, third = metadata.decode().split()
        path = os.fsdecode(raw_path)
        if commit is None and third != '0':
            raise ValueError(f'Unmerged index entry: {path}')
        entries[path] = (mode, third if commit is not None else second)
    return entries


@contextmanager
def read_objects():
    with subprocess.Popen(['git', 'cat-file', '--batch'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        def read(object_id):
            proc.stdin.write(object_id.encode() + b'\n')
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[1] != b'blob':
                raise ValueError(f'Unavailable Git blob: {object_id}')
            data = proc.stdout.read(int(header[2]))
            if proc.stdout.read(1) != b'\n':
                raise ValueError(f'Incomplete Git blob: {object_id}')
            return data

        try:
            yield read
        finally:
            proc.stdin.close()


def valid_date(year, month, day):
    try:
        date(int(year), int(month), int(day))
    except ValueError:
        return False
    return True


def dates(line):
    for match in DATE.finditer(line):
        yield match.span(), match[0]
    for match in COMPACT_DATE.finditer(line):
        if valid_date(*match.groups()):
            yield match.span(), match[0]


CATALOGUES = {
    'skills/material-catalogue/references/materials-catalogue-sources.md',
    'docs/materials-catalogue.md',
}
CATALOGUE_OBSERVATION = re.compile(
    r'(?:\b(?:created|updated|published|released|retrieved|checked|observed|inspected|acquired|'
    r'hashed|available|read|accessed|modified|search-indexed|package version date|dataset update|'
    r'SHA-256 recorded on|for licensees accepting on or after|search-only discovery on|'
    r'curl` attempt on|database version) |DELPHIN [\d.]+ on |'
    r'installed EnergyPlus schema [\d.]+ on |curve entries on )$', re.I)
FIXTURE_DATE_TESTS = {
    'tests/test_ifc_architecture.py', 'tests/test_material_catalogue_adapters.py',
    'tests/test_material_catalogue_store.py', 'tests/test_material_catalogue_core.py',
    'tests/test_skill_packages.py',
}


ARTIFACT_STRING = re.compile(
    r"""(?P<quote>["'])(?:(?P<day>\d{4}-\d{2}-\d{2})(?P<time>T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)"""
    r"""|https://files\.pythonhosted\.org/packages/(?P<digest>[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60})/[^"'\s]+)(?P=quote)""")
ARTIFACT_TABLE = re.compile(r"""^\s*(?:(?:sdist|wheels|"sdist"|"wheels"|'sdist'|'wheels')\s*=\s*)?(?:\[\s*)?\{""")


def lock_artifact_spans(body):
    """Use TOML field membership to identify the exact source spans to exempt."""
    marker = 'audit_artifact_'
    while marker in body:
        marker += '_'
    candidates = {}
    marked = []
    for number, line in enumerate(body.splitlines(), 1):
        if not ARTIFACT_TABLE.match(line):
            marked.append(line)
            continue

        def mark(match):
            if match['day']:
                try:
                    datetime.fromisoformat(match['day'] + match['time'])
                except ValueError:
                    return match[0]
                field, span, rule = 'upload-time', match.span('day'), 'package-upload-date'
            else:
                field, span, rule = 'url', match.span('digest'), 'package-object-digest'
            token = marker + str(len(candidates))
            candidates[token] = (number, field, span, rule)
            return match['quote'] + token + match['quote']
        marked.append(ARTIFACT_STRING.sub(mark, line))
    try:
        lock = tomllib.loads('\n'.join(marked))
    except tomllib.TOMLDecodeError:
        return {}
    spans = {}
    packages = lock.get('package', [])
    for package in [lock, *(packages if isinstance(packages, list) else [])]:
        if not isinstance(package, dict):
            continue
        wheels = package.get('wheels', [])
        for artifact in [package.get('sdist'), *(wheels if isinstance(wheels, list) else [])]:
            if not isinstance(artifact, dict):
                continue
            for field in ('url', 'upload-time'):
                token = artifact.get(field)
                if isinstance(token, str) and token in candidates:
                    number, expected, span, rule = candidates[token]
                    if field == expected:
                        spans.setdefault(number, []).append((span, rule))
    return spans


def provenance_rule(path, line, span, catalogue_section):
    """Classify this date span only. Other text and links keep their normal checks."""
    start, end = span
    before, after = line[:start], line[end:]
    if path in CATALOGUES:
        if re.fullmatch(r'\*\*(?:Catalogue edition|Source observation date)\*\* ', before):
            return 'catalogue-provenance'
        if re.fullmatch(r'\d+\. \*\*Research basis\.\*\* The ', before) and after.startswith(' reports '):
            return 'catalogue-provenance'
        if re.match(r'^\[source-\d+-link-\d+\]: https?://\S+$', line):
            return 'publisher-url'
        if re.match(r'^\s*\d+\. ', line):
            source_section = catalogue_section in {
                'Source findings', 'Catalogue fields',
                'Primary-page retrieval and licence evidence',
            }
            if source_section and CATALOGUE_OBSERVATION.search(before):
                return 'catalogue-provenance'
            if (re.search(r'\*\*Filename\*\* [^\s]*$', before)
                    or re.search(r'as `[^\s`]+$', before) and re.match(r'[^\s`]*`', after)):
                return 'publisher-filename'
            if re.search(r'\*\*Release\*\* .*; $', before) and after.startswith(' (database)'):
                return 'publisher-release'
    fixture_date = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', line[start:end])
    if not fixture_date or not valid_date(*fixture_date.groups()) or '#' in before:
        return None
    if path in FIXTURE_DATE_TESTS:
        if re.search(r"""(?:acquired_at=|["']Measurement date["']\]?, |self\.catalogue\.observation_date, )["']$""", before):
            return 'fixture-provenance'
        # Material measurement CSV fixture rows end in the ISO measurement date.
        if (re.search(r"""(?:['"]|\\n)[\w-]+,[\w-]+,.+,$""", before)
                and re.match(r"""(?:\\{1,2}r)?\\{1,2}n["']""", after)):
            return 'fixture-measurement-date'
    if path == 'tests/test_translator_sculta_live.py':
        if re.search(r"""(?:protocolVersion=|info\[['"]protocolVersion['"]\], )['"]$""", before):
            return 'protocol-version'
    return None


def scan_line(path, number, line, *, filename=False, catalogue_section=None, artifact_spans=None):
    for pattern, rule in ((PRIVATE_REFERENCE, 'private-reference'),
                          (HISTORICAL_PROSE, 'historical-prose')):
        for match in pattern.finditer(line):
            yield Finding(path, number, rule, match[0])

    labelled = {}
    if not filename:
        for pattern, rule in ((COPYRIGHT_YEAR, 'copyright-year'),
                              (STANDARD_EDITION, 'standard-edition'),
                              (PROTOCOL_DATE, 'protocol-version')):
            for match in pattern.finditer(line):
                if rule == 'protocol-version' and not valid_date(*match[1].split('-')):
                    continue
                labelled[match.span(1)] = rule
                yield Finding(path, number, rule, match[1], blocking=False)

    # Allow the dated attribution explicitly requested for source-study comments.
    if not filename and path.endswith(".py"):
        attribution = re.fullmatch(
            r"# Read (\d{4}-\d{2}-\d{2})\. Upstream licence: [\w.() +\-]+\. https://github\.com/[\w.-]+/[\w.-]+", line)
        if attribution and valid_date(*attribution[1].split("-")):
            labelled[attribution.span(1)] = "source-attribution"
            yield Finding(path, number, "source-attribution", attribution[1], blocking=False)

    if path == 'uv.lock' and not filename and artifact_spans is None:
        artifact_spans = lock_artifact_spans(line).get(1, [])
    for span, value in dates(line):
        if span in labelled:
            continue
        rule = None if filename else provenance_rule(path, line, span, catalogue_section)
        for (start, end), artifact_rule in artifact_spans or ():
            if start <= span[0] and span[1] <= end:
                rule = artifact_rule
                break
        if rule:
            yield Finding(path, number, rule, value, blocking=False)
        else:
            yield Finding(path, number, 'dated-path' if filename else 'calendar-date', value)


def link_targets(line, markdown):
    if markdown:
        for pattern in (MARKDOWN_LINK, MARKDOWN_REFERENCE):
            for match in pattern.finditer(line):
                yield match[1] or match[2]
    for match in HTML_LINK.finditer(line):
        yield match[2]


def resolve_link(path, link):
    # Generated GitHub Pages links map back to their source documents.
    base = posixpath.dirname(path)
    relative_url = JEKYLL_LINK.fullmatch(link)
    if relative_url:
        base = 'docs'
        link = relative_url[1].lstrip('/')
        if not link:
            return base
    if link.startswith(('{{', '{%')):
        return None
    parsed = urlsplit(link)
    if (parsed.scheme and parsed.scheme != 'file') or parsed.netloc or not parsed.path:
        return None
    target = unquote(parsed.path).replace(r'\(', '(').replace(r'\)', ')')
    if target.startswith('/'):
        if not parsed.scheme and path.startswith('docs/'):
            return posixpath.normpath('docs' + target)
        return target
    return posixpath.normpath(posixpath.join(base, target))


def heading_ids(body):
    ids = set()
    fence = None
    for line in body.splitlines():
        marker = FENCE.match(line)
        if marker:
            if fence is None:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = None
            continue
        if fence:
            continue
        ids.update(re.findall(r"""(?:id|name)=["']([^"']+)["']""", line))
        heading = re.match(r'^#{1,6}\s+(.+)', line)
        if heading:
            text = re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', heading[1])
            slug = re.sub(r'[^\w -]', '', text.lower().strip()).replace(' ', '-')
            key, n = slug, 0
            while key in ids:
                n += 1
                key = f'{slug}-{n}'
            ids.add(key)
    return ids


def scan_text(path, body, tracked, directories, headings=None):
    markdown = path.endswith(('.md', '.markdown'))
    html = path.endswith(('.html', '.htm'))
    fence = None
    catalogue_section = None
    artifacts = lock_artifact_spans(body) if path == 'uv.lock' else {}
    for number, line in enumerate(body.splitlines(), 1):
        if path in CATALOGUES and line.startswith('#'):
            catalogue_section = line.lstrip('#').strip()
        yield from scan_line(path, number, line, catalogue_section=catalogue_section,
                             artifact_spans=artifacts.get(number, ()))
        if not (markdown or html):
            continue
        marker = FENCE.match(line) if markdown else None
        if marker:
            delimiter = marker[1]
            if fence is None:
                fence = delimiter
            elif delimiter.startswith(fence) and line[marker.end():].strip() == '':
                fence = None
            continue
        if fence:
            continue
        for link in link_targets(INLINE_CODE.sub('', line), markdown):
            try:
                target = resolve_link(path, link)
            except ValueError:
                yield Finding(path, number, 'invalid-link', link)
                continue
            if headings and markdown and '#' in link:
                destination = path if link.startswith('#') else target
                fragment = unquote(link.partition('#')[2])
                if destination and destination.endswith('.md') and destination in tracked and fragment:
                    if not re.fullmatch(r'L[1-9]\d*(?:-L[1-9]\d*)?', fragment) and fragment not in headings(destination):
                        yield Finding(path, number, 'unknown-heading', link)
            if target is None or target in tracked or target in directories:
                continue
            if path.startswith('docs/') and target.endswith('.html') and target[:-5] + '.md' in tracked:
                continue
            yield Finding(path, number, 'untracked-link', link)


def package_findings(root):
    """Reuse the package builder against the same bytes audited above."""
    result = subprocess.run([sys.executable, BUILDER, '--check'], cwd=root,
                            text=True, capture_output=True)
    if not result.returncode:
        return
    for message in (result.stderr or result.stdout).splitlines():
        path, separator, _ = message.partition(' ')
        if separator and path.startswith('cad-') and '/' in path:
            path = 'skills/' + path
        else:
            path = BUILDER
        yield Finding(path, 1, 'package-sync', message)


def check(commit):
    entries = snapshot(commit)
    directories = {parent.as_posix() for name in entries for parent in PurePosixPath(name).parents}
    with tempfile.TemporaryDirectory(prefix='repository-audit-') as temporary, read_objects() as read:
        root = Path(temporary)
        anchors = {}
        def headings(name):
            if name not in anchors:
                anchors[name] = heading_ids(read(entries[name][1]).decode(errors='replace'))
            return anchors[name]
        for path, (mode, object_id) in sorted(entries.items()):
            yield from scan_line(path, 1, path, filename=True)
            if mode not in ('100644', '100755'):
                yield Finding(path, 1, 'unsupported-entry', mode)
                continue

            asset = PurePosixPath(path).suffix.lower() in ASSET_EXTENSIONS
            package_input = path == BUILDER or path.startswith(
                ('scripts/', 'skills/', 'translator/', 'format_translation/')) or path in (
                    'LICENSE', 'pyproject.toml', 'uv.lock', 'docs/modeling-operation-selection.md')
            if asset and not package_input:
                continue
            data = read(object_id)
            if package_input:
                output = root / path
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(data)
            if not asset and b'\0' not in data:
                yield from scan_text(path, data.decode('utf-8', errors='replace'), entries, directories, headings)
        if BUILDER in entries and (root / BUILDER).is_file():
            yield from package_findings(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--index', action='store_true', help='Check the staged index')
    target.add_argument('--commit', metavar='REV', help='Check the tree of a local commit')
    args = parser.parse_args()
    try:
        findings = list(check(args.commit))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Repository audit failed: {error}\n')
    for finding in findings:
        print(finding)
    failures = sum(finding.blocking for finding in findings)
    print(f'Repository audit {"FAIL" if failures else "PASS"} '
          f'({failures} errors, {len(findings) - failures} labelled identifiers or notices)')
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
