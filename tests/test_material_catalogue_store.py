"""Verify local staging, review, immutable revision access and recovery."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

SKILL_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "material-catalogue" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))

import material_catalogue_download as download
import material_catalogue_store as store
from material_catalogue import IndexState, MaterialRecord, PropertyValue, RecordIdentity, SourceLocator, load_catalogue
from material_catalogue_download import AcquisitionStatus, DownloadError, register_original


class CatalogueStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.destination = self.root / "catalogues"
        self.catalogue = load_catalogue()
        self.primary = self.destination / ".catalogue" / "records.sqlite3"
        self.backup = self.destination / ".catalogue" / "records-recovery.sqlite3"

    def manual(self, value="3.1", *, source_id="002", material="Concrete", record_id="Soil.Concrete", revision=1):
        release, resource = ("15.0.0", "soil") if source_id == "002" else ("1.0", "dataset")
        record = MaterialRecord(
            RecordIdentity(source_id, release, resource, record_id, revision),
            material, (
                PropertyValue(
                    "thermal_conductivity", "Thermal conductivity", value, "W/(m.K)", "library default",
                    SourceLocator("page 12, table 2, Concrete row", publication_title="Catalogue publication"),
                    conditions=(("Moisture", "dry"),),
                ),
                PropertyValue(
                    "density", "Density", None, "kg/m3", "unavailable",
                    SourceLocator("page 12, Concrete row", publication_title="Catalogue publication"),
                ),
            ),
            "Grade A",
        )
        return self.stage(record)

    def stage(self, record):
        manual = self.root / "manual.json"
        manual.write_text(json.dumps(asdict(record)), encoding="utf-8")
        return store.stage_manual_candidate(self.destination, record.identity.source_id, manual)

    def review(self, candidate, reason="Checked publication values"):
        return store.review_candidate(self.catalogue, self.destination, candidate.sha256, reason)

    def register(self, source_id, resource_id, name, data, *, publisher_checksum=False):
        file = self.root / name
        file.write_text(data, encoding="utf-8")
        resource = self.catalogue.get_resource(source_id, resource_id)
        if publisher_checksum:
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            resource = replace(resource, size_bytes=file.stat().st_size, checksum_algorithm="sha256", checksum=digest)
        result = register_original(
            source_id=source_id, resource=resource, release=resource.release,
            destination=self.destination, file=file,
        )
        self.assertIn(result.status, (AcquisitionStatus.REGISTERED, AcquisitionStatus.CONFLICT))
        return result

    def modelica(self):
        return self.register("002", "soil", "Soil.mo", """within Buildings.HeatTransfer.Data;
package Soil
  record Generic
    extends Buildings.HeatTransfer.Data.BaseClasses.ThermalProperties;
  end Generic;
  record Concrete = Buildings.HeatTransfer.Data.Soil.Generic (k=3.1, d=2000, c=840);
  // Source table transcription: c=0.840 kJ/(kg.K)
  // Source table transcription: porosity=0.14 1
end Soil;
""")

    def base_classes(self, name="BaseClasses.mo", comment="", *, publisher_checksum=False):
        return self.register("002", "base-classes", name, """within Buildings.HeatTransfer.Data;
package BaseClasses
  record ThermalProperties
    parameter Modelica.Units.SI.ThermalConductivity k;
    parameter Modelica.Units.SI.Density d;
    parameter Modelica.Units.SI.SpecificHeatCapacity c;
  end ThermalProperties;
end BaseClasses;
""" + comment, publisher_checksum=publisher_checksum)

    def test_extract_requires_local_dependency_and_preserves_ambiguity_and_verified_provenance(self):
        artifact = self.modelica()
        kwargs = dict(source_id="002", artifact_sha256=artifact.sha256)
        with self.assertRaisesRegex(store.StoreError, "No verified local manifest for 002/base-classes"):
            store.extract_candidate(self.catalogue, self.destination, **kwargs)
        base = self.base_classes()
        competing = self.base_classes("other-base.mo", "// revised")
        with self.assertRaisesRegex(store.StoreError, "Multiple local manifests match 002/base-classes"):
            store.extract_candidate(self.catalogue, self.destination, **kwargs)
        candidate = store.extract_candidate(self.catalogue, self.destination, **kwargs, dependency_sha256=base.sha256)
        self.assertEqual(candidate, store.read_candidate(self.destination, candidate.sha256))
        self.assertNotEqual(base.sha256, competing.sha256)
        self.assertEqual([manifest.sha256 for manifest in candidate.manifests], [artifact.sha256, base.sha256])
        self.assertEqual(store.read_record_index(self.destination).state, IndexState.UNINDEXED)
        value = self.review(candidate)[0].values[0]
        self.assertEqual((value.original_value, value.original_unit), ("3.1", "W/(m.K)"))
        self.assertEqual(value.source_locator.artifact_sha256, artifact.sha256)
        self.assertIn(base.sha256, dict(value.conditions)["Modelica unit declaration"])
        artifact.path.write_text("changed bytes")
        result = store.validate_candidate(self.catalogue, self.destination, candidate)
        self.assertTrue(any("original sha-256" in error.lower() for error in result.errors))
        self.assertEqual(store.read_record_index(self.destination).records[0].values[0], value)

    def test_extract_verifies_only_dependencies_relevant_to_the_selected_release(self):
        artifact = self.modelica()
        base = self.base_classes()
        older_file = self.root / "older-base.mo"
        older_file.write_bytes(base.path.read_bytes() + b"// Earlier publisher release\n")
        release = "14.0.0"
        resource = replace(
            self.catalogue.get_resource("002", "base-classes"), release=release,
            url=f"https://publisher.example/{release}/{older_file.name}",
            filename=older_file.name, size_bytes=older_file.stat().st_size,
        )
        older = register_original(
            source_id="002", resource=resource, release=release, destination=self.destination, file=older_file,
        )
        self.assertEqual(older.status, AcquisitionStatus.REGISTERED)
        older.path.write_text("damaged dependency", encoding="utf-8")
        selection = dict(source_id="002", artifact_sha256=artifact.sha256)
        with patch.object(download, "_inspect_file", wraps=download._inspect_file) as inspect_file:
            candidate = store.extract_candidate(self.catalogue, self.destination, **selection)
        self.assertEqual({call.args[0] for call in inspect_file.call_args_list}, {artifact.path, base.path})
        self.assertEqual([manifest.sha256 for manifest in candidate.manifests], [artifact.sha256, base.sha256])
        with self.assertRaisesRegex(store.StoreError, "Original SHA-256 or size differs"):
            store.extract_candidate(self.catalogue, self.destination, dependency_sha256=older.sha256, **selection)

        manifest_data = older.manifest_path.read_text(encoding="utf-8")
        older.manifest_path.write_text(json.dumps({**json.loads(manifest_data), "release": []}), encoding="utf-8")
        with self.assertRaisesRegex(store.StoreError, rf"{older.sha256}: Invalid publisher release in catalogue manifest"):
            store.extract_candidate(self.catalogue, self.destination, **selection)
        older.manifest_path.write_text(manifest_data, encoding="utf-8")

        base.path.write_text("damaged selected dependency", encoding="utf-8")
        with self.assertRaisesRegex(store.StoreError, rf"{base.sha256}: Original SHA-256 or size differs"):
            store.extract_candidate(self.catalogue, self.destination, **selection)

    def test_alternate_releases_keep_provenance_across_source_directory_changes(self):
        cases = (
            ("001", "0.9", "brdf-am15g", self.register(
                "001", "brdf-am15g", "measurements.csv",
                "material_name,theta_in,phi_in,theta_out,phi_out,brdf\nexample,0,0,9,180,0.0412\n",
            ), "materials", self.register(
                "001", "materials", "materials.csv",
                "material_name,category,description,measurement_date\nexample,roof,Ceramic sample,2024-08-03\n",
            )),
            ("002", "14.0.0", "soil", self.modelica(), "base-classes", self.base_classes()),
        )
        for source_id, release, resource_id, listed_artifact, dependency_id, listed_dependency in cases:
            with self.subTest(source_id=source_id, release=release):
                alternate = []
                for resource_key, listed in ((resource_id, listed_artifact), (dependency_id, listed_dependency)):
                    listed_resource = self.catalogue.get_resource(source_id, resource_key)
                    original = self.root / f"{release}-{listed.path.name}"
                    data = listed.path.read_bytes() + b"\n"
                    original.write_bytes(data)
                    artifact = replace(
                        listed_resource, release=release, url=f"https://publisher.example/{release}/{listed.path.name}",
                        filename=original.name, size_bytes=len(data), checksum_algorithm="sha256",
                        checksum=hashlib.sha256(data).hexdigest(),
                    )
                    register = dict(source_id=source_id, release=release, destination=self.destination, file=original)
                    with self.assertRaisesRegex(DownloadError, "checksum mismatch"):
                        register_original(resource=replace(artifact, checksum="0" * 64), **register)
                    registered = register_original(resource=artifact, **register)
                    self.assertEqual(registered.status, AcquisitionStatus.REGISTERED)
                    alternate.append(registered)
                original, dependency = alternate
                before = {
                    item.manifest_path: item.manifest_path.read_bytes()
                    for item in (listed_artifact, listed_dependency, original, dependency)
                }
                original_args = dict(source_id=source_id, artifact_sha256=original.sha256)
                listed_args = dict(source_id=source_id, artifact_sha256=listed_artifact.sha256)
                candidate = store.extract_candidate(self.catalogue, self.destination, **original_args)
                listed_candidate = store.extract_candidate(self.catalogue, self.destination, **listed_args)
                self.review(listed_candidate)
                with self.assertRaisesRegex(store.StoreError, "expected " + repr(release)):
                    store.extract_candidate(
                        self.catalogue, self.destination, dependency_sha256=listed_dependency.sha256, **original_args,
                    )
                self.assertEqual([manifest.sha256 for manifest in candidate.manifests], [original.sha256, dependency.sha256])
                self.assertEqual([manifest.release for manifest in candidate.manifests], [release, release])
                self.assertEqual(candidate.manifests[0].checksum, original.sha256)
                self.assertEqual(candidate.records[0].identity.release, release)
                locator = candidate.records[0].values[0].source_locator
                self.assertTrue(locator.url.startswith(f"https://publisher.example/{release}/"))
                self.assertTrue(locator.publication_title.endswith(f"version {release}"))

                source = self.catalogue.get_source(source_id)
                changed_source = replace(
                    source,
                    title=source.title.replace(source.release, "future"),
                    release="future",
                    resources=tuple(replace(resource, release="future", url=f"https://publisher.example/future/{resource.id}")
                                    for resource in source.resources),
                )
                updated = replace(
                    self.catalogue,
                    sources=tuple(changed_source if item.id == source_id else item for item in self.catalogue.sources),
                )
                for previous in (listed_candidate, candidate):
                    self.assertEqual(store.validate_candidate(updated, self.destination, previous).errors, ())
                reviewed, = store.review_candidate(updated, self.destination, candidate.sha256, "Checked alternate release")
                self.assertEqual(reviewed.values[0].source_locator, locator)
                self.assertEqual(store.extract_candidate(updated, self.destination, **listed_args), listed_candidate)
                self.assertEqual(store.extract_candidate(updated, self.destination, **original_args), candidate)
                index = store.read_record_index(self.destination, source_id=source_id, resource_id=resource_id)
                self.assertEqual({record.identity.release for record in index.records}, {source.release, release})
                self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_shared_dependency_bytes_resolve_each_observed_release(self):
        readings = self.register(
            "001", "brdf-am15g", "measurements.csv",
            "material_name,theta_in,phi_in,theta_out,phi_out,brdf\nexample,0,0,9,180,0.0412\n",
        )
        materials = self.register(
            "001", "materials", "materials.csv",
            "material_name,category,description,measurement_date\nexample,roof,Ceramic sample,2024-08-03\n",
            publisher_checksum=True,
        )
        for source_id, release, resource_id, original, dependency_id, dependency in (
            ("001", "0.9", "brdf-am15g", readings, "materials", materials),
            ("002", "14.0.0", "soil", self.modelica(), "base-classes", self.base_classes(publisher_checksum=True)),
        ):
            with self.subTest(source_id=source_id, release=release):
                artifact = self.root / f"{release}-{original.path.name}"
                artifact.write_bytes(original.path.read_bytes() + b"\n")
                files = (
                    (resource_id, artifact),
                    (dependency_id, dependency.path),
                )
                registered = []
                original_dependency = dependency.path.read_bytes()
                original_manifest = dependency.manifest_path.read_bytes()
                current = store.extract_candidate(
                    self.catalogue, self.destination, source_id=source_id, artifact_sha256=original.sha256,
                )
                self.review(current)
                for resource_key, file in files:
                    resource = replace(
                        self.catalogue.get_resource(source_id, resource_key),
                        release=release, url=f"https://publisher.example/{release}/{file.name}",
                        size_bytes=file.stat().st_size, checksum_algorithm=None, checksum=None,
                    )
                    registered.append(register_original(
                        source_id=source_id, release=release, resource=resource, file=file, destination=self.destination,
                    ))
                alternate, shared = registered
                self.assertEqual(shared.status, AcquisitionStatus.CONFLICT)
                self.assertEqual(shared.manifest_path, dependency.manifest_path)
                self.assertEqual(shared.sha256, dependency.sha256)
                selection = dict(source_id=source_id, artifact_sha256=alternate.sha256)
                candidate = store.extract_candidate(self.catalogue, self.destination, **selection)
                self.assertEqual(candidate, store.extract_candidate(
                    self.catalogue, self.destination, dependency_sha256=dependency.sha256, **selection,
                ))
                _, evidence = candidate.manifests
                self.assertEqual(evidence.release, release)
                self.assertEqual(evidence.publisher_url, f"https://publisher.example/{release}/{dependency.path.name}")
                self.assertEqual(evidence.acquisition, "release-observation")
                self.assertIsNone(evidence.checksum_algorithm)
                self.assertIsNone(evidence.checksum)
                self.assertEqual(current.manifests[1].checksum, dependency.sha256)
                self.assertEqual(evidence.local_path, current.manifests[1].local_path)
                self.assertEqual(store.validate_candidate(self.catalogue, self.destination, candidate).errors, ())
                accepted, = self.review(candidate)
                correction = self.stage(accepted)
                self.assertEqual(correction.manifests, candidate.manifests)
                corrected, = self.review(correction)
                self.assertEqual(corrected.identity.revision, 2)
                self.assertEqual(store.extract_candidate(self.catalogue, self.destination, **selection), candidate)
                malformed = self.stage(replace(accepted, identity=replace(accepted.identity, release=[])))
                invalid = store.validate_candidate(self.catalogue, self.destination, malformed)
                self.assertTrue(any("record identity" in error for error in invalid.errors))

                release_key = hashlib.sha256(release.encode()).hexdigest()
                marker = self.destination / ".catalogue" / "releases" / source_id / dependency_id / f"{release_key}.json"
                observed = marker.read_bytes()
                marker.write_text(json.dumps({**json.loads(observed), "sha256": "0" * 64}), encoding="utf-8")
                with self.assertRaisesRegex(store.StoreError, "expected " + repr(release)):
                    store.extract_candidate(
                        self.catalogue, self.destination, dependency_sha256=dependency.sha256, **selection,
                    )
                result = store.validate_candidate(self.catalogue, self.destination, candidate)
                self.assertTrue(any("Manifest metadata changed" in error for error in result.errors))
                marker.write_bytes(observed)
                self.assertEqual(dependency.path.read_bytes(), original_dependency)
                self.assertEqual(dependency.manifest_path.read_bytes(), original_manifest)

    def test_exact_extraction_replay_preserves_manual_review_and_accepts_changed_original(self):
        modelica = self.modelica()
        base_classes = self.base_classes()
        materials = self.register(
            "001", "materials", "materials.csv",
            "material_name,category,description,measurement_date\nexample,roof,Ceramic sample,2024-08-03\n",
        )
        readings = self.register(
            "001", "brdf-am15g", "readings.csv",
            "material_name,theta_in,phi_in,theta_out,phi_out,brdf\nexample,0,0,9,180,0.0412\n",
        )
        for source, resource, original, dependency, literal, manual, changed in (
            ("002", "soil", modelica, base_classes, "3.1", "3.2", "3.4"),
            ("001", "brdf-am15g", readings, materials, "0.0412", "0.055", "0.06"),
        ):
            with self.subTest(source=source):
                def extract(artifact):
                    return store.extract_candidate(
                        self.catalogue, self.destination, source_id=source, resource_id=resource,
                        artifact_sha256=artifact.sha256, dependency_sha256=dependency.sha256,
                    )

                candidate = extract(original)
                first, = self.review(candidate)
                self.assertEqual(first.values[0].original_value, literal)
                value = replace(
                    first.values[0], original_value=manual, normalized_value=float(manual),
                    source_locator=SourceLocator("page 12, revised result", publication_title="Fixture report"),
                    conditions=(), evidence_status="reported",
                )
                corrected, = self.review(self.stage(replace(first, values=(value, *first.values[1:]))))
                self.assertEqual(corrected.identity.revision, 2)

                replay = extract(original)
                self.assertEqual(replay, candidate)
                self.assertEqual(self.review(replay), (first,))
                self.assertEqual(store.read_record_index(self.destination, source_id=source).records, (corrected,))

                modified = self.register(
                    source, resource, original.path.name, original.path.read_text().replace(literal, changed),
                )
                update = extract(modified)
                self.assertNotEqual(update.sha256, candidate.sha256)
                third, = self.review(update)
                self.assertEqual((third.identity.revision, third.values[0].original_value), (3, changed))
                self.assertEqual(extract(modified), update)

    def test_queries_leave_missing_folder_untouched_and_support_original_and_revised_values(self):
        self.assertEqual(store.read_record_index(None).state, IndexState.UNINDEXED)
        self.assertEqual(store.read_record_index(self.destination).state, IndexState.UNINDEXED)
        self.assertFalse(self.destination.exists())
        original = self.manual()
        validation = store.validate_candidate(self.catalogue, self.destination, original)
        self.assertEqual(validation.errors, ())
        self.assertIn("density", validation.findings[0])
        first, = self.review(original)
        self.assertEqual(first.identity.revision, 1)
        corrected = self.manual("3.2")
        second, = self.review(corrected, "Corrected transcription against table 2")
        self.assertEqual(second.identity.revision, 2)
        self.assertEqual(self.review(original), (first,))
        before = {path: path.read_bytes() for path in self.destination.rglob("*") if path.is_file()}
        index = store.read_record_index(self.destination, source_id="002", record_id="Soil.Concrete")
        self.assertEqual(index.records, (second,))
        self.assertEqual(store.read_record_index(self.destination, revision=1).records, (first,))
        self.assertEqual(set(before), {path for path in self.destination.rglob("*") if path.is_file()})
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)
        match, = self.catalogue.search("Grade A", index=index).records
        self.assertEqual(match.record.values[1].evidence_status, "unavailable")
        with closing(sqlite3.connect(self.primary)) as connection:
            row = connection.execute("""
                SELECT records.supersedes, reviews.reason
                FROM records JOIN reviews ON reviews.sha256 = records.candidate_sha256
                WHERE records.revision = 2
            """).fetchone()
        self.assertEqual(row, (1, "Corrected transcription against table 2"))

    def test_registered_correction_preserves_conversion_dependency_and_originals(self):
        artifact = self.modelica()
        dependency = self.base_classes()
        inputs = (artifact.path, dependency.path, self.root / "Soil.mo", self.root / "BaseClasses.mo",
                  artifact.manifest_path, dependency.manifest_path)
        originals = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs}
        candidate = store.extract_candidate(self.catalogue, self.destination, source_id="002", artifact_sha256=artifact.sha256)
        first, = self.review(candidate)
        conductivity, density, heat = first.values
        converted = replace(
            heat, original_value="0.840", original_unit="kJ/(kg·K)", normalized_value=840, normalized_unit="J/(kg·K)",
            source_locator=replace(heat.source_locator, location="line 7, source table c"),
        )
        added = PropertyValue(
            "porosity", "Porosity", "0.14", "1", "source table",
            replace(heat.source_locator, location="line 8, source table porosity"),
        )
        corrected = replace(first, identity=replace(first.identity, revision=1), values=(conductivity, density, converted, added))
        for value, error in (
            (replace(converted, normalized_value=0.840), "normalized value does not match"),
            (replace(converted, normalized_unit="kg/m3"), "normalized value does not match"),
            (replace(converted, original_unit="kg/m³", normalized_unit="kg/m³", normalized_value=0.840),
             "normalized value does not match"),
            (replace(converted, original_unit="unsupported-unit", normalized_unit="unsupported-unit", normalized_value=0.840),
             "normalized value does not match"),
            (replace(converted, source_locator=replace(converted.source_locator, filename="alias.mo")), "property provenance differs"),
            (replace(converted, source_locator=replace(converted.source_locator, url=dependency.manifest_path.as_uri())),
             "property provenance differs"),
            (replace(converted, source_locator=replace(converted.source_locator, artifact_sha256="1" * 64)),
             "no verified staged original"),
            (replace(converted, conditions=tuple(pair for pair in converted.conditions if pair[0] != "Modelica unit declaration")),
             "requires the BaseClasses declaration"),
            (replace(converted, conditions=tuple(
                (name, value.replace("line 6", "line 5") if name == "Modelica unit declaration" else value)
                for name, value in converted.conditions
            )), "reviewed adapter dependency locator"),
        ):
            with self.subTest(error=error, value=value):
                rejected = self.stage(replace(corrected, values=(value,)))
                with self.assertRaisesRegex(store.StoreError, error):
                    self.review(rejected)
        staged = self.stage(corrected)
        self.assertEqual(staged.manifests, candidate.manifests)
        saved = dependency.path.read_bytes()
        dependency.path.write_bytes(b"changed unit declarations")
        with self.assertRaisesRegex(store.StoreError, "Original SHA-256 or size differs"):
            self.review(staged)
        dependency.path.write_bytes(saved)
        second, = self.review(staged, "Checked source table units and added porosity")
        self.assertEqual(second.identity.revision, 2)
        latest = store.read_record_index(self.destination)
        match, = self.catalogue.search("Concrete", property="porosity", index=latest).records
        self.assertEqual(match.values, (added,))
        self.assertEqual(latest.records[0].values[2], converted)
        self.assertEqual(store.read_record_index(self.destination, revision=1).records, (first,))
        self.assertEqual({path: hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs}, originals)

    def test_reported_unit_survives_when_normalization_is_unavailable(self):
        baseline = self.manual().records[0]
        reported = replace(
            baseline.values[0], property_id="specific_heat_capacity", property_name="Specific heat capacity",
            original_value="0.84", original_unit="publisher-unit",
        )
        generic = replace(
            reported, property_id="porosity", property_name="Porosity", original_unit="1",
            normalized_value=0.84, normalized_unit="1",
        )
        candidate = self.stage(replace(baseline, values=(reported, generic)))
        self.assertEqual(self.review(candidate)[0].values, (reported, generic))

    def test_modelica_correction_cannot_drop_the_reviewed_base_classes_reference(self):
        artifact = self.modelica()
        dependency = self.base_classes()
        candidate = store.extract_candidate(self.catalogue, self.destination, source_id="002", artifact_sha256=artifact.sha256)
        first, = self.review(candidate)
        stripped = replace(first.values[0], conditions=(), evidence_status="source table")
        self.assert_rejects_stripped_dependency(replace(first, values=(stripped, *first.values[1:])), dependency)

    def test_hannover_correction_cannot_keep_sample_conditions_after_dropping_the_metadata_reference(self):
        dependency = self.register(
            "001", "materials", "materials.csv",
            "material_name,category,description,measurement_date\nexample,roof,Ceramic sample,2024-08-03\n",
        )
        readings = self.register(
            "001", "brdf-spectral", "readings.csv",
            "material_name,theta_in,phi_in,theta_out,phi_out,w400,w405\nexample,0,0,9,180,0.0412,0.06\n",
        )
        candidate = store.extract_candidate(self.catalogue, self.destination, source_id="001", artifact_sha256=readings.sha256)
        first, = self.review(candidate)
        value, = first.values
        stripped = replace(value, conditions=tuple(pair for pair in value.conditions if pair[0] != "Hannover material metadata"))
        self.assert_rejects_stripped_dependency(replace(first, values=(stripped,)), dependency)

    def assert_rejects_stripped_dependency(self, record, dependency):
        original = dependency.path.read_bytes()
        dependency.path.write_bytes(b"damaged dependency")
        staged = self.stage(record)
        self.assertIn(dependency.sha256, {manifest.sha256 for manifest in staged.manifests})
        errors = store.validate_candidate(self.catalogue, self.destination, staged).errors
        self.assertTrue(any("Original SHA-256 or size differs" in error for error in errors))
        with self.assertRaisesRegex(store.StoreError, "reviewed adapter dependency locator"):
            self.review(staged)
        dependency.path.write_bytes(original)
        with self.assertRaisesRegex(store.StoreError, "reviewed adapter dependency locator"):
            self.review(staged)
        self.assertEqual(store.read_record_index(self.destination).records[0].identity.revision, 1)

    def test_pending_manifest_is_ignored_until_registration_finishes(self):
        artifact = self.modelica()
        self.base_classes()
        pending = self.destination / ".catalogue" / "pending" / "002" / "soil" / artifact.manifest_path.name
        pending.parent.mkdir(parents=True, exist_ok=True)
        artifact.manifest_path.rename(pending)
        with self.assertRaisesRegex(store.StoreError, "No verified local manifest for 002/solids, 002/soil"):
            store.extract_candidate(self.catalogue, self.destination, source_id="002", artifact_sha256=artifact.sha256)

    def test_invalid_manual_provenance_remains_staged_and_fails_review(self):
        valid, = self.manual().records
        value = replace(valid.values[0], source_locator=SourceLocator("page 12"))
        invalid = self.stage(replace(valid, values=(value,)))
        warnings = store.validate_candidate(self.catalogue, self.destination, invalid)
        self.assertIn("publication title", warnings.errors[0])
        with self.assertRaisesRegex(store.StoreError, "Candidate validation failed"):
            self.review(invalid)
        self.assertFalse(self.primary.exists())
        self.assertEqual(store.read_candidate(self.destination, invalid.sha256), invalid)

    def test_competing_corrections_reject_stale_base_and_preserve_recovery(self):
        first, = self.review(self.manual())
        edit = replace(first, values=(first.values[0], replace(first.values[1], original_value="1950", evidence_status="reported")))
        candidates = (self.manual("3.2"), self.stage(edit))
        barrier = Barrier(len(candidates))

        def write(candidate):
            barrier.wait(timeout=10)
            try:
                return self.review(candidate)
            except store.StoreError as exc:
                return str(exc)

        with ThreadPoolExecutor(max_workers=len(candidates)) as executor:
            outcomes = list(executor.map(write, candidates))
        accepted = [outcome for outcome in outcomes if isinstance(outcome, tuple)]
        rejected = [outcome for outcome in outcomes if isinstance(outcome, str)]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 1)
        self.assertIn("candidate based on revision 1, latest reviewed revision is 2", rejected[0])
        winner = candidates[outcomes.index(accepted[0])]
        second, = accepted[0]
        self.assertEqual(self.review(winner), (second,))
        late = self.manual("3.3")
        with self.assertRaisesRegex(store.StoreError, "Revision conflict"):
            self.review(late)
        third, = self.review(self.manual("3.3", revision=2))
        self.primary.write_bytes(b"corrupt")
        index = store.read_record_index(self.destination)
        self.assertEqual(index.state, IndexState.UNAVAILABLE)
        self.assertTrue(self.catalogue.search("reflectance", index=index).sources)
        self.assertEqual(store.recover_record_index(self.destination), self.primary)
        self.assertEqual(self.review(winner), (second,))
        for record in (first, second, third):
            self.assertEqual(store.read_record_index(self.destination, revision=record.identity.revision).records, (record,))

    def test_record_payload_corruption_keeps_an_independent_source_readable(self):
        first, = self.review(self.manual())
        independent, = self.review(self.manual("2.0", source_id="001", material="Roof", record_id="Tile"))
        with closing(sqlite3.connect(self.primary)) as connection, connection:
            connection.execute(
                "UPDATE records SET payload = replace(payload, ?, ?) WHERE source_id = ?",
                ('"original_value":"3.1"', '"original_value":"9.9"', "002"),
            )
        index = store.read_record_index(self.destination)
        self.assertEqual(index.state, IndexState.AVAILABLE)
        self.assertEqual(index.records, (independent,))
        self.assertIn("Source 002, release 15.0.0, resource soil, record Soil.Concrete, revision 1", index.diagnostics[0])
        self.assertEqual(store.read_record_index(self.destination, source_id="001").records, (independent,))
        store.recover_record_index(self.destination)
        self.assertEqual(store.read_record_index(self.destination, source_id="002").records, (first,))

    def test_source_prefilter_decodes_only_matching_payloads(self):
        self.review(self.manual())
        first, = self.review(self.manual(source_id="001", material="Roof", record_id="Tile"))
        full = store.read_record_index(self.destination)
        ids = self.catalogue.source_ids_matching(source="001")
        with patch.object(store, "_record_from_row", wraps=store._record_from_row) as decode:
            narrowed = store.read_record_index(self.destination, restrict_sources=ids)
            self.assertEqual(narrowed.records, (first,))
            self.assertEqual(self.catalogue.search(source="001", index=full),
                             self.catalogue.search(source="001", index=narrowed))
            self.assertEqual(store.read_record_index(self.destination, restrict_sources=()).records, ())
            self.assertEqual(decode.call_count, 1)

    def test_selected_lookup_staging_and_review_use_record_keys_with_an_established_backup(self):
        unrelated, = self.review(self.manual())
        first, = self.review(self.manual(source_id="001", material="Roof", record_id="Tile"))
        with closing(sqlite3.connect(self.primary)) as connection, connection:
            connection.execute("UPDATE records SET payload = '{}' WHERE source_id = '002'")
        statements = []
        connect = sqlite3.connect

        def trace(*args, **kwargs):
            connection = connect(*args, **kwargs)
            connection.set_trace_callback(statements.append)
            return connection

        selectors = dict(source_id="001", release="1.0", resource_id="dataset", record_id="Tile")
        with (
            patch.object(sqlite3, "connect", side_effect=trace),
            patch.object(store, "_record_from_row", wraps=store._record_from_row) as decode,
        ):
            exact = store.read_record_index(self.destination, revision=1, **selectors)
            self.assertEqual(exact.records, (first,))
            self.assertEqual(exact.indexed_source_ids, {"001"})
            missing = store.read_record_index(self.destination, revision=9, **selectors)
            self.assertEqual(missing.records, ())
            self.assertEqual(missing.indexed_source_ids, {"001"})
            update = self.manual("3.2", source_id="001", material="Roof", record_id="Tile")
            self.assertEqual(update.base_revisions, (1,))
            self.assertEqual(decode.call_count, 1)
            reviewed, = self.review(update)
            self.assertEqual(reviewed.identity.revision, 2)
            self.assertEqual(decode.call_count, 1)
            self.assertEqual(self.review(update), (reviewed,))
            self.assertEqual([call.args[:5] for call in decode.call_args_list], [
                ("001", "1.0", "dataset", "Tile", 1),
                ("001", "1.0", "dataset", "Tile", 2),
                ("001", "1.0", "dataset", "Tile", 2),
            ])

        self.assertFalse(any(
            keyword in sql.lower() for sql in statements
            for keyword in ("quick_check", "foreign_key_check", "select distinct")
        ))
        for sql in (sql for sql in statements if sql.lstrip().startswith("SELECT")):
            if ".reviews" in sql:
                self.assertIn(f"WHERE sha256 = '{update.sha256}'", sql)
            else:
                self.assertIn("source_id = '001'", sql)
                if sql != "SELECT 1 FROM records WHERE source_id = '001' LIMIT 1":
                    self.assertIn("record_id = 'Tile'", sql)

        damaged = store.read_record_index(self.destination, source_id="002", record_id="Soil.Concrete", revision=1)
        self.assertEqual(damaged.records, ())
        self.assertIn("SHA-256 differs", damaged.diagnostics[0])
        self.assertEqual(store.recover_record_index(self.destination), self.primary)
        self.assertEqual(store.read_record_index(self.destination).records, (reviewed, unrelated))
        self.assertEqual(store.read_record_index(self.destination, revision=1, **selectors).records, (first,))

    def test_review_with_a_missing_backup_preserves_previous_reviews_in_both_copies(self):
        first, = self.review(self.manual())
        self.backup.unlink()
        second, = self.review(self.manual("3.2"))
        self.primary.unlink()
        self.assertEqual(store.recover_record_index(self.destination), self.primary)
        self.assertEqual(store.read_record_index(self.destination).records, (second,))
        self.assertEqual(store.read_record_index(self.destination, revision=1).records, (first,))

    def test_recovery_keeps_the_newest_valid_review_history(self):
        first, = self.review(self.manual())
        old_index = self.primary.read_bytes()
        second, = self.review(self.manual("3.2"))
        self.primary.write_bytes(old_index)
        candidate = self.manual("3.3")
        with self.assertRaisesRegex(store.StoreError, "differ for the latest reviewed revision"):
            self.review(candidate)
        self.assertEqual(store.recover_record_index(self.destination), self.primary)
        self.assertEqual(store.read_record_index(self.destination).records, (second,))
        self.assertEqual(store.read_record_index(self.destination, revision=1).records, (first,))
        with self.assertRaisesRegex(store.StoreError, "Revision conflict"):
            self.review(candidate)
        self.assertEqual(self.review(self.manual("3.3", revision=2))[0].identity.revision, 3)

    def test_recovery_detects_a_missing_newest_row_with_the_review_and_other_records_present(self):
        first, = self.review(self.manual())
        edited, = self.manual("3.2").records
        additional = replace(edited, identity=replace(edited.identity, source_record_id="Soil.Granite"), material="Granite")
        manual = self.root / "manual.json"
        manual.write_text(json.dumps([asdict(edited), asdict(additional)]), encoding="utf-8")
        candidate = store.stage_manual_candidate(self.destination, "002", manual)
        reviewed = self.review(candidate)
        with closing(sqlite3.connect(self.primary)) as connection, connection:
            connection.execute("DELETE FROM records WHERE record_id = 'Soil.Concrete' AND revision = 2")
        update = self.manual("3.3")
        with self.assertRaisesRegex(store.StoreError, "differ for the latest reviewed revision"):
            self.review(update)
        self.assertEqual(store.recover_record_index(self.destination), self.primary)
        self.assertEqual(store.read_record_index(self.destination).records, reviewed)
        self.assertEqual(store.read_record_index(self.destination, revision=1, record_id="Soil.Concrete").records, (first,))
        with closing(sqlite3.connect(self.primary)) as connection, connection:
            connection.execute("DELETE FROM records WHERE record_id = 'Soil.Concrete' AND revision = 2")
        with closing(sqlite3.connect(self.backup)) as connection, connection:
            connection.execute("DELETE FROM records WHERE record_id = 'Soil.Granite'")
        before = (self.primary.read_bytes(), self.backup.read_bytes())
        with self.assertRaisesRegex(store.StoreError, "No valid reviewed index"):
            store.recover_record_index(self.destination)
        self.assertEqual((self.primary.read_bytes(), self.backup.read_bytes()), before)

    def test_failed_write_rolls_back_both_indexes_and_retry_retains_independent_source(self):
        first, = self.review(self.manual())
        independent, = self.review(self.manual("2.0", source_id="001", material="Roof", record_id="Tile"))
        update = self.manual("3.2")
        append = store._append_reviews

        def fail_before_commit(connection, candidate, reason):
            append(connection, candidate, reason)
            raise sqlite3.OperationalError("disk is full")

        with patch.object(store, "_append_reviews", side_effect=fail_before_commit):
            with self.assertRaisesRegex(store.StoreError, "disk is full"):
                self.review(update)
        self.assertEqual(store.read_record_index(self.destination, source_id="002").records, (first,))
        self.assertEqual(store.read_record_index(self.destination, source_id="001").records, (independent,))
        self.primary.unlink()
        self.assertEqual(store.read_record_index(self.destination).state, IndexState.UNAVAILABLE)
        store.recover_record_index(self.destination)
        self.assertEqual(store.read_record_index(self.destination).records, (independent, first))
        second, = self.review(update)
        self.assertEqual(second.identity.revision, 2)
        self.backup.write_bytes(b"corrupt")
        self.assertEqual(store.read_record_index(self.destination, source_id="002").records, (second,))
        store.recover_record_index(self.destination)
        self.primary.write_bytes(b"corrupt")
        store.recover_record_index(self.destination)
        self.assertEqual(store.read_record_index(self.destination, source_id="002").records, (second,))

    def test_process_exit_during_review_preserves_last_committed_revision(self):
        first, = self.review(self.manual())
        pending = self.manual("3.2" + "0" * 150_000)
        crashed = subprocess.run(
            [sys.executable, "-B", "-c", """
import os
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[3])
import material_catalogue_store as store
from material_catalogue import load_catalogue

append = store._append_reviews
def leave_before_commit(connection, candidate, reason):
    connection.execute('PRAGMA main.cache_size = 1')
    connection.execute('PRAGMA recovery.cache_size = 1')
    append(connection, candidate, reason)
    os._exit(55)

store._append_reviews = leave_before_commit
store.review_candidate(load_catalogue(), Path(sys.argv[1]), sys.argv[2], 'Interrupted')
""", str(self.destination), pending.sha256, str(SKILL_SCRIPTS)],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=20,
        )
        self.assertEqual(crashed.returncode, 55, crashed.stderr)
        self.assertTrue(list(self.primary.parent.glob("*-journal")))
        store.recover_record_index(self.destination)
        self.assertEqual(store.read_record_index(self.destination).records, (first,))
        self.assertEqual(self.review(pending)[0].identity.revision, 2)
