"""Shared native session, save verification and cleanup operations."""
import hashlib
import json
import re
from pathlib import Path

from job_paths import parse_roots, rooted_path, selected_roots


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False,
                                     allow_nan=False) + '\n', encoding='utf-8')


def resolve_locator(locator, roots, base_dir=None):
    return rooted_path(locator, roots, base_dir)


def runner_roots(args, job_path, job_dir):
    roots = selected_roots(
        parse_roots(args.root), job=job_path, evidence=job_dir,
        project=getattr(args, 'project_root', None), cad=getattr(args, 'cad_root', None),
        index=getattr(args, 'index', None), work_index=getattr(args, 'work_index', None),
    )
    output = resolve_locator(args.output, roots, job_path.parent)
    roots.setdefault('OUTPUT_ROOT', output.parent)
    return roots, output


def portableize(value, roots):
    if isinstance(value, dict):
        return {key: portableize(item, roots) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [portableize(item, roots) for item in value]
    if isinstance(value, str):
        for name, root in sorted(roots.items(),
                                 key=lambda item: len(str(item[1])), reverse=True):
            pattern = re.escape(str(root)) + r'''(?=/|$|[\s'"),;:\]])'''
            value = re.sub(pattern, lambda match: '${' + name + '}', value)
    return value


def source_locator(path, roots):
    resolved = Path(path).resolve()
    for name, root in roots.items():
        try:
            return '${' + name + '}/' + resolved.relative_to(root).as_posix()
        except ValueError:
            continue
    raise ValueError('Path is outside the configured origins for this job')


def check_write_targets(output, job_dir, allow_write):
    """Reject overwrite and replay conditions before any native request."""
    output = Path(output).resolve()
    job_dir = Path(job_dir).resolve()
    if output.exists():
        raise FileExistsError('Output exists; inspect the existing model instead of overwriting')
    if not output.parent.is_dir():
        raise FileNotFoundError('Output parent directory must already exist')
    if not job_dir.is_dir():
        raise FileNotFoundError('External job directory must already exist')
    if output.suffix.lower() != '.dwg':
        raise ValueError('Native envelope output must use .dwg')
    receipts = ('ocs-journal.jsonl', 'native-handles.json', 'result.json',
                'document-start.json', 'pre-save-feature-checks.json',
                'pre-save-source-metadata-check.json', 'save-reopen.json',
                'reopened-feature-checks.json', 'native-failure.json',
                'source-check-errors.json')
    present = [name for name in receipts if (job_dir / name).exists()]
    for path in job_dir.rglob('*.json'):
        name = path.name.casefold()
        if any(token in name for token in ('failure', 'error')) and path.relative_to(job_dir).as_posix() not in present:
            present.append(path.relative_to(job_dir).as_posix())
        if 'source' in name and any(token in name for token in ('check', 'feature')):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as error:
                raise ValueError('Existing source-check record is unreadable; preserve and inspect it') from error
            if _has_failed_check(record):
                present.append(path.relative_to(job_dir).as_posix() + ' with a failed source check')
    prior_preflight = job_dir / 'native-preflight.json'
    if prior_preflight.is_file():
        try:
            previous = json.loads(prior_preflight.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise ValueError('Existing native preflight record is unreadable; preserve and inspect it') from error
        if previous.get('result') != 'PASS':
            present.append('native-preflight.json with non-PASS result')
    if allow_write and present:
        raise FileExistsError('Existing write receipts prohibit replay: ' + ', '.join(present))
    return {'mode': 'WRITE_AUTHORIZED' if allow_write else 'READ_ONLY_PREFLIGHT',
            'output': str(output), 'existing_write_receipts': present}


def _has_failed_check(value):
    if isinstance(value, dict):
        for key in ('result', 'status'):
            if isinstance(value.get(key), str) and value[key].upper() in {'FAIL', 'FAILED', 'ERROR'}:
                return True
        return any(_has_failed_check(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_failed_check(item) for item in value)
    return False


def document_snapshot(state, roots):
    """Keep only identity and preservation fields from the OCS session state."""
    if not isinstance(state.get('documents'), list):
        raise ValueError('OCS state needs an explicit documents list')
    documents = []
    for row in state['documents']:
        if not isinstance(row, dict) or row.get('id') is None:
            raise ValueError('Each open document needs an identity')
        documents.append({'id': row['id'], 'path': portableize(row.get('path'), roots),
                          'dirty': row.get('dirty')})
    if len({row['id'] for row in documents}) != len(documents):
        raise ValueError('OCS document identities must be unique')
    return {
        'document_id': state.get('document_id'),
        'revision': state.get('revision'),
        'geometry_revision': state.get('geometry_revision'),
        'command': state.get('command'), 'modal': state.get('modal'),
        'documents': documents,
    }


def check_audit(audit, expected_total, expected_by_type=None):
    """Check the entity count and reject reported audit errors or unknowns."""
    if not isinstance(audit, dict) or audit.get('ok') is not True:
        raise ValueError('Native audit did not report success')
    manifest = audit.get('manifest')
    summary = audit.get('summary')
    if summary != {'errors': 0, 'warnings': 0}:
        raise ValueError('Native audit must report zero errors and warnings')
    for label, record in (('audit', audit), ('manifest', manifest)):
        if not isinstance(record, dict):
            continue
        for field in ('errors', 'unknown', 'unknown_entities', 'dropped', 'dropped_entities'):
            value = record.get(field)
            if value not in (None, False, 0, [], {}):
                raise ValueError('Native ' + label + ' reports ' + field)
    if not isinstance(manifest, dict) or manifest.get('total') != expected_total:
        raise ValueError('Native audit entity count differs from expected total')
    by_type = manifest.get('by_type')
    if expected_by_type is not None and by_type != expected_by_type:
        raise ValueError('Native audit entity types differ from expected types')
    return {'result': 'PASS', 'total': expected_total, 'by_type': by_type}


def validate_save_receipt(receipt, output, expected_by_type):
    """Validate the real save/reopen return and every reported dropped count."""
    if not isinstance(receipt, dict) or receipt.get('result') != 'PASS' \
            or receipt.get('stage') != 'reopened':
        raise ValueError('save_reopen did not return a reopened PASS receipt')
    saved = receipt.get('save')
    reopened_audit = receipt.get('reopened_audit')
    if not isinstance(saved, dict) or not isinstance(reopened_audit, dict):
        raise ValueError('save_reopen receipt needs saved result and reopened audit')
    if saved.get('verified') is not True:
        raise ValueError('Saved file is not marked verified')
    if saved.get('ok') is False or saved.get('status') in {'failed', 'rejected', 'error'}:
        raise ValueError('Saved-file result reports failure')
    if saved.get('target_format') not in (None, 'dwg'):
        raise ValueError('Saved-file target format differs from DWG')
    dropped = []

    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == 'dropped_on_save':
                    dropped.append(item)
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect({'save': saved, 'reopened_audit': reopened_audit})
    if not dropped or any(value != 0 for value in dropped):
        raise ValueError('Save result must report zero dropped entities at every location')
    file_hash = sha256(output)
    if saved.get('sha256') != file_hash or receipt.get('sha256', file_hash) != file_hash:
        raise ValueError('save_reopen file hash differs from the output file')
    if saved.get('bytes') is not None and saved['bytes'] != Path(output).stat().st_size:
        raise ValueError('save_reopen byte count differs from the output file')
    saved_manifest = saved.get('manifest')
    if not isinstance(saved_manifest, dict) or saved_manifest.get('by_type') != expected_by_type:
        raise ValueError('Saved entity manifest differs from expected type counts')
    check_audit(reopened_audit, sum(expected_by_type.values()), expected_by_type)
    if reopened_audit['manifest'] != saved_manifest:
        raise ValueError('Reopened manifest differs from saved manifest')
    if isinstance(saved.get('audit'), dict):
        check_audit(saved['audit'], sum(expected_by_type.values()), expected_by_type)
    return {'result': 'PASS', 'sha256': file_hash, 'bytes': Path(output).stat().st_size,
            'dropped_on_save_observations': dropped}


def sab_reader_preflight():
    """Import saved-body readers in this process before any OCS write."""
    try:
        import ezdxf
        from ezdxf.acis.sab import parse_sab, SabDataLoader  # noqa: F401
    except ImportError as error:
        raise RuntimeError(
            'Saved-body reader preflight failed before OCS writes: import '
            'ezdxf.acis.sab.parse_sab and SabDataLoader in this interpreter.') from error
    return {'result': 'PASS',
            'checks': ['ezdxf.acis.sab.parse_sab import',
                       'ezdxf.acis.sab.SabDataLoader import'],
            'ezdxf_version': getattr(ezdxf, '__version__', 'UNKNOWN')}


from cadtools.runtime import RecoveringClient


def cleanup_completed_envelope(*, helper, descriptor, client, namespace, output,
                               saved_sha256, pre_save_geometry,
                               reopened_geometry, construction_path=None):
    """Close this completed job's two owned tabs after retaining its checks."""
    from cadtools.runtime import Client, Uncertain
    from ocs_document_cleanup import cleanup_active_owned_document

    receipt = {'result': 'PASS', 'saved_path': str(output),
               'sha256': saved_sha256}
    owned = {}
    for record, path, construction in (
            (pre_save_geometry, construction_path, True),
            (reopened_geometry, str(output), False)):
        identity = record['document_id']
        owned[identity] = {
            'document_id': identity, 'expected_path': path,
            'expected_geometry_revision': record['geometry_revision'],
            'construction_copy': construction,
            'dirty_discard_allowed': construction,
            'saved_model_path': str(output),
            'saved_model_sha256': saved_sha256,
            'persistence_receipt': receipt,
        }

    def state_reader():
        return helper.request(descriptor, {'op': 'state'}, client.timeout)

    def client_factory(identity, request_namespace):
        return Client(helper, descriptor, identity, request_namespace,
                      client.journal, allow_write=True, timeout=client.timeout)

    events = []
    try:
        for _ in owned:
            event = cleanup_active_owned_document(
                state_reader=state_reader, client_factory=client_factory,
                owned_documents=list(owned.values()), namespace=namespace,
                uncertain_type=Uncertain)
            events.append(event)
            if event.get('result') != 'PASS':
                return {'status': 'NEEDS_FOLLOWUP', 'events': events,
                        'remaining_owned_document_ids':
                            event['remaining_owned_document_ids']}
            if not event['remaining_owned_document_ids']:
                return {'status': 'DONE', 'events': events,
                        'remaining_owned_document_ids': []}
    except Exception as error:
        return {'status': 'NEEDS_FOLLOWUP', 'events': events,
                'error': str(error), 'owned_document_ids': sorted(owned)}
    return {'status': 'NEEDS_FOLLOWUP', 'events': events,
            'owned_document_ids': sorted(owned)}
