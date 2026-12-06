"""Translate Blender geometry and write IFC4 from a placed mesh."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

METRES = {"mm": .001, "cm": .01, "m": 1., "in": .0254, "ft": .3048}
IFC_TAGS = ("type", "level", "thermal-zone")
MATERIAL_PROPERTY = "CADTOOLS_MATERIAL_V1"
MESH_RECORD = "3dmodeling:blender-ifc:"
MESH_ERROR = "3dmodeling:blender-ifc-error:"


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("expected a positive finite length")
    return number


def _read_ifc_mesh(argv):
    """Read one selected Blender mesh in Blender's own interpreter."""
    import bpy
    from idprop.types import IDPropertyGroup

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("name")
    parser.add_argument("navigation_id", nargs="?")
    args = parser.parse_args(argv)
    result = bpy.ops.wm.open_mainfile(filepath=str(args.source), load_ui=False, use_scripts=False)
    if result != {"FINISHED"}:
        raise ValueError(f"Blender could not open {args.source}")
    view = bpy.context.view_layer
    objects = [obj for obj in view.objects if obj.name == args.name and
               (args.navigation_id is None or obj.get("navigation_id") == args.navigation_id)]
    if len(objects) != 1 or objects[0].type != "MESH":
        raise ValueError("Select exactly one mesh by name and, when needed, navigation ID")
    obj, = objects
    tags = {name: obj.get(name) for name in IFC_TAGS}
    for name, value in tags.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Object {obj.name!r} has no text value for custom property {name!r}")
    settings = bpy.context.scene.unit_settings
    if settings.system not in ("METRIC", "IMPERIAL"):
        raise ValueError("The Blender scene must declare the physical length of a Blender unit")
    metres = positive(settings.scale_length)
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    matrix = evaluated.matrix_world.copy()
    rotation = matrix.to_quaternion().to_matrix()
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        vertices = [tuple(vertex.co) for vertex in mesh.vertices]
        faces = [tuple(face.vertices) for face in mesh.loop_triangles]
    finally:
        evaluated.to_mesh_clear()
    if not faces:
        raise ValueError(f"Object {obj.name!r} has no evaluated mesh faces")
    material = obj.get(MATERIAL_PROPERTY)
    if material is not None and not isinstance(material, IDPropertyGroup):
        raise ValueError(f"Object {obj.name!r} has an invalid catalogue reference")
    print(MESH_RECORD + json.dumps(dict(
        name=obj.name, navigation_id=obj.get("navigation_id"), tags=tags,
        material=material.to_dict() if material is not None else None, metres=metres,
        matrix=[list(row) for row in matrix], rotation=[list(row) for row in rotation],
        vertices=vertices, faces=faces,
    ), allow_nan=False))


def write_ifc_mesh(data, staged, catalogue_directory=None):
    """Write a source mesh, its world frame and authored tags into one IFC object."""
    import numpy as np
    from ifcopenshell.api import context, geometry, project, root, unit
    if __package__:
        from .ifc_architecture import assign_catalogue_material, edit_object_tags
    else:
        from ifc_architecture import assign_catalogue_material, edit_object_tags

    model = project.create_file(version="IFC4")
    root.create_entity(model, ifc_class="IfcProject", name=data["name"])
    unit.assign_unit(model, units=[unit.add_si_unit(model, unit_type="LENGTHUNIT")])
    model_context = context.add_context(model, context_type="Model")
    body = context.add_context(
        model, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model_context,
    )
    product = root.create_entity(model, ifc_class="IfcBuildingElementProxy", name=data["name"])
    if data["navigation_id"] is not None:
        product.Tag = data["navigation_id"]
    edit_object_tags(model, product.GlobalId, data["tags"])

    # IFC placement is rigid. Keep translation and rotation there and apply the
    # remaining linear transform to the mesh in the placement's local frame.
    world = np.array(data["matrix"])
    rotation = np.array(data["rotation"])
    local = np.linalg.solve(rotation, world[:3, :3])
    determinant = np.linalg.det(local)
    if not math.isfinite(determinant) or determinant == 0:
        raise ValueError("The selected mesh has a singular world transform")
    vertices = np.array(data["vertices"]) @ local.T * data["metres"]
    if not np.isfinite(vertices).all():
        raise ValueError("The world transform produces nonfinite geometry")
    faces = [face[::-1] for face in data["faces"]] if determinant < 0 else data["faces"]
    representation = geometry.add_mesh_representation(model, body, [vertices], faces=[faces])
    geometry.assign_representation(model, product, representation)
    placement = np.eye(4)
    placement[:3, :3] = rotation
    placement[:3, 3] = world[:3, 3] * data["metres"]
    geometry.edit_object_placement(model, product, matrix=placement, is_si=True)

    if data["material"] is not None:
        from material_catalogue import load_catalogue

        if catalogue_directory is None:
            raise ValueError("Provide the local catalogue for the object's existing reviewed material")
        reference = data["material"].copy()
        title = reference.pop("catalogue_name")
        source = load_catalogue().get_source(reference["source_id"])
        if source is None or source.title != title:
            raise ValueError("The stored material catalogue name differs from the local source")
        assign_catalogue_material(model, product.GlobalId, catalogue_directory=catalogue_directory, **reference)
    model.write(str(staged))
    return product.GlobalId


def export_ifc(source, target, name, *, navigation_id=None, catalogue_directory=None, blender="blender"):
    """Convert one Blender mesh to IFC4 through the installed readers and writer."""
    source, target = Path(source).resolve(), Path(target).absolute()
    with tempfile.NamedTemporaryFile(mode="w", prefix="blender-ifc-", suffix=".log", delete=False) as log:
        print(f"Blender → IFC4: {source} | {name} → {target}", file=log)
        try:
            if (source.suffix.lower(), target.suffix.lower()) != (".blend", ".ifc"):
                raise ValueError("Provide a .blend source and a new .ifc destination")
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"Destination already exists: {target}")
            command = [
                blender, "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                "--python", str(Path(__file__).resolve()), "--", "--ifc-mesh", "--", str(source), name,
            ]
            if navigation_id is not None:
                command.append(navigation_id)
            result = subprocess.run(command, capture_output=True, text=True)
            records = []
            failure = None
            for line in result.stdout.splitlines():
                if line.startswith(MESH_RECORD):
                    records.append(line[len(MESH_RECORD):])
                elif line.startswith(MESH_ERROR):
                    failure = line[len(MESH_ERROR):]
                else:
                    print(line, file=log)
            if result.stderr:
                print(result.stderr, file=log)
            if failure or result.returncode or len(records) != 1:
                raise ValueError(failure or "Blender mesh extraction failed")
            with tempfile.TemporaryDirectory(dir=target.parent) as temp:
                staged = Path(temp) / target.name
                global_id = write_ifc_mesh(json.loads(records[0]), staged, catalogue_directory)
                os.link(staged, target)
            print(f"Exported IFC object {global_id}", file=log)
        except Exception as error:
            print(f"Export failed: {error}", file=log)
            raise ValueError(f"{error} (export log: {log.name})") from error
        return global_id, Path(log.name)


def _ifc_main(argv):
    parser = argparse.ArgumentParser(description="Export one Blender mesh to IFC4.")
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--object", required=True)
    parser.add_argument("--navigation-id")
    parser.add_argument("--catalogue-directory", type=Path)
    parser.add_argument("--blender", default="blender")
    args = parser.parse_args(argv)
    try:
        global_id, log = export_ifc(
            args.source, args.target, args.object, navigation_id=args.navigation_id,
            catalogue_directory=args.catalogue_directory, blender=args.blender,
        )
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(f"Exported IFC object {global_id}. Export log: {log}")


def main(args):
    import bpy
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    stl = parser.add_mutually_exclusive_group(required=True)
    stl.add_argument("--stl-unit", choices=METRES)
    stl.add_argument("--stl-reference", nargs=3, metavar=("STL_DISTANCE", "LENGTH", "UNIT"))
    scale = parser.add_mutually_exclusive_group()
    scale.add_argument("--metres-per-bu", type=positive)
    scale.add_argument("--reference", nargs=3, metavar=("DISTANCE_BU", "LENGTH", "UNIT"))
    parser.add_argument("--scene-system", choices=("METRIC", "IMPERIAL"), help="unit display system for the new Blender scene")
    parser.add_argument("--object", help="source scene mesh object for STL export")
    options = parser.parse_args(args)
    source, target = options.source.resolve(), options.target.absolute()
    pair = source.suffix.lower(), target.suffix.lower()
    if pair not in {(".blend", ".stl"), (".stl", ".blend")} or target.exists():
        parser.error("supply a .blend and an .stl in opposite directions and a new target")
    importing = pair[0] == ".stl"
    if not importing and options.scene_system:
        parser.error("--scene-system applies only to a new Blender scene")
    if importing and not options.scene_system:
        parser.error("select METRIC or IMPERIAL for the new Blender scene")
    if importing and options.object:
        parser.error("--object selects a source Blender mesh only")
    if importing:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    else:
        bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    settings = scene.unit_settings
    metres = options.metres_per_bu
    def reference_metres(reference):
        distance, length, unit = reference
        if unit not in METRES:
            parser.error("reference unit must be mm, cm, m, in or ft")
        return positive(length) * METRES[unit] / positive(distance)

    if options.reference:
        metres = reference_metres(options.reference)
    if metres is None:
        if importing or settings.system == "NONE":
            parser.error("specify the physical length of one Blender unit or a reference distance")
        metres = settings.scale_length
    if options.stl_reference and not importing:
        parser.error("specify the receiving STL unit with --stl-unit")
    stl_metres = reference_metres(options.stl_reference) if options.stl_reference else METRES[options.stl_unit]
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp) / target.name
        if importing:
            factor = stl_metres / metres
            op = bpy.ops.wm.stl_import
            settings.system = options.scene_system
            settings.scale_length = metres
            if not math.isclose(settings.scale_length, metres, rel_tol=1e-6):
                parser.error("requested scene scale exceeds Blender's supported range")
        else:
            obj = scene.objects.get(options.object or "")
            if obj is None or obj.type != "MESH" or obj.name not in bpy.context.view_layer.objects:
                parser.error("select one mesh in the active view layer with --object")
            bpy.ops.object.select_all(action="DESELECT")
            obj.select_set(True)
            if list(bpy.context.selected_objects) != [obj]:
                parser.error("could not isolate the requested mesh")
            factor = metres / stl_metres
            op = bpy.ops.wm.stl_export
        prop = op.get_rna_type().properties["global_scale"]
        if not prop.hard_min <= factor <= prop.hard_max:
            parser.error("conversion factor outside Blender STL operator range")
        params = dict(global_scale=factor, use_scene_unit=False, forward_axis="Y", up_axis="Z")
        if importing:
            result = op(filepath=str(source), **params)
            if result != {"FINISHED"} or not any(o.type == "MESH" and len(o.data.polygons) for o in scene.objects):
                parser.error("STL reader produced no mesh")
            result = bpy.ops.wm.save_as_mainfile(filepath=str(staged))
        else:
            result = op(filepath=str(staged), export_selected_objects=True, apply_modifiers=True, **params)
        if result != {"FINISHED"} or staged.stat().st_size == 0:
            parser.error("writer produced no output")
        os.link(staged, target)


if __name__ == "__main__":
    arguments = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if arguments[:1] == ["--ifc-mesh"]:
        try:
            _read_ifc_mesh(arguments[1:])
        except ValueError as error:
            print(MESH_ERROR + str(error))
            raise
    elif arguments[:1] == ["--ifc"]:
        _ifc_main(arguments[1:])
    else:
        main(arguments)
