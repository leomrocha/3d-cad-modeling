"""Verify local catalogue extraction against synthetic source files."""

import hashlib
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from functools import cached_property
from pathlib import Path

SKILL_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "material-catalogue" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))

from material_catalogue import IndexState, RecordIndex, load_catalogue
from material_catalogue_adapters.hannover import HannoverExtractionError, extract_hannover
from material_catalogue_adapters.modelica import ModelicaExtractionError, extract_modelica
from material_catalogue_download import ArtifactManifest, read_manifest, register_original


_MODELICA_NAMESPACE = "Buildings.HeatTransfer.Data"
_MODELICA_FIELDS = """
    parameter Modelica.Units.SI.ThermalConductivity k;
    parameter Modelica.Units.SI.Density d(displayUnit="g/cm3");
    parameter Modelica.Units.SI.SpecificHeatCapacity c;
"""


class ModelicaAdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.destination = Path(temporary.name).resolve()
        self.catalogue = load_catalogue()

    def manifest(self, resource_id, text):
        resource = self.catalogue.get_resource("002", resource_id)
        data = text.encode("utf-8")
        path = self.destination / resource.filename
        path.write_bytes(data)
        return ArtifactManifest(
            source_id="002", release=resource.release, resource_id=resource_id,
            original_filename=resource.filename, publisher_url=resource.url, local_path=str(path),
            sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data),
            checksum_algorithm=None, checksum=None, acquired_at="2026-12-04",
            acquisition="synthetic test",
        )

    def base_manifest(self, solid_fields=_MODELICA_FIELDS, soil_fields=_MODELICA_FIELDS):
        return self.manifest("base-classes", f"""within {_MODELICA_NAMESPACE};
package BaseClasses
  record Material "Solid base"
    {solid_fields}
  end Material;
  record ThermalProperties "Soil base"
    {soil_fields}
  end ThermalProperties;
end BaseClasses;
""")

    def material_manifest(self, package, records):
        base = "Material" if package == "Solids" else "ThermalProperties"
        return self.manifest(package.lower(), f"""within {_MODELICA_NAMESPACE};
package {package}
  record Generic
    extends {_MODELICA_NAMESPACE}.BaseClasses.{base};
  end Generic;
{records}
end {package};
""")

    def extract(self, material, base_classes):
        return extract_modelica(destination=self.destination, material=material, base_classes=base_classes)

    def test_solid_and_soil_concrete_are_distinct_with_native_literals_and_declared_units(self):
        base_classes = self.base_manifest()
        records = []
        for package, k, d in (("Solids", "1.4", "2240"), ("Soil", "3.1", "2000")):
            with self.subTest(package=package):
                material = self.material_manifest(package, f"""
  record Concrete = {_MODELICA_NAMESPACE}.{package}.Generic (
    k={k},
    d={d},
    c=8.40e2) "Concrete (k={k})";
""")
                extracted, diagnostics = self.extract(material, base_classes)
                self.assertEqual(diagnostics, ())
                record, = extracted
                records.append(record)
                self.assertEqual(record.material, "Concrete")
                self.assertEqual(record.grade, f"{package}.Concrete")
                self.assertEqual(record.identity.source_record_id, f"{_MODELICA_NAMESPACE}.{record.grade}")
                self.assertEqual(record.identity.release, "15.0.0")
                self.assertEqual(record.identity.resource_id, package.lower())
                for value, (symbol, line, literal, number, unit) in zip(record.values, (
                    ("k", 8, k, float(k), "W/(m.K)"),
                    ("d", 9, d, float(d), "kg/m3"),
                    ("c", 10, "8.40e2", 840.0, "J/(kg.K)"),
                ), strict=True):
                    self.assertEqual(value.original_value, literal)
                    self.assertEqual(value.original_unit, unit)
                    self.assertEqual(value.normalized_value, number)
                    self.assertEqual(value.normalized_unit, unit)
                    self.assertEqual(value.evidence_status, "library-default")
                    self.assertEqual(value.source_locator.filename, material.original_filename)
                    self.assertEqual(value.source_locator.artifact_sha256, material.sha256)
                    self.assertEqual(value.source_locator.url, material.publisher_url)
                    self.assertEqual(value.source_locator.location, f"line {line}, {record.identity.source_record_id}.{symbol}")
                    self.assertIn(base_classes.sha256, dict(value.conditions)["Modelica unit declaration"])
        self.assertNotEqual(records[0].identity, records[1].identity)
        self.assertEqual([value.property_id for value in records[0].values],
                         ["thermal_conductivity", "density", "specific_heat_capacity"])

    def test_unsupported_value_and_missing_field_keep_independent_values_visible(self):
        material = self.material_manifest("Solids", f"""
  // record Ignored = {_MODELICA_NAMESPACE}.Solids.Generic (k=99);
  record PartialBoard = {_MODELICA_NAMESPACE}.Solids.Generic (
    k=custom(2, 4), /* d=999, */ c= +8.0e2) "Text mentioning record Shadow";
  record CompleteBoard = {_MODELICA_NAMESPACE}.Solids.Generic (
    k=0.25, d=700, c=840) "Board (k=0.40)";
  record QuotedBoard = {_MODELICA_NAMESPACE}.Solids.Generic (
    k="not numeric", d=700, c=840);
""")
        records, diagnostics = self.extract(material, self.base_manifest())
        self.assertEqual([record.grade for record in records],
                         ["Solids.PartialBoard", "Solids.CompleteBoard", "Solids.QuotedBoard"])
        conductivity, density, heat_capacity = records[0].values
        self.assertEqual(conductivity.original_unit, "W/(m.K)")
        self.assertIsNone(conductivity.original_value)
        self.assertIsNone(conductivity.normalized_value)
        self.assertEqual(conductivity.evidence_status, "unavailable")
        self.assertEqual(density.evidence_status, "unavailable")
        self.assertEqual(heat_capacity.normalized_value, 800.0)
        self.assertIn("unsupported numeric expression 'custom(2, 4)'", diagnostics[0])
        self.assertIn("parameter assignment is missing", diagnostics[1])
        self.assertIn('unsupported numeric expression \'"not numeric"\'', diagnostics[3])
        conflict = records[1].values[0]
        self.assertEqual(conflict.original_value, "0.25")
        self.assertEqual(dict(conflict.conditions)["Modelica record description"], "Board (k=0.40)")
        self.assertEqual(dict(conflict.conditions)["Modelica source conflict"],
                         "record description gives k=0.40 and parameter binding gives k=0.25")
        self.assertIn("record description gives k=0.40", diagnostics[2])

    def test_unknown_unit_is_unavailable_in_its_own_base_record(self):
        material = self.material_manifest("Soil", f"""
  record Example = {_MODELICA_NAMESPACE}.Soil.Generic (k=1.2, d=500, c=900);
""")
        base_classes = self.base_manifest(soil_fields=_MODELICA_FIELDS.replace("ThermalConductivity", "Length"))
        records, diagnostics = self.extract(material, base_classes)
        conductivity, density, heat_capacity = records[0].values
        self.assertEqual(conductivity.original_value, "1.2")
        self.assertIsNone(conductivity.original_unit)
        self.assertIsNone(conductivity.normalized_value)
        self.assertEqual(conductivity.evidence_status, "unavailable")
        self.assertEqual(density.normalized_value, 500.0)
        self.assertEqual(heat_capacity.normalized_value, 900.0)
        self.assertEqual(len(diagnostics), 1)
        self.assertIn("unresolved BaseClasses unit", diagnostics[0])

    def test_manifest_mismatch_and_changed_bytes_fail_before_extraction(self):
        material = self.material_manifest("Solids", f"""
  record Example = {_MODELICA_NAMESPACE}.Solids.Generic (k=1.2, d=500, c=900);
""")
        base_classes = self.base_manifest()
        with self.assertRaisesRegex(ModelicaExtractionError, "Expected pinned LBNL Modelica resource"):
            self.extract(material, replace(base_classes, release="14.0.0"))
        with self.assertRaisesRegex(ModelicaExtractionError, "Expected pinned LBNL Modelica resource"):
            self.extract(material, replace(base_classes, publisher_url="https://example.invalid/BaseClasses.mo"))
        source_file = Path(material.local_path)
        source_file.write_bytes(source_file.read_bytes().replace(b"1.2", b"2.4"))
        with self.assertRaisesRegex(ModelicaExtractionError, "SHA-256 or size differs"):
            self.extract(material, base_classes)

    def test_registered_original_uses_the_supplied_basename_in_the_locator(self):
        material = self.material_manifest("Solids", f"""
  record Example = {_MODELICA_NAMESPACE}.Solids.Generic (k=1.2, d=500, c=900);
""")
        resource = self.catalogue.get_resource("002", "solids")
        supplied = Path(material.local_path).rename(self.destination / "acquired-Solids.mo")
        result = register_original(
            source_id="002", resource=replace(resource, size_bytes=material.size_bytes), release=resource.release,
            destination=self.destination, file=supplied,
        )
        manifest = read_manifest(
            destination=self.destination, source_id="002", resource_id=resource.id, sha256=result.sha256,
        )
        records, diagnostics = self.extract(manifest, self.base_manifest())
        self.assertEqual(diagnostics, ())
        self.assertEqual(records[0].values[0].source_locator.filename, "acquired-Solids.mo")

    def test_conflicting_manifests_are_reported_on_diagnostics_and_property_evidence(self):
        material = self.material_manifest("Solids", f"""
  record Example = {_MODELICA_NAMESPACE}.Solids.Generic (k=1.2, d=500, c=custom(900));
""")
        base_classes = self.base_manifest()
        resource = self.catalogue.get_resource("002", "base-classes")
        result = register_original(
            source_id="002", resource=resource, release=resource.release,
            destination=self.destination, file=Path(base_classes.local_path),
        )
        base_classes = read_manifest(
            destination=self.destination, source_id="002", resource_id=resource.id, sha256=result.sha256,
        )
        self.assertIn("Publisher records 7302 bytes", base_classes.conflict)
        material_conflict = "Release '15.0.0' already has a different SHA-256."
        for candidate in (material, replace(material, conflict=material_conflict)):
            with self.subTest(material_conflict=candidate.conflict):
                records, diagnostics = self.extract(candidate, base_classes)
                self.assertIn(base_classes.conflict, diagnostics[0 if candidate.conflict is None else 1])
                conductivity, _, heat_capacity = records[0].values
                self.assertEqual(conductivity.original_value, "1.2")
                self.assertEqual(conductivity.normalized_value, 1.2)
                self.assertEqual(conductivity.evidence_status, "library-default (manifest conflict)")
                self.assertEqual(heat_capacity.evidence_status, "unavailable")
                for value in (conductivity, heat_capacity):
                    conditions = dict(value.conditions)
                    base_evidence = conditions["Modelica BaseClasses manifest conflict"]
                    self.assertIn(f"BaseClasses.mo (002/base-classes, SHA-256 {base_classes.sha256})", base_evidence)
                    self.assertIn(base_classes.conflict, base_evidence)
                    if candidate.conflict:
                        finding = conditions["Modelica material manifest conflict"]
                        self.assertIn(material.sha256, finding)
                        self.assertIn(material_conflict, finding)
                        self.assertIn(finding, diagnostics[0])


_HANNOVER_ANGLES = "material_name,theta_in,phi_in,theta_out,phi_out"
_HANNOVER_MATERIALS = (
    "material_name,category,description,measurement_date\n"
    'roofing_tiles,roof,"Clay tiles, satin finish",2026-01-15\n'
    "asphalt,ground,Asphalt from demolition waste,2024-09-25\n"
)


class HannoverAdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.destination = Path(temporary.name).resolve()
        self.catalogue = load_catalogue()

    @cached_property
    def materials(self):
        return self.manifest("materials", _HANNOVER_MATERIALS)

    def manifest(self, resource_id, text):
        resource = self.catalogue.get_resource("001", resource_id)
        resource = replace(resource, size_bytes=len(text.encode("utf-8")))
        with tempfile.TemporaryDirectory() as folder:
            filename = f"synthetic-{resource.filename}"
            path = Path(folder) / filename
            path.write_text(text, encoding="utf-8", newline="")
            result = register_original(
                source_id="001", release=resource.release, resource=resource,
                destination=self.destination, file=path,
            )
        manifest = read_manifest(
            destination=self.destination, source_id="001", resource_id=resource_id, sha256=result.sha256,
        )
        self.assertFalse(Path(manifest.local_path).is_absolute())
        return manifest

    def extract(self, measurements, materials=None):
        return extract_hannover(
            destination=self.destination, materials=materials or self.materials, measurements=measurements,
        )

    def test_joins_exact_material_ids_and_distinguishes_broadband_and_spectral_brdf(self):
        broadband = self.manifest("brdf-am15g", f"{_HANNOVER_ANGLES},brdf\n"
                                  "asphalt,1,2,3,4,0.07\nroofing_tiles,0.0,0.0,9.0,180.0,0.0412\n")
        spectral = self.manifest("brdf-spectral", f"{_HANNOVER_ANGLES},w400,w405,w1030\n"
                                  "roofing_tiles,0.0,0.0,9.0,180.0,0.5862,-0.002,7.353e-1\n")
        records, diagnostics = self.extract(broadband)
        self.assertEqual(diagnostics, ())
        ground, roof = records
        self.assertEqual(ground.material, "asphalt")
        self.assertEqual(dict(ground.values[0].conditions)["Sample category"], "ground")
        self.assertEqual(roof.material, "roofing tiles")
        self.assertEqual(roof.identity.source_record_id, "roofing_tiles")
        self.assertEqual(roof.identity.release, "1.0")
        self.assertEqual(roof.identity.resource_id, "brdf-am15g")

        value, = roof.values
        conditions = dict(value.conditions)
        self.assertEqual(value.property_id, "brdf_am15g")
        self.assertEqual(value.original_value, "0.0412")
        self.assertEqual(value.normalized_value, 0.0412)
        self.assertEqual(value.original_unit, "sr⁻¹")
        self.assertEqual(value.normalized_unit, "sr⁻¹")
        self.assertEqual(value.evidence_status, "AM1.5G-weighted")
        self.assertEqual(conditions["Spectral weighting"], "AM1.5G")
        angles = {"theta_in (°)": "0.0", "phi_in (°)": "0.0", "theta_out (°)": "9.0", "phi_out (°)": "180.0"}
        self.assertEqual({key: conditions[key] for key in angles}, angles)
        self.assertEqual(conditions["Sample description"], "Clay tiles, satin finish")
        self.assertEqual(conditions["Measurement date"], "2026-01-15")
        self.assertIn(f"{self.materials.original_filename}, line 2, SHA-256 {self.materials.sha256}",
                      conditions["Hannover material metadata"])
        self.assertEqual(value.source_locator.location, "line 3, material_name=roofing_tiles, column brdf")
        self.assertEqual(value.source_locator.filename, broadband.original_filename)
        self.assertEqual(value.source_locator.artifact_sha256, broadband.sha256)
        self.assertEqual(value.source_locator.url, broadband.publisher_url)
        self.assertIsNone(roof.grade)

        spectra, diagnostics = self.extract(spectral)
        self.assertEqual(diagnostics, ())
        spectrum, = spectra
        self.assertNotEqual(spectrum.identity, roof.identity)
        self.assertEqual(spectrum.identity.resource_id, "brdf-spectral")
        spectral_value, = spectrum.values
        spectral_conditions = dict(spectral_value.conditions)
        self.assertEqual(spectral_value.property_id, "brdf_spectral")
        self.assertEqual(json.loads(spectral_value.original_value), ["0.5862", "-0.002", "7.353e-1"])
        self.assertEqual(json.loads(spectral_conditions["Wavelength axis (nm)"]), [400, 405, 1030])
        self.assertEqual({key: spectral_conditions[key] for key in angles}, angles)
        self.assertNotIn("Spectral weighting", spectral_conditions)
        self.assertEqual(spectral_value.evidence_status, "measured")
        self.assertEqual(spectral_value.original_unit, "sr⁻¹")
        self.assertIsNone(spectral_value.normalized_value)
        self.assertIsNone(spectral_value.normalized_unit)
        self.assertEqual(spectral_value.source_locator.location,
                         "line 2, material_name=roofing_tiles, wavelength columns (see line 1)")
        self.assertEqual(spectral_value.source_locator.artifact_sha256, spectral.sha256)

    def test_indexed_creaton_visio_grade_and_brdf_lookup_matches_only_roofing_tiles(self):
        grade = "Creaton Visio"
        materials = self.manifest("materials", _HANNOVER_MATERIALS.replace(
            "Clay tiles, satin finish", f"Clay tiles ({grade}), satin finish",
        ).replace("Asphalt from demolition waste", f"Asphalt reference sample ({grade})"))
        row = "roofing_tiles,0,0,9,180,0.0412\nasphalt,0,0,9,180,0.06\n"
        measurements = (
            self.manifest("brdf-am15g", f"{_HANNOVER_ANGLES},brdf\n{row}"),
            self.manifest("brdf-spectral", f"{_HANNOVER_ANGLES},w400\n{row}"),
        )
        indexed = []
        for artifact in measurements:
            records, diagnostics = self.extract(artifact, materials)
            self.assertEqual(diagnostics, ())
            roof, ground = records
            self.assertEqual(roof.grade, grade)
            self.assertIsNone(ground.grade)
            indexed.extend(records)

        result = self.catalogue.search(
            grade, source="001", grade=grade, property="BRDF",
            index=RecordIndex(IndexState.AVAILABLE, tuple(indexed)),
        )
        self.assertEqual(
            [(match.record.identity.source_record_id, match.record.identity.resource_id) for match in result.records],
            [("roofing_tiles", "brdf-am15g"), ("roofing_tiles", "brdf-spectral")],
        )
        self.assertEqual([match.values[0].original_unit for match in result.records], ["sr⁻¹", "sr⁻¹"])

    def test_partial_cells_unknown_material_and_invalid_angle_keep_independent_rows(self):
        spectral = self.manifest("brdf-spectral", f"{_HANNOVER_ANGLES},w400,w405,w1030\n"
                                  "roofing_tiles,0,0,9,180,0.5,,NaN\n"
                                  "roofing_tiles,0,junk,9,180,1,2,3\n"
                                  "unknown,0,0,9,180,1,2,3\n"
                                  "roofing_tiles,0,0,10,180,,NaN,Inf\n"
                                  "asphalt,0,0,9,180,0.001,0.002,0.003\n")
        records, diagnostics = self.extract(spectral)
        roof, ground = records
        partial, unavailable = roof.values
        self.assertEqual(partial.evidence_status, "measured (partial)")
        self.assertEqual(json.loads(partial.original_value), ["0.5", None, None])
        self.assertEqual(json.loads(dict(partial.conditions)["Wavelength axis (nm)"]), [400, 405, 1030])
        self.assertEqual(unavailable.evidence_status, "unavailable")
        self.assertIsNone(unavailable.original_value)
        self.assertEqual(unavailable.original_unit, "sr⁻¹")
        self.assertEqual(ground.values[0].evidence_status, "measured")
        self.assertEqual(len(diagnostics), 4)
        self.assertIn("line 2, roofing_tiles: missing or invalid BRDF at w405, w1030", diagnostics[0])
        self.assertIn("line 3, roofing_tiles: missing or invalid angle at phi_in", diagnostics[1])
        self.assertIn("line 4: material_name 'unknown' has no materials CSV row", diagnostics[2])
        self.assertIn("line 5, roofing_tiles: missing or invalid BRDF at w400, w405, w1030", diagnostics[3])

    def test_short_measurement_rows_do_not_shift_angle_or_wavelength_cells(self):
        spectral = self.manifest("brdf-spectral", f"{_HANNOVER_ANGLES},w400,w405\n"
                                  "roofing_tiles,0,9,180,0.5,0.6\n"
                                  "asphalt,0,0,9,180,0.001,0.002\n")
        records, diagnostics = self.extract(spectral)
        self.assertEqual([record.identity.source_record_id for record in records], ["asphalt"])
        self.assertEqual(json.loads(records[0].values[0].original_value), ["0.001", "0.002"])
        self.assertEqual(diagnostics, (
            f"{spectral.original_filename}, line 2: expected 7 fields, found 6. Skipped this CSV row.",
        ))

    def test_manifest_and_duplicate_conflicts_keep_both_original_measurements(self):
        self.materials = self.manifest("materials", _HANNOVER_MATERIALS +
                                       "roofing_tiles,façade,Another sample,2024-03-01\n")
        broadband = self.manifest("brdf-am15g", f"{_HANNOVER_ANGLES},brdf\n"
                                  "roofing_tiles,0.0,0.0,9.0,180.0,0.0412\n"
                                  "roofing_tiles,0,0,9,180,0.055\n"
                                  "asphalt,0.0,0.0,9.0,180.0,0.06\n")
        conflict = "Release '1.0' already has a different SHA-256."
        records, diagnostics = self.extract(replace(broadband, conflict=conflict))
        roof, ground = records
        self.assertEqual(len(diagnostics), 3)
        self.assertIn(conflict, diagnostics[0])
        self.assertIn("conflicting material metadata", diagnostics[1])
        self.assertIn("conflicting BRDF values for one angular configuration", diagnostics[2])
        self.assertEqual([value.original_value for value in roof.values], ["0.0412", "0.055"])
        for value in roof.values:
            conditions = dict(value.conditions)
            self.assertIn("source conflict", value.evidence_status)
            self.assertIn(conflict, conditions["Hannover brdf-am15g manifest conflict"])
            self.assertIn("line 2", conditions["Hannover material metadata conflict"])
            self.assertIn("line 4", conditions["Hannover material metadata conflict"])
            self.assertIn("Another sample", conditions["Sample metadata (line 4)"])
            self.assertIn("line 2", conditions["Hannover angular measurement conflict"])
            self.assertIn("line 3", conditions["Hannover angular measurement conflict"])
        self.assertEqual(ground.values[0].evidence_status, "AM1.5G-weighted (manifest conflict)")

    def test_invalid_spectral_header_or_artifact_leaves_broadband_extractable(self):
        spectral = self.manifest("brdf-spectral", f"{_HANNOVER_ANGLES},w400,w400.0\n")
        broadband = self.manifest("brdf-am15g", f"{_HANNOVER_ANGLES},brdf\n"
                                  "roofing_tiles,0,0,9,180,0.0412\n")
        with self.assertRaisesRegex(HannoverExtractionError, "duplicate wavelength values"):
            self.extract(spectral)
        with self.assertRaisesRegex(HannoverExtractionError, "Expected pinned Hannover resource 001/brdf-spectral"):
            self.extract(replace(spectral, release="2.0"))
        with self.assertRaisesRegex(HannoverExtractionError, "SHA-256 or size differs"):
            self.extract(replace(spectral, sha256="1" * 64))
        with self.assertRaisesRegex(HannoverExtractionError, "SHA-256 or size differs"):
            self.extract(replace(spectral, size_bytes=spectral.size_bytes + 1))
        with self.assertRaisesRegex(HannoverExtractionError, "Expected pinned Hannover resource"):
            self.extract(replace(spectral, publisher_url=self.materials.publisher_url))
        records, diagnostics = self.extract(broadband)
        self.assertEqual(diagnostics, ())
        self.assertEqual(records[0].values[0].normalized_value, 0.0412)

    def test_artifact_path_rejects_traversal_and_symbolic_links(self):
        readings = self.manifest("brdf-am15g", f"{_HANNOVER_ANGLES},brdf\nroofing_tiles,0,0,9,180,0.0412\n")
        original = self.destination / readings.local_path
        link = self.destination / "alias.csv"
        link.symlink_to(original)
        intermediate = self.destination / "intermediate"
        intermediate.mkdir()
        for path in (link.name, f"{intermediate.name}/../{original.name}", "/outside.csv"):
            with self.subTest(path=path):
                with self.assertRaisesRegex(HannoverExtractionError, "outside|leaves|symbolic"):
                    self.extract(replace(readings, local_path=path))

    def test_multiline_metadata_and_recoverable_csv_syntax_keep_exact_lines(self):
        materials = self.manifest("materials", 'material_name,category,description,measurement_date\r\n'
                                  'roofing_tiles,roof,"Clay tiles\r\non a wood backing",2026-01-15\r\n'
                                  'asphalt,ground,Asphalt from demolition waste,2024-09-25\r\n')
        broadband = self.manifest("brdf-am15g", f"{_HANNOVER_ANGLES},brdf\r\n"
                                  'roofing_tiles,0,0,9,180,"0.50\r\n'
                                  "asphalt,0,0,9,180,0.06\r\n"
                                  "roofing_tiles,0,0,9,180,0.0412\r\n")
        records, diagnostics = self.extract(broadband, materials)
        asphalt, roofing_tiles = records
        self.assertEqual(asphalt.identity.source_record_id, "asphalt")
        self.assertEqual(asphalt.values[0].normalized_value, 0.06)
        self.assertEqual(asphalt.values[0].source_locator.location, "line 3, material_name=asphalt, column brdf")
        value, = roofing_tiles.values
        self.assertEqual(len(diagnostics), 1)
        self.assertIn("line 2: invalid CSV syntax", diagnostics[0])
        self.assertEqual(value.source_locator.location, "line 4, material_name=roofing_tiles, column brdf")
        conditions = dict(value.conditions)
        self.assertEqual(conditions["Sample description"], "Clay tiles\r\non a wood backing")
        self.assertIn("lines 2–3", conditions["Hannover material metadata"])

    def test_invalid_multiline_metadata_identifies_affected_lines(self):
        materials = self.manifest("materials", _HANNOVER_MATERIALS +
                                  'damaged,ground,"Unterminated sample\n'
                                  "brick,facade,Clay brick,2024-09-25\n")
        broadband = self.manifest("brdf-am15g", f"{_HANNOVER_ANGLES},brdf\n"
                                  "brick,0,0,9,180,0.05\n"
                                  "asphalt,0,0,9,180,0.06\n")
        records, diagnostics = self.extract(broadband, materials)
        asphalt, = records
        self.assertEqual(asphalt.identity.source_record_id, "asphalt")
        self.assertIn(f"{materials.original_filename}, lines 4–5: invalid CSV syntax", diagnostics[0])
        self.assertIn("Skipped this CSV line span", diagnostics[0])
        self.assertIn("line 2: material_name 'brick' has no materials CSV row", diagnostics[1])
