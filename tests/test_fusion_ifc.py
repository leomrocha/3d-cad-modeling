"""Verify the documented Fusion capture API against the installed IFC writer."""

import importlib.util
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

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

    def test_missing_authored_tag_stops_before_meshing(self):
        body = solid(self.root, self.mesh)
        body.attributes = owner_attributes({"type": "Partition", "level": "Floor 2"})
        with self.assertRaisesRegex(ValueError, "thermal-zone") as error:
            export_selected_body(self.design, body, GROUP, ATTRIBUTE, self.target)
        self.assertIn("thermal-zone", self.read_log(str(error.exception)))
        self.assertFalse(self.target.exists())
        self.assertEqual(self.mesh_requests, 0)
