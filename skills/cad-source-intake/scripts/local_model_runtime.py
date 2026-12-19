"""Select existing model files and user-supplied inference endpoints."""

import os
from urllib.parse import urlsplit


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


def dispatch_model(task, deployment, endpoint, model, payload, modality, purpose, output):
    """Call the operator-selected launcher once. Keep its disclosure on stderr."""
    from pathlib import Path
    import hashlib
    import json
    import subprocess
    import sys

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
    key = json.dumps(request, sort_keys=True, allow_nan=False).encode()
    request["request_id"] = task + "-" + hashlib.sha256(key).hexdigest()
    result = subprocess.run([sys.executable, "-B", str(launcher), "dispatch"],
                            input=json.dumps(request).encode(), stdout=subprocess.PIPE)
    if result.returncode:
        raise ValueError("Model request incomplete. Check the launcher journal for " + request["request_id"])
    row = json.loads(result.stdout)
    if (row["status"] not in ("RESULT", "VERIFIED")
            or row["request_id"] != request["request_id"] or row["deployment"] != deployment
            or row["requested_model"] != model or row["actual_model"] not in (model, "UNKNOWN")):
        raise ValueError("Mismatched or unavailable model response")
    return row
