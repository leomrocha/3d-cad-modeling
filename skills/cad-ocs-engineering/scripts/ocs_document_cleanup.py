"""Safely close one active OCS document owned by a completed CAD job.

The caller supplies explicit ownership and saved-persistence evidence. This
module never selects, activates, saves, or edits a document.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re


class CleanupError(ValueError):
    """Invalid cleanup evidence or malformed OCS session state."""


def _document_id(value, field):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CleanupError(f"{field} must be a nonnegative integer")
    return value


def _revision(value, field):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CleanupError(f"{field} must be a nonnegative integer")
    return value


def _required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise CleanupError(f"{field} must be a nonempty string")
    return value


def _absolute_path(value, field):
    value = _required_text(value, field)
    if not Path(value).is_absolute():
        raise CleanupError(f"{field} must be an absolute runtime path")
    return value


def _owned_documents(rows):
    if not isinstance(rows, (list, tuple)) or not rows:
        raise CleanupError("owned_documents must be a nonempty list")
    result = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise CleanupError(f"owned_documents[{index}] must be an object")
        identity = _document_id(row.get("document_id"),
                                f"owned_documents[{index}].document_id")
        if identity in result:
            raise CleanupError(f"duplicate owned document ID {identity}")
        expected_path = row.get("expected_path")
        if expected_path is not None and (not isinstance(expected_path, str)
                                          or not expected_path.strip()
                                          or not Path(expected_path).is_absolute()):
            raise CleanupError(
                f"owned_documents[{index}].expected_path must be an absolute path or null")
        _revision(row.get("expected_geometry_revision"),
                  f"owned_documents[{index}].expected_geometry_revision")
        if type(row.get("dirty_discard_allowed")) is not bool:
            raise CleanupError(
                f"owned_documents[{index}].dirty_discard_allowed must be boolean")
        if type(row.get("construction_copy")) is not bool:
            raise CleanupError(
                f"owned_documents[{index}].construction_copy must be boolean")
        if row["dirty_discard_allowed"] and not row["construction_copy"]:
            raise CleanupError(
                "dirty discard is allowed only for an owned construction copy")
        saved_path = _absolute_path(row.get("saved_model_path"),
                                    f"owned_documents[{index}].saved_model_path")
        saved_hash = row.get("saved_model_sha256")
        if not isinstance(saved_hash, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", saved_hash):
            raise CleanupError(
                f"owned_documents[{index}].saved_model_sha256 must be a SHA-256 digest")
        receipt = row.get("persistence_receipt")
        if not isinstance(receipt, dict):
            raise CleanupError(
                f"owned_documents[{index}].persistence_receipt must be an object")
        result[identity] = {**row, "saved_model_path": saved_path,
                            "saved_model_sha256": saved_hash.lower()}
    return result


def _session_snapshot(state):
    if not isinstance(state, dict) or state.get("ok") is not True:
        raise CleanupError("OCS state read did not return ok=true")
    if state.get("command") not in (None, "") or state.get("modal") not in (None, ""):
        raise CleanupError("OCS command or modal state is active")
    active = _document_id(state.get("document_id"), "active document_id")
    rows = state.get("documents")
    if not isinstance(rows, list):
        raise CleanupError("OCS state documents must be a list")
    docs = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise CleanupError(f"documents[{index}] must be an object")
        identity = _document_id(row.get("id"), f"documents[{index}].id")
        if identity in docs:
            raise CleanupError(f"duplicate OCS document ID {identity}")
        if type(row.get("dirty")) is not bool:
            raise CleanupError(f"documents[{index}].dirty must be boolean")
        path = row.get("path")
        if path is not None and not isinstance(path, str):
            raise CleanupError(f"documents[{index}].path must be a string or null")
        title = row.get("title")
        if title is not None and not isinstance(title, str):
            raise CleanupError(f"documents[{index}].title must be a string or null")
        docs[identity] = {"path": path, "dirty": row["dirty"], "title": title}
    if active not in docs:
        raise CleanupError("active document_id is absent from OCS document list")
    geometry_revision = _revision(state.get("geometry_revision"),
                                  "active geometry_revision")
    return active, geometry_revision, docs


def _persistence_binding(receipt):
    """Read the caller-normalized passing receipt required by this helper."""
    if receipt.get("result") != "PASS":
        return None
    path = receipt.get("saved_path")
    digest = receipt.get("sha256")
    if not isinstance(path, str) or not path.strip() or not Path(path).is_absolute():
        return None
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        return None
    return path, digest.lower()


def _file_sha256_once(path):
    """Hash a saved model once and reject a file changed during the read."""
    path = Path(path)
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    after = path.stat()
    stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if any(getattr(before, field) != getattr(after, field) for field in stable_fields):
        raise OSError("saved model changed while its hash was being checked")
    return digest.hexdigest()


def _blocked(status, reason, active, docs, owned, *, closed_document_id=None,
             request_id=None, close_acknowledged=False):
    return {
        "cleanup_status": status,
        "result": status,
        "reason": reason,
        "active_document_id": active,
        "remaining_owned_document_ids": sorted(set(docs) & set(owned)),
        "closed_document_id": closed_document_id,
        "close_confirmed": close_acknowledged and closed_document_id is not None and closed_document_id not in docs,
        "close_acknowledged": close_acknowledged,
        "request_id": request_id,
    }


def _active_close_baseline(client, request_id, target_id, evidence):
    """Bind the saved pre-close state to this session, intent and owned target."""
    intent = client.journal.requests[request_id]
    request = intent.get("request", {})
    if (request.get("request_id") != request_id or request.get("op") != "close"
            or _document_id(request.get("document_id"), "journal document_id") != target_id):
        raise CleanupError("Journal intent does not identify this document close")
    session_id = getattr(client, "descriptor", {}).get("session_id")
    if not session_id or intent.get("context") != {"document_id": target_id, "session_id": session_id}:
        raise CleanupError("Journal close session or document differs")
    revision = _revision(request.get("revision"), "journal revision")
    epoch = _revision(request.get("geometry_revision"), "journal geometry_revision")
    snapshot = None
    with client.journal.path.open(encoding="utf-8") as stream:
        for line in stream:
            event = json.loads(line)
            if event.get("event") == "intent" and event["request"].get("request_id") == request_id:
                break
            if event.get("event") == "cleanup_snapshot" and event.get("request_id") == request_id:
                snapshot = event
    if (not snapshot or snapshot.get("active_document_id") != target_id
            or snapshot.get("revision", revision) != revision
            or snapshot.get("geometry_revision", epoch) != epoch):
        raise CleanupError("Original pre-close snapshot is missing or differs from the intent")
    _, _, docs = _session_snapshot(dict(
        ok=True, document_id=target_id, geometry_revision=epoch,
        documents=[dict(row, id=int(key)) for key, row in snapshot["documents"].items()]))
    target = docs[target_id]
    if (epoch != evidence["expected_geometry_revision"] or target["path"] != evidence["expected_path"]
            or request.get("discard") is not target["dirty"]
            or target["dirty"] and not evidence["dirty_discard_allowed"]):
        raise CleanupError("Journal close target differs from the ownership evidence")
    return revision, epoch, docs


def _close_acknowledged(response, target_id, *, allow_implicit_id=False):
    result = response.get("result") if isinstance(response, dict) else None
    if not isinstance(result, dict) or result.get("closed") is not True:
        return False
    if "closed_document_id" not in result:
        return allow_implicit_id
    identity = result["closed_document_id"]
    return type(identity) is int and identity == target_id


def cleanup_active_owned_document(*, state_reader, client_factory,
                                  owned_documents, namespace,
                                  uncertain_type=None):
    """Close the active document only when its complete ownership proof passes.

    Args:
        state_reader: Callable returning the native OCS ``state`` response.
        client_factory: Callable ``(document_id, namespace) -> Client`` bound to
            that exact active document. The returned client must expose
            ``mutate(label, 'close', discard=...)`` and ``recover(request_id)``.
        owned_documents: Explicit evidence rows. Each row has ``document_id``,
            ``expected_path``, ``expected_geometry_revision``,
            ``construction_copy``, ``dirty_discard_allowed``,
            ``saved_model_path``, ``saved_model_sha256`` and a normalized
            ``persistence_receipt`` with ``result='PASS'``, ``saved_path`` and
            ``sha256``.
        namespace: Nonempty caller-owned stable request namespace.
        uncertain_type: Runtime ``Uncertain`` exception type. When omitted, it
            is imported lazily from ``cadtools.runtime``.

    Returns a cleanup-only status. It never changes a component's saved-model
    completion state and never activates another document.
    """
    if not callable(state_reader) or not callable(client_factory):
        raise CleanupError("state_reader and client_factory must be callable")
    _required_text(namespace, "namespace")
    owned = _owned_documents(owned_documents)
    state = state_reader()
    active, geometry_revision, docs = _session_snapshot(state)
    if active not in owned:
        return _blocked("ACTIVE_DOCUMENT_OUTSIDE_OWNED_SET",
                        "Active document is not in the caller's owned-document evidence.",
                        active, docs, owned)

    revision = _revision(state.get("revision"), "revision")
    evidence = owned[active]
    observed = docs[active]
    if observed["path"] != evidence["expected_path"]:
        return _blocked("OWNERSHIP_PATH_MISMATCH",
                        "Active document path differs from the recorded owned path.",
                        active, docs, owned)
    if geometry_revision != evidence["expected_geometry_revision"]:
        return _blocked("GEOMETRY_REVISION_MISMATCH",
                        "Active geometry revision differs from the recorded owned epoch.",
                        active, docs, owned)
    if observed["dirty"] and not evidence["dirty_discard_allowed"]:
        return _blocked("DIRTY_DISCARD_NOT_AUTHORIZED",
                        "Dirty document is not an authorized construction copy.",
                        active, docs, owned)

    receipt = _persistence_binding(evidence["persistence_receipt"])
    if receipt is None:
        return _blocked("PERSISTENCE_RECEIPT_FAILED",
                        "Persistence receipt must pass and bind a saved path and SHA-256.",
                        active, docs, owned)
    receipt_path, receipt_hash = receipt
    allowed_receipt_paths = {evidence["saved_model_path"]}
    if evidence["expected_path"] is not None:
        allowed_receipt_paths.add(evidence["expected_path"])
    if receipt_path not in allowed_receipt_paths \
            or receipt_hash != evidence["saved_model_sha256"]:
        return _blocked("PERSISTENCE_RECEIPT_MISMATCH",
                        "Persistence receipt path or hash differs from saved-model evidence.",
                        active, docs, owned)
    try:
        actual_hash = _file_sha256_once(evidence["saved_model_path"])
    except OSError as error:
        return _blocked("SAVED_MODEL_UNAVAILABLE",
                        "Saved-model hash check failed: " + str(error),
                        active, docs, owned)
    if actual_hash != evidence["saved_model_sha256"]:
        return _blocked("SAVED_MODEL_HASH_MISMATCH",
                        "Saved model SHA-256 differs from caller evidence.",
                        active, docs, owned)

    if uncertain_type is None:
        try:
            from cadtools.runtime import Uncertain
        except ImportError as error:
            raise CleanupError("uncertain_type is required when cadtools.runtime is unavailable") from error
        uncertain_type = Uncertain
    if not isinstance(uncertain_type, type) or not issubclass(uncertain_type, BaseException):
        raise CleanupError("uncertain_type must be an exception class")

    client = client_factory(active, namespace)
    label = f"close-owned-document-{active}"
    request_id = namespace + ":" + label
    journal = getattr(client, "journal", None)
    recovering = journal is not None and request_id in journal.requests
    if recovering:
        try:
            revision, geometry_revision, docs = _active_close_baseline(client, request_id, active, evidence)
        except (ValueError, KeyError, TypeError, OSError) as error:
            return _blocked("CLOSE_INTENT_MISMATCH", str(error), active, docs, owned,
                            request_id=request_id)
        observed = docs[active]
    elif journal is not None:
        journal.append(dict(event="cleanup_snapshot", request_id=request_id, active_document_id=active,
                            revision=revision, geometry_revision=geometry_revision,
                            documents={str(k): dict(path=v["path"], dirty=v["dirty"]) for k, v in docs.items()}))

    def close_status(status, reason, current_active, current_docs, *, target_absent=None, acknowledged=False):
        result = _blocked(status, reason, current_active, current_docs, owned, request_id=request_id,
                          close_acknowledged=acknowledged,
                          closed_document_id=active if acknowledged and target_absent else None)
        if status in {"POSTCHECK_DOCUMENT_SET_CHANGED", "POSTCHECK_OTHER_DOCUMENT_CHANGED"}:
            result["other_documents_unchanged"] = False
        return dict(result, revision=revision, geometry_revision=geometry_revision, target_absent=target_absent)

    try:
        if recovering:
            response = client.recover(request_id)
        else:
            try:
                response = client.mutate(label, "close", discard=observed["dirty"],
                                         expected_revision=revision, geometry_revision=geometry_revision)
            except uncertain_type:
                response = client.recover(request_id)
    except uncertain_type:
        raise
    except Exception as error:
        # The close request may be rejected by the runtime's fresh-state CAS.
        # Read state once to report the guard outcome; never retry the mutation.
        try:
            rejected_state = state_reader()
            rejected_active, rejected_revision, rejected_docs = _session_snapshot(rejected_state)
        except Exception:
            return close_status("CLOSE_REJECTED_STATE_UNKNOWN",
                                "Close failed and its post-failure state could not be read.", active, docs)
        if rejected_active == active and rejected_revision != geometry_revision:
            return close_status("GEOMETRY_REVISION_CHANGED_BEFORE_CLOSE",
                                "The runtime rejected close after the geometry epoch changed.",
                                rejected_active, rejected_docs, target_absent=False)
        if active in rejected_docs:
            return close_status("CLOSE_REJECTED", str(error), rejected_active, rejected_docs, target_absent=False)
        return close_status("CLOSE_OUTCOME_UNCERTAIN",
                            "The target is absent after a close error. The original request outcome is unknown.",
                            rejected_active, rejected_docs, target_absent=True)

    acknowledged = _close_acknowledged(response, active, allow_implicit_id=True)
    try:
        active_after, _, after_docs = _session_snapshot(state_reader())
    except (CleanupError, OSError, RuntimeError) as error:
        return close_status("POSTCHECK_STATE_INVALID", str(error), active, docs, acknowledged=acknowledged)
    if not acknowledged:
        return close_status("CLOSE_NOT_CONFIRMED", "OCS did not acknowledge a close for this document.",
                            active_after, after_docs, target_absent=active not in after_docs)
    if active in after_docs:
        return close_status("POSTCHECK_DOCUMENT_REMAINS", "Closed document ID remains in OCS state.",
                            active_after, after_docs, target_absent=False, acknowledged=True)
    expected_ids = set(docs) - {active}
    replacement_id = None
    if not expected_ids and len(after_docs) == 1:
        candidate_id, candidate = next(iter(after_docs.items()))
        if (candidate_id not in docs and candidate["path"] is None
                and candidate["dirty"] is False):
            replacement_id = candidate_id
    if set(after_docs) != expected_ids and replacement_id is None:
        return close_status("POSTCHECK_DOCUMENT_SET_CHANGED",
                            "OCS document set changed beyond removal of the owned active document.",
                            active_after, after_docs, target_absent=True, acknowledged=True)
    changed = [identity for identity in expected_ids
               if any(after_docs[identity][key] != docs[identity][key]
                      for key in ("path", "dirty"))]
    if changed:
        return close_status("POSTCHECK_OTHER_DOCUMENT_CHANGED",
                            "Other document path or dirty state changed: " + ", ".join(map(str, sorted(changed))),
                            active_after, after_docs, target_absent=True, acknowledged=True)

    return {
        "cleanup_status": "CLOSED",
        "result": "PASS",
        "document_id": active,
        "document_path": observed["path"],
        "geometry_revision": geometry_revision,
        "revision": revision,
        "closed_document_id": active,
        "close_acknowledged": True,
        "close_confirmed": True,
        "target_absent": True,
        "dirty_construction_copy_discarded": observed["dirty"],
        "saved_model_sha256": actual_hash,
        "persistence_receipt": {"result": "PASS", "saved_path": receipt_path,
                                "sha256": receipt_hash},
        "request_id": request_id,
        "replacement_document_id": replacement_id,
        "replacement_document_status": (
            "NEW_CLEAN_UNTITLED_REPLACEMENT" if replacement_id is not None else None),
        "remaining_owned_document_ids": sorted(set(after_docs) & set(owned)),
        "active_document_after": active_after,
        "other_documents_unchanged": True,
    }


def _journalled_control(client,payload,context):
    """Send once or poll an existing original intent, including inactive closes."""
    import time
    from cadtools.runtime import CadError,Uncertain
    key=payload['request_id'];journal=client.journal
    intent=journal.requests.get(key)
    if intent:
        original=intent['request']
        if any(original.get(k)!=payload.get(k) for k in ('op','document_id','discard')):
            raise CleanupError('Cleanup recovery target differs')
        if intent['context'].get('session_id')!=client.descriptor['session_id']:raise CleanupError('Cleanup session differs')
        response=None
    else:
        journal.intent(payload,dict(context,session_id=client.descriptor['session_id']))
        try:response=client.helper.request(client.descriptor,payload,client.timeout)
        except Exception:response=None
    deadline=time.monotonic()+client.recovery_deadline
    for query in range(client.max_queries+1):
        if response is not None:
            journal.append(dict(event='response',request_id=key,response=response))
            if response.get('status')=='completed' and response.get('ok'):return response
            if response.get('status') not in ('accepted','running') and response.get('code')!='response_timeout':
                raise CadError('Cleanup operation failed or requires input')
        if query==client.max_queries or time.monotonic()>=deadline:raise Uncertain('Cleanup original operation pending: '+key)
        try:response=client.helper.request(client.descriptor,dict(op='operation',request_id=key),min(client.timeout,deadline-time.monotonic()))
        except Exception:response=None
    raise Uncertain(key)


def cleanup_owned_documents(*,state_reader,client,owned_documents,namespace,
                            exclusive_interval=False,allow_inactive_clean=False,allow_activate=False):
    """Close explicit owned IDs, preserving recorded epochs and real persistence receipts.

    Inactive close uses active-tab CAS fields; the caller must serialize the whole
    interval and explicitly enable that installed protocol route. Activation is
    separately opt-in and rechecks the recorded construction epoch before discard.
    """
    from cadtools.runtime import Client,CadError,Uncertain
    owned=_owned_documents(owned_documents);results=[]
    for target_id,evidence in owned.items():
        before=state_reader();active,epoch,docs=_session_snapshot(before)
        close_id=namespace+':close-inactive-'+str(target_id)
        active_key = namespace + ':close-owned-document-' + str(target_id)
        inactive_intent = close_id in client.journal.requests
        active_intent = active_key in client.journal.requests
        if inactive_intent or (active_intent and active != target_id):
            if inactive_intent and active_intent:
                raise CleanupError("Two close intents exist for the same owned document")
            if active_intent:
                close_id = active_key
                revision, original_epoch, original_docs = _active_close_baseline(client, close_id, target_id, evidence)
                others = {str(k): dict(path=v["path"], dirty=v["dirty"])
                          for k, v in original_docs.items() if k != target_id}
            intent = client.journal.requests[close_id]
            original = intent["request"]
            if (original.get("request_id") != close_id or original.get("op") != "close"
                    or _document_id(original.get("document_id"), "journal document_id") != target_id):
                raise CleanupError("Journal intent does not identify this document close")
            if inactive_intent:
                context = intent["context"]
                target = context.get("target", {})
                if (original.get("discard") is not False or target.get("dirty") is not False
                        or target.get("path") != evidence["expected_path"]):
                    raise CleanupError("Inactive close intent differs from the owned target")
                others = context["other_documents"]
                revision = _revision(original.get("revision"), "journal revision")
                original_epoch = _revision(original.get("geometry_revision"), "journal geometry_revision")
            try:
                response = _journalled_control(client, original, {})
            except Uncertain:
                results.append(dict(cleanup_status='UNKNOWN', document_id=target_id, request_id=close_id))
                break
            active_after, _, after_docs = _session_snapshot(state_reader())
            current = {str(k): dict(path=v["path"], dirty=v["dirty"]) for k, v in after_docs.items()}
            matching = current == others
            if active_intent and not others and len(current) == 1:
                replacement, = current.values()
                matching = replacement == {"path": None, "dirty": False}
            if inactive_intent:
                matching = matching and active_after == context["active_document_id"]
            absent = target_id not in after_docs
            acknowledged = _close_acknowledged(response, target_id)
            passed = absent and acknowledged and matching
            results.append(dict(cleanup_status='CLOSED' if passed else 'POSTCHECK_FAILED', document_id=target_id,
                                response=response, request_id=close_id, revision=revision, geometry_revision=original_epoch,
                                target_absent=absent, close_acknowledged=acknowledged, close_confirmed=absent and acknowledged,
                                other_documents_unchanged=matching))
            if not passed:
                break
            continue
        if target_id not in docs:
            results.append(dict(cleanup_status='ABSENT_WITHOUT_CLOSE_RECEIPT', document_id=target_id))
            continue
        target=docs[target_id]
        if target['path']!=evidence['expected_path']:
            results.append(dict(cleanup_status='OWNERSHIP_PATH_MISMATCH',document_id=target_id));break
        if active!=target_id and target['dirty']:
            if not client.allow_write:raise CadError('Cleanup requires write authorization')
            if not (exclusive_interval and allow_activate and evidence['construction_copy'] and evidence['dirty_discard_allowed']):
                results.append(dict(cleanup_status='INACTIVE_OWNED_DIRTY_DOCUMENT',document_id=target_id));break
            if _persistence_binding(evidence['persistence_receipt'])!=(evidence['saved_model_path'],evidence['saved_model_sha256']) or _file_sha256_once(evidence['saved_model_path'])!=evidence['saved_model_sha256']:
                raise CleanupError('Activation persistence binding differs')
            payload=dict(op='activate',document_id=target_id,revision=before['revision'],geometry_revision=epoch,request_id=namespace+':activate-owned-'+str(target_id))
            try:_journalled_control(client,payload,dict(owned_document_id=target_id))
            except Uncertain:
                results.append(dict(cleanup_status='UNKNOWN',document_id=target_id,request_id=payload['request_id']));break
            now=state_reader();active,epoch,activated=_session_snapshot(now)
            if active!=target_id or epoch!=evidence['expected_geometry_revision'] or set(activated)!=set(docs) or any(activated[k]!=docs[k] for k in docs):
                raise CleanupError('Owned activation state differs; document retained')
        if active==target_id:
            def factory(identity,ns):
                return Client(client.helper,client.descriptor,identity,ns,client.journal,allow_write=client.allow_write,timeout=client.timeout,max_queries=client.max_queries)
            try:result=cleanup_active_owned_document(state_reader=state_reader,client_factory=factory,owned_documents=[evidence],namespace=namespace)
            except Uncertain:
                results.append(dict(cleanup_status='UNKNOWN',document_id=target_id,request_id=namespace+':close-owned-document-'+str(target_id)));break
            results.append(result)
            if result['cleanup_status']!='CLOSED':break
            continue
        if not exclusive_interval or not allow_inactive_clean:
            results.append(dict(cleanup_status='ACTIVE_DOCUMENT_OUTSIDE_OWNED_SET',document_id=target_id));break
        if not client.allow_write:raise CadError('Cleanup requires write authorization')
        if _persistence_binding(evidence['persistence_receipt'])!=(evidence['saved_model_path'],evidence['saved_model_sha256']) or _file_sha256_once(evidence['saved_model_path'])!=evidence['saved_model_sha256']:
            raise CleanupError('Inactive persistence binding differs')
        payload=dict(op='close',document_id=target_id,revision=before['revision'],geometry_revision=epoch,discard=False,request_id=close_id)
        try:response=_journalled_control(client,payload,dict(active_document_id=active,target=target,other_documents={str(k):dict(path=v['path'],dirty=v['dirty']) for k,v in docs.items() if k!=target_id}))
        except Uncertain:
            results.append(dict(cleanup_status='UNKNOWN',document_id=target_id,request_id=close_id));break
        after=state_reader();after_active,_,after_docs=_session_snapshot(after)
        acknowledged = _close_acknowledged(response, target_id)
        absent = target_id not in after_docs
        matching = (after_active == active and set(after_docs) - {target_id} == set(docs) - {target_id}
                    and all(after_docs[k]['path'] == docs[k]['path'] and after_docs[k]['dirty'] == docs[k]['dirty']
                            for k in docs if k != target_id))
        passed = acknowledged and absent and matching
        results.append(dict(cleanup_status='CLOSED' if passed else 'POSTCHECK_FAILED', document_id=target_id,
                            request_id=close_id, target_absent=absent, close_acknowledged=acknowledged,
                            close_confirmed=acknowledged and absent, other_documents_unchanged=matching))
        if not passed:break
    return dict(results=results,result='PASS' if all(r['cleanup_status']=='CLOSED' for r in results) else 'INCOMPLETE')
