"""Verify the documented Fusion capture API against the installed IFC writer."""

import importlib.util
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from format_translation import fusion_exchange
from format_translation.blend_exchange import MATERIAL_PROPERTY
from format_translation.fusion_exchange import export_selected_body


GROUP = "Fixture metadata"
ATTRIBUTE = "Solid classification"
TAGS = {"type": "Partition", "level": "Floor 2", "thermal-zone": "West"}
VERTICES = [(0, 0, 0), (1, 0, 0), (0, 2, 0), (0, 0, 3)]


def xyz(values):
    return SimpleNamespace(**dict(zip("xyz", values)))


def owner_attributes(value):
    entries = {(GROUP, ATTRIBUTE): SimpleNamespace(value=json.dumps(value))}
    return SimpleNamespace(itemByName=lambda group, name: entries.get((group, name)))


def solid(component, on_mesh):
    return SimpleNamespace(
        name="Partition Solid", objectType="adsk::fusion::BRepBody", isSolid=True,
        parentComponent=component, assemblyContext=None, entityToken="Body lookup token",
        attributes=owner_attributes(TAGS),
        meshManager=SimpleNamespace(createMeshCalculator=lambda: SimpleNamespace(calculate=on_mesh)),
    )


@unittest.skipUnless(importlib.util.find_spec("ifcopenshell"), "Requires local IfcOpenShell")
class FusionIFCAdapter(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.target = Path(temporary.name) / "partition.ifc"
        self.root = object()
        self.design = SimpleNamespace(rootComponent=self.root)
        self.mesh_requests = 0

    def mesh(self):
        self.mesh_requests += 1
        return SimpleNamespace(
            triangleCount=4, nodeCoordinates=[xyz(vertex) for vertex in VERTICES],
            nodeIndices=[0, 2, 1, 0, 1, 3, 0, 3, 2, 1, 2, 3],
        )

    def read_log(self, message):
        match = re.search(r"Export log: (.+)$|\(export log: (.+)\)$", message)
        self.assertIsNotNone(match)
        path = Path(match.group(1) or match.group(2))
        self.addCleanup(path.unlink)
        return path.read_text(encoding="utf-8")

    def check_ifc(self, message, tag, tags, expected_world, expected_transform):
        import ifcopenshell
        import numpy as np
        from ifcopenshell.util.element import get_pset
        from ifcopenshell.util.placement import get_local_placement

        model = ifcopenshell.open(str(self.target))
        self.assertEqual(model.schema, "IFC4")
        self.assertEqual(model.by_type("IfcProject")[0].UnitsInContext.Units[0].Name, "METRE")
        product, = model.by_type("IfcBuildingElementProxy")
        self.assertEqual((product.Name, product.Tag), ("Partition Solid", tag))
        self.assertEqual({key: get_pset(product, "CADToolsObjectTags", key) for key in tags}, tags)
        transform = get_local_placement(product.ObjectPlacement)
        np.testing.assert_allclose(transform, expected_transform, atol=1e-12, rtol=0)
        mesh, = product.Representation.Representations[0].Items
        local = np.array(mesh.Coordinates.CoordList)
        world = local @ transform[:3, :3].T + transform[:3, 3]
        self.assertEqual(len(world), len(expected_world))
        np.testing.assert_allclose(world, expected_world, atol=1e-12, rtol=0)
        self.assertEqual(len(mesh.Faces), 4)
        self.assertIn(product.GlobalId, self.read_log(message))

    def test_selected_root_body_uses_the_same_interpreter(self):
        import numpy as np

        body = solid(self.root, self.mesh)
        message = export_selected_body(self.design, body, GROUP, ATTRIBUTE, self.target)
        self.check_ifc(message, body.entityToken, TAGS, np.array(VERTICES) * .01, np.eye(4))
        self.assertEqual(self.mesh_requests, 1)

    def test_selected_direct_occurrence_uses_its_native_mesh_and_authored_tags(self):
        component = object()
        body = solid(component, self.mesh)
        tags = {**TAGS, "thermal-zone": "East"}
        matrix = ((0, -1, 0), (1, 0, 0), (0, 0, 1))
        occurrence = SimpleNamespace(
            name="Partition:2", fullPathName="Partition:2", entityToken="Occurrence lookup token",
            component=component, assemblyContext=None, attributes=owner_attributes(tags),
            transform2=SimpleNamespace(translation=xyz((3, -4, 5)),
                                       getCell=lambda row, column: matrix[row][column]),
        )
        root = SimpleNamespace(occurrences=SimpleNamespace(itemByName={"Partition:2": occurrence}.get))
        design = SimpleNamespace(rootComponent=root)
        proxy = SimpleNamespace(objectType=body.objectType, isSolid=True, nativeObject=body,
                                assemblyContext=occurrence)
        message = export_selected_body(design, proxy, GROUP, ATTRIBUTE, self.target,
                                       python=sys.executable, attribute_on_occurrence=True)
        self.check_ifc(message, "Partition:2 | Occurrence lookup token | Body lookup token", tags,
                       [(0.03, -0.04, 0.05), (0.03, -0.03, 0.05), (0.01, -0.04, 0.05), (0.03, -0.04, 0.08)],
                       [(0, -1, 0, 0.03), (1, 0, 0, -0.04), (0, 0, 1, 0.05), (0, 0, 0, 1)])
        self.assertEqual(self.mesh_requests, 1)

        before = self.target.read_bytes()
        with self.assertRaisesRegex(ValueError, "Destination already exists") as error:
            export_selected_body(design, proxy, GROUP, ATTRIBUTE, self.target,
                                 python=sys.executable, attribute_on_occurrence=True)
        self.assertIn("Destination already exists", self.read_log(str(error.exception)))
        self.assertEqual(self.target.read_bytes(), before)

    def test_nested_or_unplaced_native_body_produces_an_error_log(self):
        native = solid(object(), self.mesh)
        proxy = SimpleNamespace(objectType=native.objectType, isSolid=True, nativeObject=native,
                                assemblyContext=SimpleNamespace(assemblyContext=object()))
        for selected in (native, proxy):
            with self.subTest(selected=selected):
                with self.assertRaisesRegex(ValueError, "direct occurrence") as error:
                    export_selected_body(self.design, selected, GROUP, ATTRIBUTE, self.target,
                                         python=sys.executable)
                self.assertIn("direct occurrence", self.read_log(str(error.exception)))
                self.assertFalse(self.target.exists())
        self.assertEqual(self.mesh_requests, 0)

    def test_missing_or_empty_attribute_keeps_geometry(self):
        import ifcopenshell
        import numpy as np
        from ifcopenshell.util.element import get_pset

        body = solid(self.root, self.mesh)
        patterns = (
            (None, None, None), (GROUP, ATTRIBUTE, None),
            (GROUP, ATTRIBUTE, ""), (GROUP, ATTRIBUTE, "{}"),
        )
        for group, name, value in patterns:
            with self.subTest(group=group, name=name, value=value):
                body.attributes = SimpleNamespace(
                    itemByName=lambda *_: None if value is None else SimpleNamespace(value=value),
                )
                message = export_selected_body(self.design, body, group, name, self.target)
                self.check_ifc(message, body.entityToken, {}, np.array(VERTICES) * .01, np.eye(4))
                product, = ifcopenshell.open(str(self.target)).by_type("IfcBuildingElementProxy")
                self.assertIsNone(get_pset(product, "CADToolsObjectTags"))
                self.target.unlink()

    def test_partial_authored_tags_keep_unset_editable_fields(self):
        import ifcopenshell
        import numpy as np

        body = solid(self.root, self.mesh)
        body.attributes = owner_attributes({"type": "Partition"})
        message = export_selected_body(self.design, body, GROUP, ATTRIBUTE, self.target)
        tags = {"type": "Partition", "level": None, "thermal-zone": None}
        self.check_ifc(message, body.entityToken, tags, np.array(VERTICES) * .01, np.eye(4))
        model = ifcopenshell.open(str(self.target))
        pset, = model.by_type("IfcPropertySet")
        self.assertEqual({prop.Name for prop in pset.HasProperties}, tags.keys())
        self.assertEqual(self.mesh_requests, 1)

    def test_material_only_attribute_keeps_reviewed_catalogue_record(self):
        import ifcopenshell
        from ifcopenshell.util.element import get_material, get_pset

        root = Path(__file__).resolve().parents[1]
        scripts = root / "skills/material-catalogue/scripts"
        with patch.object(sys, "path", [str(scripts), *sys.path]):
            from material_catalogue import load_catalogue
            from material_catalogue_store import review_candidate, stage_manual_candidate

        catalogue = load_catalogue()
        directory = self.target.parent / "catalogue"
        record = {"source_id": "002", "release": "15.0.0", "resource_id": "soil",
                  "source_record_id": "Soil.Concrete", "revision": 1}
        manual = self.target.parent / "manual.json"
        manual.write_text(json.dumps({
            "identity": record, "material": "Concrete",
            "values": [{
                "property_id": "thermal_conductivity", "property_name": "Thermal conductivity",
                "original_value": "1.1", "original_unit": "W/(m.K)", "evidence_status": "library-default",
                "source_locator": {"location": "Table 1, concrete row", "publication_title": "Fixture data"},
            }],
        }), encoding="utf-8")
        candidate = stage_manual_candidate(directory, "002", manual, catalogue=catalogue)
        review_candidate(catalogue, directory, candidate.sha256, "Check material data")
        body = solid(self.root, self.mesh)
        body.attributes = owner_attributes({
            MATERIAL_PROPERTY: {"catalogue_name": catalogue.get_source("002").title, **record},
        })
        cad_scripts = root / "skills/cad-ocs-engineering/scripts"
        pythonpath = os.pathsep.join(filter(None, (str(scripts), str(cad_scripts), os.getenv("PYTHONPATH"))))
        with patch.dict(os.environ, {"PYTHONPATH": pythonpath}):
            message = export_selected_body(self.design, body, GROUP, ATTRIBUTE, self.target,
                                           catalogue_directory=directory, python=sys.executable)
        self.read_log(message)
        model = ifcopenshell.open(str(self.target))
        product, = model.by_type("IfcBuildingElementProxy")
        self.assertIsNone(get_pset(product, "CADToolsObjectTags"))
        material = get_material(product)
        self.assertEqual(material.Name, "Concrete")
        self.assertEqual(get_pset(material, "CADToolsMaterialCatalogue", "source_record_id"), "Soil.Concrete")
        self.assertAlmostEqual(get_pset(material, "Pset_MaterialThermal", "ThermalConductivity"), 1.1)

    def test_supplied_malformed_metadata_stops_export(self):
        body = solid(self.root, self.mesh)
        for value, expected in (
            ('{"type":', "Expecting value"), ("[]", "JSON object"),
            ('{"type":42}', "nonblank text"), ('{"level":" "}', "nonblank text"),
            (json.dumps({MATERIAL_PROPERTY: "Concrete"}), "invalid catalogue reference"),
        ):
            with self.subTest(value=value):
                body.attributes = SimpleNamespace(itemByName=lambda *_: SimpleNamespace(value=value))
                with self.assertRaisesRegex(ValueError, expected) as error:
                    export_selected_body(self.design, body, GROUP, ATTRIBUTE, self.target)
                self.assertIn(expected, self.read_log(str(error.exception)))
                self.assertFalse(self.target.exists())
        self.assertEqual(self.mesh_requests, 0)

    def test_python_startup_failure_uses_sanitized_temporary_log(self):
        body = solid(self.root, self.mesh)
        missing_converter = self.target.parent / "private-startup-path" / "fusion_exchange.py"
        with patch.object(fusion_exchange, "__file__", str(missing_converter)):
            with self.assertRaisesRegex(ValueError, "status 2 before reporting an export log") as error:
                export_selected_body(self.design, body, GROUP, ATTRIBUTE, self.target, python=sys.executable)
        message = str(error.exception)
        log = self.read_log(message)
        for value in (body.name, body.entityToken, str(self.target), "status 2"):
            self.assertIn(value, log)
        self.assertNotIn("private-startup-path", log + message)
        self.assertFalse(self.target.exists())

    def test_python_launcher_failure_uses_sanitized_temporary_log(self):
        body = solid(self.root, self.mesh)
        missing_python = self.target.parent / "private-executable-path"
        with self.assertRaisesRegex(ValueError, "Could not launch the Fusion IFC writer") as error:
            export_selected_body(self.design, body, GROUP, ATTRIBUTE, self.target, python=missing_python)
        message = str(error.exception)
        log = self.read_log(message)
        for value in (body.name, body.entityToken, str(self.target), "Could not launch"):
            self.assertIn(value, log)
        self.assertNotIn("private-executable-path", log + message)
        self.assertFalse(self.target.exists())
