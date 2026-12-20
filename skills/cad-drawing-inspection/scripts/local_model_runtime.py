"""Select existing model files and user-supplied inference endpoints."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit


DISPATCH_CONTEXT = frozenset({"request_id", "stage_ref", "evidence_digest", "cad_request_id", "exception"})
STAGE_FIELDS = frozenset({
    "project", "route_id", "route_revision", "stage_id", "artifact_revision", "authorization_event_id",
})
EXCEPTION_FIELDS = frozenset({"kind", "trigger", "deterministic_failure", "scope"})
SYSTEM_POLICY = Path("/etc/engineering-skills/policy.json")


class ModelDispatchError(ValueError):
    """Keep the original attempt evidence when the launcher cannot return a result."""

    def __init__(self, message, attempt):
        super().__init__(message)
        self.attempt = attempt


def dispatch_context(record):
    context = {key: record[key] for key in DISPATCH_CONTEXT if key in record}
    return context or None


def _stage_policy(path):
    try:
        rules = json.loads(path.read_bytes())
    except FileNotFoundError as error:
        if path.is_symlink():
            raise ValueError(f"Unresolved model policy: {path}") from error
        return False
    if not isinstance(rules, dict):
        raise ValueError(f"Invalid model policy: {path}")
    if "stage_control" not in rules:
        return False
    control = rules["stage_control"]
    operations = control.get("governed_operations") if isinstance(control, dict) else None
    if (
        not isinstance(operations, dict)
        or any(not name.strip() or mode not in ("local", "cad", "model")
               for name, mode in operations.items())
        or type(control.get("operator_uid")) is not int
        or not isinstance(control.get("project"), str)
        or not isinstance(control.get("journal"), str)
        or not Path(control["journal"]).is_absolute()
    ):
        raise ValueError(f"Invalid stage model policy: {path}")
    info = path.stat()
    if path.resolve() != path or info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
        raise ValueError(f"Untrusted stage model policy: {path}")
    return True


def model_scope(*source_paths):
    """Find stage governance in the bound, working and selected source projects."""
    cwd = Path.cwd()
    binding = os.environ.get("ENGINEERING_SKILLS_BINDING")
    bound = Path(binding).resolve().parent.parent if binding else None
    origins = [cwd, *([bound] if bound else [])]
    for source in source_paths:
        if source is not None:
            path = Path(source)
            origins.extend((Path(os.path.abspath(path)).parent, path.resolve().parent))
    roots = dict.fromkeys(parent for origin in origins for parent in (origin, *origin.parents))
    governed = [root for root in roots if _stage_policy(root / ".engineering-skills/policy.json")]
    system = _stage_policy(SYSTEM_POLICY)
    if len(governed) + system > 1:
        raise ValueError("Choose one trusted model stage policy")
    if governed and bound is not None and governed[0] != bound:
        raise ValueError("Selected source stage policy differs from the launcher binding")
    project = governed[0] if governed else bound
    if project is None and not system:
        return cwd, False
    if project is None:
        project = next((root for root in roots if (root / ".engineering-skills").is_dir()), cwd)
    return project, bool(governed or system)


def require_standalone_model(*source_paths):
    if model_scope(*source_paths)[1]:
        raise ValueError("Direct inference is unavailable under a model stage policy")


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def require_image_region(context):
    if not isinstance(context, dict) or context.keys() != DISPATCH_CONTEXT:
        raise ValueError("Governed vision requires the prepared request, stage, evidence, CAD ID and exception")
    for key in ("request_id", "cad_request_id"):
        if not _text(context[key]):
            raise ValueError(f"Missing governed vision identity: {key}")
    ref = context["stage_ref"]
    if (
        not isinstance(ref, dict) or ref.keys() != STAGE_FIELDS
        or type(ref["route_revision"]) is not int or ref["route_revision"] < 1
        or not all(_text(value) for key, value in ref.items() if key != "route_revision")
    ):
        raise ValueError("Governed vision requires a complete stage_ref")
    digest = context["evidence_digest"]
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Governed vision requires the prepared evidence digest")
    exception = context["exception"]
    if (
        not isinstance(exception, dict) or exception.keys() != EXCEPTION_FIELDS
        or exception["kind"] != "image-region" or not all(map(_text, exception.values()))
    ):
        raise ValueError("Governed vision requires an image-region exception and deterministic failure evidence")


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def offline_model_libraries():
    """Set library offline modes before importing a model or processor."""
    os.environ.update(
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        TRANSFORMERS_OFFLINE="1",
        PIP_NO_INDEX="1",
        UV_OFFLINE="1",
        PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True",
    )


def inference_endpoint(endpoint):
    """Accept a user-supplied HTTP(S) destination without embedded credentials."""
    url = urlsplit(endpoint)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.fragment
    ):
        raise ValueError(
            "Specify an HTTP(S) inference endpoint without userinfo or fragment"
        )
    return url


def dispatch_model(task, deployment, endpoint, model, payload, modality, purpose, output,
                   *, context=None, source_paths=(), timeout=None):
    """Call the operator-selected launcher once. Keep its disclosure on stderr."""
    project, policy_required = model_scope(*source_paths)
    governed = policy_required or context is not None
    if governed:
        if task != "vision" or modality != "image":
            raise ValueError("Only prepared image-region inference may run through the CAD adapter under stage control")
        require_image_region(context)
    if not isinstance(deployment, str) or not deployment.strip():
        raise ValueError("Select an explicit model deployment")
    launcher = Path(os.environ.get("ENG_SK_LAUNCHER", ""))
    if not launcher.is_absolute() or not launcher.is_file():
        raise ValueError("Set ENG_SK_LAUNCHER to the installed eng_sk.py path")
    url = inference_endpoint(endpoint)
    if url.query:
        raise ValueError("Use a registered endpoint without a query")
    request = dict(task=task, deployment=deployment, expected_endpoint=endpoint,
                   expected_model=model, input=payload, data_class="project",
                   modality=modality, purpose=purpose, output=output)
    if governed:
        request.update(context)
    else:
        key = json.dumps(request, sort_keys=True, allow_nan=False).encode()
        request["request_id"] = task + "-" + hashlib.sha256(key).hexdigest()
    disclosure = dict(request_id=request["request_id"], deployment=deployment, requested_model=model,
                      task=task, status="UNKNOWN")
    if governed:
        disclosure.update(context)
        disclosure["input_digest"] = hashlib.sha256(_canonical(payload)).hexdigest()
    message = "Model request incomplete. Check the launcher journal for " + request["request_id"]
    command = [sys.executable, "-B", str(launcher)]
    if session := os.environ.get("ENG_SK_SESSION"):
        command.extend(["--session", session])
    options = dict(input=_canonical(request), stdout=subprocess.PIPE)
    if governed or project != Path.cwd():
        options["cwd"] = project
    if timeout is not None:
        options["timeout"] = timeout
    try:
        response = subprocess.run([*command, "dispatch"], **options)
    except (OSError, subprocess.SubprocessError) as error:
        raise ModelDispatchError(message, disclosure) from error
    try:
        row = json.loads(response.stdout)
    except (TypeError, ValueError) as error:
        if response.returncode == 2:
            disclosure["status"] = "BLOCKED"
        raise ModelDispatchError(message, disclosure) from error
    pins = {"request_id", "deployment", "requested_model"}
    if governed:
        pins |= DISPATCH_CONTEXT | {"input_digest", "task"}
    if (
        not isinstance(row, dict)
        or any(key not in row or _canonical(row[key]) != _canonical(disclosure[key]) for key in pins)
        or row.get("actual_model") not in (model, "UNKNOWN")
    ):
        raise ModelDispatchError("Mismatched dispatcher response. " + message, disclosure)
    if response.returncode or row.get("status") not in ("RESULT", "VERIFIED") or row.get("result") is None:
        raise ModelDispatchError(message, {key: value for key, value in row.items() if key != "result"})
    return row
