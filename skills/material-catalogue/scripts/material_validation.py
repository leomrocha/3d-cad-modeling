"""Material validation operations."""
from __future__ import annotations
from contextlib import closing
import json
import math
import re
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING
from collections.abc import Iterator
if TYPE_CHECKING:
    from .material_catalogue_store import (
        MaterialRecord, RecordIdentity, PropertyValue, _EvidenceRef, _ManifestKey,
        ArtifactManifest, Catalogue, Candidate, Validation,
    )


def _nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _candidate_bases(
    destination: Path, records: tuple[MaterialRecord, ...], *, manual: bool = False,
) -> tuple[int, ...]:
    if __package__:
        from .material_catalogue_store import StoreError, _INDEX, _check_schema_version, _latest_revision, _open_readonly, _private_path, _record_key
    else:
        from material_catalogue_store import StoreError, _INDEX, _check_schema_version, _latest_revision, _open_readonly, _private_path, _record_key
    keys = [_record_key(record.identity) for record in records]
    latest = {}
    if keys:
        try:
            path = _private_path(destination, _INDEX)
            with closing(_open_readonly(path)) as connection:
                connection.execute("BEGIN")
                _check_schema_version(connection)
                for key in dict.fromkeys(key for key in keys if all(map(_nonempty, key))):
                    tip = _latest_revision(connection, key)
                    if tip is not None:
                        latest[key] = tip[0]
        except (sqlite3.Error, OSError, StoreError, RuntimeError):
            # As for an unavailable index, staging can still retain the candidate.
            latest.clear()
    bases = []
    for record, key in zip(records, keys, strict=True):
        revision = latest.get(key, 0) if all(map(_nonempty, key)) else 0
        if revision and manual and type(record.identity.revision) is int and record.identity.revision > 0:
            revision = record.identity.revision
        bases.append(revision)
    return tuple(bases)


def _evidence_refs(
    identity: RecordIdentity, value: PropertyValue,
) -> Iterator[_EvidenceRef]:
    if __package__:
        from .material_catalogue_store import StoreError, _DEPENDENCY_LOCATORS, _LOCATOR_DIGEST
    else:
        from material_catalogue_store import StoreError, _DEPENDENCY_LOCATORS, _LOCATOR_DIGEST
    locator = value.source_locator
    if _nonempty(locator.artifact_sha256):
        yield identity.resource_id, locator.artifact_sha256, locator.filename, locator.url, locator.location
    for name, location in value.conditions:
        resource = _DEPENDENCY_LOCATORS.get((identity.source_id, name))
        if resource:
            parts = re.split(r"(?<=[a-f0-9]{64}); ", location) if resource == "materials" else (location,)
            for part in parts:
                match = _LOCATOR_DIGEST.fullmatch(part)
                if match is None:
                    raise StoreError(f"{name} requires an original filename, source locator and SHA-256.")
                yield resource, match["digest"], match["filename"], None, match["location"]


def _carried_dependencies(
    destination: Path, record: MaterialRecord, base: int,
) -> tuple[dict[_ManifestKey, ArtifactManifest], dict[int, tuple[_EvidenceRef, ...]]]:
    """Find dependency pins from accepted evidence for observations carried into a correction."""
    if __package__:
        from .material_catalogue_store import ArtifactManifest, StoreError, _ADAPTERS, _INDEX, _open_readonly, _private_path, _record_from_row, _record_key
    else:
        from material_catalogue_store import ArtifactManifest, StoreError, _ADAPTERS, _INDEX, _open_readonly, _private_path, _record_from_row, _record_key
    identity = record.identity
    resources, dependency = _ADAPTERS.get(identity.source_id, ((), ""))
    if not base or identity.resource_id not in resources:
        return {}, {}
    path = _private_path(destination, _INDEX)
    if not path.is_file():
        return {}, {}
    manifests = {}
    by_digest = {}
    by_location = {}
    try:
        with closing(_open_readonly(path)) as connection:
            rows = connection.execute(
                "SELECT revision, CAST(payload AS BLOB), CAST(payload_sha256 AS BLOB), evidence"
                " FROM records JOIN reviews ON candidate_sha256 = sha256"
                " WHERE source_id = ? AND release = ? AND resource_id = ? AND record_id = ? AND revision <= ?"
                " ORDER BY revision DESC",
                (*_record_key(identity), base),
            )
            for revision, payload, digest, evidence in rows:
                predecessor = _record_from_row(*_record_key(identity), revision, payload, digest)
                for value in predecessor.values:
                    prior = tuple(ref for ref in _evidence_refs(identity, value) if ref[0] == dependency)
                    locator = value.source_locator
                    if prior and _nonempty(locator.artifact_sha256):
                        by_digest.setdefault((value.property_id, locator.artifact_sha256), prior)
                        by_location.setdefault((value.property_id, locator.location), prior)
                for row in json.loads(evidence)["manifests"]:
                    manifest = ArtifactManifest(**row)
                    if (manifest.source_id, manifest.resource_id, manifest.release) == (
                        identity.source_id, dependency, identity.release,
                    ):
                        manifests.setdefault((identity.source_id, dependency, manifest.sha256, manifest.release), manifest)
    except (sqlite3.Error, OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise StoreError(f"Cannot read dependency evidence for {'/'.join(_record_key(identity))}: {exc}") from exc
    required = {}
    for index, value in enumerate(record.values):
        locator = value.source_locator
        if not _nonempty(value.property_id):
            continue
        if _nonempty(locator.artifact_sha256):
            prior = by_digest.get((value.property_id, locator.artifact_sha256))
        elif _nonempty(locator.location):
            prior = by_location.get((value.property_id, locator.location))
        else:
            prior = None
        if prior:
            required[index] = prior
    keys = {
        (identity.source_id, resource, digest, identity.release)
        for refs in required.values() for resource, digest, _, _, _ in refs
    }
    return {key: manifest for key, manifest in manifests.items() if key in keys}, required


def _conversion_matches(value: PropertyValue) -> bool:
    if __package__:
        from .material_catalogue_store import _PROPERTY_QUANTITIES, _SCALAR, _UNITS
    else:
        from material_catalogue_store import _PROPERTY_QUANTITIES, _SCALAR, _UNITS
    literal = value.original_value.strip()
    if not _SCALAR.fullmatch(literal) or value.evidence_status == "unavailable":
        return False
    original_unit = _UNITS.get(value.original_unit)
    converted_unit = _UNITS.get(value.normalized_unit)
    quantity = _PROPERTY_QUANTITIES.get(value.property_id) if _nonempty(value.property_id) else None
    if quantity is not None and (
        original_unit is None or converted_unit is None or original_unit[0] != quantity or converted_unit[0] != quantity
    ):
        return False
    ratio = 1
    if original_unit and converted_unit and original_unit[0] == converted_unit[0]:
        ratio = original_unit[1] / converted_unit[1]
    elif value.original_unit != value.normalized_unit:
        return False
    original = float(literal.replace(" ", "").replace("\t", ""))
    try:
        expected = original * ratio
        return math.isfinite(expected) and math.isclose(value.normalized_value, expected, rel_tol=1e-12)
    except OverflowError:
        return False


def _validate_evidence(
    identity: RecordIdentity, value: PropertyValue, manifests: dict[_ManifestKey, ArtifactManifest],
    required: tuple[_EvidenceRef, ...],
) -> Iterator[str]:
    if __package__:
        from .material_catalogue_store import StoreError, _ADAPTERS, _DEPENDENCY_LOCATORS
    else:
        from material_catalogue_store import StoreError, _ADAPTERS, _DEPENDENCY_LOCATORS
    locator = value.source_locator
    conditions = dict(value.conditions)
    if locator.artifact_sha256 is None and any(
        (identity.source_id, name) in _DEPENDENCY_LOCATORS for name in conditions
    ):
        yield "an adapter dependency locator requires a local original SHA-256."
    if locator.artifact_sha256 is None and not _nonempty(locator.publication_title):
        yield "manual entries require a publication title."
    elif locator.artifact_sha256 is not None and not _nonempty(locator.artifact_sha256):
        yield "a local source locator requires a SHA-256."
    if (
        identity.source_id == "002" and identity.resource_id in _ADAPTERS["002"][0]
        and locator.artifact_sha256 is not None and _nonempty(value.original_unit)
        and ("Modelica base record" in conditions or value.evidence_status.startswith("library-default"))
        and "Modelica unit declaration" not in conditions
    ):
        yield "a Modelica library unit requires the BaseClasses declaration locator."
    try:
        references = tuple(_evidence_refs(identity, value))
        if any(ref not in references for ref in required):
            yield "carried observation requires its reviewed adapter dependency locator."
        for resource, digest, filename, url, _ in dict.fromkeys((*references, *required)):
            manifest = manifests.get((identity.source_id, resource, digest, identity.release))
            if manifest is None:
                yield f"no verified staged original for {resource}/{digest}."
            elif manifest.original_filename != filename or (
                resource == identity.resource_id and manifest.publisher_url != url
            ):
                yield f"property provenance differs from the {resource}/{digest} manifest."
    except StoreError as exc:
        yield str(exc)


def validate_candidate(catalogue: Catalogue, destination: Path, candidate: Candidate) -> Validation:
    if __package__:
        from .material_catalogue_store import DownloadError, StoreError, Validation, _ADAPTERS, _json, _record_key, _verified_manifest
    else:
        from material_catalogue_store import DownloadError, StoreError, Validation, _ADAPTERS, _json, _record_key, _verified_manifest
    errors = []
    findings = list(candidate.diagnostics)
    if not candidate.records:
        errors.append("Candidate contains no material records.")
    manifests = {}
    for manifest in candidate.manifests:
        try:
            _, dependency = _ADAPTERS.get(manifest.source_id, ((), ""))
            dependency_release = manifest.release if manifest.resource_id == dependency else None
            current = _verified_manifest(
                catalogue, destination, manifest.source_id, manifest.resource_id, manifest.sha256,
                dependency_release=dependency_release,
            )
            if current != manifest:
                errors.append(f"Manifest metadata changed for {manifest.resource_id}/{manifest.sha256}.")
            else:
                manifests[(current.source_id, current.resource_id, current.sha256, current.release)] = current
        except (DownloadError, StoreError) as exc:
            errors.append(str(exc))
    seen = set()
    bases = candidate.base_revisions or (0,) * len(candidate.records)
    for record, base in zip(candidate.records, bases, strict=True):
        identity = record.identity
        key = _record_key(identity)
        prefix = "/".join(map(str, key))
        if not all(map(_nonempty, key)) or not _nonempty(record.material):
            errors.append(f"{prefix}: record identity and material must be nonempty strings.")
            continue
        if key in seen:
            errors.append(f"{prefix}: duplicate record identity in the candidate.")
        seen.add(key)
        source = catalogue.get_source(identity.source_id)
        resource = catalogue.get_resource(identity.source_id, identity.resource_id)
        if source is None or resource is None:
            errors.append(f"{prefix}: source or resource absent from the source directory.")
        if type(identity.revision) is not int or identity.revision < 1 or (not base and identity.revision != 1):
            errors.append(f"{prefix}: use revision 1 for a new record or the reviewed base revision for a correction.")
        if record.grade is not None and not _nonempty(record.grade):
            errors.append(f"{prefix}: grade must be a nonempty string when supplied.")
        if not record.values:
            findings.append(f"{prefix}: no property values supplied.")
        try:
            inherited, required = _carried_dependencies(destination, record, base)
        except StoreError as exc:
            errors.append(str(exc))
            continue
        for manifest_key, snapshot in inherited.items():
            if manifests.get(manifest_key) != snapshot:
                errors.append(f"{prefix}: reviewed adapter dependency changed for {snapshot.resource_id}/{snapshot.sha256}.")
        properties_seen = set()
        for index, value in enumerate(record.values):
            property_label = f"{prefix}/{value.property_id}"
            locator = value.source_locator
            if not all(map(_nonempty, (value.property_id, value.property_name, value.evidence_status, locator.location))):
                errors.append(f"{property_label}: property ID, name, evidence status and exact source locator are required.")
            fields_valid = all(item is None or isinstance(item, str) for item in (
                value.original_value, value.original_unit, locator.filename, locator.artifact_sha256,
                locator.publication_title, locator.url, locator.location,
            ))
            conditions_valid = all(len(pair) == 2 and all(isinstance(item, str) for item in pair)
                                   for pair in value.conditions)
            if not fields_valid:
                errors.append(f"{property_label}: original value, unit and provenance fields must use strings.")
            if not conditions_valid:
                errors.append(f"{property_label}: conditions must contain name and value strings.")
            if fields_valid and conditions_valid and _nonempty(value.evidence_status):
                errors.extend(f"{property_label}: {error}" for error in
                              _validate_evidence(identity, value, manifests, required.get(index, ())))
            normalized = value.normalized_value
            if normalized is not None or value.normalized_unit is not None:
                if (
                    type(normalized) not in (int, float) or (type(normalized) is float and not math.isfinite(normalized))
                    or not _nonempty(value.normalized_unit) or not _nonempty(value.original_unit)
                    or not _nonempty(value.original_value)
                ):
                    errors.append(f"{property_label}: a normalized value requires a finite number, unit and original value and unit.")
                elif not _conversion_matches(value):
                    errors.append(f"{property_label}: normalized value does not match the original scalar and supported units.")
            if not _nonempty(value.original_unit) or not _nonempty(value.original_value):
                findings.append(f"{property_label}: original value or unit unavailable at {locator.location}.")
            fingerprint = _json((value.property_id, value.conditions))
            if fingerprint in properties_seen:
                findings.append(f"{property_label}: multiple observations share conditions. Review source locators.")
            properties_seen.add(fingerprint)
    return Validation(tuple(errors), tuple(findings))
