"""Verify acquisition against an injected HTTP transport and synthetic originals."""

import errno
import hashlib
import json
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from email.message import Message
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlsplit
from unittest.mock import patch

SKILL_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "material-catalogue" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))

import material_catalogue_download as download
from material_catalogue import Resource, Route
from material_catalogue_download import (
    AcquisitionStatus,
    DownloadError,
    RouteUnavailable,
    fetch_resource,
    read_manifest,
    register_original,
)


ORIGINAL = b"material,reflectance\nClay,0.42\n"
CHANGED = b"material,reflectance\nClay,0.51\n"


class FixtureResponse(BytesIO):
    def __init__(self, url, status, payload, headers):
        super().__init__(payload)
        self.url = url
        self.status = status
        self.headers = Message()
        for name, value in ({"Content-Length": str(len(payload))} | headers).items():
            self.headers[name] = value

    def geturl(self):
        return self.url


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.destination = self.root / "catalogues"
        self.requests = []
        self.responses = {
            "/materials.csv": (200, ORIGINAL, {"ETag": '"release-1"'}),
            "/changed.csv": (200, CHANGED, {}),
            "/other.csv": (200, b"material\nWood\n", {}),
            "/restricted": (403, b"Access denied", {}),
            "/interrupted": (200, ORIGINAL[:10], {"Content-Length": str(len(ORIGINAL))}),
        }
        opener = patch.object(download, "build_opener")
        opener.start().return_value.open.side_effect = self.fixture_open
        self.addCleanup(opener.stop)

    def fixture_open(self, request, timeout):
        path = urlsplit(request.full_url).path
        self.requests.append(path)
        status, payload, headers = self.responses.get(path, (404, b"Unavailable", {}))
        response = FixtureResponse(request.full_url, status, payload, headers)
        if status >= 400:
            raise HTTPError(request.full_url, status, "Fixture error", response.headers, response)
        return response

    def resource(self, path="/materials.csv", resource_id="materials", **attributes):
        attributes = {"release": "1.0", "filename": "materials.csv"} | attributes
        url = f"https://materials.example.invalid{path}"
        return Resource(resource_id, "Catalogue material", url, Route.DIRECT, **attributes)

    def fetch(self, resource=None):
        resource = self.resource() if resource is None else resource
        return fetch_resource(
            source_id="001", release=resource.release, resource=resource, destination=self.destination,
        )

    def register(self, resource, path):
        return register_original(
            source_id="001", release=resource.release, resource=resource,
            destination=self.destination, file=path,
        )

    def manifest(self, resource_id, result):
        return read_manifest(
            destination=self.destination, source_id="001", resource_id=resource_id, sha256=result.sha256,
        )

    def test_selected_resources_return_verified_origins_and_keep_first_manifest(self):
        resource = self.resource(checksum_algorithm="md5", checksum=hashlib.md5(ORIGINAL).hexdigest())
        first = self.fetch(resource)
        self.assertEqual(self.requests, ["/materials.csv"])
        self.assertEqual(first.status, AcquisitionStatus.REGISTERED)
        self.assertEqual(first.path, self.destination / "materials.csv")
        self.assertEqual(first.path.read_bytes(), ORIGINAL)
        self.assertEqual(first.sha256, hashlib.sha256(ORIGINAL).hexdigest())
        manifest = self.manifest(resource.id, first)
        self.assertEqual(manifest.source_id, "001")
        self.assertEqual(manifest.resource_id, resource.id)
        self.assertEqual(manifest.release, "1.0")
        self.assertEqual(manifest.original_filename, "materials.csv")
        self.assertEqual(manifest.publisher_url, resource.url)
        self.assertEqual(manifest.local_path, first.path.name)
        self.assertEqual(manifest.response_url, resource.url)
        self.assertEqual(manifest.response_headers["ETag"], '"release-1"')
        self.assertEqual(manifest.checksum, resource.checksum)
        self.assertEqual(manifest.acquisition, "downloaded")
        self.assertTrue(manifest.acquired_at.endswith("+00:00"))

        first_manifest = first.manifest_path.read_bytes()
        same_digest = self.fetch(replace(resource, filename="alias.csv"))
        self.assertEqual(same_digest.path, first.path)
        self.assertFalse((self.destination / "alias.csv").exists())
        self.assertEqual(first.manifest_path.read_bytes(), first_manifest)

        other_resource = self.resource("/other.csv", "other", filename="other.csv")
        other = self.fetch(other_resource)
        self.assertEqual(other.path.read_bytes(), b"material\nWood\n")
        self.assertEqual(self.manifest(other_resource.id, other).release, "1.0")

    def test_non_direct_routes_preserve_publisher_url_and_manual_procedure(self):
        for route in (Route.PUBLISHER, Route.MANUAL):
            with self.subTest(route=route):
                resource = replace(self.resource(), route=route, manual_procedure="Request an export.")
                with self.assertRaisesRegex(RouteUnavailable, "Request an export") as err:
                    self.fetch(resource)
                self.assertEqual(err.exception.resource, resource)
                self.assertIn(resource.url, str(err.exception))
        self.assertEqual(self.requests, [])
        self.assertFalse(self.destination.exists())

    def test_access_denied_and_missing_resources_are_isolated(self):
        for path, error, status in (
            ("/restricted", RouteUnavailable, 403),
            ("/missing", DownloadError, 404),
        ):
            with self.subTest(status=status):
                resource = self.resource(path)
                with self.assertRaisesRegex(error, f"HTTP {status}") as err:
                    self.fetch(resource)
                self.assertIn(resource.url, str(err.exception))
                self.assertEqual(list(self.destination.iterdir()), [])
        self.assertEqual(self.fetch().path.read_bytes(), ORIGINAL)
        self.assertEqual(self.requests, ["/restricted", "/missing", "/materials.csv"])

    def test_interrupted_stream_cleans_temporary_file_and_can_retry(self):
        retained = self.fetch()
        resource = self.resource("/interrupted", "other", filename="other.csv")
        with self.assertRaisesRegex(DownloadError, "transfer incomplete"):
            self.fetch(resource)
        self.assertEqual(list(self.destination.glob(".transfer-*")), [])
        self.assertEqual(retained.path.read_bytes(), ORIGINAL)
        self.assertEqual(self.manifest("materials", retained).sha256, retained.sha256)
        self.responses["/interrupted"] = (200, CHANGED, {})
        self.assertEqual(self.fetch(resource).path.read_bytes(), CHANGED)

    def test_insufficient_storage_preserves_original_and_allows_retry(self):
        retained = self.fetch()
        resource = self.resource("/other.csv", "other", filename="other.csv")
        with patch.object(download.os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaisesRegex(DownloadError, "No space left"):
                self.fetch(resource)
        self.assertEqual(list(self.destination.glob(".transfer-*")), [])
        self.assertFalse((self.destination / "other.csv").exists())
        self.assertEqual(retained.path.read_bytes(), ORIGINAL)
        self.assertEqual(self.fetch(resource).status, AcquisitionStatus.REGISTERED)

    def test_buffered_flush_and_close_failures_clean_temporary_file(self):
        retained = self.fetch()
        resource = self.resource("/other.csv", "other", filename="other.csv")

        class FailingTemporaryFile:
            def __init__(self, fail_on_flush, *args, **kwargs):
                self.temp = NamedTemporaryFile(*args, **kwargs)
                self.fail_on_flush = fail_on_flush

            def __getattr__(self, name):
                return getattr(self.temp, name)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.temp.close()

            def flush(self):
                if self.fail_on_flush:
                    raise OSError(errno.ENOSPC, "Buffered flush failed")
                self.temp.flush()

            def close(self):
                self.temp.close()
                raise OSError(errno.ENOSPC, "Buffered close failed")

        for fail_on_flush in (False, True):
            with self.subTest(fail_on_flush=fail_on_flush):
                with patch.object(
                    download, "NamedTemporaryFile",
                    side_effect=lambda *args, **kwargs: FailingTemporaryFile(fail_on_flush, *args, **kwargs),
                ):
                    with self.assertRaisesRegex(DownloadError, "Buffered close failed"):
                        self.fetch(resource)
                self.assertEqual(list(self.destination.glob(".transfer-*")), [])
                self.assertFalse((self.destination / "other.csv").exists())
                self.assertEqual(retained.path.read_bytes(), ORIGINAL)
                self.assertEqual(self.manifest("materials", retained).sha256, retained.sha256)
        self.assertEqual(self.fetch(resource).status, AcquisitionStatus.REGISTERED)

    def test_checksum_mismatch_discards_payload_for_download_and_local_original(self):
        resource = self.resource(checksum_algorithm="sha256", checksum="a" * 64)
        with self.assertRaisesRegex(DownloadError, "checksum mismatch.*local SHA-256"):
            self.fetch(resource)
        original = self.root / "manual.csv"
        original.write_bytes(ORIGINAL)
        with self.assertRaisesRegex(DownloadError, "checksum mismatch"):
            self.register(resource, original)
        self.assertEqual(list(self.destination.iterdir()), [])
        self.assertEqual(original.read_bytes(), ORIGINAL)
        independent = self.fetch(self.resource("/other.csv", "other", filename="other.csv"))
        self.assertEqual(independent.status, AcquisitionStatus.REGISTERED)

    def test_filename_collision_preserves_both_resources(self):
        first = self.fetch()
        other_bytes = b"material\nWood\n"
        other_digest = hashlib.sha256(other_bytes).hexdigest()
        occupied = self.destination / f"materials-{other_digest}.csv"
        occupied.write_bytes(b"Unrelated bytes")
        second = self.fetch(self.resource("/other.csv", "other"))
        self.assertEqual(second.status, AcquisitionStatus.REGISTERED)
        self.assertIn("already occupied", second.message)
        self.assertIn(second.sha256, second.path.name)
        self.assertEqual(first.path.read_bytes(), ORIGINAL)
        self.assertEqual(second.path.read_bytes(), other_bytes)
        self.assertEqual(occupied.read_bytes(), b"Unrelated bytes")

    def test_changed_bytes_under_one_release_have_a_conflict_manifest(self):
        first = self.fetch()
        changed_resource = self.resource("/changed.csv")
        second = self.fetch(changed_resource)
        self.assertEqual(second.status, AcquisitionStatus.CONFLICT)
        self.assertIn(first.sha256, second.message)
        self.assertIn(second.sha256, second.path.name)
        self.assertEqual(second.path.read_bytes(), CHANGED)
        self.assertEqual(first.path.read_bytes(), ORIGINAL)
        self.assertIn("already has SHA-256", self.manifest("materials", second).conflict)
        self.assertIsNone(self.manifest("materials", first).conflict)
        self.assertEqual(self.fetch(changed_resource), second)

    def test_existing_digest_replays_publisher_size_and_checksum_checks(self):
        first = self.fetch()
        first_manifest = first.manifest_path.read_bytes()
        size_mismatch = self.resource(size_bytes=len(ORIGINAL) + 1)
        replay = self.fetch(size_mismatch)
        self.assertEqual(replay.status, AcquisitionStatus.CONFLICT)
        self.assertIn(f"Publisher records {size_mismatch.size_bytes} bytes", replay.message)
        self.assertEqual(self.fetch(size_mismatch), replay)
        self.assertEqual(self.register(size_mismatch, first.path), replay)
        with self.assertRaisesRegex(DownloadError, "checksum mismatch"):
            self.fetch(self.resource(checksum_algorithm="sha256", checksum="a" * 64))
        self.assertEqual(first.manifest_path.read_bytes(), first_manifest)
        self.assertEqual(first.path.read_bytes(), ORIGINAL)

    def test_repeated_digest_under_second_release_records_second_release(self):
        first = self.fetch()
        first_manifest = first.manifest_path.read_bytes()

        repeated = self.fetch(self.resource(release="2.0"))
        self.assertEqual(repeated.status, AcquisitionStatus.CONFLICT)
        self.assertEqual(repeated.path, first.path)
        self.assertEqual(repeated.manifest_path, first.manifest_path)
        self.assertEqual(first.manifest_path.read_bytes(), first_manifest)
        release_key = hashlib.sha256(b"2.0").hexdigest()
        release_record = self.destination / ".catalogue" / "releases" / "001" / "materials" / f"{release_key}.json"
        observation = json.loads(release_record.read_bytes())
        self.assertEqual(observation["release"], "2.0")
        self.assertEqual(observation["sha256"], first.sha256)

        changed = self.fetch(self.resource("/changed.csv", release="2.0"))
        self.assertEqual(changed.status, AcquisitionStatus.CONFLICT)
        self.assertIn(first.sha256, changed.message)
        self.assertEqual(changed.path.read_bytes(), CHANGED)
        self.assertEqual(self.manifest("materials", changed).release, "2.0")
        self.assertEqual(self.manifest("materials", first).release, "1.0")

    def test_simultaneous_different_bytes_under_one_release_preserve_one_conflict(self):
        barrier = threading.Barrier(2)
        def transfer(path):
            barrier.wait(timeout=5)
            return self.fetch(self.resource(path))
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(transfer, ("/materials.csv", "/changed.csv")))
        self.assertCountEqual(
            [result.status for result in outcomes],
            [AcquisitionStatus.REGISTERED, AcquisitionStatus.CONFLICT],
        )
        self.assertEqual([result.path.read_bytes() for result in outcomes], [ORIGINAL, CHANGED])
        self.assertEqual(len({result.manifest_path for result in outcomes}), 2)

    def test_simultaneous_identical_bytes_share_original_and_manifest(self):
        workers = 4
        barrier = threading.Barrier(workers)
        def transfer():
            barrier.wait(timeout=5)
            return self.fetch()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(transfer) for _ in range(workers)]
            outcomes = [future.result(timeout=10) for future in futures]
        self.assertTrue(all(result.status == AcquisitionStatus.REGISTERED for result in outcomes))
        self.assertEqual(len({result.path for result in outcomes}), 1)
        self.assertEqual(len({result.manifest_path for result in outcomes}), 1)

    def test_manual_registration_retries_failed_manifest_without_refetch(self):
        resource = self.resource()
        manifest_folder = self.destination / ".catalogue" / "manifests"
        manifest_folder.mkdir(parents=True)
        manifest_folder.rmdir()
        manifest_folder.write_text("Obstruct manifest writes.")
        first = self.fetch(resource)
        self.assertEqual(first.status, AcquisitionStatus.UNREGISTERED)
        self.assertEqual(first.path.read_bytes(), ORIGINAL)
        self.assertEqual(first.sha256, hashlib.sha256(ORIGINAL).hexdigest())
        self.assertIsNone(first.manifest_path)
        manifest_folder.unlink()

        retry = self.register(resource, first.path)
        self.assertEqual(retry.status, AcquisitionStatus.REGISTERED)
        self.assertEqual(retry.path, first.path)
        self.assertEqual(self.requests, ["/materials.csv"])
        self.assertEqual(self.manifest("materials", retry).acquisition, "downloaded")
        self.assertEqual(self.manifest("materials", retry).response_headers["ETag"], '"release-1"')
        self.assertEqual(list((self.destination / ".catalogue" / "pending").rglob("*.json")), [])

    def test_download_leaves_no_original_when_pending_provenance_cannot_be_saved(self):
        retained = self.fetch(self.resource("/other.csv", "other", filename="other.csv"))
        pending_folder = self.destination / ".catalogue" / "pending" / "001" / "materials"
        pending_folder.write_text("Obstruct pending provenance writes.")
        name = self.destination / "materials.csv"
        with self.assertRaisesRegex(DownloadError, "Cannot save pending acquisition record"):
            self.fetch()
        self.assertFalse(name.exists())
        self.assertEqual(list(self.destination.glob(".transfer-*")), [])
        self.assertEqual(retained.path.read_bytes(), b"material\nWood\n")
        pending_folder.unlink()

        retry = self.fetch()
        self.assertEqual(retry.status, AcquisitionStatus.REGISTERED)
        manifest = self.manifest("materials", retry)
        self.assertEqual(manifest.acquisition, "downloaded")
        self.assertEqual(manifest.response_headers["ETag"], '"release-1"')

    def test_catalogue_reopens_original_and_pending_provenance_in_place(self):
        saved = self.fetch()
        resource = self.resource("/other.csv", "other", filename="other.csv")
        original_atomic_json = download._atomic_json

        def prevent_manifest_write(path, record):
            if "manifests" in path.parts:
                raise OSError("Obstruct final manifest writes.")
            return original_atomic_json(path, record)

        with patch.object(download, "_atomic_json", side_effect=prevent_manifest_write):
            incomplete = self.fetch(resource)
        self.assertEqual(incomplete.status, AcquisitionStatus.UNREGISTERED)
        self.assertEqual(incomplete.path.read_bytes(), b"material\nWood\n")
        manifest = self.manifest("materials", saved)
        self.assertEqual(manifest.local_path, saved.path.name)
        self.assertEqual((self.destination / manifest.local_path).read_bytes(), ORIGINAL)
        retried = self.register(resource, incomplete.path)
        self.assertEqual(retried.status, AcquisitionStatus.REGISTERED)
        self.assertEqual(retried.path, incomplete.path)
        recovered = self.manifest("other", retried)
        self.assertEqual(recovered.acquisition, "downloaded")
        self.assertEqual(recovered.response_url, resource.url)
        self.assertEqual(self.requests, ["/materials.csv", "/other.csv"])

    def test_legacy_absolute_manifest_requires_original_inside_catalogue(self):
        saved = self.fetch()
        record = json.loads(saved.manifest_path.read_bytes())
        record["local_path"] = str(saved.path)
        saved.manifest_path.write_text(json.dumps(record))
        self.assertEqual(self.manifest("materials", saved).local_path, str(saved.path))
        outside = self.root / "outside.csv"
        outside.write_bytes(ORIGINAL)
        record["local_path"] = str(outside)
        saved.manifest_path.write_text(json.dumps(record))
        with self.assertRaisesRegex(DownloadError, "Legacy absolute original path is outside the catalogue folder"):
            self.manifest("materials", saved)
        with self.assertRaisesRegex(DownloadError, "Legacy absolute original path is outside the catalogue folder"):
            self.fetch()
        self.assertEqual(saved.path.read_bytes(), ORIGINAL)

    def test_relative_manifest_rejects_parent_escape_and_symlink(self):
        saved = self.fetch()
        record = json.loads(saved.manifest_path.read_bytes())
        outside = self.root / "outside.csv"
        outside.write_bytes(ORIGINAL)
        link = self.destination / "link.csv"
        link.symlink_to(outside)
        for path in ("../outside.csv", "link.csv"):
            with self.subTest(path=path):
                record["local_path"] = path
                saved.manifest_path.write_text(json.dumps(record))
                with self.assertRaisesRegex(DownloadError, "Path leaves the catalogue folder or uses a symbolic link"):
                    self.manifest("materials", saved)

    def test_manual_original_retains_bytes_and_unknown_release(self):
        resource = replace(self.resource(release=None), route=Route.MANUAL)
        original = self.root / "manual.csv"
        original.write_bytes(ORIGINAL)
        saved = self.register(resource, original)
        self.assertEqual(self.requests, [])
        self.assertEqual(saved.status, AcquisitionStatus.REGISTERED)
        self.assertEqual(saved.path, self.destination / original.name)
        self.assertEqual(original.read_bytes(), ORIGINAL)
        self.assertEqual(saved.path.read_bytes(), ORIGINAL)
        manifest = self.manifest("materials", saved)
        self.assertEqual(manifest.acquisition, "registered")
        self.assertIsNone(manifest.release)
        self.assertIsNone(manifest.response_url)

    def test_response_filename_cannot_escape_and_symlink_is_preserved(self):
        self.responses["/attachment"] = (
            200, ORIGINAL, {"Content-Disposition": 'attachment; filename="../../escaped.csv"'},
        )
        result = self.fetch(self.resource("/attachment", filename=None))
        self.assertEqual(result.path.parent, self.destination)
        self.assertEqual(result.path.read_bytes(), ORIGINAL)
        self.assertEqual(self.manifest("materials", result).original_filename, "../../escaped.csv")
        self.assertFalse((self.root / "escaped.csv").exists())

        outside = self.root / "outside.csv"
        outside.write_bytes(CHANGED)
        link = self.destination / "materials.csv"
        link.symlink_to(outside)
        collision = self.fetch(self.resource(resource_id="other"))
        self.assertIn(collision.sha256, collision.path.name)
        self.assertTrue(link.is_symlink())
        self.assertEqual(outside.read_bytes(), CHANGED)

    def test_release_selection_and_resource_identifier_fail_before_writing(self):
        with self.assertRaisesRegex(DownloadError, "records release"):
            fetch_resource(
                source_id="001", release="2.0", resource=self.resource(), destination=self.destination,
            )
        with self.assertRaisesRegex(DownloadError, "Invalid catalogue identifier"):
            self.fetch(self.resource(resource_id="../materials"))
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.requests, [])

    def test_manifest_read_detects_changed_original_and_other_remains_usable(self):
        first = self.fetch()
        other = self.fetch(self.resource("/other.csv", "other", filename="other.csv"))
        first.path.write_bytes(CHANGED)
        with self.assertRaisesRegex(DownloadError, "SHA-256 or size differs"):
            self.manifest("materials", first)
        self.assertEqual(self.manifest("other", other).sha256, other.sha256)


if __name__ == "__main__":
    unittest.main()
