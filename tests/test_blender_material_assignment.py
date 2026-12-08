"""Exercise Blender object operations with disposable native models and a local catalogue."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


FIXTURE_SCRIPT = Path(__file__).resolve()
ROOT = FIXTURE_SCRIPT.parents[1]
SCRIPT = ROOT / "skills/cad-model-repair/scripts/repair_blend.py"
CATALOGUE_SCRIPTS = ROOT / "skills/material-catalogue/scripts"
TARGET = "Concrete panel"
SIBLING = "Panel instance"
PROPERTY = "CADTOOLS_MATERIAL_V1"
IDENTITY = {
    "source_id": "002", "release": "15.0.0", "resource_id": "soil",
    "source_record_id": "Soil.Concrete", "revision": 1,
}
IFC_TAGS = {"type": "panel", "level": "Storey A", "thermal-zone": "Zone A"}


def _create_fixture(bpy, path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 0.01
    scene["project_id"] = "Fixture"
    before, after = (bpy.data.collections.new(name) for name in ("Before", "After"))
    for collection in (before, after):
        scene.collection.children.link(collection)
        collection["floor"] = collection.name
    parent = bpy.data.objects.new("Parent", None)
    before.objects.link(parent)
    parent.location = (2, 0, 0)
    mesh = bpy.data.meshes.new("Shared panel mesh")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 1)], [], [(0, 1, 2), (0, 2, 3)])
    mesh.update()
    mesh["mesh_id"] = "Fixture mesh"
    for name in ("Face appearance", "Edge appearance"):
        material = bpy.data.materials.new(name)
        material.diffuse_color = (0.25, 0.5, 0.75, 1)
        mesh.materials.append(material)
    mesh.polygons[1].material_index = 1
    for name, number in ((TARGET, 1), (SIBLING, 2)):
        obj = bpy.data.objects.new(name, mesh)
        before.objects.link(obj)
        obj.parent = parent
        obj.location = (number, number + 1, 0)
        obj["navigation_id"] = f"object-{number}"
        obj["navigation_role"] = "panel"
        obj["existing_note"] = name
    slot = bpy.data.objects[TARGET].material_slots[1]
    slot.link = "OBJECT"
    slot.material = bpy.data.materials.new("Panel face override")
    bpy.context.view_layer.update()
    assert bpy.ops.wm.save_as_mainfile(filepath=str(path)) == {"FINISHED"}


def _create_linked_name_fixture(bpy, library, output):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    linked_first = bpy.data.collections.new("Linked library")
    scene.collection.children.link(linked_first)
    with bpy.data.libraries.load(str(library), link=True, relative=True) as (_, loaded):
        loaded.objects = [TARGET, SIBLING]
    for obj in loaded.objects:
        linked_first.objects.link(obj)
    local_collection = bpy.data.collections.new("Local panels")
    scene.collection.children.link(local_collection)
    local_mesh = bpy.data.meshes.new("Local panel mesh")
    local_target = bpy.data.objects.new(TARGET, local_mesh)
    local_target["navigation_id"] = "local duplicate"
    local_collection.objects.link(local_target)
    other_scene = bpy.data.scenes.new("Other scene")
    other_scene.collection.objects.link(bpy.data.objects.new(SIBLING, local_mesh))
    assert bpy.ops.wm.save_as_mainfile(filepath=str(output)) == {"FINISHED"}


def _linked_name_snapshot(bpy):
    scene = bpy.context.scene
    return {
        "first_match_is_linked": bool(scene.objects.get(TARGET).library),
        "targets": [
            {"linked": bool(obj.library), "navigation_id": obj.get("navigation_id"),
             "assignment": obj[PROPERTY].to_dict() if PROPERTY in obj else None}
            for obj in scene.objects if obj.name == TARGET
        ],
    }


def _view_state(view):
    return (
        view.objects.active,
        [(obj, obj.select_get(view_layer=view), obj.hide_get(view_layer=view))
         for obj in view.objects],
    )


def _check_object_search(bpy, repair_blend):
    view = bpy.context.view_layer
    before = bpy.data.collections["Before"]
    target, sibling, parent = (view.objects[name] for name in (TARGET, SIBLING, "Parent"))
    sibling.select_set(True, view_layer=view)
    view.objects.active = sibling
    target.hide_set(True, view_layer=view)
    target["count"] = 0
    target["inspected"] = False
    initial = _view_state(view)
    filepath = bpy.data.filepath

    def unexpected(*args, **kwargs):
        raise AssertionError("Unexpected repair, material or file operation during Blender search")

    with (
        patch.dict(sys.modules, {"bpy": SimpleNamespace()}),
        patch.object(repair_blend, "_open_blend", side_effect=unexpected),
        patch.object(repair_blend, "_staged_blend", side_effect=unexpected),
        patch.object(repair_blend, "fingerprint", side_effect=unexpected),
        patch.object(repair_blend, "check_navigation", side_effect=unexpected),
        patch.object(repair_blend, "_material_object", side_effect=unexpected),
    ):
        search = repair_blend.search_objects
        assert search(view, name=TARGET, object_type="MESH", collection=before,
                      properties={"navigation_role": "panel", "count": 0, "inspected": False}) == [target]
        assert search(view, name="Parent", object_type="EMPTY") == [parent]
        assert search(view, object_type="MESH", properties={"navigation_role": "panel"}) == [target, sibling]
        assert search(view, name=TARGET.lower()) == []
        assert search(view, name=TARGET, object_type="EMPTY") == []
        assert search(view, name=TARGET, collection=bpy.data.collections["After"]) == []
        assert search(view, name=TARGET, properties={"count": False}) == []
        assert search(view, name=TARGET, properties={"inspected": 0}) == []
        assert search(view, name=SIBLING, properties={"inspected": False}) == []
        assert search(view, name=SIBLING, properties={"count": 0}) == []
        assert search(view) == list(view.objects)

    assert _view_state(view) == initial
    assert bpy.context.view_layer == view
    assert bpy.data.filepath == filepath


def _check_linked_object_search(bpy, repair_blend):
    scene = bpy.context.scene
    view = bpy.context.view_layer
    root = bpy.data.collections.new("Fixture levels")
    scene.collection.children.link(root)
    local_collection = bpy.data.collections["Local panels"]
    root.children.link(local_collection)
    scene.collection.children.unlink(local_collection)
    view.update()
    local = local_collection.objects[TARGET]
    linked = bpy.data.collections["Linked library"].objects[TARGET]
    other_scene = bpy.data.scenes["Other scene"]
    other_view = other_scene.view_layers[0]
    other = other_scene.objects[SIBLING]
    excluded_view = scene.view_layers.new("Excluded local panels")
    excluded_view.layer_collection.children[root.name].exclude = True
    excluded_view.update()
    initial = _view_state(view), _view_state(excluded_view), _view_state(other_view)

    search = repair_blend.search_objects
    assert set(search(view, name=TARGET, object_type="MESH")) == {local, linked}
    assert local.name == linked.name == TARGET
    assert local.library is None
    assert Path(bpy.path.abspath(linked.library.filepath)).name == "source.blend"
    assert search(view, name=TARGET, collection=root) == [local]
    assert search(view, name=TARGET, collection=root, properties={"navigation_id": "local duplicate"}) == [local]
    assert search(excluded_view, name=TARGET) == [linked]
    assert search(excluded_view, collection=root) == []
    assert search(view, name=SIBLING) == [bpy.data.collections["Linked library"].objects[SIBLING]]
    assert search(other_view, name=SIBLING) == [other]
    assert search(other_view, name=TARGET) == []
    assert (_view_state(view), _view_state(excluded_view), _view_state(other_view)) == initial
    assert bpy.context.view_layer == view
    sibling = bpy.data.collections["Linked library"].objects[SIBLING]
    local.color = (0.25, 0.5, 0.75, 1)
    matches = search(view, name=TARGET, object_type="MESH")
    assert search(view, within=matches, object_color=local.color) == [local]
    assert search(view, within=[], name=TARGET) == []
    assert set(repair_blend.select_search_objects(bpy.context, [linked, sibling])) == {linked, sibling}
    assert view.objects.active == linked
    for rejected in ([], [other]):
        try:
            repair_blend.select_search_objects(bpy.context, rejected)
        except ValueError:
            assert {obj for obj in view.objects if obj.select_get(view_layer=view)} == {linked, sibling}
            assert view.objects.active == linked
        else:
            raise AssertionError("Invalid selection should fail")
    assert repair_blend.select_search_objects(bpy.context, [local]) == [local]
    assert view.objects.active == local
    assert (_view_state(excluded_view), _view_state(other_view)) == initial[1:]


def _snapshot(bpy, repair_blend, target_name=TARGET):
    scene = bpy.context.scene
    objects = {}
    for obj in scene.objects:
        reference = obj.get(PROPERTY)
        assignment = reference.to_dict() if reference is not None else None
        if assignment is not None:
            assert type(assignment["revision"]) is int
        objects[obj.name] = {
            "mesh": obj.data.name if obj.type == "MESH" else None,
            "geometry": repair_blend.fingerprint(obj),
            "parent": obj.parent.name if obj.parent else None,
            "collections": sorted(collection.name for collection in obj.users_collection),
            "slots": [(slot.link, slot.material.name, tuple(slot.material.diffuse_color))
                      for slot in obj.material_slots],
            "metadata": {key: obj[key] for key in obj.keys() if key != PROPERTY},
            "assignment": assignment,
        }
    first, second = (scene.objects[name] for name in (target_name, SIBLING))
    return {
        "objects": objects,
        "shared_mesh": first.data == second.data,
        "meshes": {mesh.name: dict(mesh.items()) for mesh in bpy.data.meshes},
        "collections": {collection.name: dict(collection.items()) for collection in bpy.data.collections},
        "units": (scene.unit_settings.system, scene.unit_settings.scale_length),
        "scene_metadata": dict(scene.items()),
    }


def _guarded_assignment(bpy, repair_blend, source, target, catalogue):
    def unexpected(*args, **kwargs):
        raise AssertionError("Unexpected Blender assignment verification")

    def native_call(operator):
        def call(**kwargs):
            with patch.dict(sys.modules, {"bpy": bpy}):
                return operator(**kwargs)
        return Mock(side_effect=call)

    sys.path.insert(0, str(CATALOGUE_SCRIPTS))
    import material_catalogue_store

    with (
        patch.object(material_catalogue_store, "read_record_index",
                     wraps=material_catalogue_store.read_record_index) as index,
        patch.object(repair_blend, "fingerprint", side_effect=unexpected),
        patch.object(repair_blend, "check_navigation", side_effect=unexpected),
        patch.object(repair_blend, "hashlib", SimpleNamespace(sha256=unexpected)),
    ):
        # Count actual native calls and expose only a named lookup on scene objects.
        def context_get(name):
            return bpy.context.scene.objects.get(name)

        reader = native_call(bpy.ops.wm.open_mainfile)
        writer = native_call(bpy.ops.wm.save_as_mainfile)
        guarded_bpy = SimpleNamespace(
            ops=SimpleNamespace(wm=SimpleNamespace(open_mainfile=reader, save_as_mainfile=writer)),
            context=SimpleNamespace(
                scene=SimpleNamespace(objects=SimpleNamespace(get=context_get)),
                preferences=bpy.context.preferences,
            ),
        )
        with patch.dict(sys.modules, {"bpy": guarded_bpy}):
            repair_blend.assign_material(source, target, TARGET, catalogue_directory=catalogue, **IDENTITY)
        reader.assert_called_once_with(filepath=str(source), load_ui=False, use_scripts=False)
        writer.assert_called_once()
        index.assert_called_once_with(
            catalogue, source_id="002", resource_id="soil", release="15.0.0",
            record_id="Soil.Concrete", revision=1,
        )
    return {"read": reader.call_count, "save": writer.call_count}


def _fixture_command(argv):
    import bpy

    sys.path.insert(0, str(SCRIPT.parent))
    import repair_blend

    command, source, *paths = argv
    source = Path(source)
    if command == "create":
        _create_fixture(bpy, source)
        return
    if command == "create-linked-name":
        _create_linked_name_fixture(bpy, source, paths[0])
        return
    if command == "guard-runtime":
        target, catalogue = map(Path, paths)
        print(json.dumps(_guarded_assignment(bpy, repair_blend, source, target, catalogue)))
        return
    assert bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False) == {"FINISHED"}
    if command == "snapshot":
        print(json.dumps(_snapshot(bpy, repair_blend, *paths)))
    elif command == "snapshot-linked-name":
        print(json.dumps(_linked_name_snapshot(bpy)))
    elif command == "search":
        _check_object_search(bpy, repair_blend)
    elif command == "search-linked":
        _check_linked_object_search(bpy, repair_blend)
    elif command == "prepare-ifc":
        from mathutils import Vector

        obj = bpy.context.scene.objects[TARGET]
        obj.rotation_euler = (0.25, 0.0, 0.45)
        obj.scale = (-1.25, 2.0, 0.75)
        for key, value in IFC_TAGS.items():
            obj[key] = value
        bpy.context.view_layer.update()
        bpy.ops.wm.save_as_mainfile(filepath=paths[0])
        matrix = obj.matrix_world
        metres = bpy.context.scene.unit_settings.scale_length
        print(json.dumps({
            "points": [list((matrix @ Vector(vertex.co)) * metres) for vertex in obj.data.vertices],
            "origin": list(matrix.translation * metres),
        }))
    elif command == "move":
        obj = bpy.context.scene.objects[TARGET]
        bpy.data.collections["After"].objects.link(obj)
        bpy.data.collections["Before"].objects.unlink(obj)
        assert bpy.ops.wm.save_as_mainfile(filepath=paths[0]) == {"FINISHED"}
    else:
        raise ValueError(f"Unknown fixture command {command}")


@unittest.skipUnless(shutil.which("blender"), "requires a local Blender executable")
class BlenderMaterialAssignment(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(CATALOGUE_SCRIPTS))
        self.addCleanup(sys.path.remove, str(CATALOGUE_SCRIPTS))
        from material_catalogue import load_catalogue

        temporary = TemporaryDirectory(prefix="catalogue-blender-assignment-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.catalogue_directory = self.directory / "catalogue"
        self.catalogue = load_catalogue()
        self.source = self.directory / "source.blend"
        self.assigned = self.directory / "assigned.blend"
        self.reference = {"catalogue_name": self.catalogue.get_source("002").title, **IDENTITY}
        self.run_blender(FIXTURE_SCRIPT, "create", self.source)
        self.source_hash = self.digest(self.source)

    def run_blender(self, script, *args, error=None):
        completed = subprocess.run(
            [shutil.which("blender"), "-b", "--factory-startup", "--disable-autoexec", "-t", "1",
             "--python-exit-code", "1", "--python", script, "--", *args],
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
            cwd=self.directory, capture_output=True, text=True, timeout=90,
        )
        output = completed.stdout + completed.stderr
        if error is not None:
            self.assertNotEqual(completed.returncode, 0, output)
            self.assertIn(error, output)
            return
        self.assertEqual(completed.returncode, 0, output)
        lines = [line for line in completed.stdout.splitlines() if line.startswith("{")]
        if lines:
            self.assertEqual(len(lines), 1, output)
            return json.loads(lines[0])

    @staticmethod
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_search_combines_native_clues_without_changing_view_state(self):
        original_files = set(self.directory.iterdir())
        self.run_blender(FIXTURE_SCRIPT, "search", self.source)
        self.assertEqual(self.digest(self.source), self.source_hash)
        self.assertEqual(set(self.directory.iterdir()), original_files)

    def test_search_uses_view_layer_and_keeps_linked_and_local_objects(self):
        source = self.directory / "linked-name.blend"
        self.run_blender(FIXTURE_SCRIPT, "create-linked-name", self.source, source)
        source_hash = self.digest(source)
        original_files = set(self.directory.iterdir())
        self.run_blender(FIXTURE_SCRIPT, "search-linked", source)
        self.assertEqual(self.digest(source), source_hash)
        self.assertEqual(self.digest(self.source), self.source_hash)
        self.assertEqual(set(self.directory.iterdir()), original_files)

    def review(self, revision=1):
        from material_catalogue_store import review_candidate, stage_manual_candidate

        manual = self.directory / f"manual-{revision}.json"
        manual.write_text(json.dumps({
            "identity": IDENTITY, "material": "Concrete",
            "values": [{
                "property_id": "thermal_conductivity", "property_name": "Thermal conductivity",
                "original_value": f"{revision}.1", "original_unit": "W/(m.K)",
                "evidence_status": "library-default",
                "source_locator": {"location": "Table 4, concrete row", "publication_title": "Fixture data"},
            }],
        }), encoding="utf-8")
        candidate = stage_manual_candidate(self.catalogue_directory, "002", manual, catalogue=self.catalogue)
        reviewed, = review_candidate(self.catalogue, self.catalogue_directory, candidate.sha256, "Checked fixture")
        self.assertEqual(reviewed.identity.revision, revision)

    def assign(self, *, source=None, target=None, name=TARGET, navigation_id="object-1", revision=1, error=None):
        return self.run_blender(
            SCRIPT, "assign-material", source or self.source, target or self.assigned,
            "--object", name, "--navigation-id", navigation_id, "--catalogue-scripts", CATALOGUE_SCRIPTS,
            "--catalogue-directory", self.catalogue_directory, "--source-id", "002",
            "--release", "15.0.0", "--resource-id", "soil", "--entry-id", "Soil.Concrete",
            "--revision", str(revision), error=error,
        )

    def inspect(self, source, name=TARGET, *, navigation_id=None, error=None):
        selector = ["--navigation-id", navigation_id] if navigation_id is not None else []
        return self.run_blender(SCRIPT, "inspect-material", source, "--object", name, *selector, error=error)

    def snapshot(self, source, target_name=TARGET):
        return self.run_blender(FIXTURE_SCRIPT, "snapshot", source, target_name)

    def test_blender_ifc_keeps_authored_tags_placement_mesh_and_catalogue(self):
        try:
            import ifcopenshell
            from ifcopenshell.util.placement import get_local_placement
        except ImportError:
            self.skipTest("requires the local IfcOpenShell writer")
        from format_translation.blend_exchange import export_ifc
        from format_translation.ifc_architecture import read_object_tags

        self.review()
        self.assign()
        source = self.directory / "tagged.blend"
        expected = self.run_blender(FIXTURE_SCRIPT, "prepare-ifc", self.assigned, source)
        source_hash = self.digest(source)
        target = self.directory / "selected.ifc"
        global_id, log = export_ifc(source, target, TARGET, navigation_id="object-1",
                                    catalogue_directory=self.catalogue_directory)
        self.addCleanup(log.unlink)
        model = ifcopenshell.open(str(target))
        product, = model.by_type("IfcBuildingElementProxy")
        self.assertEqual((product.GlobalId, product.Name, product.Tag), (global_id, TARGET, "object-1"))
        self.assertEqual(read_object_tags(model, global_id), IFC_TAGS)
        self.assertEqual(model.by_type("IfcProject")[0].UnitsInContext.Units[0].Name, "METRE")
        placement = get_local_placement(product.ObjectPlacement)
        item, = product.Representation.Representations[0].Items
        points = item.Coordinates.CoordList
        for actual, wanted in zip(placement[:3, 3], expected["origin"], strict=True):
            self.assertAlmostEqual(actual, wanted, places=8)
        for local, wanted in zip(points, expected["points"], strict=True):
            for actual, coordinate in zip((placement @ [*local, 1])[:3], wanted, strict=True):
                self.assertAlmostEqual(actual, coordinate, places=8)
        material, = [rel.RelatingMaterial for rel in product.HasAssociations if rel.is_a("IfcRelAssociatesMaterial")]
        self.assertEqual(material.Name, "Concrete")
        properties = {prop.Name: prop.NominalValue.wrappedValue
                      for group in material.HasProperties for prop in group.Properties}
        self.assertIn("Soil.Concrete", properties.values())
        self.assertEqual(properties["ThermalConductivity"], 1.1)
        self.assertIn(global_id, log.read_text())
        self.assertEqual(self.digest(source), source_hash)

    def test_blender_ifc_reports_a_missing_source_tag_without_creating_output(self):
        from format_translation.blend_exchange import export_ifc

        target = self.directory / "unsupported.ifc"
        with self.assertRaisesRegex(ValueError, "custom property 'type'") as failure:
            export_ifc(self.source, target, TARGET)
        log = Path(str(failure.exception).split("(export log: ")[-1][:-1])
        self.addCleanup(log.unlink)
        self.assertIn("Export failed", log.read_text())
        self.assertFalse(target.exists())
        self.assertEqual(self.digest(self.source), self.source_hash)

    def test_assignment_survives_reopen_and_independent_collection_move(self):
        self.review()
        baseline = self.snapshot(self.source)
        self.assertTrue(baseline["shared_mesh"])
        self.assertTrue(all(obj["assignment"] is None for obj in baseline["objects"].values()))
        self.assertEqual(self.assign(), {"object": TARGET, "assignment": self.reference})
        baseline["objects"][TARGET]["assignment"] = self.reference
        self.assertEqual(self.snapshot(self.assigned), baseline)
        self.assertEqual(self.inspect(self.assigned), {"object": TARGET, "assignment": self.reference})
        self.assertEqual(self.inspect(self.assigned, SIBLING), {"object": SIBLING, "assignment": None})

        moved = self.directory / "moved.blend"
        self.run_blender(FIXTURE_SCRIPT, "move", self.assigned, moved)
        baseline["objects"][TARGET]["collections"] = ["After"]
        self.assertEqual(self.snapshot(moved), baseline)
        self.assertEqual(self.inspect(moved), {"object": TARGET, "assignment": self.reference})
        self.assertEqual(self.digest(self.source), self.source_hash)

    def test_replacement_selects_exact_revision_and_preserves_input(self):
        self.review()
        self.assign()
        assigned_hash = self.digest(self.assigned)
        self.review(revision=2)
        replacement = self.directory / "replacement.blend"
        self.assign(source=self.assigned, target=replacement, revision=2)
        expected = {"object": TARGET, "assignment": {**self.reference, "revision": 2}}
        self.assertEqual(self.inspect(replacement), expected)
        self.assertEqual(self.inspect(self.assigned), {"object": TARGET, "assignment": self.reference})
        self.assertEqual(self.digest(self.assigned), assigned_hash)

    def test_selects_local_object_when_linked_object_has_same_name(self):
        self.review()
        source = self.directory / "linked-name.blend"
        self.run_blender(FIXTURE_SCRIPT, "create-linked-name", self.source, source)
        digest = self.digest(source)
        expected = {
            "first_match_is_linked": True,
            "targets": [
                {"linked": True, "navigation_id": "object-1", "assignment": None},
                {"linked": False, "navigation_id": "local duplicate", "assignment": None},
            ],
        }
        self.assertEqual(self.run_blender(FIXTURE_SCRIPT, "snapshot-linked-name", source), expected)
        self.assertEqual(self.inspect(source), {"object": TARGET, "assignment": None})
        self.inspect(source, navigation_id="object-1", error="Navigation ID does not match")
        self.inspect(source, SIBLING, error="Expected a local mesh")
        self.assign(source=source, name=SIBLING, error="Expected a local mesh")
        self.assertFalse(self.assigned.exists())
        self.assertEqual(self.assign(source=source, navigation_id="local duplicate"),
                         {"object": TARGET, "assignment": self.reference})
        self.assertEqual(self.inspect(self.assigned, navigation_id="local duplicate"),
                         {"object": TARGET, "assignment": self.reference})
        expected["targets"][1]["assignment"] = self.reference
        self.assertEqual(self.run_blender(FIXTURE_SCRIPT, "snapshot-linked-name", self.assigned), expected)
        self.assertEqual(self.digest(source), digest)
        self.assertEqual(self.digest(self.source), self.source_hash)

    def test_rejects_unavailable_record_wrong_object_and_destination_collision(self):
        self.assign(error="Local catalogue index is unindexed")
        self.assertFalse(self.assigned.exists())
        self.review()
        for options in (
            {"name": "Absent", "error": "Expected a local mesh"},
            {"name": "Parent", "error": "Expected a local mesh"},
            {"navigation_id": "object-2", "error": "Navigation ID does not match"},
            {"revision": 2, "error": "Expected one exact reviewed catalogue record"},
        ):
            with self.subTest(options=options):
                self.assign(**options)
                self.assertFalse(self.assigned.exists())
        self.assigned.symlink_to(self.directory / "absent.blend")
        self.assign(error="Provide a new, distinct .blend output path")
        self.assertTrue(self.assigned.is_symlink())
        self.assigned.unlink()
        self.assign()
        assigned_hash = self.digest(self.assigned)
        self.assign(error="Provide a new, distinct .blend output path")
        self.assertEqual(self.digest(self.assigned), assigned_hash)
        self.assertEqual(self.digest(self.source), self.source_hash)

    def test_runtime_uses_one_native_read_and_one_save(self):
        self.review()
        counts = self.run_blender(FIXTURE_SCRIPT, "guard-runtime", self.source, self.assigned,
                                  self.catalogue_directory)
        self.assertEqual(counts, {"read": 1, "save": 1})
        self.assertEqual(self.inspect(self.assigned), {"object": TARGET, "assignment": self.reference})

    def test_legacy_repair_positional_entry_point(self):
        target = self.directory / "repaired.blend"
        mapping = self.directory / "mapping.json"
        mapping.write_text(json.dumps({
            "source_sha256": self.source_hash,
            "objects": [{
                "source_name": TARGET, "id": "object-1", "label": "Renamed panel",
                "role": "wall panel", "layer": "After",
            }],
        }), encoding="utf-8")
        expected = self.snapshot(self.source)
        obj = expected["objects"].pop(TARGET)
        obj["collections"] = ["After", "Before"]
        obj["metadata"]["navigation_role"] = "wall panel"
        expected["objects"]["Renamed panel"] = obj
        self.run_blender(SCRIPT, self.source, mapping, target)
        self.assertEqual(self.snapshot(target, "Renamed panel"), expected)
        self.assertEqual(self.digest(self.source), self.source_hash)


if __name__ == "__main__":
    if "--" in sys.argv:
        sys.dont_write_bytecode = True
        _fixture_command(sys.argv[sys.argv.index("--") + 1:])
    else:
        unittest.main()
