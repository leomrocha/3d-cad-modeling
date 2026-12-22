"""Route a reviewed batch to locally qualified CAD methods and report its saved result."""

import argparse
import json
import math
import os
from pathlib import Path
from batch_request import InventoryStale, Preview, require_fresh_inventory
import sys
import hashlib
import stat
from batch_sample_readback import target_ids, measured_ids, verify_native
import subprocess
import tempfile

from ocs_control import StageError, stage_digest, stage_handoff, stage_record, stage_required
from operation_catalogue import file_digest, load, read, provider_call, provider_python


# Each tuple identifies the action, native input and saved result the writer verifies.
CONTRACTS = {
    "circle": ("create", "planar positions", "DXF circles"),
    "cut": ("create", "solid host", "STEP cylindrical cuts"),
    "occurrence": ("create", "catalogue part", "XCAF shared occurrences"),
    "bar length": ("modify", "rectangular XCAF bar", "anchored bar length"),
    "bore diameter": ("modify", "reviewed cylindrical bore", "anchored bore diameter"),
    "occurrence name": ("modify", "XCAF occurrence", "occurrence name"),
    "replace occurrence": (
        "replace",
        "keyed XCAF occurrence",
        "seated catalogue occurrence",
    ),
}


def writer(operation):
    if CONTRACTS[operation][0] == "create":
        from batch_creation import execute
    else:
        from batch_modification import execute
    return execute


def provider(operation):
    from importlib.metadata import version

    package = "ezdxf" if operation == "circle" else "cadquery"
    return f"{package}/{version(package)}"


def verify_job_sample(row, resource, sample, *, replay):
    """Bind a local writer's published sample to its original contract and measured results."""
    method = next(m for m in resource["methods"] if m["name"] == row["name"])
    request = Path(method["sample_request"]).resolve()
    operation = read(request)["operation"]
    if (
        Path(resource["location"]).resolve()
        != Path(writer(operation).__code__.co_filename).resolve()
    ):
        raise ValueError("Catalogue resource differs from the installed batch writer")
    if CONTRACTS[operation] != (row["action"], row["input"], row["output"]):
        raise ValueError("Sample operation differs from the catalogue method")
    if resource["backend"] != provider(operation):
        raise ValueError("Installed sample backend differs")
    if sample.name != "manifest.json" or not sample.is_file():
        raise ValueError("Specify the published batch sample manifest")
    spec = read(request)
    source = (request.parent / spec["model"]).resolve()
    job = sample.parent
    manifest = read(sample)
    suffix = {"circle": "dxf", "cut": "step", "bore diameter": "step"}.get(
        operation, "xbf"
    )
    result = job / ("result." + suffix)
    if set(manifest) != {"request.json", "readback.json", result.name} or any(
        file_digest(job / name) != digest for name, digest in manifest.items()
    ):
        raise ValueError("Sample manifest differs from its saved artifacts")
    receipt = read(job / "readback.json")
    if (
        file_digest(request) != manifest["request.json"]
        or receipt["request_sha256"] != manifest["request.json"]
        or receipt["source_sha256"] != spec["revision"]
        or file_digest(source) != spec["revision"]
        or receipt["result_sha256"] != manifest[result.name]
        or receipt["operation"] != operation
    ):
        raise ValueError("Sample request, source or result changed")
    verify_native(spec, request.parent, source, result, receipt["elements"])
    return file_digest(sample)


def measure_row(spec, doc, *, planned):
    """Project straight-edged occurrences on a measured modelspace LINE."""
    from batch_dxf_frames import TOL, resolve_frame
    from step_placements import apply, dot, unit

    check = spec["row_check"]
    edge = doc.entitydb[check["line"]]
    if (
        edge.dxftype() != "LINE"
        or edge.dxf.get("thickness", 0)
        or edge.dxf.owner != doc.modelspace().block_record_handle
    ):
        raise ValueError("Row reference must be a modelspace LINE")
    start, end = edge.dxf.start, edge.dxf.end
    axis = unit(list(end - start))

    def station(point):
        return dot(axis, [v - o for v, o in zip(point, start)])

    intervals = []
    stations = []
    for row in sorted(spec["rows"], key=lambda r: r["position_index"]):
        insert, _, matrix = resolve_frame(doc, row["target"])
        if planned:
            matrix = row["requested"]["world_frame"]
        stations.append(station([line[3] for line in matrix[:3]]))
        block = doc.blocks[insert.dxf.name]
        limits = []
        for entity in block:
            if entity.dxftype() == "LINE" and not entity.dxf.get("thickness", 0):
                points = (entity.dxf.start, entity.dxf.end)
            elif (
                entity.dxftype() == "LWPOLYLINE"
                and not entity.has_arc
                and not entity.has_width
                and not entity.dxf.get("thickness", 0)
            ):
                points = entity.vertices_in_wcs()
            else:
                raise ValueError(
                    "Row edge offsets require straight LINE or zero-width polyline geometry"
                )
            for point in points:
                limits.append(
                    station(apply(matrix, point - block.block.dxf.base_point))
                )
        if not limits:
            raise ValueError("Empty bar definition")
        intervals.append((min(limits), max(limits)))
    measured = dict(
        first_offset=intervals[0][0],
        last_offset=station(end) - intervals[-1][1],
        pitches=[b - a for a, b in zip(stations, stations[1:])],
        clear_gaps=[b[0] - a[1] for a, b in zip(intervals, intervals[1:])],
    )
    for key in ("first_offset", "last_offset", "pitches", "clear_gaps"):
        if key not in check:
            continue
        expected, actual = check[key], measured[key]
        if key in ("first_offset", "last_offset"):
            expected, actual = [expected], [actual]
        if len(actual) != len(expected) or any(
            not math.isclose(x, y, abs_tol=TOL, rel_tol=0)
            for x, y in zip(actual, expected)
        ):
            raise ValueError(f"Row {key}: measured {actual}, requested {expected}")
    return measured


def delivery_report_request(spec, record, directory):
    """Build a report request from a completed readback and its measured row input."""
    if "row_check" not in spec or not isinstance(record, dict):
        return None
    measurements = record.get("row_measurements")
    receipt_path = Path(directory) / "readback.json"
    plan_path = Path(directory) / "plan.json"
    if not isinstance(measurements, dict) or not measurements or not receipt_path.is_file():
        return None
    unit = record.get("unit")
    if not isinstance(unit, str) or not unit.strip():
        if not plan_path.is_file():
            return None
        unit = read(plan_path).get("unit")
    if not isinstance(unit, str) or not unit.strip() or unit != spec.get("model_unit"):
        return None
    operation_id = record.get("operation_id")
    reference_line = spec.get("row_check", {}).get("line")
    source_revision = spec.get("revision")
    if not all(isinstance(value, str) and value.strip()
               for value in (operation_id, reference_line, source_revision)):
        return None
    receipt_sha256 = file_digest(receipt_path)
    relationships = {
        "first_offset": "has measured first offset of",
        "last_offset": "has measured last offset of",
        "pitches": "has measured pitch of",
        "clear_gaps": "has measured clear gap of",
    }
    sections = []
    for name in ("first_offset", "last_offset", "pitches", "clear_gaps"):
        if name not in measurements:
            continue
        values = measurements[name]
        values = values if isinstance(values, list) else [values]
        for index, value in enumerate(values):
            if type(value) not in (int, float) or not math.isfinite(value):
                return None
            suffix = f"[{index}]" if isinstance(measurements[name], list) else ""
            feature = name + suffix
            sections.append(dict(kind="measurement", data=dict(
                object="Placed DXF occurrence row", feature=feature, quantity=value, unit=unit,
                relationship=relationships[name],
                conditions=dict(reference_line=reference_line,
                                source_model_revision=source_revision,
                                readback_sha256=receipt_sha256),
                source=dict(kind="project", id=operation_id,
                            revision=receipt_sha256,
                            locator=f"readback.json#row_measurements.{feature}"),
            )))
    if not sections:
        return None
    return dict(view="result", request_id=operation_id,
                original_request="Report the measured offsets and spacing from this completed DXF placement.",
                requested_fields=["object", "feature", "quantity", "unit", "relationship", "conditions"],
                sections=sections)


def place_existing(
    preview, spec, targets, row, resource, directory, catalogue, report, entry,
    *, reserve=None,
):
    from batch_dxf_frames import METHOD
    from batch_dxf_placement import resume, start

    if row["name"] != METHOD or row not in spec["routes"]:
        raise ValueError("No reviewed individual occurrence move adapter")
    if "row_check" in spec:
        from batch_dxf_lines import drawing

        measure_row(spec, drawing(spec["model"], spec["model_unit"]), planned=True)
    if reserve:
        reserve()
    if directory.exists():
        plan = read(directory / "plan.json")
        if (
            plan.get("row_check") != spec.get("row_check")
            or plan["unit"] != spec["model_unit"]
            or plan["resource"] != resource["id"]
            or plan["source_sha256"] != spec["revision"]
            or plan["source"] != str(Path(spec["model"]).resolve())
            or set(plan["expected"]) != set(targets)
            or plan["sample"]
            or any(
                plan["expected"][r["target"]]["world_frame"]
                != r["requested"]["world_frame"]
                or plan["expected"][r["target"]]["before"]
                != r["current"]["world_frame"]
                or plan["expected"][r["target"]]["reference"] != r["reference"]
                or plan["expected"][r["target"]]["position_id"] != r["position_id"]
                or plan["expected"][r["target"]]["position_index"]
                != r["position_index"]
                for r in spec["rows"]
            )
        ):
            raise ValueError("Existing placement job differs from the reviewed targets")
    else:
        start(preview, directory, resource["id"], catalogue)
    if "row_check" in spec:
        results = resume(
            directory, read_row=lambda doc: measure_row(spec, doc, planned=False)
        )
    else:
        results = resume(directory)
    if set(results) != set(targets):
        raise ValueError("Placement result identities differ from the reviewed targets")
    report["readback"] = (
        read(directory / "readback.json")
        if (directory / "readback.json").is_file()
        else None
    )
    if "row_check" in spec and report["readback"]:
        report["row_measurements"] = report["readback"]["row_measurements"]
        report["report_request"] = delivery_report_request(spec, report["readback"], directory)
    report["completed"] = [k for k, v in results.items() if v["status"] == "completed"]
    report["remaining"] = [k for k in targets if k not in report["completed"]]
    if report["remaining"]:
        entry["results"] = results
        raise ValueError(
            "Inspect the recorded move effects and resume the owned drawing"
        )


def provider_runner(resource, row, method):
    """Use the approved writer installation; standalone DXF packages share the same writer source."""
    here = Path(__file__).resolve()
    if "location" not in resource:
        return here
    location = Path(resource["location"])
    if method.get("sample_request"):
        filename = (
            "batch_creation.py"
            if row["action"] == "create"
            else "batch_modification.py"
        )
    elif row["action"] == "place":
        filename = "batch_dxf_placement.py"
    else:
        filename = "batch_dxf_lines.py"
    if (
        not location.is_absolute()
        or location.name != filename
        or not location.is_file()
    ):
        raise ValueError("Selected resource must identify its installed batch writer")
    destination = location.resolve().parent / here.name
    if (
        destination.is_file()
        and destination.resolve().parent == location.resolve().parent
    ):
        return destination
    if not method.get("sample_request") and file_digest(location) == file_digest(
        here.with_name(filename)
    ):
        return here
    raise ValueError("Selected writer installation lacks the matching batch runner")


def legacy_footprint_verification(directory, request):
    from batch_creation import needs_disk_clearances
    from batch_sample_readback import verify_creation

    spec = read(request)
    if not needs_disk_clearances(spec):
        raise ValueError(
            "Supplemental footprint verification requires an interior creation request"
        )
    source = request.parent / spec["model"]
    suffix = {"circle": "dxf", "cut": "step"}[spec["operation"]]
    return verify_creation(
        spec,
        source,
        directory / ("result." + suffix),
        read(directory / "readback.json")["elements"],
    )


def result_suffix(spec):
    return {"circle": "dxf", "cut": "step", "bore diameter": "step"}.get(
        spec["operation"], "xbf"
    ) if "operation" in spec else "dxf"


def existing_batch_artifact(directory, request, spec, digest):
    """Exclude the current job's existing artifact from its original inventory."""
    artifact = directory / ("result." + result_suffix(spec))
    if not artifact.is_file() or artifact.is_symlink():
        return None
    if "operation" in spec:
        original = directory / "request.json"
        if original.is_file() and not original.is_symlink() and file_digest(original) == digest:
            return artifact.resolve()
    elif spec.get("action") == "place":
        plan_file = directory / "plan.json"
        if not plan_file.is_file() or plan_file.is_symlink():
            return None
        plan = read(plan_file)
        if (
            read(directory / "review.json")["plan_sha256"] == file_digest(plan_file)
            and not plan["sample"]
            and plan["source_sha256"] == spec["revision"]
            and plan["source"] == str(batch_source(request, spec))
            and set(plan["expected"]) == {row["target"] for row in spec["rows"]}
            and all(plan["expected"][row["target"]]["world_frame"] == row["requested"]["world_frame"]
                    for row in spec["rows"])
        ):
            return artifact.resolve()
    else:
        operation = directory / "operation.json"
        if operation.is_file() and not operation.is_symlink() and read(operation).get("preview_sha256") == digest:
            return artifact.resolve()
    return None


def published_readback(directory, request, spec, digest, targets, row, *, governed=False):
    """Check the worker's result and receipt against the job actually published."""
    suffix = result_suffix(spec)
    if governed:
        verify_staged_artifacts(directory, spec, suffix)
    receipt = read(directory / "readback.json")
    if not isinstance(receipt, dict) or not receipt:
        raise ValueError("Published readback must contain measured target properties")
    source = batch_source(request, spec)
    if file_digest(source) != spec["revision"]:
        raise ValueError("Published batch source revision differs")
    if "operation" in spec:
        operation = spec["operation"]
        result = directory / ("result." + suffix)
        manifest = read(directory / "manifest.json")
        expected = {
            name: file_digest(directory / name)
            for name in ("request.json", "readback.json", result.name)
        }
        if (
            manifest != expected
            or manifest["request.json"] != digest
            or receipt["request_sha256"] != digest
            or receipt["operation"] != operation
            or receipt["source_sha256"] != spec["revision"]
            or receipt["result_sha256"] != manifest[result.name]
            or set(measured_ids(receipt["elements"])) != set(targets)
        ):
            raise ValueError(
                "Published batch artifacts differ from the reviewed request or targets"
            )
    else:
        evidence = read(directory / "evidence.json")
        for key in ("operation", "readback"):
            name = key + ".json"
            if evidence[key] != name or evidence[key + "_sha256"] != file_digest(
                directory / name
            ):
                raise ValueError("Published DXF evidence differs from its receipts")
        operation = read(directory / "operation.json")
        for item in (receipt, operation):
            if (
                item["status"] != "completed"
                or item["result"] != "result.dxf"
                or item["result_sha256"] != file_digest(directory / "result.dxf")
                or any(
                    item[k] != row[k]
                    for k in (
                        "resource",
                        "name",
                        "action",
                        "input",
                        "output",
                        "backend",
                    )
                )
            ):
                raise ValueError(
                    "Published DXF result differs from its selected method or model"
                )
        if (
            receipt["operation_id"] != operation["operation_id"]
            or operation["source_sha256"] != spec["revision"]
            or Path(operation["source"]).resolve() != source
            or set(receipt["observed"]) != set(targets)
            or set(operation["expected"]) != set(targets)
        ):
            raise ValueError("Published DXF receipts differ from the reviewed targets")
        if spec["action"] == "place":
            plan = read(directory / "plan.json")
            if (
                read(directory / "review.json")["plan_sha256"]
                != file_digest(directory / "plan.json")
                or plan["job_id"] != operation["operation_id"]
                or plan["expected"] != operation["expected"]
                or plan["resource"] != row["resource"]
                or plan["sample"]
                or plan.get("row_check") != spec.get("row_check")
                or plan["unit"] != spec["model_unit"]
            ):
                raise ValueError(
                    "Published placement plan differs from reviewed ownership or layout"
                )
            for r in spec["rows"]:
                dest = plan["expected"][r["target"]]
                if (
                    dest["before"] != r["current"]["world_frame"]
                    or dest["world_frame"] != r["requested"]["world_frame"]
                    or any(
                        dest[k] != r[k]
                        for k in ("reference", "position_id", "position_index")
                    )
                ):
                    raise ValueError(
                        "Published placement differs from the reviewed destination"
                    )
        elif operation.get("preview_sha256") != digest:
            raise ValueError("Published LINE job differs from its reviewed preview")
    return receipt


def verify_staged_artifacts(directory, spec, suffix):
    if directory.is_symlink() or not directory.is_dir():
        raise StageError("Governed result requires a regular staging directory")
    entries = {path.name: path.lstat() for path in directory.iterdir()}
    if "operation" in spec:
        expected = {"request.json", "readback.json", "manifest.json", "result." + suffix}
    else:
        expected = {"result.dxf", "operation.json", "readback.json", "evidence.json"}
        if spec["action"] == "place":
            expected.update({"plan.json", "review.json", "results.json", "writer.lock"})
            # A placement with no saved move intent has no requests journal.
            if "requests.jsonl" in entries:
                expected.add("requests.jsonl")
    if entries.keys() != expected or any(
        not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 for info in entries.values()
    ):
        raise StageError("Governed result artifacts differ from the expected file set or contain links")


def stage_manifest(workspace, name):
    path = workspace / (name + ".json")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise StageError("Governed batch manifest must be a regular file")
    return read(path)


def batch_binding(manifest, request, spec, digest, output):
    target = dict(source_digest=spec["revision"], output_target=str(output))
    payload = manifest["payload"]
    if (
        target != manifest["target"]
        or payload["request"] != str(request.resolve())
        or payload["preview_digest"] != digest
    ):
        raise StageError("Recovery source, preview or output differs from the original batch")
    return dict(target=target, payload_digest=stage_digest(payload),
                effect_id=manifest["stage"]["effect_id"])


def lacks_dependency(error):
    return isinstance(error, ImportError) or isinstance(error.__cause__, ImportError)


class BatchStage:
    """Reserve each writer effect once and keep its output in a private directory."""

    def __init__(self, stage, output, workspace, child_effect_id=None):
        self.stage = stage
        self.output = output
        self.workspace = workspace
        self.child_effect_id = child_effect_id
        self.handoff_id = None

    def reserve(self, request, catalogue, spec, digest, row, resource, runner, delegated):
        source = batch_source(request, spec)
        if file_digest(source) != spec["revision"]:
            raise StageError("Reviewed batch source revision differs")
        if delegated and (
            not self.child_effect_id or file_digest(runner) != file_digest(__file__)
        ):
            raise StageError("Governed delegation requires a child effect and the matching runner")
        if not delegated and self.child_effect_id:
            raise StageError("Child effect requires a delegated batch writer")
        target = dict(source_digest=spec["revision"], output_target=str(self.output))
        payload = dict(
            preview_digest=digest,
            request=str(request.resolve()),
            catalogue=str(catalogue.resolve()),
            catalogue_digest=file_digest(catalogue),
            selected=[row, resource],
            runner_digest=file_digest(runner),
            delegated=delegated,
            child_effect_id=self.child_effect_id,
        )
        self.handoff_id = stage_handoff(self.stage, target, stage_digest(payload), 15)
        name = "child" if "parent_handoff_id" in self.stage else "parent"
        with (self.workspace / (name + ".json")).open("x") as stream:
            json.dump(dict(
                stage=self.stage, handoff_id=self.handoff_id, target=target,
                payload=payload,
            ), stream)
            stream.flush()
            os.fsync(stream.fileno())

    def child(self):
        return dict(self.stage, effect_id=self.child_effect_id, parent_handoff_id=self.handoff_id)

    def record(self, request, payload, report):
        manifest = stage_manifest(self.workspace, "child" if "parent_handoff_id" in self.stage else "parent")
        if manifest["stage"] != self.stage or manifest["handoff_id"] != self.handoff_id:
            raise StageError("Governed batch manifest differs from the original handoff")
        spec = Preview(payload.decode()).read()
        digest = stage_digest(payload)
        binding = batch_binding(manifest, request, spec, digest, self.output)
        result = published_readback(
            self.workspace / "result", request, spec,
            digest, report["completed"], manifest["payload"]["selected"][0], governed=True,
        )
        if result != report["readback"]:
            raise StageError("Batch response differs from the staged readback")
        if "inventory_pin" in spec:
            require_fresh_inventory(spec["inventory_pin"])
        stage_record(self.stage["request_id"], self.handoff_id, result, "VERIFIED", 15, binding=binding)


def batch_source(request, spec):
    return (
        (request.parent / spec["model"]).resolve()
        if "operation" in spec else Path(spec["model"]).resolve()
    )


def deliver(
    request, catalogue, directory, *, request_sha256=None, payload=None, selected=None,
    stage=None, child_effect_id=None,
):
    if not stage_required(stage) and child_effect_id is None:
        return _deliver(
            request, catalogue, directory, request_sha256=request_sha256,
            payload=payload, selected=selected,
        )
    if not isinstance(stage, dict) or "parent_handoff_id" in stage or selected is not None:
        raise StageError("A governed batch requires a prepared root stage effect")
    if payload is None:
        payload = request.read_bytes()
    output = directory.resolve()
    if output.exists():
        raise StageError("Governed batch output already exists")
    workspace = Path(tempfile.mkdtemp(prefix=".cad-stage-", dir=output.parent))
    guard = BatchStage(stage, output, workspace, child_effect_id)
    try:
        report = _deliver(
            request, catalogue, workspace / "result", request_sha256=request_sha256,
            payload=payload, guard=guard,
        )
        if not guard.handoff_id:
            return report
        if "blocker" in report or report["remaining"] or not report.get("readback"):
            raise StageError(report.get("blocker", "Batch readback is incomplete"))
        guard.record(request, payload, report)
        from batch_dxf_lines import publish_directory

        spec = Preview(payload.decode()).read()
        if "inventory_pin" in spec:
            require_fresh_inventory(spec["inventory_pin"])
        publish_directory(workspace / "result", output)
        return report
    except Exception as exc:
        if guard.handoff_id:
            raise StageError(
                f"Batch output withheld for {stage['request_id']}, handoff {guard.handoff_id}. "
                f"Recovery directory {workspace}. {exc}"
            ) from exc
        raise
    finally:
        if not (workspace / "result").exists() and not guard.handoff_id:
            workspace.rmdir()


def recover_delivery(request, directory, workspace):
    """Reconcile saved readback through the original handoffs without a provider call."""
    output = directory.resolve()
    if (workspace.is_symlink() or not workspace.name.startswith(".cad-stage-")
            or workspace.resolve().parent != output.parent):
        raise StageError("Recovery requires the original batch staging directory")
    info = workspace.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise StageError("Recovery requires a private batch staging directory")
    parent = stage_manifest(workspace, "parent")
    payload = request.read_bytes()
    spec = Preview(payload.decode()).read()
    if "inventory_pin" in spec:
        require_fresh_inventory(spec["inventory_pin"])
    digest = stage_digest(payload)
    parent_binding = batch_binding(parent, request, spec, digest, output)
    if "parent_handoff_id" in parent["stage"]:
        raise StageError("Recovery requires the root batch handoff")
    directory = workspace / "result"
    selected = parent["payload"]["selected"]
    targets = target_ids(spec)
    record = published_readback(
        directory, request, spec, digest, targets, selected[0], governed=True,
    )
    if "pattern" in spec:
        from batch_creation import needs_disk_clearances

        if needs_disk_clearances(spec):
            try:
                verified = legacy_footprint_verification(directory, request)
            except ImportError as exc:
                raise StageError("Recovery requires the footprint verification dependencies") from exc
            if set(verified) != set(targets):
                raise StageError("Recovery footprint verification differs from the reviewed targets")
    if parent["payload"]["delegated"]:
        child = stage_manifest(workspace, "child")
        expected = dict(
            parent["stage"], effect_id=parent["payload"]["child_effect_id"],
            parent_handoff_id=parent["handoff_id"],
        )
        if (
            child["stage"] != expected or child["payload"] != dict(
                parent["payload"], delegated=False, child_effect_id=None
            )
        ):
            raise StageError("Recovery child differs from the original batch delegation")
        child_binding = batch_binding(child, request, spec, digest, output)
        if "inventory_pin" in spec:
            require_fresh_inventory(spec["inventory_pin"])
        stage_record(expected["request_id"], child["handoff_id"], record, "VERIFIED", 15,
                     binding=child_binding)
    if "inventory_pin" in spec:
        require_fresh_inventory(spec["inventory_pin"])
    stage_record(parent["stage"]["request_id"], parent["handoff_id"], record, "VERIFIED", 15,
                 binding=parent_binding)
    from batch_dxf_lines import publish_directory

    if "inventory_pin" in spec:
        require_fresh_inventory(spec["inventory_pin"])
    publish_directory(directory, output)
    return record


REUSE_ORDER = {"unchanged": 0, "parameter": 1, "script": 2, "guided": 3}


def observed_cost(row, method, objective):
    """Compare measurements for the same observation, units and price basis."""
    record = method.get("cost_observation", row.get("cost_observation"))
    if not isinstance(record, dict) or any(
        record.get(key) != value for key, value in objective.items()
    ):
        return None
    expected = row.get("evidence_sha256")
    if not expected or record.get("qualification_sha256") != expected:
        return None
    try:
        if file_digest(row["readback_file"]) != expected:
            return None
    except (OSError, KeyError, TypeError):
        return None
    phases = ("setup", "execution", "correction", "verification") if objective["metric"] == "elapsed" else ("charge",)
    values = [record.get(phase) for phase in phases]
    if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in values):
        return None
    return math.fsum(values)


def rank_routes(candidates, resources, objective):
    if objective is not None and (
        not isinstance(objective, dict)
        or objective.keys() != {"metric", "unit", "observation", "basis"}
        or objective["metric"] not in ("elapsed", "charge")
        or any(not isinstance(value, str) or not value.strip() for value in objective.values())
    ):
        raise ValueError("Supply the cost metric, unit, comparable observation and cost basis")
    levels = {}
    for row in candidates:
        definitions = resources[row["resource"]].get("methods", [])
        method = next((m for m in definitions if m["name"] == row["name"]), {})
        level = REUSE_ORDER.get(method.get("reuse", "script"), len(REUSE_ORDER))
        cost = observed_cost(row, method, objective) if objective else None
        levels.setdefault(level, []).append((row, cost))
    result = []
    for level in sorted(levels):
        rows = levels[level]
        if all(cost is not None for _, cost in rows):
            rows = sorted(rows, key=lambda entry: entry[1])
        result.extend(row for row, _ in rows)
    return result


def occurrence_definitions(spec, report, row, runner):
    """Describe the shared XCAF definition verified by the occurrence writer."""
    if spec.get("operation") != "occurrence":
        return
    from assembly_occurrences import occurrence_definition
    from step_placements import eye

    identity = dict(
        source_sha256=spec["revision"], configuration=spec.get("configuration", spec["part"]["id"]),
        local_parameters={}, unit=report["readback"]["unit"],
        method_revision=stage_digest([
            row.get("backend"), row.get("evidence_sha256"),
            file_digest(runner.with_name("batch_creation.py")),
        ]),
    )
    report["occurrences"] = [
        occurrence_definition([element["id"]], [*element["frame"], [0, 0, 0, 1]], eye(), identity)
        for element in report["readback"]["elements"]
    ]


def _deliver(
    request, catalogue, directory, *, request_sha256=None, payload=None, selected=None,
    guard=None,
):
    if payload is None:
        payload = request.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if request_sha256 is not None and digest != request_sha256:
        raise ValueError("Reviewed request digest differs")
    preview = Preview(payload.decode())
    spec = preview.read()
    if "inventory_pin" in spec:
        require_fresh_inventory(
            spec["inventory_pin"], owned_result=existing_batch_artifact(directory, request, spec, digest),
        )
    data = load(catalogue)
    placement = spec.get("action") == "place"
    # Pattern target enumeration can require the provider's geometry libraries.
    targets = None if "pattern" in spec else target_ids(spec)
    if "rows" in spec:
        contract = (spec["action"], spec["entity"], spec["output"])
    else:
        operation = spec["operation"]
        contract = CONTRACTS[operation]
    attempts = []
    report = dict(attempts=attempts, completed=[], remaining=targets or [])
    resources = {resource["id"]: resource for resource in data["resources"]}
    candidates = [row for row in data["operations"]
                  if (row.get("action"), row["input"], row["output"]) == contract]
    if "rows" in spec:
        candidates = [row for row in candidates if row in spec["routes"]]
    if "selected_route" in spec:
        choice = spec["selected_route"]
        if (not isinstance(choice, dict) or choice.keys() != {"resource", "method"}
                or not all(isinstance(value, str) and value.strip() for value in choice.values())):
            raise ValueError("An explicit route requires resource and method")
        candidates = [row for row in candidates
                      if (row["resource"], row["name"]) == (choice["resource"], choice["method"])]
        if not candidates:
            raise ValueError("The selected route cannot deliver the reviewed action, input and output")
    if placement and directory.exists():
        owner = read(directory / "plan.json")["resource"]
        candidates = [row for row in candidates if row["resource"] == owner]
        if not candidates:
            report["blocker"] = (
                f"Existing placement job needs its owning resource {owner}"
            )
            return report
    if selected is not None:
        row, approved = selected
        if (
            resources.get(row["resource"]) != approved
            or row not in candidates
            or provider_python(approved) != Path(sys.executable)
        ):
            raise ValueError(
                "Selected resource or interpreter changed before batch execution"
            )
        candidates = [row]
    available = []
    for row in candidates:
        if row.get("usable") and row.get("readback_verified"):
            available.append(row)
        else:
            attempts.append(dict(resource=row["resource"], method=row["name"],
                                 outcome=row.get("reason", "Method lacks a verified sample")))
    for row in rank_routes(available, resources, spec.get("objective")):
        entry = dict(resource=row["resource"], method=row["name"])
        attempts.append(entry)
        owns_result = False
        try:
            if spec.get("relationship", "individual") != "individual":
                raise ValueError("An editable native pattern provider is required")
            resource = next(r for r in data["resources"] if r["id"] == row["resource"])
            method = next(m for m in resource["methods"] if m["name"] == row["name"])
            runner = provider_runner(resource, row, method)
            delegated = selected is None and (
                provider_python(resource) != Path(sys.executable)
                or runner != Path(__file__).resolve()
            )
            def reserve():
                if "inventory_pin" in spec:
                    require_fresh_inventory(
                        spec["inventory_pin"],
                        owned_result=existing_batch_artifact(directory, request, spec, digest),
                    )
                if guard:
                    guard.reserve(
                        request, catalogue, spec, digest, row, resource, runner, delegated
                    )
                    if "inventory_pin" in spec:
                        require_fresh_inventory(spec["inventory_pin"])

            if delegated:
                reserve()
                owns_result = True
                child = dict(stage=guard.child(), output_target=str(guard.output)) if guard else {}
                response = provider_call(
                    resource,
                    runner,
                    "execute-method",
                    dict(
                        request=str(request.absolute()),
                        catalogue=str(catalogue.absolute()),
                        directory=str(directory.absolute()),
                        payload=preview.document,
                        digest=digest,
                        selected=[row, resource],
                        **child,
                    ),
                )
                completed = response.get("completed")
                remaining = response.get("remaining")
                if not isinstance(completed, list) or not isinstance(remaining, list):
                    raise ValueError("Provider returned no batch target readback")
                returned = completed + remaining
                if (
                    any(not isinstance(k, str) or not k for k in returned)
                    or len(set(returned)) != len(returned)
                    or (targets is not None and set(returned) != set(targets))
                ):
                    raise ValueError("Provider returned inconsistent target IDs")
                if "blocker" in response:
                    if placement and (directory / "results.json").is_file():
                        effects = read(directory / "results.json")
                        if set(effects) == set(targets):
                            report["completed"] = [
                                k
                                for k in targets
                                if effects[k]["status"] == "completed"
                            ]
                            report["remaining"] = [
                                k for k in targets if k not in report["completed"]
                            ]
                    raise ValueError(response["blocker"])
                record = response.get("readback")
                if (
                    remaining
                    or not completed
                    or not isinstance(record, dict)
                    or not record
                ):
                    raise ValueError("Provider returned no completed batch readback")
                if targets is None:
                    try:
                        targets = target_ids(spec)
                    except (ImportError, ValueError) as exc:
                        if not lacks_dependency(exc):
                            raise
                        identity = provider_call(
                            resource, runner, "pattern-targets", spec
                        )
                        targets = identity["targets"]
                        if (
                            not isinstance(targets, list)
                            or not targets
                            or any(not isinstance(k, str) or not k for k in targets)
                            or len(set(targets)) != len(targets)
                        ):
                            raise ValueError(
                                "Provider could not identify reviewed pattern members"
                            )
                    report["remaining"] = targets
                if set(completed) != set(targets) or record != published_readback(
                    directory, request, spec, digest, targets, row
                ):
                    raise ValueError(
                        "Provider readback differs from its published job or reviewed targets"
                    )
                from batch_creation import needs_supplement

                legacy = "pattern" in spec and needs_supplement(
                    spec, record["elements"]
                )
                if legacy != ("footprint_verification" in response):
                    raise ValueError(
                        "Provider supplemental footprint verification differs from the published receipt"
                    )
                if legacy:
                    verified = provider_call(
                        resource,
                        runner,
                        "verify-footprints",
                        [str(directory.resolve()), str(request.resolve())],
                    )
                    if response["footprint_verification"] != verified or set(
                        verified
                    ) != set(targets):
                        raise ValueError(
                            "Supplemental footprint measurements differ from the published CAD result"
                        )
                    report["footprint_verification"] = verified
                report.update(completed=completed, remaining=[], readback=record)
                occurrence_definitions(spec, report, row, runner)
                if "row_check" in spec:
                    report["row_measurements"] = record["row_measurements"]
                    report["report_request"] = delivery_report_request(spec, record, directory)
                entry["outcome"] = "completed"
                return report
            if targets is None:
                targets = target_ids(spec)
                report["remaining"] = targets
            if placement:
                owns_result = True
                place_existing(
                    preview,
                    spec,
                    targets,
                    row,
                    resource,
                    directory,
                    catalogue,
                    report,
                    entry,
                    reserve=reserve,
                )
            elif spec.get("action") == "modify" and "rows" in spec:
                from batch_dxf_lines import (
                    apply as resize_lines,
                    METHOD as resize_method,
                )

                if row["name"] != resize_method or row not in spec["routes"]:
                    raise ValueError("No reviewed DXF line-length adapter")
                reserve()
                owns_result = True
                if directory.exists():
                    from operation_catalogue import verify_receipts

                    evidence = read(directory / "evidence.json")
                    if (
                        evidence.get("operation") != "operation.json"
                        or evidence.get("readback") != "readback.json"
                    ):
                        raise ValueError(
                            "Published LINE receipts must name this job's files"
                        )
                    prior = read(directory / "operation.json")
                    if (
                        prior.get("preview_sha256") != digest
                        or prior["result"] != "result.dxf"
                        or prior["source_sha256"] != spec["revision"]
                        or Path(prior["source"]).resolve()
                        != Path(spec["model"]).resolve()
                        or prior["unit"] != spec["model_unit"]
                        or set(prior["expected"]) != set(targets)
                    ):
                        raise ValueError(
                            "Published LINE operation differs from the reviewed request"
                        )
                    verify_receipts(
                        row, resource, directory / "evidence.json", require_change=False
                    )
                else:
                    resize_lines(
                        preview,
                        directory,
                        resource=resource["id"],
                        catalogue_path=catalogue,
                    )
                report.update(
                    completed=targets,
                    remaining=[],
                    readback=read(directory / "readback.json"),
                )
            else:
                if not method.get("sample_request") or "operation" not in spec:
                    raise ValueError("No installed adapter for this method")
                if read(Path(method["sample_request"]))["operation"] != operation:
                    raise ValueError("Sample uses a different writer")
                qualification_digest = verify_job_sample(
                    row, resource, Path(row["readback_file"]), replay=False
                )
                if qualification_digest != row["evidence_sha256"]:
                    raise ValueError("Qualification changed")
                reserve()
                owns_result = True
                receipt = writer(operation)(request, directory, reviewed_bytes=payload)
                if set(measured_ids(receipt["elements"])) != set(targets):
                    raise ValueError(
                        "Readback target IDs differ from the reviewed targets"
                    )
                if "footprint_verification" in receipt:
                    report["footprint_verification"] = receipt.pop(
                        "footprint_verification"
                    )
                report.update(completed=targets, remaining=[], readback=receipt)
            entry["outcome"] = "completed"
            occurrence_definitions(spec, report, row, runner)
            return report
        except InventoryStale:
            raise
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            ImportError,
            RuntimeError,
            subprocess.SubprocessError,
        ) as exc:
            entry["outcome"] = str(exc)
            if (guard and guard.handoff_id) or (owns_result and directory.exists()):
                break  # Preserve the published job for reconciliation by its owning writer.
    report["blocker"] = (
        attempts[-1]["outcome"]
        if attempts
        else "No catalogue method matches " + ", ".join(contract)
    )
    if targets is None and not report["remaining"]:
        try:
            report["remaining"] = target_ids(spec)
        except (ImportError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            report["target_error"] = str(exc)
            report["unresolved_pattern"] = spec["pattern"]
            report["blocker"] += f"; target enumeration: {exc}"
    return report


def deliver_provider(job):
    """Run the exact selected writer with its own delegated effect."""
    stage = job.get("stage")
    directory = Path(job["directory"])
    guard = None
    if stage_required(stage):
        if not isinstance(stage, dict) or not stage.get("parent_handoff_id"):
            raise StageError("A governed provider requires its original parent handoff")
        output = Path(job["output_target"]).resolve()
        if (
            directory != directory.resolve() or directory.name != "result"
            or directory.parent.parent != output.parent
            or not directory.parent.name.startswith(".cad-stage-")
            or directory.parent.stat().st_uid != os.getuid()
            or directory.parent.stat().st_mode & 0o077
        ):
            raise StageError("Governed provider requires the batch staging directory")
        parent = stage_manifest(directory.parent, "parent")
        expected = dict(
            parent["stage"], effect_id=parent["payload"]["child_effect_id"],
            parent_handoff_id=parent["handoff_id"],
        )
        if stage != expected or str(output) != parent["target"]["output_target"]:
            raise StageError("Governed provider differs from its parent batch handoff")
        guard = BatchStage(stage, output, directory.parent)
    payload = job["payload"].encode()
    result = _deliver(
        Path(job["request"]),
        Path(job["catalogue"]),
        directory,
        request_sha256=job["digest"],
        payload=payload,
        selected=job["selected"],
        guard=guard,
    )
    if guard and "blocker" not in result and not result["remaining"]:
        guard.record(Path(job["request"]), payload, result)
    return result


if __name__ == "__main__":
    if sys.argv[1:] == ["verify-footprints"]:
        try:
            directory, request = map(Path, json.load(sys.stdin))
            print(json.dumps(legacy_footprint_verification(directory, request)))
        except (
            ImportError,
            ValueError,
            TypeError,
            KeyError,
            OSError,
            RuntimeError,
        ) as error:
            sys.exit(str(error))
        sys.exit(0)
    if sys.argv[1:] == ["pattern-targets"]:
        try:
            print(json.dumps({"targets": target_ids(json.load(sys.stdin))}))
        except (ImportError, ValueError, TypeError, KeyError) as error:
            sys.exit(str(error))
        sys.exit(0)
    if sys.argv[1:] == ["execute-method"]:
        try:
            job = json.load(sys.stdin)
            result = deliver_provider(job)
            print(json.dumps(result))
        except (
            KeyError,
            ValueError,
            TypeError,
            OSError,
            ImportError,
            RuntimeError,
            StageError,
        ) as error:
            sys.exit(str(error))
        sys.exit(0)
    if sys.argv[1:] == ["verify-sample"]:
        try:
            row, resource, path = json.load(sys.stdin)
            print(
                json.dumps(
                    {
                        "sha256": verify_job_sample(
                            row, resource, Path(path), replay=False
                        )
                    }
                )
            )
        except (
            KeyError,
            ValueError,
            TypeError,
            OSError,
            ImportError,
            RuntimeError,
        ) as error:
            sys.exit(str(error))
        sys.exit(0)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--catalogue", type=Path)
    parser.add_argument("--request-sha256")
    parser.add_argument("--stage-file", type=Path)
    parser.add_argument("--child-effect-id")
    parser.add_argument("--recover-workspace", type=Path)
    args = parser.parse_args()
    try:
        if args.recover_workspace:
            result = recover_delivery(args.request, args.directory, args.recover_workspace)
            print(json.dumps(result, indent=2))
            raise SystemExit(0)
        if not (args.catalogue and args.request_sha256):
            parser.error("--catalogue and --request-sha256 are required for delivery")
        stage = read(args.stage_file) if args.stage_file else None
        if args.stage_file and not isinstance(stage, dict):
            raise StageError("Stage file must contain a JSON object")
        result = deliver(
            args.request,
            args.catalogue,
            args.directory,
            request_sha256=args.request_sha256,
            stage=stage,
            child_effect_id=args.child_effect_id,
        )
    except (KeyError, ValueError, TypeError, OSError, StageError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(2 if "blocker" in result or result["remaining"] else 0)
