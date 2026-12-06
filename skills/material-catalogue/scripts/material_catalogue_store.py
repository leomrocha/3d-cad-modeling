"""Stage evidence, review immutable revisions and read the private local catalogue index."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

if __package__:
    from .material_catalogue import Catalogue, IndexState, MaterialRecord, PropertyValue, RecordIdentity, RecordIndex, SourceLocator, load_catalogue
    from .material_catalogue_adapters.hannover import extract_hannover
    from .material_catalogue_adapters.modelica import extract_modelica
    from .material_catalogue_download import (
        ArtifactManifest, DownloadError, read_manifest, read_manifest_for_release, resolve_release_observation,
    )
else:
    from material_catalogue import Catalogue, IndexState, MaterialRecord, PropertyValue, RecordIdentity, RecordIndex, SourceLocator, load_catalogue
    from material_catalogue_adapters.hannover import extract_hannover
    from material_catalogue_adapters.modelica import extract_modelica
    from material_catalogue_download import (
        ArtifactManifest, DownloadError, read_manifest, read_manifest_for_release, resolve_release_observation,
    )


_VERSION = 1
_SHA256 = re.compile(r"[0-9a-f]{64}")
_INDEX = "records.sqlite3"
_BACKUP = "records-recovery.sqlite3"
_ADAPTERS = {
    "001": (("brdf-am15g", "brdf-spectral"), "materials"),
    "002": (("solids", "soil"), "base-classes"),
}
_DEPENDENCY_LOCATORS = {
    ("001", "Hannover material metadata"): "materials",
    ("002", "Modelica unit declaration"): "base-classes",
}
_LOCATOR_DIGEST = re.compile(
    r"(?P<filename>.+), (?P<location>lines? [0-9]+(?:–[0-9]+)?(?:, [^,]+)?), SHA-256 (?P<digest>[0-9a-f]{64})"
)
_SCALAR = re.compile(r"[+-]?[ \t]*(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_UNITS = {
    "sr⁻¹": ("inverse_solid_angle", 1),
    "W/(m.K)": ("thermal_conductivity", 1),
    "W/(m·K)": ("thermal_conductivity", 1),
    "kg/m3": ("density", 1),
    "kg/m³": ("density", 1),
    "J/(kg.K)": ("specific_heat_capacity", 1),
    "J/(kg·K)": ("specific_heat_capacity", 1),
    "kJ/(kg.K)": ("specific_heat_capacity", 1000),
    "kJ/(kg·K)": ("specific_heat_capacity", 1000),
}
_PROPERTY_QUANTITIES = {
    "thermal_conductivity": "thermal_conductivity",
    "density": "density",
    "specific_heat_capacity": "specific_heat_capacity",
    "brdf_am15g": "inverse_solid_angle",
    "brdf_spectral": "inverse_solid_angle",
}


class StoreError(ValueError):
    """The selected catalogue evidence or local index could not be used."""


class RevisionConflict(StoreError):
    """The candidate's base revision has changed."""


type _EvidenceRef = tuple[str, str, str | None, str | None, str]
type _ManifestKey = tuple[str, str, str, str | None]


@dataclass(frozen=True)
class Candidate:
    sha256: str
    records: tuple[MaterialRecord, ...]
    diagnostics: tuple[str, ...] = ()
    manifests: tuple[ArtifactManifest, ...] = ()
    base_revisions: tuple[int, ...] | None = None


@dataclass(frozen=True)
class Validation:
    errors: tuple[str, ...]
    findings: tuple[str, ...]


def _private_path(destination: Path, *components: str) -> Path:
    path = destination.resolve().joinpath(".catalogue", *components)
    if path.resolve() != path:
        raise StoreError(f"Local catalogue path uses a symbolic link: {path}")
    return path


def _check_digest(value: str) -> None:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise StoreError(f"Invalid SHA-256: {value!r}")


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _review_evidence(manifests: tuple[ArtifactManifest, ...], diagnostics: tuple[str, ...]) -> str:
    return _json({"manifests": [asdict(manifest) for manifest in manifests], "diagnostics": diagnostics})


def _decode_record(data: dict) -> MaterialRecord:
    if not isinstance(data["values"], list):
        raise StoreError("Record values must use a JSON array")
    values = []
    for value in data["values"]:
        conditions = value.get("conditions", [])
        if not isinstance(conditions, list) or any(
            not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(item, str) for item in pair)
            for pair in conditions
        ):
            raise StoreError("Property conditions must use an array of name and value pairs")
        values.append(PropertyValue(**{
            **value,
            "source_locator": SourceLocator(**value["source_locator"]),
            "conditions": tuple(tuple(pair) for pair in conditions),
        }))
    return MaterialRecord(
        identity=RecordIdentity(**data["identity"]),
        material=data["material"],
        grade=data.get("grade"),
        values=tuple(values),
    )


def candidate_path(destination: Path, sha256: str) -> Path:
    """Return the private file path for exact candidate evidence."""
    _check_digest(sha256)
    return _private_path(destination, "candidates", f"{sha256}.json")


def _stage(
    destination: Path, records: tuple[MaterialRecord, ...], diagnostics: tuple[str, ...] = (),
    manifests: tuple[ArtifactManifest, ...] = (), *, base_revisions: tuple[int, ...],
) -> Candidate:
    data = _json({
        "version": _VERSION, "records": [asdict(record) for record in records],
        "diagnostics": diagnostics, "manifests": [asdict(manifest) for manifest in manifests],
        "base_revisions": base_revisions,
    }).encode("utf-8")
    sha256 = hashlib.sha256(data).hexdigest()
    path = candidate_path(destination, sha256)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.read_bytes() != data:
                    raise StoreError(f"Staged candidate {sha256} has different contents. See {path}.")
        finally:
            temporary.unlink(missing_ok=True)
    return Candidate(sha256, records, diagnostics, manifests, base_revisions)


def _verified_manifest(
    catalogue: Catalogue, destination: Path, source_id: str, resource_id: str, sha256: str,
    *, dependency_release: str | None = None,
) -> ArtifactManifest:
    if catalogue.get_resource(source_id, resource_id) is None:
        raise StoreError(f"Unknown catalogue resource {source_id}/{resource_id}")
    manifest = read_manifest(destination=destination, source_id=source_id, resource_id=resource_id, sha256=sha256)
    if _nonempty(dependency_release) and manifest.release != dependency_release:
        return resolve_release_observation(destination, manifest, dependency_release) or manifest
    return manifest


def _resolve_original(
    catalogue: Catalogue, destination: Path, source_id: str, resources: tuple[str, ...],
    sha256: str | None, *, selection_flag: str, matching_release: str | None = None,
) -> ArtifactManifest:
    if sha256 is not None:
        _check_digest(sha256)
    automatic_release = matching_release if sha256 is None else None
    matches = []
    rejected = []
    for resource_id in resources:
        folder = _private_path(destination, "manifests", source_id, resource_id)
        paths = sorted(folder.glob("*.json")) if sha256 is None else (folder / f"{sha256}.json",)
        for path in paths:
            if not path.exists():
                continue
            try:
                if automatic_release is not None:
                    if catalogue.get_resource(source_id, resource_id) is None:
                        raise StoreError(f"Unknown catalogue resource {source_id}/{resource_id}")
                    manifest = read_manifest_for_release(
                        destination=destination, source_id=source_id, resource_id=resource_id,
                        sha256=path.stem, release=automatic_release,
                    )
                else:
                    manifest = _verified_manifest(
                        catalogue, destination, source_id, resource_id, path.stem, dependency_release=matching_release,
                    )
            except (DownloadError, StoreError) as exc:
                rejected.append(f"{resource_id}/{path.stem}: {exc}")
                continue
            if manifest is None:
                continue
            if matching_release is None or manifest.release == matching_release:
                matches.append(manifest)
            elif sha256 is not None:
                rejected.append(f"{resource_id}/{path.stem}: release {manifest.release!r}, expected {matching_release!r}.")
    resources_label = ", ".join(f"{source_id}/{resource}" for resource in resources)
    if matching_release is not None:
        resources_label += f" at release {matching_release!r}"
    if rejected:
        selection = f" Select a verified manifest with {selection_flag}." if matches else ""
        raise StoreError(f"Cannot resolve {resources_label}. " + " ".join(rejected) + selection)
    if len(matches) == 1:
        return matches[0]
    if not matches:
        detail = f" with SHA-256 {sha256}" if sha256 else ""
        raise StoreError(f"No verified local manifest for {resources_label}{detail}. Register the required original first.")
    selections = ", ".join(f"{manifest.resource_id}/{manifest.sha256}" for manifest in matches)
    raise StoreError(f"Multiple local manifests match {resources_label}: {selections}. Select with {selection_flag}.")


def extract_candidate(
    catalogue: Catalogue, destination: Path, *, source_id: str, artifact_sha256: str,
    resource_id: str | None = None, dependency_sha256: str | None = None,
) -> Candidate:
    if source_id not in _ADAPTERS:
        raise StoreError(f"Source {source_id} has no local extraction adapter")
    resources, dependency = _ADAPTERS[source_id]
    if resource_id is not None:
        if resource_id not in resources:
            raise StoreError(f"Source {source_id} cannot extract resource {resource_id}. Supported resources: {', '.join(resources)}.")
        resources = (resource_id,)
    original = _resolve_original(catalogue, destination, source_id, resources, artifact_sha256, selection_flag="--resource")
    if not _nonempty(original.release):
        raise StoreError(f"Registered artifact {source_id}/{original.resource_id} requires a publisher release for extraction.")
    support = _resolve_original(
        catalogue, destination, source_id, (dependency,), dependency_sha256,
        selection_flag="--dependency", matching_release=original.release,
    )
    if source_id == "001":
        records, diagnostics = extract_hannover(destination=destination, materials=support, measurements=original)
    else:
        records, diagnostics = extract_modelica(destination=destination, material=original, base_classes=support)
    manifests = original, support
    # Capture bases first. A review racing the replay lookup then either supplies
    # an accepted match or makes a newly staged candidate stale.
    bases = _candidate_bases(destination, records)
    if any(bases):
        reviewed = _reviewed_extraction(destination, records, diagnostics, manifests)
        if reviewed is not None:
            return reviewed
    return _stage(destination, records, diagnostics, manifests, base_revisions=bases)


def _reviewed_extraction(
    destination: Path, records: tuple[MaterialRecord, ...], diagnostics: tuple[str, ...],
    manifests: tuple[ArtifactManifest, ...],
) -> Candidate | None:
    """Find an accepted candidate with exactly the same extraction payload."""
    key = _record_key(records[0].identity)
    path = _private_path(destination, _INDEX)
    try:
        with closing(_open_readonly(path)) as connection:
            rows = connection.execute(
                "SELECT candidate_sha256 FROM records JOIN reviews ON candidate_sha256 = sha256"
                " WHERE source_id = ? AND release = ? AND resource_id = ? AND record_id = ? AND evidence = ?"
                " ORDER BY revision",
                (*key, _review_evidence(manifests, diagnostics)),
            )
            for sha256, in rows:
                candidate = read_candidate(destination, sha256)
                if (candidate.records, candidate.diagnostics, candidate.manifests) == (records, diagnostics, manifests):
                    return candidate
    except sqlite3.Error as exc:
        raise StoreError(f"Cannot check earlier extraction reviews: {exc}") from exc
    return None


def stage_manual_candidate(
    destination: Path, source_id: str, file: Path, *, catalogue: Catalogue | None = None,
) -> Candidate:
    """Stage one or more MaterialRecord objects and snapshot their registered evidence."""
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        records = tuple(_decode_record(item) for item in (data if isinstance(data, list) else (data,)))
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise StoreError(f"Cannot read manual MaterialRecord JSON {file}: {exc}") from exc
    if any(record.identity.source_id != source_id for record in records):
        raise StoreError(f"Manual entries must identify selected source {source_id}")
    catalogue = catalogue if catalogue is not None else load_catalogue()
    bases = _candidate_bases(destination, records, manual=True)
    manifests = {}
    for record in records:
        identity = record.identity
        if not _nonempty(identity.resource_id) or not _nonempty(identity.release):
            continue
        for value in record.values:
            try:
                references = tuple(_evidence_refs(identity, value))
            except StoreError:
                # Validation reports malformed locators beside their observations.
                continue
            for resource_id, digest, _, _, _ in references:
                key = identity.source_id, resource_id, digest, identity.release
                if key not in manifests:
                    try:
                        dependency_release = identity.release if resource_id != identity.resource_id else None
                        manifests[key] = _verified_manifest(
                            catalogue, destination, identity.source_id, resource_id, digest,
                            dependency_release=dependency_release,
                        )
                    except (DownloadError, StoreError):
                        # Validation reports missing evidence beside its observation.
                        manifests[key] = None
    for record, base in zip(records, bases, strict=True):
        inherited, _ = _carried_dependencies(destination, record, base)
        manifests.update(inherited)
    return _stage(
        destination, records, manifests=tuple(item for item in manifests.values() if item is not None),
        base_revisions=bases,
    )


def read_candidate(destination: Path, sha256: str) -> Candidate:
    path = candidate_path(destination, sha256)
    try:
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha256:
            raise StoreError(f"Candidate contents do not match SHA-256 {sha256}")
        payload = json.loads(data)
        if payload["version"] != _VERSION:
            raise StoreError(f"Unsupported candidate format version {payload['version']}")
        bases = payload.get("base_revisions")
        if bases is not None and (
            not isinstance(bases, list) or len(bases) != len(payload["records"])
            or any(type(base) is not int or base < 0 for base in bases)
        ):
            raise StoreError("Candidate contains invalid base revisions")
        return Candidate(
            sha256, tuple(_decode_record(row) for row in payload["records"]),
            tuple(payload["diagnostics"]), tuple(ArtifactManifest(**row) for row in payload["manifests"]),
            tuple(bases) if bases is not None else None,
        )
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise StoreError(f"Cannot read candidate {sha256} at {path}: {exc}") from exc


def _nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _record_key(identity: RecordIdentity) -> tuple[str, str, str, str]:
    return identity.source_id, identity.release, identity.resource_id, identity.source_record_id


def _candidate_bases(
    destination: Path, records: tuple[MaterialRecord, ...], *, manual: bool = False,
) -> tuple[int, ...]:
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


@contextmanager
def _write_lock(destination: Path) -> Iterator[None]:
    path = _private_path(destination, "records-writer.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Recovery replaces the index file, so writes and recovery lock a separate file.
    with closing(sqlite3.connect(path, timeout=30)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        yield


def _check_schema_version(connection: sqlite3.Connection, schema: str = "main") -> None:
    version, = connection.execute(f"PRAGMA {schema}.user_version").fetchone()
    if version != _VERSION:
        raise StoreError(f"Unsupported local index schema version {version}")


def _check_database(connection: sqlite3.Connection) -> None:
    _check_schema_version(connection)
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise StoreError("SQLite integrity check failed")


def _initialize(connection: sqlite3.Connection, schema: str) -> None:
    connection.execute(f"""
        CREATE TABLE {schema}.reviews (
            sha256 TEXT PRIMARY KEY NOT NULL,
            reviewed_at TEXT NOT NULL,
            reason TEXT NOT NULL,
            evidence TEXT NOT NULL,
            records_sha256 TEXT NOT NULL
        )
    """)
    connection.execute(f"""
        CREATE TABLE {schema}.records (
            source_id TEXT NOT NULL,
            release TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            record_id TEXT NOT NULL,
            revision INTEGER NOT NULL CHECK (revision > 0),
            supersedes INTEGER,
            candidate_sha256 TEXT NOT NULL REFERENCES reviews(sha256),
            payload TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            PRIMARY KEY (source_id, release, resource_id, record_id, revision),
            FOREIGN KEY (source_id, release, resource_id, record_id, supersedes)
                REFERENCES records(source_id, release, resource_id, record_id, revision)
        )
    """)
    connection.execute(f"PRAGMA {schema}.user_version = {_VERSION}")


def _open_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)


def _record_from_row(
    source: str, release: str, resource: str, record_id: str, revision: int, payload: bytes, digest: bytes,
) -> MaterialRecord:
    if hashlib.sha256(payload).hexdigest().encode("ascii") != digest:
        raise StoreError("Stored record payload SHA-256 differs from its recorded digest")
    record = _decode_record(json.loads(payload.decode("utf-8")))
    if record.identity != RecordIdentity(source, release, resource, record_id, revision):
        raise StoreError("Stored record payload identity differs from its indexed identity")
    if not _nonempty(record.material) or (record.grade is not None and not _nonempty(record.grade)):
        raise StoreError("Stored record material or grade is invalid")
    if any(not _nonempty(value.property_id) or not _nonempty(value.property_name) for value in record.values):
        raise StoreError("Stored record property name or ID is invalid")
    return record


def _select_records(
    connection: sqlite3.Connection, *, source_id: str | None = None, resource_id: str | None = None,
    release: str | None = None, record_id: str | None = None, revision: int | None = None,
    candidate_sha256: str | None = None, diagnostics: list[str] | None = None,
    source_ids: set[str] | None = None, schema: str = "main",
) -> tuple[MaterialRecord, ...]:
    filters = []
    values = []
    for field, value in (
        ("source_id", source_id), ("resource_id", resource_id), ("release", release),
        ("record_id", record_id), ("revision", revision), ("candidate_sha256", candidate_sha256),
    ):
        if value is not None:
            filters.append(f"current.{field} = ?")
            values.append(value)
    if revision is None and candidate_sha256 is None:
        filters.append(f"""
            NOT EXISTS (
                SELECT 1 FROM {schema}.records AS newer
                WHERE newer.source_id = current.source_id AND newer.release = current.release
                    AND newer.resource_id = current.resource_id AND newer.record_id = current.record_id
                    AND newer.revision > current.revision
            )
        """)
    where = " WHERE " + " AND ".join(filters) if filters else ""
    rows = connection.execute(
        "SELECT source_id, release, resource_id, record_id, revision, CAST(payload AS BLOB),"
        f" CAST(payload_sha256 AS BLOB) FROM {schema}.records AS current"
        + where + " ORDER BY source_id, release, resource_id, record_id, revision",
        values,
    )
    records = []
    for row in rows:
        if source_ids is not None:
            source_ids.add(row[0])
        try:
            records.append(_record_from_row(*row))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            source, source_release, resource, source_record, record_revision = row[:5]
            message = (
                f"Source {source}, release {source_release}, resource {resource}, "
                f"record {source_record}, revision {record_revision} is unavailable. {exc}"
            )
            if diagnostics is None:
                raise StoreError(message) from exc
            diagnostics.append(message)
    return tuple(records)


def read_record_index(
    destination: Path | None, *, source_id: str | None = None, resource_id: str | None = None,
    release: str | None = None, record_id: str | None = None, revision: int | None = None,
) -> RecordIndex:
    """Read selected revisions and source status without creating or changing files."""
    if destination is None:
        return RecordIndex(IndexState.UNINDEXED)
    try:
        path = _private_path(destination, _INDEX)
        try:
            path.stat()
        except FileNotFoundError:
            try:
                _private_path(destination, _BACKUP).stat()
            except FileNotFoundError:
                return RecordIndex(IndexState.UNINDEXED)
            return RecordIndex(IndexState.UNAVAILABLE)
        with closing(_open_readonly(path)) as connection:
            connection.execute("BEGIN")
            _check_schema_version(connection)
            diagnostics = []
            source_ids = set()
            records = _select_records(
                connection, source_id=source_id, resource_id=resource_id, release=release,
                record_id=record_id, revision=revision, diagnostics=diagnostics, source_ids=source_ids,
            )
            if source_id is not None and not source_ids and connection.execute(
                "SELECT 1 FROM records WHERE source_id = ? LIMIT 1", (source_id,),
            ).fetchone():
                source_ids.add(source_id)
        return RecordIndex(IndexState.AVAILABLE, records, frozenset(source_ids), tuple(diagnostics))
    except (sqlite3.Error, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError):
        return RecordIndex(IndexState.UNAVAILABLE)


def _latest_revision(
    connection: sqlite3.Connection, key: tuple[str, str, str, str], schema: str = "main",
) -> tuple[int, str, str] | None:
    return connection.execute(
        f"SELECT revision, candidate_sha256, payload_sha256 FROM {schema}.records"
        " WHERE source_id = ? AND release = ? AND resource_id = ? AND record_id = ?"
        " ORDER BY revision DESC LIMIT 1",
        key,
    ).fetchone()


def _append_reviews(connection: sqlite3.Connection, candidate: Candidate, reason: str) -> tuple[MaterialRecord, ...]:
    existing = connection.execute("SELECT * FROM main.reviews WHERE sha256 = ?", (candidate.sha256,)).fetchone()
    replica = connection.execute("SELECT * FROM recovery.reviews WHERE sha256 = ?", (candidate.sha256,)).fetchone()
    if existing != replica:
        raise StoreError("Primary and recovery indexes differ for this candidate review. Run recover-index.")
    new_records = []
    rows = []
    bases = candidate.base_revisions or (0,) * len(candidate.records)
    for record, base in zip(candidate.records, bases, strict=True):
        key = _record_key(record.identity)
        if existing is not None:
            selectors = dict(
                source_id=key[0], release=key[1], resource_id=key[2], record_id=key[3],
                revision=base + 1, candidate_sha256=candidate.sha256,
            )
            reviewed = _select_records(connection, **selectors)
            if not reviewed or reviewed != _select_records(connection, schema="recovery", **selectors):
                raise StoreError(
                    f"Primary or recovery index has incomplete or changed reviewed records for {'/'.join(key)}. "
                    "Run recover-index."
                )
            new_records.extend(reviewed)
            continue
        latest = _latest_revision(connection, key)
        if latest != _latest_revision(connection, key, "recovery"):
            raise StoreError(
                f"Primary and recovery indexes differ for the latest reviewed revision of {'/'.join(key)}. "
                "Run recover-index."
            )
        previous = latest[0] if latest is not None else None
        if (previous or 0) != base:
            raise RevisionConflict(
                f"Revision conflict for {'/'.join(key)}: candidate based on revision {base}, "
                f"latest reviewed revision is {previous or 0}. Review the latest record and stage a new correction."
            )
        identity = replace(record.identity, revision=(previous or 0) + 1)
        reviewed_record = replace(record, identity=identity)
        payload = _json(asdict(reviewed_record))
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        rows.append((*key, identity.revision, previous, candidate.sha256, payload, digest))
        new_records.append(reviewed_record)
    if existing is not None:
        return tuple(sorted(new_records, key=lambda record: _record_key(record.identity)))
    evidence = _review_evidence(candidate.manifests, candidate.diagnostics)
    membership = _membership_sha256([(*row[:6], row[-1]) for row in rows])
    review_row = (candidate.sha256, datetime.now(timezone.utc).isoformat(), reason, evidence, membership)
    for schema in ("main", "recovery"):
        connection.execute(f"INSERT INTO {schema}.reviews VALUES (?, ?, ?, ?, ?)", review_row)
        connection.executemany(f"INSERT INTO {schema}.records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return tuple(new_records)


def _membership_sha256(entries: list[tuple]) -> str:
    return hashlib.sha256(_json(sorted(entries)).encode("utf-8")).hexdigest()


def _index_history(connection: sqlite3.Connection, schema: str = "main") -> frozenset[tuple[str, ...]]:
    reviews = frozenset(connection.execute(f"SELECT * FROM {schema}.reviews"))
    members: dict[str, list[tuple]] = {review[0]: [] for review in reviews}
    if connection.execute(f"PRAGMA {schema}.foreign_key_check").fetchone() is not None:
        raise StoreError(f"The {schema} index has missing review or predecessor rows")
    rows = connection.execute(f"""
        SELECT source_id, release, resource_id, record_id, revision, supersedes, candidate_sha256,
               CAST(payload AS BLOB), CAST(payload_sha256 AS BLOB)
        FROM {schema}.records
    """)
    for row in rows:
        source, release, resource, record_id, revision, supersedes, candidate_digest, payload, digest = row
        _record_from_row(source, release, resource, record_id, revision, payload, digest)
        if supersedes != (revision - 1 or None):
            raise StoreError(f"Invalid predecessor for {source}/{resource}/{record_id} revision {revision}")
        members[candidate_digest].append((*row[:6], digest.decode("ascii")))
    for sha256, _reviewed_at, _reason, _evidence, expected in reviews:
        if not members[sha256] or _membership_sha256(members[sha256]) != expected:
            raise StoreError(f"The {schema} index has incomplete or changed record membership for candidate {sha256}")
    return reviews


def review_candidate(catalogue: Catalogue, destination: Path, sha256: str, reason: str) -> tuple[MaterialRecord, ...]:
    if not _nonempty(reason):
        raise StoreError("Review requires a reason")
    candidate = read_candidate(destination, sha256)
    validation = validate_candidate(catalogue, destination, candidate)
    if validation.errors:
        raise StoreError("Candidate validation failed:\n" + "\n".join(validation.errors))
    with _write_lock(destination):
        path = _private_path(destination, _INDEX)
        backup = _private_path(destination, _BACKUP)
        for copy in (path, backup):
            _settle_journal(copy)
        primary_established = path.exists() and path.stat().st_size > 0
        backup_established = backup.exists() and backup.stat().st_size > 0
        if not primary_established and backup_established:
            raise StoreError("Primary index unavailable. Run recover-index before reviewing the candidate.")
        if primary_established and not backup_established:
            _copy_database(path, backup)
        try:
            with closing(sqlite3.connect(path)) as connection, connection:
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("ATTACH DATABASE ? AS recovery", (str(backup),))
                # Both databases participate in SQLite's disk-backed atomic commit.
                for schema in ("main", "recovery"):
                    mode, = connection.execute(f"PRAGMA {schema}.journal_mode = DELETE").fetchone()
                    if mode != "delete":
                        raise StoreError(f"Cannot set rollback journal mode on {schema} catalogue index")
                    connection.execute(f"PRAGMA {schema}.synchronous = FULL")
                connection.execute("BEGIN IMMEDIATE")
                for schema in ("main", "recovery"):
                    if primary_established:
                        _check_schema_version(connection, schema)
                    else:
                        _initialize(connection, schema)
                return _append_reviews(connection, candidate, reason)
        except RevisionConflict:
            raise
        except (sqlite3.Error, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise StoreError(f"Catalogue review could not update the index. Retry or run recover-index. {exc}") from exc


def _copy_database(source: Path, destination: Path) -> None:
    with NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with closing(_open_readonly(source)) as original, closing(sqlite3.connect(temporary)) as copy:
            original.execute("BEGIN")
            _check_database(original)
            original.backup(copy)
            _check_database(copy)
            if not _index_history(copy):
                raise StoreError("No reviewed records to recover")
        journal = destination.with_name(destination.name + "-journal")
        if journal.exists():
            # A corrupt database can leave a journal SQLite cannot replay. Preserve it
            # separately so it cannot be applied to the restored database.
            os.replace(journal, temporary.with_name(temporary.name + "-previous-journal"))
        os.replace(temporary, destination)
    except (sqlite3.Error, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise StoreError(f"Cannot restore catalogue database from {source}: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)


def _settle_journal(path: Path) -> None:
    if not path.with_name(path.name + "-journal").exists():
        return
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True)) as connection:
            connection.execute("PRAGMA schema_version").fetchone()
    except sqlite3.Error:
        # A corrupt copy remains a recovery target rather than a recovery source.
        return


def _recovery_history(path: Path) -> frozenset[tuple[str, ...]] | None:
    try:
        with closing(_open_readonly(path)) as connection:
            connection.execute("BEGIN")
            _check_database(connection)
            return _index_history(connection) or None
    except (sqlite3.Error, OSError, KeyError, TypeError, ValueError, AttributeError):
        return None


def recover_record_index(destination: Path) -> Path:
    """Repair the primary index or refresh its recovery copy from a valid primary."""
    with _write_lock(destination):
        path = _private_path(destination, _INDEX)
        backup = _private_path(destination, _BACKUP)
        for copy in (path, backup):
            _settle_journal(copy)
        primary_history = _recovery_history(path)
        backup_history = _recovery_history(backup)
        if primary_history is None and backup_history is None:
            raise StoreError(f"No valid reviewed index is available at {path} or {backup}")
        if primary_history is None or backup_history is not None and primary_history < backup_history:
            _copy_database(backup, path)
            return path
        if backup_history is not None and not backup_history <= primary_history:
            raise StoreError("Primary and recovery indexes have divergent review histories. Both copies were kept.")
        _copy_database(path, backup)
        return backup
