"""Verify IFC derivatives using independent reads of native DXF and IFC."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
CATALOGUE_SCRIPTS = ROOT / "skills/material-catalogue/scripts"
TRANSLATION = ROOT / "format_translation"
FIXTURES = ROOT / "tests/fixtures/sat-sab-persistence"
sys.path[0:0] = [str(TRANSLATION), str(SCRIPTS), str(CATALOGUE_SCRIPTS)]

import dxf_material_assignment
from ifc_dxf import ExportError, export
from material_catalogue import load_catalogue
from material_catalogue_store import review_candidate, stage_manual_candidate


@unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("ezdxf", "ifcopenshell")),
                     "requires local ezdxf and IfcOpenShell")
class DXFIFCExport(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        temporary_logs = patch("tempfile.tempdir", str(self.directory))
        temporary_logs.start()
        self.addCleanup(temporary_logs.stop)
        self.catalogue = self.directory / "catalogue"
        self.identity = {
            "source_id": "002", "release": "15.0.0", "resource_id": "soil",
            "source_record_id": "Soil.Concrete", "revision": 1,
        }
        self.review_fixture("+\t2250")

    def review_fixture(self, density):
        source = self.directory / "manual.json"
        rows = [
            ("thermal_conductivity", "Thermal conductivity", "1.25", "W/(m.K)", None, None),
            ("density", "Mass density", density, "kg/m3", None, None),
            ("specific_heat_capacity", "Specific heat capacity", "0.91", "kJ/(kg.K)", 910, "J/(kg.K)"),
        ]
        values = []
        for key, name, number, unit, normalized, normalized_unit in rows:
            row = {
                "property_id": key, "property_name": name, "original_value": number,
                "original_unit": unit, "evidence_status": "library-default",
                "source_locator": {"location": "Table 4, concrete row", "publication_title": "Fixture data"},
            }
            if normalized is not None:
                row.update(normalized_value=normalized, normalized_unit=normalized_unit)
            values.append(row)
        source.write_text(json.dumps({"identity": self.identity, "material": "Concrete", "values": values}),
                          encoding="utf-8")
        catalogue = load_catalogue()
        candidate = stage_manual_candidate(self.catalogue, "002", source, catalogue=catalogue)
        reviewed, = review_candidate(catalogue, self.catalogue, candidate.sha256, "Check material data")
        self.assertEqual(reviewed.identity.revision, 1)

    def drawing(self, binary=False, drawing_units=4, *, change_body=None, assigned=True):
        import ezdxf
        from ezdxf.acis.dxf import export_dxf, load_dxf

        model = ezdxf.new("R2018" if binary else "R2010", units=drawing_units)
        model.layers.new("Display only")
        first = model.modelspace().add_3dsolid({"layer": "Display only"})
        second = model.modelspace().add_3dsolid()
        for solid in (first, second):
            if binary:
                solid.sab = (FIXTURES / "after-reopen.sab").read_bytes()
            else:
                solid.sat = (FIXTURES / "before-save.sat").read_text().splitlines()
        if change_body is not None:
            bodies = load_dxf(first)
            change_body(bodies[0])
            export_dxf(first, bodies)
        source = self.directory / "source.dxf"
        model.saveas(source)
        if not assigned:
            return source, first.dxf.handle, second.dxf.handle
        derivative = self.directory / "assigned.dxf"
        dxf_material_assignment.assign(source, derivative, first.dxf.handle, catalogue_directory=self.catalogue,
                                       **self.identity)
        return derivative, first.dxf.handle, second.dxf.handle

    def run_export(self, source, handle, schema="IFC4", **kwargs):
        target = self.directory / "result.ifc"
        log = export(source, target, handle, catalogue_directory=self.catalogue, schema=schema, **kwargs)
        self.addCleanup(log.unlink, missing_ok=True)
        self.assertIn(f"Export complete: {handle}", log.read_text())
        return target

    def reopened(self, path, handle):
        import ifcopenshell
        import ifcopenshell.validate

        result = ifcopenshell.open(str(path))
        logger = ifcopenshell.validate.json_logger()
        ifcopenshell.validate.validate(result, logger)
        self.assertEqual(logger.statements, [])
        product, = result.by_type("IfcProduct")
        self.assertEqual(product.Tag, handle)
        self.assertEqual(result.by_type("IfcRelContainedInSpatialStructure"), [])
        self.assertEqual(result.by_type("IfcMaterialLayerSet"), [])
        association, = result.by_type("IfcRelAssociatesMaterial")
        self.assertEqual(association.RelatedObjects, (product,))
        self.assertEqual(association.RelatingMaterial.Name, "Concrete")
        return result, product, association.RelatingMaterial

    def material_properties(self, model, material, name):
        if model.schema == "IFC2X3":
            group, = (item for item in model.by_type("IfcExtendedMaterialProperties")
                      if item.Material == material and item.Name == name)
            properties = group.ExtendedProperties
        else:
            group, = (item for item in material.HasProperties if item.Name == name)
            properties = group.Properties
        return {item.Name: item.NominalValue for item in properties}

    def test_sat_and_sab_selection_geometry_and_reviewed_material(self):
        from ezdxf import readfile
        from ezdxf.acis.dxf import load_dxf
        from ezdxf.acis.entities import Transform
        from ezdxf.acis.mesh import flat_polygon_faces_from_body
        from ezdxf.math import Matrix44
        from ifcopenshell.util.unit import calculate_unit_scale
        from ifcopenshell.util.placement import get_local_placement

        cases = (
            (False, "IFC4", False),
            (True, "IFC4X3_ADD2", False),
            (True, "IFC4X3_ADD2", True),
        )
        for binary, schema, move_layer in cases:
            with self.subTest(binary=binary, schema=schema, move_layer=move_layer):
                def translate(body):
                    offset = Matrix44.translate(20, 35, -4)
                    if body.transform.is_none:
                        body.transform = Transform()
                        body.transform.matrix = offset
                    else:
                        body.transform.matrix *= offset

                change_body = translate if move_layer or not binary else None
                assigned, handle, sibling = self.drawing(binary, change_body=change_body)
                drawing = readfile(assigned)
                expected_reference = dxf_material_assignment.inspect(assigned, handle)
                body, = load_dxf(drawing.entitydb[handle])
                expected_faces, = flat_polygon_faces_from_body(body)
                source = assigned
                if move_layer:
                    source = self.directory / "moved.dxf"
                    self.assertEqual(drawing.entitydb[handle].dxf.layer, "Display only")
                    sibling_layer = drawing.entitydb[sibling].dxf.layer
                    drawing.entitydb[handle].dxf.layer = sibling_layer
                    drawing.saveas(source, fmt="bin")
                    moved = readfile(source)
                    self.assertEqual(moved.entitydb[handle].dxf.layer, sibling_layer)
                    self.assertEqual(moved.entitydb[sibling].dxf.layer, sibling_layer)
                    self.assertEqual(dxf_material_assignment.inspect(source, handle), expected_reference)
                    self.assertIsNone(dxf_material_assignment.inspect(source, sibling))
                    sibling_body, = load_dxf(moved.entitydb[sibling])
                    sibling_faces, = flat_polygon_faces_from_body(sibling_body)
                    self.assertNotEqual(expected_faces, sibling_faces)
                source_hash = hashlib.sha256(source.read_bytes()).digest()
                output = self.run_export(source, handle, schema)
                model, product, material = self.reopened(output, handle)
                self.assertEqual(model.schema_identifier, schema)
                self.assertEqual(calculate_unit_scale(model), 0.001)
                placement = get_local_placement(product.ObjectPlacement)
                shape, = product.Representation.Representations
                brep, = shape.Items
                actual_faces = []
                for face in brep.Outer.CfsFaces:
                    bound, = face.Bounds
                    actual_faces.append([tuple((placement @ [*point.Coordinates, 1.0])[:3])
                                         for point in bound.Bound.Polygon])
                self.assertEqual(actual_faces, [[tuple(point) for point in face] for face in expected_faces])
                identity = self.material_properties(model, material, "CADToolsMaterialCatalogue")
                for name, value in expected_reference.items():
                    self.assertEqual(identity[name].wrappedValue, value)
                self.assertIn("0.91 kJ/(kg.K)", identity["SourceEvidence3"].wrappedValue)
                self.assertIn("Table 4, concrete row", identity["SourceEvidence3"].wrappedValue)
                thermal = self.material_properties(model, material, "Pset_MaterialThermal")
                self.assertTrue(thermal["ThermalConductivity"].is_a("IfcThermalConductivityMeasure"))
                self.assertEqual(thermal["ThermalConductivity"].wrappedValue, 1.25)
                self.assertTrue(thermal["SpecificHeatCapacity"].is_a("IfcSpecificHeatCapacityMeasure"))
                self.assertEqual(thermal["SpecificHeatCapacity"].wrappedValue, 910.0)
                density = self.material_properties(model, material, "Pset_MaterialCommon")["MassDensity"]
                self.assertTrue(density.is_a("IfcMassDensityMeasure"))
                self.assertEqual(density.wrappedValue, 2250.0)
                property_group, = (item for item in material.HasProperties if item.Name == "Pset_MaterialThermal")
                self.assertEqual({value.Unit.UnitType for value in property_group.Properties},
                                 {"THERMALCONDUCTANCEUNIT", "SPECIFICHEATCAPACITYUNIT"})
                self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), source_hash)
                output.unlink()
                source.unlink()

    def test_ifc2x3_typed_material_and_conversion_length_unit(self):
        from ifcopenshell.util.unit import calculate_unit_scale

        source, handle, _ = self.drawing(drawing_units=1)
        model, _, material = self.reopened(self.run_export(source, handle, "IFC2X3"), handle)
        self.assertAlmostEqual(calculate_unit_scale(model), 0.0254)
        thermal, = model.by_type("IfcThermalMaterialProperties")
        general, = model.by_type("IfcGeneralMaterialProperties")
        self.assertEqual(thermal.Material, material)
        self.assertEqual(thermal.ThermalConductivity, 1.25)
        self.assertEqual(thermal.SpecificHeatCapacity, 910.0)
        self.assertEqual(general.MassDensity, 2250.0)
        identity = self.material_properties(model, material, "CADToolsMaterialCatalogue")
        self.assertEqual(identity["source_record_id"].wrappedValue, "Soil.Concrete")

    def test_unsupported_body_and_unassigned_object_produce_log_only(self):
        def open_shell(body):
            body.lump.shell.face.double_sided = True

        source, handle, sibling = self.drawing(change_body=open_shell)
        original = source.read_bytes()
        for selected, message in ((handle, "closed planar boundary"), (sibling, "no catalogue assignment")):
            with self.subTest(handle=selected):
                with self.assertRaisesRegex(ExportError, message) as failure:
                    self.run_export(source, selected)
                log = Path(str(failure.exception).split("Export log: ")[1])
                self.assertIn("Export failed:", log.read_text())
                self.assertIn(message, log.read_text())
                self.assertFalse((self.directory / "result.ifc").exists())
        self.assertEqual(source.read_bytes(), original)

    def test_malformed_native_transform_reports_failure_in_export_log(self):
        import ezdxf

        source, handle, _ = self.drawing()
        drawing = ezdxf.readfile(source)
        original_solid = drawing.entitydb[handle]
        original_solid.sat = [
            "transform $-1 -1 #" if row.startswith("transform ") else row for row in original_solid.sat
        ]
        malformed = self.directory / "malformed.dxf"
        drawing.saveas(malformed)
        before = malformed.read_bytes()
        with self.assertRaisesRegex(ExportError, "Cannot read ACIS body") as failure:
            self.run_export(malformed, handle)
        log = Path(str(failure.exception).split("Export log: ")[1])
        self.assertIn("Export failed: Cannot read ACIS body", log.read_text())
        self.assertFalse((self.directory / "result.ifc").exists())
        self.assertEqual(malformed.read_bytes(), before)

    def test_truncated_sab_reports_failure_in_export_log(self):
        import ezdxf

        source, handle, _ = self.drawing(binary=True)
        drawing = ezdxf.readfile(source)
        solid = drawing.entitydb[handle]
        solid.sab = solid.sab[:16]
        truncated = self.directory / "truncated-sab.dxf"
        drawing.saveas(truncated)
        before = truncated.read_bytes()
        with self.assertRaisesRegex(ExportError, "Cannot read ACIS body") as failure:
            self.run_export(truncated, handle)
        log = Path(str(failure.exception).split("Export log: ")[1])
        self.assertIn("Export failed: Cannot read ACIS body", log.read_text())
        self.assertFalse((self.directory / "result.ifc").exists())
        self.assertEqual(truncated.read_bytes(), before)

    def test_collapsed_native_transform_reports_failure_in_export_log(self):
        from ezdxf.math import Matrix44

        def collapse(body):
            # Project all three input axes into one plane without merging the fixture vertices.
            body.transform.matrix *= Matrix44([
                1, 0, 0.5, 0,
                0, 1, 0.25, 0,
                0.25, 0.5, 0.25, 0,
                0, 0, 0, 1,
            ])

        source, handle, _ = self.drawing(change_body=collapse)
        before = source.read_bytes()
        with self.assertRaisesRegex(ExportError, "ACIS body transform collapses the solid") as failure:
            self.run_export(source, handle)
        log = Path(str(failure.exception).split("Export log: ")[1])
        self.assertIn("Export failed: The ACIS body transform collapses the solid", log.read_text())
        self.assertFalse((self.directory / "result.ifc").exists())
        self.assertEqual(source.read_bytes(), before)

    def test_exactly_dependent_transform_with_float_residual_reports_error(self):
        import ezdxf

        source, handle, _ = self.drawing()
        drawing = ezdxf.readfile(source)
        solid = drawing.entitydb[handle]
        # The third row is exactly the sum of the first two in the source record.
        transform = (
            "transform $-1 -1 "
            "0.115690894424915313720703125 3.2627662904560565948486328125 0.181585438549518585205078125 "
            "0.151833526790142059326171875 3.147460512816905975341796875 3.5425509102642536163330078125 "
            "0.267524421215057373046875 6.4102268032729625701904296875 3.7241363488137722015380859375 "
            "0 0 0 1 no_rotate no_reflect no_shear #"
        )
        solid.sat = [transform if row.startswith("transform ") else row for row in solid.sat]
        collapsed = self.directory / "collapsed.dxf"
        drawing.saveas(collapsed)
        with self.assertRaisesRegex(ExportError, "ACIS body transform collapses the solid") as failure:
            self.run_export(collapsed, handle)
        log = Path(str(failure.exception).split("Export log: ")[1])
        self.assertIn("Export failed: The ACIS body transform collapses the solid", log.read_text())
        self.assertFalse((self.directory / "result.ifc").exists())

    def test_small_nonzero_transform_retains_thickness(self):
        from ezdxf.math import Matrix44

        def thin(body):
            body.transform.matrix *= Matrix44.scale(1, 1, 1e-12)

        source, handle, _ = self.drawing(change_body=thin)
        model, _, _ = self.reopened(self.run_export(source, handle), handle)
        brep, = model.by_type("IfcFacetedBrep")
        heights = [point.Coordinates[2] for face in brep.Outer.CfsFaces
                   for bound in face.Bounds for point in bound.Bound.Polygon]
        self.assertAlmostEqual((max(heights) - min(heights)) / 2e-12, 1.0)

    def test_grouped_reviewed_density_still_exports_typed_property(self):
        self.catalogue = self.directory / "grouped-catalogue"
        self.review_fixture("2 250")
        source, handle, _ = self.drawing()
        model, _, material = self.reopened(self.run_export(source, handle), handle)
        density = self.material_properties(model, material, "Pset_MaterialCommon")["MassDensity"]
        self.assertTrue(density.is_a("IfcMassDensityMeasure"))
        self.assertEqual(density.wrappedValue, 2250.0)
        provenance = self.material_properties(model, material, "CADToolsMaterialCatalogue")
        self.assertIn("2 250 kg/m3", provenance["SourceEvidence2"].wrappedValue)

    def test_requires_source_units_and_preserves_existing_destination(self):
        from ifcopenshell.util.unit import calculate_unit_scale

        source, handle, _ = self.drawing(drawing_units=0)
        with self.assertRaisesRegex(ExportError, "Supply metres per drawing unit"):
            self.run_export(source, handle)
        output = self.run_export(source, handle, metres_per_unit=0.25)
        model, _, _ = self.reopened(output, handle)
        self.assertEqual(calculate_unit_scale(model), 0.25)
        existing = output.read_bytes()
        with self.assertRaisesRegex(ExportError, "new, distinct IFC output path"):
            self.run_export(source, handle, metres_per_unit=0.25)
        self.assertEqual(output.read_bytes(), existing)

    def test_cli_writes_one_ifc_and_reports_log(self):
        import ezdxf
        import ifcopenshell

        source, handle, _ = self.drawing()
        target = self.directory / "result.ifc"
        env = dict(os.environ, TMPDIR=str(self.directory), PYTHONPATH=os.pathsep.join(
            item for item in (str(SCRIPTS), str(CATALOGUE_SCRIPTS), os.environ.get("PYTHONPATH")) if item
        ))
        result = subprocess.run(
            [sys.executable, "-B", str(TRANSLATION / "ifc_dxf.py"), str(source), str(target),
             "--handle", handle, "--catalogue-directory", str(self.catalogue), "--schema", "IFC4"],
            env=env, cwd=self.directory, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        log_path = result.stdout.strip().removeprefix("Export log: ")
        self.assertIn("Export complete:", Path(log_path).read_text())
        self.assertEqual(list(self.directory.glob("*.ifc")), [target])
        self.reopened(target, handle)
        with (
            patch.object(ezdxf, "readfile", wraps=ezdxf.readfile) as reader,
            patch.object(ifcopenshell, "open", side_effect=AssertionError("unexpected IFC reopen")),
        ):
            export(source, self.directory / "without-reopen.ifc", handle,
                   catalogue_directory=self.catalogue, schema="IFC4")
        reader.assert_called_once_with(source)


if __name__ == "__main__":
    unittest.main()
