"""Check approved modeling methods by their dependencies and save their local availability."""

import argparse
import hashlib
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import subprocess
import sys
import tempfile

ACTIONS = {'create', 'modify', 'replace', 'place'}
VERSION = 2
CAD_REVIEWS = {
    'projection': ('registered view', 'feature pixel residuals', ['numpy']),
    'dimensions': ('drawing spans', 'dependent dimension changes', []),
    'section': ('occurrence meshes', 'inclined section loops', ['numpy']),
    'ifc-section': ('IFC occurrence IDs', 'inclined section loops', ['numpy', 'ifcopenshell.geom']),
    'pairs': ('static IFC reports', 'pair changes', []),
    'sequence': ('task graph and envelopes', 'assembly access evidence', []),
    'purpose': ('feature inventory', 'model purpose coverage', []),
    'cuts': ('prismatic cutters', 'residual sections', ['cadquery']),
    'fit': ('prismatic members', 'fitted end measurements', ['cadquery']),
    'step-comparison': ('two STEP revisions', 'reopened feature measurements',
                        ['cadquery', 'batch_creation', 'batch_modification']),
}
HERE = Path(__file__).resolve().parent
OPENCV = {
    "contours": ("binary image", "contours"),
    "plane": ("four point correspondences", "homography"),
    "thinning": ("binary image", "skeleton"),
}


def location():
    base = os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "cad-modeling" / "operations.json"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load(path):
    if not path.exists():
        return {"version": VERSION, "resources": [], "operations": []}
    catalogue = read(path)
    if catalogue.get("version") not in (1, VERSION):
        raise ValueError("Unsupported operation catalogue version")
    return catalogue


@contextmanager
def update_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as tmp:
        name = Path(tmp.name)
        try:
            json.dump(data, tmp, indent=2, allow_nan=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            name.unlink(missing_ok=True)
            raise
    try:
        name.replace(path)
    finally:
        name.unlink(missing_ok=True)


def selected_script(resource, name):
    # Other installed skills may own the selected helper.
    path = Path(resource.get("scripts", HERE)) / name
    if not path.is_absolute() or not path.is_file():
        raise ValueError(f"Missing operation helper: {path}")
    return path


def require_path(value, *, file=False):
    path = Path(value)
    if not value or not (path.is_file() if file else path.exists()):
        raise ValueError(f"Missing dependency: {value}")
    return path


class CADReaderUnavailable(ValueError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def cad_reader_descriptor(resource, operation):
    if operation not in CAD_REVIEWS:
        raise CADReaderUnavailable("MISSING_ALGORITHM", f"Unknown CAD review method: {operation}")
    directory = Path(resource.get("scripts", HERE))
    if not directory.is_absolute():
        raise ValueError("Specify the absolute CAD reader scripts directory")
    path = directory.resolve() / "cad_review_contracts.json"
    if not path.is_file():
        raise CADReaderUnavailable("MISSING_DEPENDENCY", f"Missing CAD reader descriptor file: {path}")
    if path.resolve() != path:
        raise ValueError("Redirected CAD reader descriptor file")
    data = read(path)
    if data["schema_version"] != 1:
        raise ValueError("Unsupported CAD reader descriptor version")
    try:
        descriptor = data["readers"][operation]
    except KeyError as error:
        raise CADReaderUnavailable("MISSING_ALGORITHM", f"No descriptor for CAD reader {operation}") from error
    if (descriptor["operation"] != operation or descriptor["entry"] != "scripts/cad_review.py"
            or descriptor["runner"] not in ("isolated", "project")):
        raise ValueError(f"Incorrect CAD reader descriptor for {operation}")
    if descriptor["runner"] == "isolated" and descriptor.get("callable") != "run_isolated":
        raise CADReaderUnavailable("MISSING_ALGORITHM", f"No permitted isolated entry for CAD reader {operation}")
    return descriptor


def cad_reader_paths(resource, descriptor):
    directory = Path(resource.get("scripts", HERE)).resolve()
    for locator in [descriptor["entry"], *descriptor["dependencies"]]:
        path = Path(locator)
        if (len(path.parts) < 2 or path.parts[0] != "scripts" or ".." in path.parts
                or path.suffix != ".py" or path.as_posix() != locator):
            raise ValueError("Invalid CAD reader dependency path")
        artifact = directory.joinpath(*path.parts[1:])
        if artifact.resolve() != artifact:
            raise ValueError(f"Redirected CAD reader dependency: {locator}")
        yield locator, artifact


def qualify(resource, method):
    kind = method["probe"]
    helpers = {
        "cad-review": "cad_review.py",
        "vision": "vision_provider.py",
        "sam": "sam_mask.py",
        "sam2": "vision_provider_sam2.py",
        "parts": "catalogue_candidates.py",
        "dxf": "dxf_inspect.py",
        "intake": "source_intake.py",
        "cad-sequence": "learned_cad_provider.py",
    }
    outputs = {
        "sam": "mask",
        "sam2": "mask",
        "cad-sequence": "editable sequence",
        "dxf": "entity inventory",
        "parts": "part candidates",
        "intake": "source revision",
        **{name: pair[1] for name, pair in OPENCV.items()},
    }
    if kind in outputs and method["output"] != outputs[kind]:
        raise ValueError(f"{kind} produces {outputs[kind]}")
    modules = list(method.get("modules", []))
    if kind == 'cad-review':
        descriptor = cad_reader_descriptor(resource, method["name"])
        source, target = descriptor["input"]["label"], descriptor["output"]["label"]
        if (method['input'], method['output']) != (source, target):
            raise ValueError('Incorrect CAD review input or output')
        for locator, path in cad_reader_paths(resource, descriptor):
            if not path.is_file():
                raise CADReaderUnavailable("MISSING_DEPENDENCY", f"Missing CAD reader dependency: {locator}")
        modules.extend(descriptor["python_modules"])
    for dependency in method.get("paths", []):
        require_path(dependency)
    if kind == "guided":
        require_path(resource["location"])
        if not modules and "python" not in resource:
            return
    elif kind in helpers:
        helper = selected_script(resource, helpers[kind])
    elif kind not in OPENCV:
        raise ValueError(f"Unknown operation: {kind}")
    if kind == "cad-review":
        try:
            python = require_path(resource["python"], file=True)
        except (KeyError, ValueError) as error:
            raise CADReaderUnavailable("MISSING_DEPENDENCY", f"CAD reader interpreter unavailable: {error}") from error
    else:
        python = require_path(resource["python"], file=True)
    if not python.is_absolute():
        raise ValueError("Specify the absolute path of the selected interpreter")
    if kind in OPENCV:
        command = [python, "-I", str(HERE / "opencv_probe.py"), kind]
    else:
        if kind in ("vision", "cad-sequence"):
            location = resource["location"]
            if kind == "vision":
                modules.extend(["numpy", "PIL.Image", "image_observations"])
                config = read(method["config"])
                if (config.get("url") or config.get("local_checkpoint")) != location:
                    raise ValueError(
                        "Vision configuration selects a different resource"
                    )
                if config.get("format") == "moondream":
                    modules.append("cairosvg")
                if "local_checkpoint" in config:
                    require_path(location)
                    modules.extend(["torch", "ultralytics"])
            if kind == "cad-sequence" or "url" in config:
                endpoint = urlsplit(location)
                if (
                    endpoint.scheme not in ("http", "https")
                    or not endpoint.hostname
                    or endpoint.username is not None
                    or endpoint.password is not None
                    or endpoint.fragment
                ):
                    raise ValueError("Missing HTTP(S) inference endpoint")
        elif kind in ("sam", "sam2"):
            model = require_path(resource["location"])
            files = ["config.json", "model.safetensors", "preprocessor_config.json"]
            if kind == "sam2":
                files.append("processor_config.json")
            for filename in files:
                require_path(model / filename, file=True)
            modules.extend(
                ["torch", "transformers", "PIL.Image", "numpy", "safetensors"]
            )
        elif kind == "dxf":
            modules.append("ezdxf")
        elif kind == "parts":
            require_path(method["search_cli"], file=True)
            for filename in ("catalogue.json", "catalogue.sqlite"):
                require_path(Path(resource["location"]) / filename, file=True)
        # Import the client and its dependencies, without invoking the operation.
        directory = str(helper.parent) if kind in helpers else str(HERE)
        if kind in helpers:
            modules.append(helper.stem)
        code = (
            "import importlib, sys; sys.path.insert(0, sys.argv[1]); "
            "[importlib.import_module(name) for name in sys.argv[2:]]"
        )
        if kind in ("sam", "sam2"):
            prefix = "Sam2" if kind == "sam2" else "Sam"
            code += f"; from transformers import {prefix}Model, {prefix}Processor"
        command = [python, "-B", "-c", code, directory, *modules]
        if kind == 'cad-review':
            operation = descriptor["operation"]
            command[3] += f"; reader = sys.modules['cad_review']; operation = {operation!r}"
            available = "callable(getattr(reader, 'OPERATIONS', {}).get(operation))"
            if descriptor["runner"] == "isolated":
                entry = descriptor["callable"]
                available += (
                    f" and callable(getattr(reader, {entry!r}, None))"
                    " and operation in getattr(reader, 'ISOLATED_OPERATIONS', ())"
                )
            else:
                available += " and callable(getattr(reader, 'review', None))"
            command[3] += f"; sys.exit(0 if {available} else 42)"
    env = dict(
        os.environ,
        YOLO_OFFLINE="true",
        YOLO_AUTOINSTALL="false",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        PIP_NO_INDEX="1",
    )
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    if result.returncode:
        if kind == 'cad-review':
            if result.returncode == 42:
                raise CADReaderUnavailable("MISSING_ALGORITHM", f"CAD reader algorithm is absent: {method['name']}")
            reason = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else str(result.returncode)
            raise CADReaderUnavailable("MISSING_DEPENDENCY", f"CAD reader import failed: {reason}")
        if kind in OPENCV and result.stdout:
            outcome = json.loads(result.stdout)
            raise ValueError(outcome.get("error") or outcome["status"])
        raise ValueError(
            result.stderr.strip().splitlines()[-1]
            if result.stderr.strip()
            else f"Dependency check exited with status {result.returncode}"
        )
    if kind == 'cad-review':
        return descriptor


def methods(resource):
    if resource.get('kind') == 'cad-review' and 'methods' not in resource:
        return [dict(name=name, probe='cad-review', input=source, output=target)
                for name, (source, target, _) in CAD_REVIEWS.items()]
    if resource.get("kind") == "opencv":
        return [
            dict(name=name, probe=name, input=src, output=dst)
            for name, (src, dst) in OPENCV.items()
        ]
    if not resource.get("methods"):
        raise ValueError(
            f"Specify the modeling operations to check for {resource['id']}"
        )
    return resource["methods"]


def changes(before, after):
    old = {(row["resource"], row["name"]): row["usable"] for row in before}
    new = {(row["resource"], row["name"]): row["usable"] for row in after}
    return {
        label: [
            list(key)
            for key in sorted(old.keys() | new.keys())
            if new.get(key, False) == state and old.get(key, False) != state
        ]
        for label, state in (("became_available", True), ("became_unavailable", False))
    }


def file_digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def receipt_object(value, field):
    if not isinstance(value, dict) or not value:
        raise ValueError(f"Specify a nonempty {field} record")
    return value


def receipt_text(record, field):
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Specify {field} in receipt")
    return value


def bound_path(base, record, field):
    path = (base / receipt_text(record, field)).resolve()
    if file_digest(path) != receipt_text(record, field + "_sha256"):
        raise ValueError(f"Changed {field} file")
    return path


def verify_receipts(row, resource, path, *, require_change=True):
    """Validate the actual writer and independent readback records for one sample."""
    evidence = receipt_object(read(path), "evidence")
    base = path.parent
    writer_path = bound_path(base, evidence, "operation")
    reader_path = bound_path(base, evidence, "readback")
    if writer_path == reader_path:
        raise ValueError("Operation and readback receipts must be separate files")
    writer = receipt_object(read(writer_path), "operation")
    reader = receipt_object(read(reader_path), "readback")
    for record in (writer, reader):
        for field in ("resource", "name", "action", "input", "output"):
            if receipt_text(record, field) != row[field]:
                raise ValueError(f"Receipt describes a different {field}")
        if receipt_text(record, "backend") != receipt_text(resource, "backend"):
            raise ValueError("Receipt describes a different backend")
        if receipt_text(record, "status") != "completed":
            raise ValueError("Incomplete operation or readback")
    if receipt_text(reader, "operation_id") != receipt_text(writer, "operation_id"):
        raise ValueError("Readback belongs to another operation")
    if receipt_text(reader, "readback_id") == writer["operation_id"]:
        raise ValueError("Specify a separate readback ID")
    source = bound_path(writer_path.parent, writer, "source")
    result = bound_path(writer_path.parent, writer, "result")
    if require_change and writer["source_sha256"] == writer["result_sha256"]:
        raise ValueError("Sample edit must change the source revision")
    if bound_path(reader_path.parent, reader, "result") != result:
        raise ValueError("Readback belongs to another model")
    expected = receipt_object(writer.get("expected"), "expected target properties")
    observed = receipt_object(reader.get("observed"), "measured target properties")
    for target, properties in expected.items():
        if not isinstance(target, str) or not target.strip():
            raise ValueError("Specify a target ID")
        receipt_object(properties, "expected target properties")
    if set(expected) != set(observed):
        raise ValueError("Readback target set differs from the operation")
    if writer["backend"].startswith("ezdxf/") and row["input"] == "DXF LINE":
        from batch_dxf_lines import verify_sample
        verify_sample(source, result, writer, expected, require_change=require_change)
        from batch_dxf_lines import drawing, line, measured
        saved = drawing(result, writer["unit"])
        for target, props in observed.items():
            start, _, length = measured(line(saved, target))
            actual = {"start": list(start), "length": length}
            if json.dumps(actual, sort_keys=True) != json.dumps(props, sort_keys=True):
                raise ValueError("Readback differs from saved DXF geometry")
    elif writer["backend"].startswith("ezdxf/") and row["input"] == "DXF INSERT":
        from batch_dxf_frames import verify_result
        actual = verify_result(source, result, writer, require_change=require_change)
        if actual != observed:
            raise ValueError("Readback differs from reopened occurrence frames")
    else:
        raise ValueError("No backend artifact verification for this operation")
    return file_digest(path)


def provider_python(resource):
    interpreter = require_path(resource.get("python", sys.executable), file=True)
    if not interpreter.is_absolute():
        raise ValueError("Specify the absolute approved local interpreter")
    # Retain a virtual environment's executable path even when it is a symlink.
    return interpreter


def provider_call(resource, helper, mode, payload):
    result = subprocess.run(
        [str(provider_python(resource)), "-E", "-s", "-B", str(helper), mode],
        input=json.dumps(payload), text=True, capture_output=True,
        env=dict(os.environ, PYTHONNOUSERSITE="1", PIP_NO_INDEX="1", HF_HUB_OFFLINE="1"),
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"{mode} exited {result.returncode}")
    lines = result.stdout.strip().splitlines()
    if not lines:
        raise ValueError(result.stderr.strip() or f"{mode} returned no result")
    try:
        response = json.loads(lines[-1])
    except ValueError as exc:
        raise ValueError(result.stderr.strip() or f"{mode} returned an invalid result") from exc
    if not isinstance(response, dict):
        raise ValueError(f"{mode} returned an invalid result")
    return response


def verify_method(row, resource, evidence_path, *, replay=False):
    method = next(m for m in resource["methods"] if m["name"] == row["name"])
    if method.get("sample_request"):
        location = require_path(resource["location"], file=True)
        expected_writer = "batch_creation.py" if row["action"] == "create" else "batch_modification.py"
        if not location.is_absolute() or location.name != expected_writer:
            raise ValueError("Specify the absolute installed engineering writer")
        helper = selected_script({"scripts": str(location.resolve().parent)}, "batch_delivery.py")
        if helper.resolve().parent != location.resolve().parent:
            raise ValueError("Specify the approved writer installation")
        mode = "verify-sample"
    elif provider_python(resource) != Path(sys.executable):
        helper = Path(__file__).resolve()
        mode = "verify-receipts"
    else:
        return verify_receipts(row, resource, evidence_path)
    result = provider_call(resource, helper, mode, [row, resource, str(evidence_path)])
    digest = result["sha256"]
    if digest != file_digest(evidence_path):
        raise ValueError("Sample manifest changed during qualification")
    return digest


def qualification_inputs(resource, method):
    """Fingerprint one declared operation without copying environment values."""
    config = {k: v for k, v in resource.items() if k != 'methods'}
    payload = json.dumps([config, method], sort_keys=True, allow_nan=False).encode()
    inputs = {'definition': hashlib.sha256(payload).hexdigest(),
              'probe': file_digest(__file__)}
    if method.get('probe') == 'cad-review':
        scripts = Path(resource.get('scripts', HERE))
        contract = scripts / 'cad_review_contracts.json'
        inputs['cad_review_contracts'] = file_digest(contract) if contract.is_file() else 'missing'
        try:
            descriptor = cad_reader_descriptor(resource, method['name'])
        except CADReaderUnavailable:
            # Keep the fingerprint. The qualification probe records the reason.
            pass
        else:
            for locator, path in cad_reader_paths(resource, descriptor):
                inputs[Path(locator).stem] = file_digest(path) if path.is_file() else 'missing'
    for index, value in enumerate([resource.get('location'), resource.get('python'),
                                    method.get('config'), method.get('readback_file'),
                                    method.get('sample_request'), *method.get('paths', [])]):
        if not value or '://' in str(value):
            continue
        path = Path(value)
        inputs[str(index)] = file_digest(path) if path.is_file() else ('directory' if path.is_dir() else 'missing')
    return inputs


def refresh(path, resources, *, resource_base=None, selective=False, explain=False):
    previous = load(path)
    prior = {(r['resource'], r['name']): r for r in previous['operations']}
    decisions = []
    if not isinstance(resources, list):
        raise ValueError("Approved resources must be a JSON list")
    operations = []
    identifiers = set()
    for resource in resources:
        identifier = resource["id"]
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in identifiers
        ):
            raise ValueError("Each resource needs a unique nonempty id")
        identifiers.add(identifier)
        if not resource.get("kind"):
            raise ValueError(f"Specify the resource kind for {identifier}")
        names = set()
        for method in methods(resource):
            name = method["name"]
            if not name or name in names:
                raise ValueError(f"Duplicate or empty method in {identifier}")
            names.add(name)
            row = dict(
                resource=identifier,
                name=name,
                input=method["input"],
                output=method["output"],
                usable=False,
            )
            try:
                for obsolete in (
                    "approved_files",
                    "sample",
                    "images",
                    "query",
                    "prompt",
                ):
                    method.pop(obsolete, None)
                if "action" in method:
                    row.update(action=method["action"], readback_verified=False)
                    if method.get("readback_file"):
                        method["readback_file"] = str(((resource_base or path.parent) / method["readback_file"]).resolve())
                old = prior.get((identifier, name), {})
                inputs = qualification_inputs(resource, method)
                row['qualification_inputs'] = inputs
                changeset = sorted(k for k in set(inputs) | set(old.get('qualification_inputs', {}))
                                   if inputs.get(k) != old.get('qualification_inputs', {}).get(k))
                # Only file-backed guidance has no runtime or live provider state.
                reusable = bool(not changeset and old.get('usable') and method['probe'] == 'guided'
                                and not method.get('modules') and 'python' not in resource
                                and 'action' not in method and '0' in inputs
                                and not {'directory', 'missing'}.intersection(inputs.values()))
                decisions.append(dict(resource=identifier, name=name, changed=changeset,
                                      decision='reuse' if reusable else 'recheck'))
                if explain:
                    continue
                if selective and reusable:
                    operations.append(old)
                    continue
                descriptor = qualify(resource, method)
                if method["probe"] == "cad-review":
                    row.update(reader=dict(
                        operation=descriptor["operation"], revision=descriptor["revision"],
                        runner=descriptor["runner"],
                    ))
                if "action" in method:
                    if method["action"] not in ACTIONS:
                        raise ValueError("Unknown batch action")
                    if not method.get("readback_file"):
                        raise ValueError("Operation needs sample execution and readback")
                    evidence_path = Path(method["readback_file"])
                    if method.get("sample_request"):
                        method["sample_request"] = str(((resource_base or path.parent) / method["sample_request"]).resolve())
                    digest = verify_method(row, resource, evidence_path, replay=True)
                    row.update(readback_verified=True, readback_file=str(evidence_path), evidence_sha256=digest, backend=resource["backend"])
                row["usable"] = True
            except CADReaderUnavailable as exc:
                row.update(reason=str(exc), reader_status=exc.status)
            except (OSError, ValueError, KeyError, TypeError, ImportError, subprocess.SubprocessError) as exc:
                row["reason"] = str(exc)
            operations.append(row)
    if explain:
        return {'decisions': decisions, 'errors': [r for r in operations if 'reason' in r]}
    catalogue = dict(version=VERSION, resources=resources, operations=operations)
    write(path, catalogue)
    return {**catalogue, **changes(previous["operations"], operations)}


def cad_reader_status(path, operation):
    """Report the selected catalogue state independently of the installed reader."""
    path = Path(path)
    result = dict(operation=operation, catalogue=str(path), registrations=[])
    if operation not in CAD_REVIEWS:
        return dict(result, status="MISSING_ALGORITHM")
    if not path.is_file():
        return dict(result, status="MISSING_CATALOGUE")
    catalogue = load(path)
    selected = {
        resource["id"] for resource in catalogue["resources"]
        if any(method.get("probe") == "cad-review" and method["name"] == operation
               for method in methods(resource))
    }
    registrations = [row for row in catalogue["operations"]
                     if row["resource"] in selected and row["name"] == operation]
    if not registrations:
        status = "UNREGISTERED"
    elif any(row["usable"] for row in registrations):
        status = "AVAILABLE"
    else:
        statuses = {row.get("reader_status", "UNAVAILABLE") for row in registrations}
        status = statuses.pop() if len(statuses) == 1 else "UNAVAILABLE"
    return dict(result, status=status, registrations=registrations)


def record_result(path, args):
    with update_lock(path):
        catalogue = load(path)
        row = next(
            (
                item
                for item in catalogue["operations"]
                if (item["resource"], item["name"]) == (args.resource, args.method)
            ),
            None,
        )
        if row is None:
            raise ValueError("Unknown catalogued operation")
        row.update(usable=False, reason=args.reason)
        write(path, catalogue)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, default=location())
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("show")
    update = sub.add_parser("refresh")
    update.add_argument("--explain", action="store_true", help="Describe changes without writing or replaying")
    update.add_argument("--selective", action="store_true", help="Reuse unchanged local guidance")
    update.add_argument(
        "--resources", type=Path, help="Complete user-confirmed resource list (JSON)"
    )
    routes = sub.add_parser("routes")
    routes.add_argument("output", help="Required operation output")
    cad = sub.add_parser("cad-reader", help="Report CAD reader registration in this catalogue")
    cad.add_argument("operation")
    failed = sub.add_parser("failed")
    failed.add_argument("resource")
    failed.add_argument("method")
    failed.add_argument("reason")
    args = parser.parse_args()
    try:
        if args.action == "cad-reader":
            print(json.dumps(cad_reader_status(args.catalogue, args.operation), indent=2))
            return
        catalogue = load(args.catalogue)
        if catalogue["version"] == 1 and args.action != "refresh":
            with update_lock(args.catalogue):
                catalogue = load(args.catalogue)
                if catalogue["version"] == 1:
                    catalogue = refresh(args.catalogue, catalogue["resources"])
        if args.action == "show":
            result = {
                **catalogue,
                "setup_required": not args.catalogue.is_file(),
                "discovered_python": sys.executable,
            }
        elif args.action == "refresh" and args.explain:
            result = refresh(args.catalogue, read(args.resources) if args.resources else catalogue['resources'],
                             resource_base=args.resources.resolve().parent if args.resources else args.catalogue.parent,
                             explain=True)
        elif args.action == "refresh":
            with update_lock(args.catalogue):
                current = load(args.catalogue)
                if args.resources is None and not args.catalogue.is_file():
                    raise ValueError(
                        "Initial setup needs a user-confirmed resource list"
                    )
                resources = (
                    read(args.resources) if args.resources else current["resources"]
                )
                result = refresh(args.catalogue, resources, selective=args.selective, resource_base=args.resources.resolve().parent if args.resources else args.catalogue.parent)
        elif args.action == "routes":
            result = [
                row
                for row in catalogue["operations"]
                if row["usable"] and row["output"] == args.output
                and ("action" not in row or row.get("readback_verified") is True and row.get("evidence_sha256"))
            ]
        else:
            result = record_result(args.catalogue, args)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["verify-receipts"]:
        try:
            row, resource, evidence = json.load(sys.stdin)
            print(json.dumps({"sha256": verify_receipts(row, resource, Path(evidence))}))
        except (OSError, ValueError, TypeError, KeyError, ImportError) as exc:
            sys.exit(str(exc))
    else:
        main()
