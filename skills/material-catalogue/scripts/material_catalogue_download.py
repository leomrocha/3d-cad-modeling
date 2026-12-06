"""Acquire one selected materials catalogue resource on the local computer."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from enum import StrEnum
from http.client import HTTPException
from itertools import count
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from typing import BinaryIO
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from .material_catalogue import Resource, Route
else:
    from material_catalogue import Resource, Route


_CHUNK_SIZE = 64 * 1024
_RESPONSE_HEADERS = (
    "Content-Disposition", "Content-Encoding", "Content-Length", "Content-Type",
    "ETag", "Last-Modified",
)
_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class AcquisitionStatus(StrEnum):
    REGISTERED = "registered"
    CONFLICT = "conflict"
    UNREGISTERED = "unregistered"


class DownloadError(Exception):
    """The selected resource could not be acquired or verified."""


class RouteUnavailable(DownloadError):
    def __init__(self, resource: Resource, reason: str):
        self.resource = resource
        procedure = f" Manual procedure: {resource.manual_procedure}" if resource.manual_procedure else ""
        super().__init__(f"{reason}. Publisher access: {resource.url}.{procedure}")


@dataclass(frozen=True)
class AcquisitionResult:
    status: AcquisitionStatus
    path: Path
    sha256: str
    manifest_path: Path | None
    message: str | None


@dataclass(frozen=True)
class ArtifactManifest:
    source_id: str
    release: str | None
    resource_id: str
    original_filename: str
    publisher_url: str
    local_path: str
    sha256: str
    size_bytes: int
    checksum_algorithm: str | None
    checksum: str | None
    acquired_at: str
    acquisition: str
    response_url: str | None = None
    response_headers: dict[str, str] | None = None
    conflict: str | None = None


def _validate_id(identifier: str) -> None:
    if len(identifier) > 80 or not _ID.fullmatch(identifier):
        raise DownloadError(f"Invalid catalogue identifier: {identifier!r}")


def _check_selection(source_id: str, release: str | None, resource: Resource) -> None:
    _validate_id(source_id)
    _validate_id(resource.id)
    if resource.release is not None and resource.release != release:
        raise DownloadError(
            f"The supplied resource {source_id}/{resource.id} at {resource.url} records release "
            f"{resource.release!r}. Supply the publisher URL and file metadata for release {release!r}."
        )


def _safe_filename(original_filename: str, fallback: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", original_filename).strip(" .")
    if not name or PureWindowsPath(name).is_reserved():
        name = fallback
    # Leave space for the digest used when a filename is already occupied.
    if len(name.encode("utf-8")) > 165:
        suffix = Path(name).suffix
        if len(suffix.encode("utf-8")) > 20:
            suffix = ""
        stem = name.removesuffix(suffix)
        name = stem.encode("utf-8")[:165 - len(suffix.encode("utf-8"))].decode("utf-8", "ignore") + suffix
    return name


def _confined(destination: Path, path: Path) -> Path:
    if not path.is_relative_to(destination) or path.resolve() != path:
        raise DownloadError(f"Path leaves the catalogue folder or uses a symbolic link: {path}")
    return path


def _record_path(destination: Path, kind: str, source_id: str, resource_id: str, key: str) -> Path:
    return _confined(destination, destination / ".catalogue" / kind / source_id / resource_id / f"{key}.json")


def _checksum(resource: Resource):
    algorithm, expected = resource.checksum_algorithm, resource.checksum
    if algorithm is None and expected is None:
        return None
    if algorithm is None or expected is None:
        raise DownloadError("Publisher checksum requires an algorithm and a digest")
    try:
        checksum = hashlib.new(algorithm, usedforsecurity=False)
    except ValueError as exc:
        raise DownloadError(f"Unsupported publisher checksum algorithm: {algorithm}") from exc
    if len(expected) != checksum.digest_size * 2 or not re.fullmatch(r"[a-fA-F0-9]+", expected):
        raise DownloadError(f"Invalid publisher {algorithm} checksum: {expected!r}")
    return checksum


def _inspect(stream: BinaryIO, resource: Resource | None = None, output: BinaryIO | None = None):
    sha256 = hashlib.sha256()
    checksum = _checksum(resource) if resource else None
    count = 0
    while chunk := stream.read(_CHUNK_SIZE):
        if output is not None:
            output.write(chunk)
        count += len(chunk)
        sha256.update(chunk)
        if checksum is not None:
            checksum.update(chunk)
    if checksum is not None:
        expected = resource.checksum.lower()
        if checksum.hexdigest() != expected:
            raise DownloadError(
                f"Publisher {resource.checksum_algorithm} checksum mismatch for {resource.id}: "
                f"expected {expected}, received {checksum.hexdigest()}; local SHA-256 {sha256.hexdigest()}"
            )
    return sha256.hexdigest(), count


def _inspect_file(path: Path, resource: Resource | None = None):
    if not stat.S_ISREG(path.stat().st_mode):
        raise DownloadError(f"Expected a regular original file: {path}")
    with path.open("rb") as stream:
        return _inspect(stream, resource)


@contextmanager
def _temporary_file(directory: Path, prefix: str):
    with NamedTemporaryFile(dir=directory, prefix=prefix, delete=False) as temp:
        try:
            yield temp
        finally:
            try:
                temp.close()
            finally:
                Path(temp.name).unlink(missing_ok=True)


def _atomic_json(path: Path, record: dict) -> bool:
    """Publish a complete file exclusively, returning false if the name exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _temporary_file(path.parent, ".record-") as temp:
        temp.write((json.dumps(record, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode())
        temp.flush()
        os.fsync(temp.fileno())
        temp.close()
        try:
            os.link(temp.name, path)
        except FileExistsError:
            return False
    return True


def resolve_original_path(destination: Path, manifest: ArtifactManifest) -> Path:
    """Resolve the stored path without changing its manifest representation."""
    destination = destination.resolve()
    if not manifest.local_path:
        raise DownloadError("Catalogue manifest does not record an original path")
    path = Path(manifest.local_path)
    if path.is_absolute() and not path.is_relative_to(destination):
        raise DownloadError(f"Legacy absolute original path is outside the catalogue folder: {path}")
    return _confined(destination, destination / path)


def _load_manifest_metadata(path: Path, source_id: str, resource_id: str, sha256: str) -> ArtifactManifest:
    try:
        if not path.is_file():
            raise DownloadError(f"Manifest is missing or is not a regular file: {path}")
        manifest = ArtifactManifest(**json.loads(path.read_text(encoding="utf-8")))
        if (manifest.source_id, manifest.resource_id, manifest.sha256) != (source_id, resource_id, sha256):
            raise DownloadError(f"Manifest identity does not match {source_id}/{resource_id}/{sha256}")
    except (OSError, TypeError, ValueError) as exc:
        raise DownloadError(f"Cannot read catalogue manifest {path}: {exc}") from exc
    return manifest


def _verify_manifest_original(path: Path, destination: Path, manifest: ArtifactManifest) -> None:
    try:
        original = resolve_original_path(destination, manifest)
        if _inspect_file(original) != (manifest.sha256, manifest.size_bytes):
            raise DownloadError(f"Original SHA-256 or size differs from the manifest: {original}")
    except (OSError, TypeError, ValueError) as exc:
        raise DownloadError(f"Cannot read catalogue manifest {path}: {exc}") from exc


def _load_manifest(path: Path, destination: Path, source_id: str, resource_id: str, sha256: str,
                   *, pending: bool = False) -> ArtifactManifest:
    manifest = _load_manifest_metadata(path, source_id, resource_id, sha256)
    if not (pending and manifest.local_path == ""):
        _verify_manifest_original(path, destination, manifest)
    return manifest


def _manifest_path(destination: Path, source_id: str, resource_id: str, sha256: str) -> Path:
    _validate_id(source_id)
    _validate_id(resource_id)
    if not _SHA256.fullmatch(sha256):
        raise DownloadError(f"Invalid local SHA-256: {sha256!r}")
    return _record_path(destination, "manifests", source_id, resource_id, sha256)


def read_manifest(*, destination: Path, source_id: str, resource_id: str, sha256: str) -> ArtifactManifest:
    """Verify the original bytes and return the manifest with its stored local path."""
    destination = destination.resolve()
    path = _manifest_path(destination, source_id, resource_id, sha256)
    return _load_manifest(path, destination, source_id, resource_id, sha256)


def _save_file(temp: Path, destination: Path, name: str, sha256: str) -> tuple[Path, str | None]:
    target = destination / name
    message = None
    candidate = target
    for attempt in count(1):
        try:
            os.link(temp, candidate)
        except FileExistsError:
            if not candidate.is_symlink() and candidate.is_file() and _inspect_file(candidate)[0] == sha256:
                return candidate, message
            message = f"Filename {name!r} is already occupied. Saved under a name containing SHA-256."
            serial = "" if attempt == 1 else f"-{attempt}"
            candidate = destination / f"{target.stem}-{sha256}{serial}{target.suffix}"
        else:
            return candidate, message


def _release_path(destination: Path, manifest: ArtifactManifest, release: str) -> Path:
    key = hashlib.sha256(release.encode("utf-8")).hexdigest()
    return _record_path(destination, "releases", manifest.source_id, manifest.resource_id, key)


def _read_release(marker: Path, release: str) -> dict:
    try:
        if not marker.is_file():
            raise DownloadError(f"Invalid catalogue release record: {marker}")
        record = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DownloadError(f"Cannot read catalogue release record {marker}: {exc}") from exc
    if not isinstance(record, dict) or record.get("release") != release:
        raise DownloadError(f"Invalid catalogue release record: {marker}")
    sha256 = record.get("sha256")
    if not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
        raise DownloadError(f"Invalid catalogue release record: {marker}")
    return record


def resolve_release_observation(
    destination: Path, manifest: ArtifactManifest, release: str,
) -> ArtifactManifest | None:
    """Find publisher evidence for the manifest digest at the requested release."""
    marker = _release_path(destination.resolve(), manifest, release)
    if not marker.exists():
        return None
    observation = _read_release(marker, release)
    if observation["sha256"] != manifest.sha256:
        return None
    url, observed_at = observation.get("publisher_url"), observation.get("observed_at")
    if not all(isinstance(value, str) and value.strip() for value in (url, observed_at)):
        raise DownloadError(f"Invalid publisher provenance in catalogue release record: {marker}")
    return replace(
        manifest, release=release, publisher_url=url, acquired_at=observed_at,
        acquisition="release-observation", checksum_algorithm=None, checksum=None,
        response_url=None, response_headers=None, conflict=None,
    )


def read_manifest_for_release(*, destination: Path, source_id: str, resource_id: str,
                              sha256: str, release: str) -> ArtifactManifest | None:
    """Return a verified match and skip byte checks for known unrelated releases."""
    destination = destination.resolve()
    path = _manifest_path(destination, source_id, resource_id, sha256)
    manifest = _load_manifest_metadata(path, source_id, resource_id, sha256)
    recorded_release = manifest.release
    if recorded_release is not None and not isinstance(recorded_release, str):
        raise DownloadError(f"Invalid publisher release in catalogue manifest: {path}")
    matching = manifest if recorded_release == release else resolve_release_observation(destination, manifest, release)
    if matching is not None or not (recorded_release and recorded_release.strip()):
        _verify_manifest_original(path, destination, manifest)
    return matching


def _record_release(destination: Path, manifest: ArtifactManifest) -> str | None:
    if manifest.release is None:
        return None
    marker = _release_path(destination, manifest, manifest.release)
    claim = {
        "release": manifest.release, "sha256": manifest.sha256,
        "observed_at": manifest.acquired_at, "publisher_url": manifest.publisher_url,
    }
    if _atomic_json(marker, claim):
        return None
    previous = _read_release(marker, manifest.release)
    if previous["sha256"] != manifest.sha256:
        return (
            f"Release {manifest.release!r} already has SHA-256 {previous['sha256']}. "
            f"Retained different bytes under SHA-256 {manifest.sha256}."
        )
    return None


def _manifest_result(destination: Path, manifest: ArtifactManifest, path: Path,
                     observed: ArtifactManifest, message: str | None = None) -> AcquisitionResult:
    original = resolve_original_path(destination, manifest)
    conflict = manifest.conflict
    if manifest.release == observed.release:
        if observed.conflict and observed.conflict != conflict:
            conflict = f"{conflict} {observed.conflict}" if conflict else observed.conflict
    else:
        conflict = (
            f"SHA-256 {manifest.sha256} already records release {manifest.release!r}. "
            f"Current release evidence is {observed.release!r}."
        )
        try:
            release_conflict = observed.conflict or _record_release(destination, observed)
        except (DownloadError, OSError, TypeError, ValueError) as exc:
            return AcquisitionResult(
                AcquisitionStatus.UNREGISTERED, original, manifest.sha256, None,
                f"Original saved. Release observation registration failed: {exc}",
            )
        if release_conflict:
            conflict = f"{conflict} {release_conflict}"
    return AcquisitionResult(
        AcquisitionStatus.CONFLICT if conflict else AcquisitionStatus.REGISTERED,
        original, manifest.sha256, path, conflict or message,
    )


def _finish(destination: Path, temp: Path, observed: ArtifactManifest,
            existing: Path | None = None) -> AcquisitionResult:
    manifest = observed
    source_id, resource_id, sha256 = manifest.source_id, manifest.resource_id, manifest.sha256
    path = _record_path(destination, "manifests", source_id, resource_id, sha256)
    if path.exists():
        stored = _load_manifest(path, destination, source_id, resource_id, sha256)
        return _manifest_result(destination, stored, path, observed)

    # Keep provenance before publishing the original. A pending record with an
    # empty local path binds the evidence to the digest until a filename is saved.
    try:
        pending = _record_path(destination, "pending", source_id, resource_id, sha256)
        if not _atomic_json(pending, asdict(manifest)):
            manifest = _load_manifest(pending, destination, source_id, resource_id, sha256, pending=True)
            if manifest.size_bytes != observed.size_bytes:
                raise DownloadError(f"Pending acquisition size differs from the original: {pending}")
    except (DownloadError, OSError, TypeError, ValueError) as exc:
        if path.exists():
            stored = _load_manifest(path, destination, source_id, resource_id, sha256)
            return _manifest_result(destination, stored, path, observed)
        raise DownloadError(f"Cannot save pending acquisition record: {exc}") from exc
    if path.exists():
        stored = _load_manifest(path, destination, source_id, resource_id, sha256)
        with suppress(OSError):
            pending.unlink(missing_ok=True)
        return _manifest_result(destination, stored, path, observed)

    filename_message = None
    if manifest.local_path:
        original = resolve_original_path(destination, manifest)
    elif existing is not None:
        original = existing
    else:
        name = _safe_filename(manifest.original_filename, manifest.resource_id)
        original, filename_message = _save_file(temp, destination, name, sha256)
    manifest = replace(manifest, local_path=original.relative_to(destination).as_posix())
    try:
        if not manifest.conflict:
            manifest = replace(manifest, conflict=_record_release(destination, manifest))
        if not _atomic_json(path, asdict(manifest)):
            manifest = _load_manifest(path, destination, source_id, resource_id, sha256)
    except (DownloadError, OSError, TypeError, ValueError) as exc:
        return AcquisitionResult(
            AcquisitionStatus.UNREGISTERED, original, sha256, None,
            f"Original saved. Manifest registration failed: {exc}",
        )
    with suppress(OSError):
        pending.unlink(missing_ok=True)
    return _manifest_result(destination, manifest, path, observed, filename_message)


def _manifest(source_id: str, release: str | None, resource: Resource, original_filename: str,
              sha256: str, count: int, acquisition: str, **response) -> ArtifactManifest:
    size_conflict = None
    if resource.size_bytes is not None and resource.size_bytes != count:
        size_conflict = f"Publisher records {resource.size_bytes} bytes. Original contains {count} bytes."
    return ArtifactManifest(
        source_id, release, resource.id, original_filename, resource.url, "", sha256, count,
        resource.checksum_algorithm, resource.checksum, datetime.now(timezone.utc).isoformat(),
        acquisition, conflict=size_conflict, **response,
    )


def _http_url(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme in {"http", "https"} and parsed.hostname is not None and parsed.username is None


class _PublisherRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _http_url(newurl):
            raise DownloadError(f"Publisher redirected to an unsupported access URL: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_resource(*, source_id: str, release: str | None, resource: Resource,
                   destination: Path) -> AcquisitionResult:
    """Stream a single direct resource to the resolved local destination."""
    _check_selection(source_id, release, resource)
    if resource.route != Route.DIRECT:
        raise RouteUnavailable(resource, f"Resource {source_id}/{resource.id} uses the {resource.route} route")
    try:
        if not _http_url(resource.url):
            raise DownloadError(f"Invalid publisher URL: {resource.url}")
        _checksum(resource)
        destination = destination.resolve()
        destination.mkdir(parents=True, exist_ok=True)
        request = Request(resource.url, headers={"Accept-Encoding": "identity", "User-Agent": "3dmodeling-material-catalogue"})
        with _temporary_file(destination, ".transfer-") as temp:
            with build_opener(_PublisherRedirect()).open(request, timeout=30) as response:
                if response.status != 200:
                    raise DownloadError(f"Publisher returned HTTP {response.status}; expected a complete HTTP 200 response")
                response_url = response.geturl()
                original_filename = (
                    resource.filename or response.headers.get_filename()
                    or unquote(urlsplit(response_url).path.rsplit("/", 1)[-1]) or resource.id
                )
                headers = {name: response.headers[name] for name in _RESPONSE_HEADERS if name in response.headers}
                sha256, count = _inspect(response, resource, temp)
                length = headers.get("Content-Length")
                if length is not None and (not length.isdecimal() or count != int(length)):
                    raise DownloadError(f"Publisher transfer incomplete: expected {length} bytes, received {count}")
            temp.flush()
            os.fsync(temp.fileno())
            temp.close()
            manifest = _manifest(
                source_id, release, resource, original_filename, sha256, count, "downloaded",
                response_url=response_url, response_headers=headers,
            )
            return _finish(destination, Path(temp.name), manifest)
    except HTTPError as exc:
        exc.close()
        if exc.code in {401, 403}:
            raise RouteUnavailable(resource, f"Resource {source_id}/{resource.id} returned HTTP {exc.code} {exc.reason}") from exc
        raise DownloadError(f"Resource {source_id}/{resource.id} at {resource.url} returned HTTP {exc.code} {exc.reason}") from exc
    except (DownloadError, HTTPException, OSError, ValueError) as exc:
        raise DownloadError(f"Cannot download {source_id}/{resource.id} from {resource.url} to {destination}: {exc}") from exc


def register_original(*, source_id: str, release: str | None, resource: Resource,
                      destination: Path, file: Path) -> AcquisitionResult:
    """Register a local original using the supplied resource's artifact metadata."""
    _check_selection(source_id, release, resource)
    try:
        destination = destination.resolve()
        resolved_file = file.resolve(strict=True)
        if not stat.S_ISREG(resolved_file.stat().st_mode):
            raise DownloadError(f"Expected a regular original file: {file}")
        if resolved_file.parent == destination:
            sha256, count = _inspect_file(resolved_file, resource)
            manifest = _manifest(source_id, release, resource, file.name, sha256, count, "registered")
            return _finish(destination, resolved_file, manifest, existing=resolved_file)
        destination.mkdir(parents=True, exist_ok=True)
        with resolved_file.open("rb") as stream, _temporary_file(destination, ".transfer-") as temp:
            sha256, count = _inspect(stream, resource, temp)
            temp.flush()
            os.fsync(temp.fileno())
            temp.close()
            manifest = _manifest(source_id, release, resource, file.name, sha256, count, "registered")
            return _finish(destination, Path(temp.name), manifest)
    except (DownloadError, OSError, ValueError) as exc:
        raise DownloadError(f"Cannot register {source_id}/{resource.id} from {file} in {destination}: {exc}") from exc
