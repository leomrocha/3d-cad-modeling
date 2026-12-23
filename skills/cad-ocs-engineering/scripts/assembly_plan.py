#!/usr/bin/env python3
"""Read assembly evidence and select the next check for the requested decision."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from model_plan import plan as component_plan
from model_inventory import InventoryBatch
from component_records import feature_state, scoped_features
from part_index import read_json
from drawing_review import select_observation


PRIORITIES = {"contradiction": 0, "shared_datum": 1, "local": 2}
STAGE_FIELDS = {
    "project", "route_id", "route_revision", "stage_id",
    "artifact_revision", "authorization_event_id",
}
COMPONENT_OPERATIONS = {
    "SELECT_OPERATION", "GENERATE_FROM_TEMPLATE", "RESUME_INTERRUPTED_JOB", "REVIEW_CONVERSION",
}
ATTEMPT_FIELDS = (
    "state", "request_id", "input_sha256", "prerequisite_pins",
    "operation_revision", "observation_sha256", "observation",
    "observation_result",
)


def retained_attempt(attempt):
    """Keep only recovery identity or the observation needed for retry selection."""
    if attempt.get("state") in ("RUNNING", "UNCERTAIN"):
        return {key: attempt[key] for key in ("state", "request_id") if key in attempt}
    return {key: attempt[key] for key in ATTEMPT_FIELDS if key in attempt}


def occurrence_path(value):
    if not isinstance(value, list) or not value or any(
        not isinstance(item, str) or not item.strip() or "/" in item for item in value
    ):
        raise ValueError("Occurrence paths require a list of occurrence IDs")
    return tuple(value)


def feature_key(entry):
    feature = entry["feature"]
    if not isinstance(feature, str) or not feature.strip():
        raise ValueError("Feature ID must be text")
    return occurrence_path(entry["occurrence_path"]), feature


def placement_record(entry):
    placement = entry["placement"]
    if not isinstance(placement, dict) or not all(key in placement for key in ("unit", "origin", "axes", "pose")):
        raise ValueError("Placement requires units, origin, axes and pose")
    if not isinstance(placement["unit"], str) or not placement["unit"].strip() or not placement["pose"]:
        raise ValueError("Placement requires a unit and a pose identity")
    axes = placement["axes"]
    if not isinstance(axes, list) or len(axes) != 3:
        raise ValueError("Placement axes require three XYZ vectors")
    for vector in [placement["origin"], *axes]:
        if not isinstance(vector, list) or len(vector) != 3 or any(
            type(value) not in (int, float) or not math.isfinite(value) for value in vector
        ):
            raise ValueError("Placement origin and axes require finite XYZ coordinates")
    state = entry["geometry_state"]
    if state not in ("nominal", "actual"):
        raise ValueError("Occurrence geometry state must be nominal or actual")
    return dict(placement, geometry_state=state)


def blockers(nodes):
    """Return observation prerequisites and their transitive dependents."""
    reverse = {key: set() for key in nodes}
    for key, node in nodes.items():
        for prerequisite in node["prerequisite_keys"]:
            if prerequisite in reverse:
                reverse[prerequisite].add(key)

    def downstream(key, visiting):
        if key in visiting:
            raise ValueError("Feature prerequisite cycle at " + repr(key))
        if key not in dependents:
            all_dependents = reverse[key].copy()
            for item in reverse[key]:
                all_dependents.update(downstream(item, visiting | {key}))
            dependents[key] = all_dependents
        return dependents[key]

    dependents = {}
    for key in nodes:
        downstream(key, set())
    return dependents


def previous_observations(previous, stage_ref, purpose):
    """Index matching checks and observation attempts by stable occurrence identity."""
    prior_stage = previous.get("stage") if isinstance(previous, dict) else None
    if not isinstance(prior_stage, dict) or prior_stage.get("stage_ref") != stage_ref:
        return {}
    if prior_stage.get("purpose") != purpose:
        return {}
    indexed = {}
    for occurrence in previous.get("occurrences", []):
        if not isinstance(occurrence, dict) or not isinstance(occurrence.get("occurrence_path"), list):
            continue
        key = tuple(occurrence["occurrence_path"]), occurrence.get("identity_sha256")
        if key in indexed:
            raise ValueError("Previous assembly plan contains duplicate occurrence identities")
        result = {}
        checks = occurrence.get("checks", {})
        if not isinstance(checks, dict):
            continue
        for feature, node in checks.items():
            assessment = node.get("assessment", {}) if isinstance(node, dict) else {}
            check = assessment.get("check")
            if (assessment.get("state") == "PASS" and isinstance(check, dict)
                    and check.get("input_sha256") == assessment.get("input_sha256")
                    and check.get("prerequisite_pins", []) == node.get("prerequisite_pins", [])):
                result[feature] = check
        histories = {}
        for feature, node in checks.items():
            if not isinstance(node, dict):
                continue
            history = node.get("observation_attempts", [])
            if isinstance(history, list):
                histories[feature] = [
                    retained_attempt(attempt)
                    for attempt in history
                    if isinstance(attempt, dict)
                ]
        indexed[key] = dict(checks=result, attempts=histories)
    return indexed


def _occurrence_identity(stage_ref, purpose, entry, path):
    identity = dict(stage_ref=stage_ref, purpose=purpose, path=list(path),
                    component_request=entry["component_request"], domain=entry["domain"],
                    placement=placement_record(entry), representation=entry["representation"],
                    revisions=entry["revisions"], feature_ids=entry.get("feature_ids"))
    encoded = json.dumps(identity, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def next_operation(node, component, attempt):
    row = node["assessment"]
    if attempt and attempt.get("state") in ("UNCERTAIN", "RUNNING"):
        if not attempt.get("request_id"):
            raise ValueError("Uncertain or running operation requires the original request ID")
        return {"operation": "recover original operation", "request_id": attempt["request_id"]}
    if row["state"] != "OPEN":
        return None
    if ("observation_request" not in node and attempt
            and attempt.get("input_sha256") == row["input_sha256"]
            and attempt.get("prerequisite_pins", []) == node["prerequisite_pins"]):
        node["stop_reason"] = "previous attempt requires new evidence"
        return None
    if node["unresolved_prerequisites"]:
        node["stop_reason"] = "resolve feature prerequisites"
        return None
    spec = node["source_feature"]
    if row.get("reason") in {
        "required job feature missing from occurrence inventory",
        "requires a discipline assessment of the stack or geometric zone",
    } and not row.get("discipline_procedure"):
        node["stop_reason"] = row["reason"]
        return None
    if component["action"] != "REUSE_EXISTING_MODEL":
        if component["action"] in COMPONENT_OPERATIONS:
            return dict(operation=component["action"], component_operation=component.get("operation"))
        node["stop_reason"] = component["summary"]
        return None
    operation = row.get("next_observation") or row.get("discipline_procedure")
    if row.get("reason") in {
        "missing source or dependency", "missing applicable tolerance record",
        "tolerance characteristic or unit differs from the source inventory",
        "select the applicable nominal or surveyed dimension",
    } or (row.get("reason") or "").startswith("tolerance "):
        node["stop_reason"] = row["reason"]
        return None
    if "observation_request" in node:
        try:
            return next_observation(node)
        except (ValueError, KeyError, TypeError) as error:
            node["stop_reason"] = "invalid observation evidence"
            node["observation_issue"] = str(error)
            return None
    if row.get("reason") == "requires a discipline assessment of the stack or geometric zone":
        if not operation:
            node["stop_reason"] = row["reason"]
            return None
    elif row.get("reason") == "incomplete representation":
        node["required_representation"] = "detailed"
        operation = spec.get("revision_operation")
    if not operation:
        operation = spec.get("operation") if row.get("reason") != "incomplete representation" else None
    if not operation:
        node["stop_reason"] = row.get("reason", "missing observation procedure")
        return None
    return dict(operation=operation)


def next_observation(node):
    """Select an applicable observation whose evidence has not been assessed."""
    request = node["observation_request"]
    revision = request["operation_revision"]
    if not isinstance(revision, str) or not revision.strip():
        raise ValueError("Supply the observation operation revision")
    def observation_digest(attempt):
        digest = attempt.get("observation_sha256")
        if not isinstance(digest, str):
            observation = attempt.get("observation")
            digest = observation.get("observation_sha256") if isinstance(observation, dict) else None
        return digest if isinstance(digest, str) else None

    current = [attempt for attempt in node["observation_attempts"]
               if attempt.get("input_sha256") == node["assessment"]["input_sha256"]
               and attempt.get("operation_revision") == revision
               and attempt.get("prerequisite_pins", []) == node["prerequisite_pins"]]
    if any(attempt.get("observation_result") == "OBSCURED" and observation_digest(attempt) is None
           for attempt in current):
        node["stop_reason"] = "previous obscured observation is missing its observation identity"
        return None
    previously_obscured = {
        observation_digest(attempt)
        for attempt in current if attempt.get("observation_result") == "OBSCURED"
        and observation_digest(attempt) is not None
    }
    current_digests = {observation_digest(attempt) for attempt in current}
    observations = []
    for candidate in request["candidates"]:
        candidate = candidate if isinstance(candidate, dict) else {}
        try:
            evidence = {key: candidate[key] for key in (
                "view", "kind", "source_revision", "unit", "reference_axes", "visibility_evidence",
                "independent_reference", "registration",
            )}
            visibility = candidate["visibility"]
            if not isinstance(visibility, dict):
                raise ValueError("Visibility must be an object")
            evidence["visibility"] = {
                boundary: visibility.get(boundary, "unobserved")
                for boundary in sorted(set(request["boundaries"]))
            }
            digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, allow_nan=False).encode()).hexdigest()
            observations.append(dict(
                candidate, observation_sha256=digest, previously_assessed=digest in current_digests,
                observed_occluded=candidate.get("observed_occluded", False)
                or digest in previously_obscured,
            ))
        except (ValueError, KeyError, TypeError, OverflowError) as error:
            observations.append(dict(candidate, _selection_error=str(error)))
    review = select_observation(boundaries=request["boundaries"], candidates=observations, unit=node["unit"])
    node["observation_review"] = review
    selected = review["selected"]
    if selected is None:
        source_revisions = sorted({candidate["source_revision"] for candidate in review["candidates"]
                                   if isinstance(candidate.get("source_revision"), str)})
        node["stop_reason"] = (
            "no eligible observation for feature " + node["feature"]
            + "; source revisions " + ", ".join(source_revisions)
            + "; unresolved boundaries " + ", ".join(review["boundaries"])
        )
        return None
    return dict(operation="assess observation", observation=selected,
                operation_revision=revision, observation_sha256=selected["observation_sha256"])


def check_prerequisites(nodes):
    """Require current prerequisite receipts before reusing a dependent receipt."""
    visited = set()

    def check(key):
        if key in visited:
            return
        node = nodes[key]
        pending, pins = [], []
        for parent, feature in node["prerequisite_keys"]:
            prerequisite = parent, feature
            ref = dict(occurrence_path=list(parent), feature=feature)
            if prerequisite in nodes:
                check(prerequisite)
                row = nodes[prerequisite]["assessment"]
                if row["state"] == "PASS":
                    receipt = json.dumps(row["check"], sort_keys=True, allow_nan=False)
                    pins.append(dict(ref, receipt_sha256=hashlib.sha256(receipt.encode()).hexdigest()))
                    continue
            pending.append(ref)
        node["unresolved_prerequisites"] = pending
        node["prerequisite_pins"] = pins
        assessment = node["assessment"]
        if node["prerequisite_keys"] and assessment["state"] in ("PASS", "FAIL") and (
            pending or assessment["check"].get("prerequisite_pins") != pins
        ):
            assessment.update(state="OPEN", reason="missing or stale prerequisite receipt")
            assessment.pop("check")
            assessment.pop("comparison", None)
            assessment.pop("geometry_action", None)
        visited.add(key)

    for key in nodes:
        check(key)


def occurrence_scope(entries, purpose):
    """Include transitive prerequisites in each occurrence before component readiness."""
    required = {}
    pending = []
    for path, entry in entries.items():
        active, _ = scoped_features(
            entry["inventory"], purpose, entry.get("feature_ids"), allow_empty=True,
        )
        required[path] = set()
        pending.extend((path, feature) for feature in active)
    while pending:
        path, feature = pending.pop()
        if path not in entries or feature not in entries[path]["inventory"] or feature in required[path]:
            continue
        required[path].add(feature)
        spec = entries[path]["inventory"][feature]
        pending.extend(feature_key(ref) for ref in spec.get("prerequisites", []))
    return required


def physical_decision(stage, decision, request_directory, occurrences, *, contradiction_reason=None):
    """Select a read-only CAD review only for an explicitly requested outcome."""
    from cad_review import PHYSICAL_OPERATIONS

    outcome = decision["outcome"]
    if outcome not in PHYSICAL_OPERATIONS:
        raise ValueError("Select fit, clash-list, motion, check-order or find-order")
    result = dict(operation=outcome, full_order_trials=0)
    if stage["status"] == "BLOCKED":
        return dict(result, state="BLOCKED", reason="stage eligibility blocks physical review")
    if contradiction_reason:
        return dict(result, state="BLOCKED", reason=contradiction_reason)
    if stage["purpose"] == "spatial" and outcome in ("check-order", "find-order"):
        return dict(result, state="OPEN", reason="assembly order requires an interface or exact purpose")
    if outcome in ("check-order", "find-order"):
        active = {(path, feature): row["assessment"]["state"]
                  for path, occurrence in occurrences.items()
                  for feature, row in occurrence["checks"].items()}
        requested = decision.get("required_features")
        relevant = [feature_key(entry) for entry in requested] if requested is not None else sorted(active)
        open_checks = [dict(occurrence_path=list(path), feature=feature,
                            state=active.get((path, feature), "MISSING"))
                       for path, feature in relevant if active.get((path, feature)) != "PASS"]
        if not relevant or open_checks:
            return dict(result, state="OPEN", reason="physical order requires verified interface evidence",
                        unresolved_features=open_checks)
    inputs = decision.get("inputs")
    if not isinstance(inputs, dict):
        return dict(result, state="OPEN", reason="supply the physical review inputs")
    # STEP evidence paths in an assembly request are relative to its directory.
    inputs = json.loads(json.dumps(inputs, allow_nan=False))
    geometry = inputs.get("job", inputs).get("occurrences", {})
    for row in geometry.values():
        if isinstance(row.get("step"), dict) and row["step"].get("path"):
            row["step"]["path"] = str(request_directory / row["step"]["path"])
    return dict(result, state="ELIGIBLE", request=dict(operation=outcome, inputs=inputs))


def plan(request):
    """Recompute the eligible observations from the current revision and check receipts."""
    locator = Path(request).absolute()
    request = locator.resolve()
    inventory_batch = InventoryBatch()
    inventory_batch.file_digest(locator)
    data = read_json(request)
    stage = data["stage"]
    if not isinstance(stage["stage_ref"], dict) or set(stage["stage_ref"]) != STAGE_FIELDS or not all(stage["stage_ref"].values()):
        raise ValueError("Supply the selected stage reference")
    if stage["status"] not in ("ELIGIBLE", "BLOCKED"):
        raise ValueError("Use the stage eligibility result from the project")
    purpose = stage["purpose"]
    if purpose not in ("spatial", "interface", "exact"):
        raise ValueError("Specify spatial, interface or exact purpose")
    if not isinstance(data["occurrences"], list) or not data["occurrences"]:
        raise ValueError("Supply the affected component occurrences")
    previous = data.get("previous_plan")
    if previous is not None and not isinstance(previous, dict):
        raise ValueError("Previous assembly plan must be a JSON object")
    previous_checks = previous_observations(previous, stage["stage_ref"], purpose)

    entries = {}
    for entry in data["occurrences"]:
        path = occurrence_path(entry["path"])
        if path in entries:
            raise ValueError("Duplicate occurrence path")
        entries[path] = entry
    required = occurrence_scope(entries, purpose)
    occurrences, nodes, attempts = {}, {}, {}
    for path, entry in entries.items():
        placement = placement_record(entry)
        checks = dict(entry.get("checks", {}))
        supplied = dict(checks.get(purpose, {}))
        checks[purpose] = supplied
        explicit = entry.get("checks", {}).get(purpose, {})
        identity = _occurrence_identity(stage["stage_ref"], purpose, entry, path)
        prior_for_occurrence = previous_checks.get((path, identity), {})
        for feature, check in prior_for_occurrence.get("checks", {}).items():
            if feature not in explicit:
                supplied[feature] = check
        component = component_plan(request.parent / entry["component_request"],
                                   inventory_batch=inventory_batch, reviewed_sources=(locator,), review=dict(
            occurrence="/".join(path), domain=entry["domain"], placement=placement,
            representation=entry["representation"], inventory=entry["inventory"],
            revisions=entry["revisions"], checks=checks, purpose=purpose,
            feature_ids=entry.get("feature_ids"), prerequisite_ids=sorted(required[path]),
            allow_empty=True,
        ))
        prior = {}
        previous_for_occurrence = prior_for_occurrence.get("attempts", {})
        explicit_attempts = entry.get("attempts", [])
        if not isinstance(explicit_attempts, list):
            raise ValueError("Observation attempts must be a list")
        for attempt in explicit_attempts:
            if (not isinstance(attempt, dict) or not isinstance(attempt.get("feature"), str)
                    or not attempt["feature"].strip() or not isinstance(attempt.get("state"), str)):
                raise ValueError("Each observation attempt requires a feature and state")
        explicit_resolutions = {
            (row["feature"], row["request_id"])
            for row in explicit_attempts
            if row.get("request_id") and row.get("state") not in ("RUNNING", "UNCERTAIN")
        }
        combined_attempts = []
        for feature, history in previous_for_occurrence.items():
            for attempt in history:
                if (attempt.get("state") in ("RUNNING", "UNCERTAIN")
                        and (feature, attempt.get("request_id")) in explicit_resolutions):
                    continue
                combined_attempts.append(dict(attempt, feature=feature))
        combined_attempts.extend(explicit_attempts)
        deduplicated = []
        seen_attempts = set()
        for attempt in combined_attempts:
            key = attempt["feature"], json.dumps(retained_attempt(attempt), sort_keys=True, allow_nan=False)
            if key not in seen_attempts:
                deduplicated.append(attempt)
                seen_attempts.add(key)
        for attempt in deduplicated:
            history = prior.setdefault(attempt["feature"], [])
            if (history and attempt["feature"] not in entry.get("observations", {})
                    and not history[-1].get("observation_sha256")):
                raise ValueError("Supply the latest attempt for each feature")
            if history and history[-1].get("state") in ("RUNNING", "UNCERTAIN"):
                raise ValueError("Resolve the original observation request before recording another attempt")
            history.append(attempt)
        review = component.get("purpose_review", {})
        occurrences[path] = dict(
            occurrence_path=list(path), placement=placement, component=component,
            identity_sha256=identity,
            omitted_features=review.get("omitted_features", {}),
            reusable_evidence={}, checks={}, next_operation=None,
        )
        for feature, assessment in review.get("purposes", {}).get(purpose, {}).get("features", {}).items():
            spec = component["feature_inventory"][feature]
            priority = spec.get("priority", "local")
            if priority not in PRIORITIES:
                raise ValueError("Feature priority must be contradiction, shared_datum or local")
            key = path, feature
            history = prior.get(feature, [])
            attempts[key] = history[-1] if history else None
            nodes[key] = dict(
                occurrence_path=list(path), feature=feature, assessment=assessment,
                source_feature=spec, priority=priority,
                prerequisite_keys=[feature_key(ref) for ref in spec.get("prerequisites", [])],
                observation_attempts=history,
            )
            if feature in entry.get("observations", {}):
                nodes[key].update(observation_request=entry["observations"][feature], unit=placement["unit"],
                                  observation_attempts=history)
            for previous in reversed(history):
                if previous.get("last_valid_result") is not None:
                    nodes[key]["last_valid_result"] = previous["last_valid_result"]
                    break
    dependents = blockers(nodes)
    check_prerequisites(nodes)
    eligible = []
    contradiction = any(
        node["assessment"]["state"] == "FAIL" and node["priority"] == "contradiction"
        for node in nodes.values()
    )
    stop_on_failure = stage.get("stop_on_contradiction") is True
    for key, node in sorted(nodes.items()):
        path, feature = key
        occurrence = occurrences[path]
        node.pop("prerequisite_keys")
        if node["assessment"]["state"] == "PASS" and not node["unresolved_prerequisites"]:
            occurrence["reusable_evidence"][feature] = node["assessment"]["check"]
        if stage["status"] == "BLOCKED":
            node["stop_reason"] = "stage eligibility blocks scheduling"
        elif contradiction and stop_on_failure:
            node["stop_reason"] = "verified contradiction settles the decision"
        else:
            operation = next_operation(node, occurrence["component"], attempts[key])
            if operation is not None:
                open_dependents = sum(nodes[item]["assessment"]["state"] == "OPEN" for item in dependents[key])
                rank = (PRIORITIES[node["priority"]], -open_dependents, path, feature)
                next_check = dict(operation, occurrence_path=list(path), feature=feature,
                                  input_sha256=node["assessment"]["input_sha256"],
                                  prerequisite_pins=node["prerequisite_pins"])
                if "inventory_pin" in occurrence["component"]:
                    next_check["inventory_pin"] = occurrence["component"]["inventory_pin"]
                eligible.append((rank, next_check))
        node["observation_attempts"] = [
            retained_attempt(attempt)
            for attempt in node["observation_attempts"]
        ]
        if not node["observation_attempts"]:
            node.pop("observation_attempts")
        occurrence["checks"][feature] = node
    ordered = [operation for _, operation in sorted(eligible)]
    for operation in ordered:
        occurrence = occurrences[tuple(operation["occurrence_path"])]
        if occurrence["next_operation"] is None:
            occurrence["next_operation"] = operation
    for occurrence in occurrences.values():
        rows = list(occurrence["checks"].values())
        component = occurrence["component"]
        if "purpose_review" in component:
            review = component["purpose_review"]["purposes"][purpose]
            review["state"] = feature_state(review["features"])
            component["unresolved_checks"] = {
                feature: row for feature, row in review["features"].items()
                if row["state"] != "PASS"
            }
        if occurrence["next_operation"] is not None:
            occurrence["stop_reason"] = None
        elif not rows:
            occurrence["stop_reason"] = occurrence["component"]["summary"]
        elif any(row.get("unresolved_prerequisites") or row["assessment"]["state"] == "OPEN" for row in rows):
            occurrence["stop_reason"] = "unresolved observation or prerequisite"
        else:
            occurrence["stop_reason"] = "requested feature evidence suffices"
    stop_reason = None
    if stage["status"] == "BLOCKED":
        stop_reason = "stage eligibility blocks scheduling"
    elif contradiction and stop_on_failure:
        stop_reason = "verified contradiction settles the decision"
    elif not ordered:
        stop_reason = (
            "unresolved observation or prerequisite" if any(
                row["stop_reason"] != "requested feature evidence suffices" for row in occurrences.values()
            ) else "requested evidence suffices"
        )
    result = dict(
        stage=stage, occurrences=[occurrences[key] for key in sorted(occurrences)],
        next_operation=ordered[0] if ordered else None, stop_reason=stop_reason,
        inventory_work=dict(scans=inventory_batch.scans, audits=len(inventory_batch.audits)),
    )
    if "physical_decision" in data:
        result["physical_decision"] = physical_decision(
            stage, data["physical_decision"], request.parent, occurrences,
            contradiction_reason=stop_reason if contradiction and stop_on_failure else None,
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    try:
        print(json.dumps(plan(parser.parse_args().request), indent=2, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
