#!/usr/bin/env python3
"""Existing-session OCS native control. Discovery/read default; explicit guarded writes."""
import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

READ_OPS = frozenset({
    'hello', 'state', 'capabilities', 'commands', 'entity_schema', 'record_schema',
    'records', 'entities', 'query', 'layers', 'header', 'properties', 'measure',
    'snap', 'grips', 'history', 'events', 'operation', 'batch_result', 'guide',
    'validate', 'xdata_get', 'audit', 'text_search', 'text_audit', 'get_selection',
})
MAX_RESPONSE = 16 * 1024 * 1024


class ControlError(Exception):
    pass


class WriteUncertain(ControlError):
    def __init__(self, request_id, handoff_id=None):
        self.request_id = request_id
        self.handoff_id = handoff_id
        super().__init__('Write completion unknown; inspect the existing operation before any retry')


class StageError(ControlError):
    pass


def stage_digest(value):
    """Hash the launcher's canonical JSON encoding, or exact supplied bytes."""
    data = value if isinstance(value, bytes) else json.dumps(
        value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')
    ).encode()
    return hashlib.sha256(data).hexdigest()


def stage_project():
    binding = os.environ.get('ENGINEERING_SKILLS_BINDING')
    if binding:
        return Path(binding).resolve().parent.parent
    directory = Path.cwd()
    for candidate in (directory, *directory.parents):
        if (candidate / '.engineering-skills').is_dir():
            return candidate
    return directory


def stage_required(stage):
    """Select the guarded entry point independently of request fields."""
    if stage is not None:
        return True
    required = False
    for path in (Path('/etc/engineering-skills/policy.json'),
                 stage_project() / '.engineering-skills/policy.json'):
        try:
            rules = json.loads(path.read_bytes())
        except FileNotFoundError as exc:
            if path.is_symlink():
                raise StageError('Stage policy link has no target') from exc
            continue
        if not isinstance(rules, dict):
            raise StageError('Invalid stage policy')
        if 'stage_control' not in rules:
            continue
        control = rules['stage_control']
        operations = control.get('governed_operations') if isinstance(control, dict) else None
        if not isinstance(operations, dict) or any(
            not operation or mode not in ('local', 'cad', 'model')
            for operation, mode in operations.items()
        ):
            raise StageError('Invalid stage policy')
        info = path.stat()
        if path.resolve() != path or info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
            raise StageError('Untrusted stage policy')
        required = required or 'cad' in operations.values()
    return required


def stage_command(action, payload, timeout):
    launcher = Path(os.environ.get('ENG_SK_LAUNCHER', ''))
    if not launcher.is_absolute() or not launcher.is_file():
        raise StageError('Set ENG_SK_LAUNCHER to the installed eng_sk.py path')
    args = [sys.executable, '-B', str(launcher)]
    if session := os.environ.get('ENG_SK_SESSION'):
        args += ['--session', session]
    try:
        reply = subprocess.run(
            [*args, action], cwd=stage_project(), input=json.dumps(payload, allow_nan=False),
            capture_output=True, text=True, timeout=timeout,
        )
        result = json.loads(reply.stdout or reply.stderr)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise StageError(f'Engineering Skills {action} response unavailable') from exc
    if not isinstance(result, dict):
        raise StageError(f'Invalid Engineering Skills {action} response')
    if reply.returncode != 0:
        reason = result.get('reason') or result.get('status') or 'refused'
        raise StageError(f'Engineering Skills {action}: {reason}')
    return result


def stage_handoff(stage, target, payload_digest, timeout):
    fields = {'request_id', 'operation', 'stage_ref', 'effect_id'}
    if not isinstance(stage, dict) or not fields <= stage.keys() <= fields | {'parent_handoff_id'}:
        raise StageError('A governed CAD effect requires stage_ref, request_id, operation and effect_id')
    result = stage_command(
        'stage-check', dict(stage, target=target, payload_digest=payload_digest), timeout
    )
    handoff_id = result.get('handoff_id')
    if (result.get('status') != 'AUTHORIZED' or result.get('effect_id') != stage['effect_id']
            or not isinstance(handoff_id, str) or not handoff_id):
        raise StageError('Engineering Skills did not authorize this CAD effect')
    return handoff_id


def stage_record(request_id, handoff_id, result, status, timeout, *, binding):
    receipt = stage_command(
        'stage-result',
        dict(request_id=request_id, handoff_id=handoff_id,
             result_digest=stage_digest(result), software_status=status, **binding),
        timeout,
    )
    if (receipt.get('status') != 'RECORDED' or receipt.get('handoff_id') != handoff_id
            or receipt.get('current') is not True or receipt.get('binding_verified') is not True):
        raise StageError('Engineering Skills did not record this CAD result')


def editor_binding(d, payload, effect_id):
    return dict(
        target=dict(document_id=str(payload['document_id']), revision=payload['revision']),
        payload_digest=stage_digest(dict(session_id=d['session_id'], payload=payload)),
        effect_id=effect_id,
    )


def record_editor_result(request_id, handoff_id, result, timeout, binding):
    if not isinstance(result, dict):
        raise WriteUncertain(request_id, handoff_id)
    if result.get('ok') is True and result.get('status') == 'completed':
        status = 'VERIFIED'
    elif result.get('status') in {'failed', 'rejected', 'cancelled'}:
        status = 'FAILED'
    else:
        raise WriteUncertain(request_id, handoff_id)
    try:
        stage_record(request_id, handoff_id, result, status, timeout, binding=binding)
    except StageError as exc:
        raise StageError(f'CAD result withheld for {request_id}, handoff {handoff_id}. {exc}') from exc
    return result


def reconcile_editor(d, document_id, editor_request_id, request_id, handoff_id,
                     timeout=15, transport=None, *, payload, effect_id):
    """Read the original operation and submit its terminal result without a write."""
    if (not isinstance(payload, dict) or payload.get('document_id') != document_id
            or type(payload.get('document_id')) is not int
            or type(payload.get('revision')) is not int
            or payload.get('request_id') != editor_request_id):
        raise StageError('Editor reconciliation requires the original write payload')
    binding = editor_binding(d, payload, effect_id)
    if transport is None:
        transport = request
    result = transport(
        d, dict(op='operation', document_id=document_id, request_id=editor_request_id), timeout
    )
    return record_editor_result(request_id, handoff_id, result, timeout, binding)


def redact(value):
    if isinstance(value, dict):
        return {k: '[redacted]' if k.lower() in {'token', 'authorization', 'cookie'}
                else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def load_descriptor(path):
    d = json.loads(Path(path).read_text())
    if not isinstance(d, dict) or not isinstance(d.get('session_id'), str):
        raise ControlError('Invalid OCS session descriptor identity')
    if not d['session_id'] or not isinstance(d.get('token'), str) or not d['token']:
        raise ControlError('Invalid OCS session descriptor authentication')
    if type(d.get('port')) is not int or not 1 <= d['port'] <= 65535:
        raise ControlError('Invalid OCS loopback port')
    return d


def candidate_paths(explicit=None):
    if explicit:
        return [Path(explicit)]
    home = Path.home()
    config = Path(os.environ.get('XDG_CONFIG_HOME', str(home / '.config')))
    paths = list((config / 'OpenCADStudio' / 'automation').glob('*.json'))
    paths += list((home / 'snap' / 'open-cad-studio').glob(
        '*/.config/OpenCADStudio/automation/*.json'))
    return sorted(set(p.resolve() for p in paths))


def request(d, payload, timeout=15):
    if any(k in payload for k in ('token', 'protocol', 'session_id')):
        raise ControlError('Authentication/envelope fields are supplied by the helper')
    wire = dict(payload, protocol=1, session_id=d['session_id'], token=d['token'])
    encoded = json.dumps(wire, allow_nan=False).encode() + b'\n'
    with socket.create_connection(('127.0.0.1', d['port']), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(encoded)
        result = bytearray()
        while b'\n' not in result:
            block = sock.recv(65536)
            if not block:
                break
            result.extend(block)
            if len(result) > MAX_RESPONSE:
                raise ControlError('OCS response exceeds 16 MiB; query a narrower scope')
    if not result:
        raise ControlError('OCS closed the connection without a response')
    return json.loads(bytes(result).split(b'\n', 1)[0])


def descriptors(explicit=None, session=None):
    found = {}
    for path in candidate_paths(explicit):
        try:
            d = load_descriptor(path)
        except (OSError, ValueError, ControlError):
            if explicit:
                raise
            continue
        if session is None or d['session_id'] == session:
            found[d['session_id']] = d
    return list(found.values())


def execute_checked(d, payload, allow_write=False, timeout=15, transport=request, *, stage=None):
    if not allow_write:
        raise ControlError('Write refused: --allow-write requires existing author authorization')
    if any(k in payload for k in ('token', 'protocol', 'session_id')):
        raise ControlError('Authentication/envelope fields are supplied by the helper')
    if payload.get('op') in READ_OPS:
        raise ControlError('Use read for read-only operations')
    if not isinstance(payload.get('op'), str) or not payload['op']:
        raise ControlError('Missing operation')
    if not isinstance(payload.get('request_id'), str) or not 1 <= len(payload['request_id']) <= 128:
        raise ControlError('Write requires a caller-stable request_id (1..128 characters)')
    for field in ('document_id', 'revision'):
        if type(payload.get(field)) is not int:
            raise ControlError('Write requires integer ' + field)
    # Reject non-JSON/NaN/Infinity before any preflight or mutation I/O.
    json.dumps(payload, allow_nan=False)
    state = transport(d, {'op': 'state'}, timeout)
    if not isinstance(state, dict) or state.get('ok') is not True:
        raise ControlError('Could not establish current OCS state; write not sent')
    if state.get('read_only') is True:
        raise ControlError('OCS session is read-only; write not sent')
    for field in ('document_id', 'revision'):
        if state.get(field) != payload[field]:
            raise ControlError('Current ' + field + ' differs; write not sent')
    if 'geometry_revision' in payload and payload['geometry_revision'] != state.get('geometry_revision'):
        raise ControlError('Current geometry_revision differs; write not sent')
    handoff_id = None
    if stage_required(stage):
        if not isinstance(stage, dict) or 'effect_id' not in stage:
            raise StageError('A governed CAD effect requires stage_ref, request_id, operation and effect_id')
        binding = editor_binding(d, payload, stage['effect_id'])
        handoff_id = stage_handoff(
            stage, binding['target'], binding['payload_digest'], timeout,
        )
    try:
        result = transport(d, payload, timeout)  # exactly once; never retry automatically
    except (OSError, ValueError, ControlError):
        request_id = stage['request_id'] if handoff_id else payload['request_id']
        raise WriteUncertain(request_id, handoff_id) from None
    if handoff_id:
        return record_editor_result(stage['request_id'], handoff_id, result, timeout, binding)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    for mode in ('discover', 'read', 'execute', 'reconcile'):
        p = sub.add_parser(mode)
        p.add_argument('--descriptor')
        p.add_argument('--session')
        p.add_argument('--timeout', type=float, default=15)
        if mode in {'read', 'execute'}:
            sources = p.add_mutually_exclusive_group(required=True)
            sources.add_argument('--request')
            sources.add_argument('--request-file')
        if mode == 'execute':
            p.add_argument('--allow-write', action='store_true')
            p.add_argument('--stage-file', type=Path)
        if mode == 'reconcile':
            p.add_argument('--document-id', type=int, required=True)
            p.add_argument('--editor-request-id', required=True)
            p.add_argument('--request-id', required=True)
            p.add_argument('--handoff-id', required=True)
            p.add_argument('--request-file', type=Path, required=True)
            p.add_argument('--effect-id', required=True)
    args = parser.parse_args(argv)
    payload = None
    try:
        if args.timeout <= 0 or not args.timeout < float('inf'):
            raise ControlError('Timeout must be finite and positive')
        ds = descriptors(args.descriptor, args.session)
        if args.mode == 'discover':
            sessions = []
            for d in ds:
                try:
                    r = request(d, {'op': 'hello'}, args.timeout)
                    sessions.append({k: r.get(k) for k in (
                        'ok', 'session_id', 'version', 'document_id', 'revision', 'documents')})
                except (OSError, ValueError, ControlError) as e:
                    sessions.append({'session_id': d['session_id'], 'error': str(e)})
            print(json.dumps({'sessions': redact(sessions)}, indent=2))
            return 0 if any(s.get('ok') for s in sessions) else 2
        if len(ds) != 1:
            raise ControlError('Select exactly one existing session with --session or --descriptor')
        if args.mode == 'reconcile':
            result = reconcile_editor(ds[0], args.document_id, args.editor_request_id,
                                      args.request_id, args.handoff_id, args.timeout,
                                      payload=json.loads(args.request_file.read_text()),
                                      effect_id=args.effect_id)
        else:
            text = Path(args.request_file).read_text() if args.request_file else args.request
            payload = json.loads(text)
            if not isinstance(payload, dict):
                raise ControlError('Request must be a JSON object')
            if args.mode == 'read':
                if payload.get('op') not in READ_OPS:
                    raise ControlError('Operation is not in the read-only allowlist')
                result = request(ds[0], payload, args.timeout)
            else:
                stage = json.loads(args.stage_file.read_text()) if args.stage_file else None
                if args.stage_file and not isinstance(stage, dict):
                    raise ControlError('Stage file must contain a JSON object')
                result = execute_checked(ds[0], payload, args.allow_write, args.timeout, stage=stage)
        print(json.dumps(redact(result), indent=2, allow_nan=False))
        if isinstance(result, dict) and (result.get('ok') is False or result.get('status') in {'failed', 'rejected'}):
            return 1
        return 0
    except WriteUncertain as e:
        print(json.dumps({'error': 'write_response_unavailable', 'completion': 'unknown',
                          'request_id': e.request_id,
                          **({'handoff_id': e.handoff_id,
                              'editor_request_id': args.editor_request_id
                              if args.mode == 'reconcile' else payload['request_id']}
                             if e.handoff_id else {}),
                          'next_action': 'Inspect state/operation; do not replay under a new request_id'}))
        return 3
    except (TimeoutError, socket.timeout):
        print(json.dumps({'error': 'timeout', 'write_request_sent': False,
                          'next_action': 'Read/discovery or preflight timed out; no mutation request was sent'}))
        return 3
    except (OSError, ValueError, ControlError) as e:
        print(json.dumps({'error': type(e).__name__, 'message': str(e)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())
