"""Read-only operation selection for one component. No provider calls."""

import argparse
import json
import sys
from pathlib import Path

from component_records import (
    load_component_job, purpose_review, readiness, required_visual_observations,
)
from catalogue_candidates import lookup
from job_paths import selected_roots
from model_inventory import InventoryBatch, audit, inventory_roots
from operation_catalogue import load, location
from part_index import read_json
from sculta_ifc_recipe import preview_size


ROUTES = {
    "REUSE_EXISTING_MODEL": "Use the linked component and its recorded checks.",
    "REVIEW_EXISTING_CANDIDATES": "Check candidate identity against the requested part.",
    "SKIP_NON_GEOMETRIC": "Retain the source classification.",
    "LOCATE_COMPLETED_MODEL": "Recover the recorded model before construction.",
    "NEEDS_SOURCE_INPUT": "Resolve the listed questions.",
    "PROVIDER_UNAVAILABLE": "Inspect operation exclusions and catalogue evidence.",
    "GENERATE_FROM_TEMPLATE": "Review the resolved preview and independent checks.",
    "RESUME_INTERRUPTED_JOB": "Verify previous cases with qualification resume.",
    "REVIEW_CONVERSION": "Review the steps and documented information losses.",
    "SELECT_OPERATION": "Check method evidence and current model revision.",
    "SELECT_CONFIGURATION": "Select the exact component configuration.",
}


def plan(request, *, review=None, inventory_batch=None, reviewed_sources=()):
    result = _plan(request, review=review, inventory_batch=inventory_batch, reviewed_sources=reviewed_sources)
    result["summary"] = ROUTES[result["action"]]
    return result


def _plan(request, *, review=None, inventory_batch=None, reviewed_sources=()):
    request_locator = Path(request).absolute()
    request = request_locator.resolve()
    data = read_json(request)
    if review is None:
        review = data.get("review")

    def path(key):
        return request.parent / data[key]

    part = data["id"]
    config = data.get("configuration")
    if inventory_batch is None and "batch" in data:
        inventory_batch = InventoryBatch()
    if inventory_batch is not None:
        inventory_batch.file_digest(request_locator)
    roots = selected_roots(
        project=path("project"),
        cad=path("cad"),
        index=path("index"),
        work_index=path("work_index"),
    )
    report = audit(
        path("index"),
        path("work_index"),
        path("cad"),
        path("project"),
        roots,
        config,
        part,
        batch=inventory_batch,
    )
    (row,) = [r for r in report["components"] if r["part_id"] == part]
    result = dict(
        component=row,
        output=data["output"],
        configuration=config,
        procedure="references/modeling-operation-selection.md",
        exclusions=[],
        questions=[],
        next_command=None,
    )
    action = row["action"]
    if action == "SKIP_NON_GEOMETRIC":
        return dict(result, action=action)
    if config is None and row.get("declared_configurations"):
        return dict(
            result, action="SELECT_CONFIGURATION",
            questions=["Select the exact configuration for each occurrence"],
        )
    active = None
    if inventory_batch is not None and "job" in data:
        inventory_batch.file_digest(path("job"))
    job_record_path = path("job") if "job" in data else None
    job_base_path = job_record_path
    job = None
    if "job" in data and (action == "NEW_MODEL_REQUIRED" or review is not None):
        job, job_base_path = load_component_job(job_record_path)
    if job is not None and (job["part_id"] != part or job.get("configuration") != config):
        raise ValueError("Job component or configuration differs from the request")
    if review is not None:
        review = dict(review)
        review.pop("assessment_cache", None)
        identity = dict(part_id=part, configuration=config, models=sorted(
            {model["sha256"] for model in row["models"]}
        ))
        review = dict(review, component_identity=identity)
        if review["purpose"] == "exact" and job is not None:
            inventory = dict(review["inventory"])
            for feature in job["features"]:
                if feature["required"]:
                    key = feature.get("id", feature["name"])
                    inventory.setdefault(key, dict(
                        dependencies=[key], missing_inventory_entry=True,
                    ))
            review["inventory"] = inventory
        if inventory_batch is not None:
            review = dict(review, assessment_cache=inventory_batch.assessments)
        decision = purpose_review(**review)
        purpose = review["purpose"]
        active = decision["purposes"][purpose]["features"]
        result.update(
            purpose_review=decision, purpose=purpose, feature_inventory=review["inventory"],
            unresolved_checks={
                feature: check for feature, check in decision["purposes"][purpose]["features"].items()
                if check["state"] != "PASS"
            },
        )
    catalogue_path = path("catalogue") if "catalogue" in data else location()
    reviewed_files = [
        request_locator, path("index"), path("work_index"), catalogue_path, location(),
        *map(Path, reviewed_sources), *map(Path, report["linked_inputs"]),
        *(path(name) for name in ("job", "recipe", "template", "conversion", "qualification", "batch") if name in data),
    ]
    if inventory_batch is not None:
        for source in reviewed_files:
            inventory_batch.file_digest(source)
    catalogue_observation = (
        inventory_batch.file_digest(catalogue_path) if inventory_batch is not None else None
    )
    catalogue_cache_key = (
        str(Path(catalogue_path).absolute()),
        catalogue_observation.get("sha256") if catalogue_observation else None,
    )
    try:
        if inventory_batch is not None and catalogue_cache_key in inventory_batch.catalogues:
            catalogue = inventory_batch.catalogues[catalogue_cache_key]
        else:
            catalogue = load(catalogue_path)
            if inventory_batch is not None:
                inventory_batch.catalogues[catalogue_cache_key] = catalogue
    except (OSError, ValueError, TypeError) as error:
        if action == "NEW_MODEL_REQUIRED":
            return dict(
                result, action="PROVIDER_UNAVAILABLE",
                exclusions=[dict(resource=str(catalogue_path), reason=str(error))],
            )
        result["exclusions"].append(dict(resource=str(catalogue_path), reason=str(error)))
        catalogue = dict(resources=[])
    result["catalogues"] = {}
    terms = {part.casefold(), row["part_name"].casefold()}
    for resource in catalogue["resources"]:
        if not any(m.get("probe") == "parts" for m in resource.get("methods", [])):
            continue

        def matches(record):
            return any(
                str(record.get(field, "")).casefold() in terms
                for field in ("id", "name", "designation", "part_number")
            )

        try:
            asset_root = Path(resource["location"])
            reviewed_files.extend(
                asset_root / name for name in ("catalogue.json", "catalogue.sqlite", "catalogue.sqlite-wal")
            )
            if inventory_batch is not None:
                for source in reviewed_files[-3:]:
                    inventory_batch.file_digest(source)
            snapshot = lookup(
                None, asset_root, part, include_record=matches
            )
            for candidate in snapshot["candidates"]:
                if candidate.get("file"):
                    reviewed_files.append(asset_root / candidate["file"])
                variant = candidate.get("variant")
                if isinstance(variant, dict):
                    variant = variant.get("configuration")
                if config is not None and isinstance(variant, str) and variant != config:
                    candidate["configuration_conflict"] = True
            result["catalogues"][resource["id"]] = snapshot
        except (ValueError, KeyError, OSError) as exc:
            result["exclusions"].append(dict(resource=resource["id"], reason=str(exc)))
    if inventory_batch is not None:
        result["inventory_pin"] = inventory_batch.freshness(
            inventory_roots(path("project"), path("cad")), reviewed_files,
        )
    if action == "SKIP_EXISTING_MODEL":
        result["action"] = "REUSE_EXISTING_MODEL"
        result["reusable_evidence"] = row["reusable_checks"]
        if row["recorded_state"] == "DONE" or (
            row["recorded_state"] == "NOT_STARTED" and row["reusable_checks"]
        ):
            result["work_list_update"] = dict(
                part_id=part, part_name=row["part_name"], configuration=config,
                state="DONE", models=row["models"], checks=row["recorded_checks"],
            )
        if not row["reusable_checks"]:
            result["completion_questions"] = ["Locate the geometry completion checks for the current model revision"]
        return result
    if action != "NEW_MODEL_REQUIRED":
        return dict(result, action=action)
    if any(
        not candidate.get("configuration_conflict")
        for snapshot in result["catalogues"].values() for candidate in snapshot["candidates"]
    ):
        return dict(result, action="REVIEW_EXISTING_CANDIDATES")
    if job is None:
        return dict(
            result,
            action="NEEDS_SOURCE_INPUT",
            questions=["Supply the component feature job"],
        )
    ready = readiness(job, roots, job_path=job_base_path, active_features=active)
    visual_observations = required_visual_observations(job, job_path=job_record_path)
    if inventory_batch is not None:
        reviewed_files.extend(Path(item["path"]) for item in ready["source_observations"])
        result["inventory_pin"] = inventory_batch.freshness(
            inventory_roots(path("project"), path("cad")), reviewed_files,
        )
    result.update(readiness=ready, questions=ready["questions"],
                  required_observations=visual_observations)
    if ready["state"] != "SOURCE_READY":
        return dict(
            result,
            action="NEEDS_SOURCE_INPUT" if ready["questions"] else "SKIP_NON_GEOMETRIC",
        )
    options = []
    ranks = {"unchanged": 0, "parameter": 1, "script": 2, "guided": 3}
    methods = {
        (r["id"], m["name"]): m
        for r in catalogue["resources"]
        for m in r.get("methods", [])
    }
    for op in catalogue["operations"]:
        key = op["resource"], op["name"]
        reason = None
        if not op["usable"]:
            reason = op.get("reason", "Unavailable method")
        elif op["output"] != data["output"] or op["input"] != data.get("input"):
            reason = "Input or output differs"
        elif "action" in op and (
            op["action"] != data.get("action")
            or not op.get("readback_verified")
            or not op.get("evidence_sha256")
        ):
            reason = "Action or readback does not match"
        elif "action" in op:
            from operation_catalogue import file_digest

            try:
                if file_digest(op["readback_file"]) != op["evidence_sha256"]:
                    reason = "Readback revision changed"
            except (KeyError, OSError):
                reason = "Missing readback evidence"
        if reason:
            result["exclusions"].append(dict(method=key, reason=reason))
        else:
            rank = ranks[methods.get(key, {}).get("reuse", "script")]
            options.append((rank, op))
    if "recipe" in data and data["output"].casefold() == "ifc":
        preview = preview_size(
            path("recipe").read_bytes(),
            path("template").read_bytes(),
            data["size"],
            base=path("recipe").parent,
        )
        options.append((1, dict(preview_sha256=preview["preview_sha256"])))
    if "conversion" in data:
        try:
            from conversion_routes import plan as conversion_plan
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            try:
                from format_translation.routes import plan as conversion_plan
            finally:
                sys.path.pop(0)
        conversion = conversion_plan(
            read_json(path("conversion")),
            data["connection"],
            data["input"],
            data["output"],
            data["preserve"],
        )
        result["exclusions"].extend(conversion["reasons"])
        if conversion["routes"]:
            options.append((2, conversion))
    if not options:
        return dict(
            result,
            action="PROVIDER_UNAVAILABLE",
            next_command=["operation_catalogue.py", "routes", data["output"]],
        )
    _, operation = min(options, key=lambda pair: pair[0])
    result.update(operation=operation, action="SELECT_OPERATION")
    if "preview_sha256" in operation:
        result.update(
            action="GENERATE_FROM_TEMPLATE",
            procedure="references/sculta-ifc.md",
            next_command=[
                "sculta_ifc_job.py",
                "preview",
                str(path("template")),
                str(path("recipe")),
                data["size"],
            ],
        )
        if "qualification" in data:
            prior = read_json(path("qualification"))
            if prior["result"] != "PASS" and any(
                r["preview_sha256"] == operation["preview_sha256"]
                for r in prior["cases"] + prior.get("pending", [])
            ):
                result.update(
                    action="RESUME_INTERRUPTED_JOB", evidence=str(path("qualification"))
                )
    elif "routes" in operation:
        result.update(
            action="REVIEW_CONVERSION",
            next_command=[
                "routes.py",
                str(path("conversion")),
                "--connection",
                data["connection"],
                "--source",
                data["input"],
                "--target",
                data["output"],
            ]
            + [item for name in data["preserve"] for item in ("--require", name)],
        )
    elif "batch" in data:
        from batch_request import prepare

        batch = read_json(path("batch"))
        if (batch["action"], batch["entity"], batch["output"]) != (
            operation.get("action"),
            operation["input"],
            operation["output"],
        ):
            raise ValueError("Batch contract differs from selected operation")
        result["batch"] = prepare(dict(batch, inventory_pin=result["inventory_pin"]), catalogue).read()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    try:
        print(json.dumps(plan(parser.parse_args().request), indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
