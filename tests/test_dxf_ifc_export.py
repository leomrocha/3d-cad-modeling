"""Verify IFC derivatives using independent reads of native DXF and IFC."""

from contextlib import contextmanager
from functools import partial
import hashlib
import importlib.util
import json
import math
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
from format_translation.ifc_architecture import assign_catalogue_material, rename_object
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

    @contextmanager
    def export_case(self, **parameters):
        with self.subTest(**parameters), TemporaryDirectory(dir=self.directory) as directory:
            with patch.object(self, "directory", Path(directory)):
                yield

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

    def drawing(self, binary=False, drawing_units=4, *, change_body=None, assigned=True, sab=None):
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
        if sab is not None:
            first.sab = sab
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
        self.assertEqual(len(result.by_type("IfcRelContainedInSpatialStructure")), 0)
        self.assertEqual(len(result.by_type("IfcMaterialLayerSet")), 0)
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

    def test_existing_ifc_object_catalogue_assignment_preserves_model_and_history(self):
        import ifcopenshell
        from ifcopenshell.util.element import get_material
        from ifcopenshell.validate import json_logger, validate

        source, handle, _ = self.drawing()
        for schema in ("IFC4", "IFC4X3_ADD2"):
            with self.export_case(schema=schema):
                original = self.run_export(source, handle, schema)
                self.addCleanup(original.unlink, missing_ok=True)
                baseline = original.read_bytes()
                model, sibling, sibling_material = self.reopened(original, handle)
                project, = model.by_type("IfcProject")
                project_units = project.UnitsInContext
                wall = model.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Original wall")
                global_id = wall.GlobalId
                assign = partial(assign_catalogue_material, model, global_id,
                                 catalogue_directory=self.catalogue, **self.identity)
                before = model.to_string()
                material = assign()
                assigned = model.to_string()
                self.assertEqual(len(model.history), 1)
                self.assertEqual(get_material(wall), material)
                self.assertEqual(get_material(sibling), sibling_material)
                self.assertEqual(project.UnitsInContext, project_units)
                model.undo()
                self.assertEqual(model.to_string(), before)
                model.redo()
                self.assertEqual(model.to_string(), assigned)

                rename_object(model, global_id, "Revised wall")
                model.undo()
                self.assertEqual(assign(), get_material(wall))
                self.assertEqual(model.to_string(), assigned)
                self.assertEqual(len(model.future), 1)
                model.redo()
                self.assertEqual(wall.Name, "Revised wall")
                target = self.directory / f"assigned-{schema}.ifc"
                model.write(str(target))
                result = ifcopenshell.open(str(target))
                logger = json_logger()
                validate(result, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                restored = result.by_guid(global_id)
                self.assertEqual(restored.Name, "Revised wall")
                material = get_material(restored)
                evidence = self.material_properties(result, material, "CADToolsMaterialCatalogue")
                for key, value in self.identity.items():
                    self.assertEqual(evidence[key].wrappedValue, value)
                self.assertEqual(evidence["catalogue_name"].wrappedValue,
                                 load_catalogue().get_source(self.identity["source_id"]).title)
                self.assertIn("Fixture data", evidence["SourceEvidence1"].wrappedValue)
                thermal = self.material_properties(result, material, "Pset_MaterialThermal")
                self.assertEqual(thermal["ThermalConductivity"].wrappedValue, 1.25)
                density = self.material_properties(result, material, "Pset_MaterialCommon")
                self.assertEqual(density["MassDensity"].wrappedValue, 2250)
                self.assertEqual(original.read_bytes(), baseline)
                original.unlink()

    def test_existing_ifc_assignment_preserves_existing_and_inherited_materials(self):
        import ifcopenshell
        from ifcopenshell.api import run

        model = ifcopenshell.file(schema="IFC4")
        wall = run("root.create_entity", model, ifc_class="IfcWall")
        typed_wall = run("root.create_entity", model, ifc_class="IfcWall")
        wall_type = run("root.create_entity", model, ifc_class="IfcWallType")
        run("type.assign_type", model, related_objects=[typed_wall], relating_type=wall_type)
        material = run("material.add_material", model, name="Existing material")
        run("material.assign_material", model, products=[wall], material=material)
        layer_set = run("material.add_material_set", model, set_type="IfcMaterialLayerSet")
        layer = run("material.add_layer", model, layer_set=layer_set, material=material)
        layer.LayerThickness = 0.1
        model.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(),
                            RelatedObjects=[wall_type], RelatingMaterial=layer_set)
        opening = run("root.create_entity", model, ifc_class="IfcOpeningElement")
        before = model.to_string()
        for product, message in ((wall, "already has"), (typed_wall, "inherits"), (opening, "cannot have")):
            with self.subTest(product=product), self.assertRaisesRegex(ValueError, message):
                assign_catalogue_material(model, product.GlobalId, catalogue_directory=self.catalogue, **self.identity)
        self.assertEqual(tuple(model.by_type("IfcMaterial")), (material,))
        self.assertEqual(layer_set.MaterialLayers, (layer,))
        self.assertEqual(model.to_string(), before)
        self.assertEqual(model.history, [])

    def test_existing_ifc_assignment_rejects_conflicting_persisted_properties(self):
        import ifcopenshell
        from ifcopenshell.util.element import get_material

        self.catalogue = self.directory / "precise-catalogue"
        density = "2250.12345678901234"
        self.review_fixture(density)
        model = ifcopenshell.file(schema="IFC4X3_ADD2")
        global_id = ifcopenshell.guid.new()
        model.create_entity("IfcWall", GlobalId=global_id, Name="Original wall")
        assign_catalogue_material(model, global_id, catalogue_directory=self.catalogue, **self.identity)
        original = self.directory / "reviewed.ifc"
        model.write(str(original))
        existing = ifcopenshell.open(str(original))
        exact = get_material(existing.by_guid(global_id))
        stored_density = self.material_properties(existing, exact, "Pset_MaterialCommon")
        expected = ifcopenshell.create_entity("IfcMassDensityMeasure", model.schema_identifier, float(density))
        self.assertEqual(stored_density["MassDensity"].to_string(), expected.to_string())
        rename_object(existing, global_id, "New name")
        existing.undo()
        before = existing.to_string()
        self.assertEqual(assign_catalogue_material(
            existing, global_id, catalogue_directory=self.catalogue, **self.identity
        ), exact)
        self.assertEqual(existing.to_string(), before)
        self.assertEqual(len(existing.future), 1)
        for conflict in ("value", "density", "type", "unit", "duplicate"):
            with self.subTest(conflict=conflict):
                changed = ifcopenshell.open(str(original))
                material = get_material(changed.by_guid(global_id))
                group, = (item for item in material.HasProperties if item.Name == "Pset_MaterialThermal")
                prop, = (item for item in group.Properties if item.Name == "ThermalConductivity")
                if conflict == "value":
                    prop.NominalValue = changed.create_entity("IfcThermalConductivityMeasure", 12.5)
                elif conflict == "density":
                    common, = (item for item in material.HasProperties if item.Name == "Pset_MaterialCommon")
                    mass_density, = (item for item in common.Properties if item.Name == "MassDensity")
                    mass_density.NominalValue = changed.create_entity("IfcMassDensityMeasure", float(density) + 0.001)
                elif conflict == "type":
                    prop.NominalValue = changed.create_entity("IfcReal", 1.25)
                elif conflict == "unit":
                    length, = (part.Unit for part in prop.Unit.Elements if part.Unit.UnitType == "LENGTHUNIT")
                    length.Prefix = "MILLI"
                else:
                    group.Properties = (*group.Properties, changed.create_entity(
                        "IfcPropertySingleValue", Name=prop.Name, NominalValue=prop.NominalValue, Unit=prop.Unit,
                    ))
                destination = self.directory / f"conflicting-{conflict}.ifc"
                changed.write(str(destination))
                persisted = destination.read_bytes()
                existing = ifcopenshell.open(str(destination))
                rename_object(existing, global_id, "New name")
                existing.undo()
                before = existing.to_string()
                with self.assertRaisesRegex(ValueError, "data differ from the reviewed catalogue material"):
                    assign_catalogue_material(existing, global_id, catalogue_directory=self.catalogue, **self.identity)
                self.assertEqual(existing.to_string(), before)
                self.assertEqual(len(existing.future), 1)
                self.assertEqual(destination.read_bytes(), persisted)

    def test_existing_ifc_assignment_discards_its_transaction_on_cancellation(self):
        import ifcopenshell
        from format_translation import ifc_dxf

        model = ifcopenshell.file(schema="IFC4")
        wall = model.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new())
        before = model.to_string()
        create = ifc_dxf._catalogue_material

        def cancel_after_create(*args):
            create(*args)
            raise KeyboardInterrupt

        for caller_owns in (False, True):
            with self.subTest(caller_owns=caller_owns):
                if caller_owns:
                    model.begin_transaction()
                with patch.object(ifc_dxf, "_catalogue_material", side_effect=cancel_after_create):
                    with self.assertRaises(KeyboardInterrupt):
                        assign_catalogue_material(
                            model, wall.GlobalId, catalogue_directory=self.catalogue, **self.identity
                        )
                self.assertEqual(model.transaction is not None, caller_owns)
                if caller_owns:
                    model.discard_transaction()
                self.assertEqual(model.to_string(), before)
                self.assertEqual(model.history, [])

    def altered_sweep(self, *, rotate=False, scale=1.0):
        from ezdxf.acis.const import Tags
        from ezdxf.acis.sab import NULL_PTR, SabEntity, Token, parse_sab
        from ezdxf.math import Vec3

        source = (FIXTURES / "native-circular-sweep.sab").read_bytes()
        graph = parse_sab(source)
        if not rotate:
            cylinder = next(row for row in graph.entities if row.name == "cone-surface")
            cylinder.data[1] = Token(Tags.LOCATION_VEC, Vec3(cylinder.data[1].value) + (1, 0, 0))
        else:
            frame = [(1, 0, 0), (0, 0, 1), (0, -1, 0), (100, -25, 17)]
            transform = SabEntity("transform", data=[
                *(Token(Tags.DIRECTION_VEC, Vec3(vector)) for vector in frame), Token(Tags.DOUBLE, scale),
            ])
            transform.attributes = NULL_PTR
            graph.bodies[0].data[3] = Token(Tags.POINTER, transform)
            graph.entities.append(transform)
            # Also exercise a body the typed reader can load before it loses
            # the first face's unsupported cylindrical surface.
            shell, = (row for row in graph.entities if row.name == "shell")
            faces = [row for row in graph.entities if row.name == "face"]
            curved = next(face for face in faces if face.data[5].value.name == "cone-surface")
            predecessor = next(face for face in faces if face.data[1].value is curved)
            predecessor.data[1] = curved.data[1]
            curved.data[1] = shell.data[3]
            shell.data[3] = Token(Tags.POINTER, curved)
            for row in graph.entities:
                if row.name == "vertex":
                    row.data.insert(2, Token(Tags.INT, 0))
                if row.name == "coedge":
                    row.data.insert(7, Token(Tags.INT, 0))
        # The provider writes its own end marker and expects Vec3 values.
        graph.entities = [row for row in graph.entities if row.name != "End-of-ACIS-data"]
        for row in graph.entities:
            row.data = [Token(token.tag, Vec3(token.value)) if token.tag in (Tags.LOCATION_VEC, Tags.DIRECTION_VEC)
                        else token for token in row.data]
        return graph.dump_sab()

    def test_native_sweep_preserves_exact_circle_profiles_and_world_frame(self):
        from ifcopenshell.util.unit import calculate_unit_scale
        from ifcopenshell.validate import json_logger, validate

        native = (FIXTURES / "native-circular-sweep.sab").read_bytes()
        rotated = self.altered_sweep(rotate=True)
        for schema, source_data, position, axis in (
            ("IFC2X3", native, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ("IFC4", native, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ("IFC4X3_ADD2", rotated, (100.0, -25.0, 17.0), (0.0, -1.0, 0.0)),
        ):
            with self.export_case(schema=schema):
                source, handle, _ = self.drawing(binary=True, sab=source_data)
                source_digest = hashlib.sha256(source.read_bytes()).digest()
                target = self.run_export(source, handle, schema)
                model, product, material = self.reopened(target, handle)
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                shape, = product.Representation.Representations
                self.assertEqual(shape.RepresentationType, "SweptSolid")
                extrusion, = shape.Items
                self.assertTrue(extrusion.is_a("IfcExtrudedAreaSolid"))
                self.assertEqual(extrusion.Depth, 10.0)
                self.assertEqual(extrusion.ExtrudedDirection.DirectionRatios, (0.0, 0.0, 1.0))
                self.assertEqual(extrusion.Position.Location.Coordinates, position)
                self.assertEqual(extrusion.Position.Axis.DirectionRatios, axis)
                self.assertEqual(extrusion.Position.RefDirection.DirectionRatios, (1.0, 0.0, 0.0))
                self.assertEqual(calculate_unit_scale(model), 0.001)
                profile = extrusion.SweptArea
                outline = [point.Coordinates for point in profile.OuterCurve.Points]
                self.assertEqual(set(outline), {(0, 0), (0, 33), (0, 40), (48, 0), (60, 0), (60, 40)})
                slot, = (curve for curve in profile.InnerCurves if curve.is_a("IfcPolyline"))
                cutout = [point.Coordinates for point in slot.Points]
                self.assertEqual(set(cutout), {(36, 29), (48, 29), (48, 33), (36, 33)})
                bores = sorted((curve.Position.Location.Coordinates, curve.Radius)
                               for curve in profile.InnerCurves if curve.is_a("IfcCircle"))
                self.assertEqual(bores, [((17.0, 23.0), 6.0), ((47.0, 12.0), 3.0)])

                def signed_area(points):
                    return sum(x * b - y * a for (x, y), (a, b) in zip(points[:-1], points[1:])) / 2

                self.assertEqual(outline[0], outline[-1])
                self.assertEqual(cutout[0], cutout[-1])
                self.assertEqual(signed_area(outline), 2400)
                self.assertEqual(signed_area(cutout), -48)
                volume = (signed_area(outline) + signed_area(cutout)
                          - math.pi * sum(radius * radius for _, radius in bores)) * extrusion.Depth
                self.assertAlmostEqual(volume, 22106.283305884594)
                evidence = self.material_properties(model, material, "CADToolsMaterialCatalogue")
                self.assertEqual({key: evidence[key].wrappedValue for key in self.identity}, self.identity)
                self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), source_digest)
                target.unlink()
                source.unlink()

    def test_native_sweep_rejects_cylinder_disagreeing_with_its_caps(self):
        source, handle, _ = self.drawing(binary=True, sab=self.altered_sweep())
        target = self.directory / "result.ifc"
        with self.assertRaisesRegex(ExportError, "cylinder support disagrees") as failed:
            export(source, target, handle, catalogue_directory=self.catalogue, schema="IFC4")
        self.assertFalse(target.exists())
        log = Path(str(failed.exception).split("Export log: ", 1)[1])
        self.assertIn("Export failed:", log.read_text())

    def test_native_sweep_rejects_nan_transform_scale(self):
        sab = self.altered_sweep(rotate=True, scale=math.nan)
        source, handle, _ = self.drawing(binary=True, sab=sab)
        target = self.directory / "result.ifc"
        message = "Only observed unit-scale native rigid transforms supported"
        with self.assertRaisesRegex(ExportError, message) as failed:
            export(source, target, handle, catalogue_directory=self.catalogue, schema="IFC4")
        self.assertFalse(target.exists())
        log = Path(str(failed.exception).split("Export log: ", 1)[1])
        self.assertIn(f"Export failed: {message}", log.read_text())

    def drawing_with_opening(self, binary, *, bad_winding=False, bad_cycle=False, width_mm=8.0):
        import ezdxf
        from ezdxf.acis.dxf import export_dxf
        from ezdxf.acis.entities import NONE_REF, Body, Face, Lump, Shell, Transform
        from ezdxf.acis.mesh import PolyhedronFaceBuilder
        from ezdxf.math import Matrix44, Vec3
        from ezdxf.render import MeshBuilder

        # A 10 × 8 × 2 mm solid with a 3 × 2 mm through-opening at default width.
        plan = ((0, 0), (10, 0), (10, 8), (0, 8), (2, 2), (5, 2), (5, 4), (2, 4))
        vertices = [Vec3(x, (y / 8) * width_mm, z) for z in (0, 2) for x, y in plan]
        outer, hole = (0, 1, 2, 3), (4, 5, 6, 7)
        top_outer, top_hole = (8, 9, 10, 11), (12, 13, 14, 15)
        faces = [(outer[::-1], hole), (top_outer, top_hole if bad_winding else top_hole[::-1])]
        for boundary in (outer, hole[::-1]):
            for start, end in zip(boundary, boundary[1:] + boundary[:1], strict=True):
                faces.append(((start, end, end + len(plan), start + len(plan)),))
        mesh = MeshBuilder()
        mesh.add_vertices(vertices)
        builder = PolyhedronFaceBuilder(mesh)
        builder.reset()
        shell = Shell()
        for bounds in faces:
            face = Face()
            face.surface = builder.make_plane(bounds[0])
            a, b, c = (vertices[index] for index in bounds[0][:3])
            face.surface.normal = (b - a).cross(c - a).normalize()
            # Store the inner loop before the outer one in the source.
            for bounds_indices in reversed(bounds):
                face.append_loop(builder.make_loop(bounds_indices))
            shell.append_face(face)
        if bad_cycle:
            face = shell.face
            inner, outer = face.loops()
            face.loop = outer
            outer.next_loop = inner
            inner.next_loop = NONE_REF
            coedges = inner.coedges()
            coedges[-1].next_coedge = coedges[1]
        lump = Lump()
        lump.append_shell(shell)
        body = Body()
        body.append_lump(lump)
        frame = Matrix44()
        if binary:
            frame = Matrix44.scale(-1, 1, 1) @ Matrix44.translate(20, 35, -4)
            body.transform = Transform()
            body.transform.matrix = frame
        drawing = ezdxf.new("R2018" if binary else "R2010", units=ezdxf.units.MM)
        solid = drawing.modelspace().add_3dsolid()
        export_dxf(solid, [body])
        source = self.directory / "opening.dxf"
        drawing.saveas(source, fmt="bin" if binary else "asc")
        assigned = self.directory / "assigned-opening.dxf"
        dxf_material_assignment.assign(source, assigned, solid.dxf.handle, catalogue_directory=self.catalogue,
                                       **self.identity)
        expected = []
        for bounds in faces:
            rings = []
            for ring in bounds:
                coordinates = tuple(tuple(point) for point in frame.transform_vertices(vertices[i] for i in ring))
                rings.append(coordinates[::-1] if binary else coordinates)
            expected.append(tuple(rings))
        return assigned, solid.dxf.handle, expected, frame

    def test_native_face_openings_preserve_geometry_and_material(self):
        import ifcopenshell.geom
        from ezdxf.math import Vec2, is_point_in_polygon_2d
        from ifcopenshell.util.shape import get_faces, get_vertices, get_volume
        from ifcopenshell.util.unit import calculate_unit_scale
        from ifcopenshell.validate import json_logger, validate

        for binary, schema in ((False, "IFC2X3"), (False, "IFC4"), (True, "IFC4X3_ADD2")):
            with self.export_case(binary=binary, schema=schema):
                source, handle, expected, frame = self.drawing_with_opening(binary)
                output = self.run_export(source, handle, schema)
                model, product, material = self.reopened(output, handle)
                logger = json_logger()
                validate(model, logger, express_rules=True)
                self.assertEqual(logger.statements, [])
                identity = self.material_properties(model, material, "CADToolsMaterialCatalogue")
                for key, value in self.identity.items():
                    self.assertEqual(identity[key].wrappedValue, value)
                brep, = model.by_type("IfcFacetedBrep")
                actual = []
                for face in brep.Outer.CfsFaces:
                    outer, = (bound for bound in face.Bounds if bound.is_a("IfcFaceOuterBound"))
                    holes = [bound for bound in face.Bounds if bound.is_a() == "IfcFaceBound"]
                    self.assertTrue(all(bound.Orientation for bound in face.Bounds))
                    actual.append(tuple(tuple(point.Coordinates for point in bound.Bound.Polygon)
                                        for bound in (outer, *holes)))
                self.assertEqual(actual, expected)

                # Check the tessellator's readback only. The export stores native face bounds.
                scale = calculate_unit_scale(model)
                shape = ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(), product)
                geometry = shape.geometry
                self.assertAlmostEqual(get_volume(geometry) / scale**3, 148.0)
                points = get_vertices(geometry) / scale
                top = frame.transform((0, 0, 2)).z
                cap = [[Vec2(*point[:2]) for point in points[indices]] for indices in get_faces(geometry)
                       if all(abs(point[2] - top) < 1e-9 for point in points[indices])]
                self.assertTrue(cap)
                for point, covered in (((3.5, 3, 2), False), ((1, 1, 2), True)):
                    sample = Vec2(frame.transform(point))
                    self.assertEqual(any(is_point_in_polygon_2d(sample, triangle) >= 0 for triangle in cap),
                                     covered)
                for path in (source, output, self.directory / "opening.dxf"):
                    path.unlink()

    def test_invalid_face_opening_winding_reports_export_error(self):
        source, handle, _, _ = self.drawing_with_opening(True, bad_winding=True)
        with self.assertRaisesRegex(ExportError, "oppositely wound face openings") as failure:
            self.run_export(source, handle)
        log = Path(str(failure.exception).split("Export log: ")[1])
        self.assertIn("Export failed:", log.read_text())
        self.assertFalse((self.directory / "result.ifc").exists())

    def test_thin_face_opening_retains_distinct_enclosing_vertices(self):
        source, handle, expected, _ = self.drawing_with_opening(False, width_mm=1e-12)
        model, _, _ = self.reopened(self.run_export(source, handle), handle)
        brep, = model.by_type("IfcFacetedBrep")
        for face, expected_bounds in zip(brep.Outer.CfsFaces, expected, strict=True):
            outer, = (bound for bound in face.Bounds if bound.is_a("IfcFaceOuterBound"))
            holes = [bound for bound in face.Bounds if bound.is_a() == "IfcFaceBound"]
            self.assertEqual(tuple(tuple(point.Coordinates for point in bound.Bound.Polygon)
                                   for bound in (outer, *holes)), expected_bounds)

    def test_invalid_face_opening_coedge_cycle_reports_export_error(self):
        source, handle, _, _ = self.drawing_with_opening(True, bad_cycle=True)
        with self.assertRaisesRegex(ExportError, "closed planar boundary") as failure:
            self.run_export(source, handle)
        log = Path(str(failure.exception).split("Export log: ")[1])
        self.assertIn("Export failed:", log.read_text())
        self.assertFalse((self.directory / "result.ifc").exists())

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
            with self.export_case(binary=binary, schema=schema, move_layer=move_layer):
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
