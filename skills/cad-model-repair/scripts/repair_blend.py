"""Apply Blender mesh navigation or catalogue material assignments to a derivative."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

MATERIAL_PROPERTY = "CADTOOLS_MATERIAL_V1"
IDENTITY_FIELDS = ("source_id", "release", "resource_id", "source_record_id", "revision")


def _open_blend(bpy, source):
    if bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False) != {"FINISHED"}:
        raise ValueError(f"Blender could not open {source}")


@contextmanager
def _staged_blend(bpy, target):
    # Keep relative asset references valid when the staged file receives its final name.
    bpy.context.preferences.filepaths.save_version = 0
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".blend") as temporary:
        staged = temporary.name
        if bpy.ops.wm.save_as_mainfile(filepath=staged) != {"FINISHED"}:
            raise ValueError(f"Blender could not save {target}")
        yield staged


def fingerprint(obj):
    digest = hashlib.sha256()
    def add(value):
        digest.update(repr(value).encode())
        digest.update(b"\n")
    add(obj.type)
    add(tuple(tuple(row) for row in obj.matrix_world))
    if obj.type == "MESH":
        for vert in obj.data.vertices:
            add(tuple(vert.co))
        for edge in obj.data.edges:
            add(tuple(edge.vertices))
        for face in obj.data.polygons:
            add((tuple(face.vertices), face.material_index))
        add(tuple(slot.material.name if slot.material else None for slot in obj.material_slots))
    return digest.hexdigest()


def search_objects(view_layer, *, name=None, object_type=None, collection=None, properties=None,
                   object_color=None, within=None):
    """Return Objects in an open view layer that match all supplied native clues."""
    collection_members = set(collection.all_objects) if collection is not None else None
    candidates = set(within) if within is not None else None
    color = tuple(object_color) if object_color is not None else None
    property_clues = tuple(properties.items()) if properties is not None else ()
    missing = object()
    matches = []
    for obj in view_layer.objects:
        if candidates is not None and obj not in candidates:
            continue
        if name is not None and obj.name != name:
            continue
        if object_type is not None and obj.type != object_type:
            continue
        if collection_members is not None and obj not in collection_members:
            continue
        if color is not None and tuple(obj.color) != color:
            continue
        for key, value in property_clues:
            actual = obj.get(key, missing)
            if actual is missing or type(actual) is not type(value) or actual != value:
                break
        else:
            matches.append(obj)
    return matches


def select_search_objects(context, results):
    """Replace the Blender Object Mode selection with exact search results and read it back."""
    if context.mode != "OBJECT":
        raise ValueError("Select search results in Blender Object Mode")
    view_layer = context.view_layer
    objects = list(view_layer.objects)
    targets = tuple(dict.fromkeys(results))
    if not targets:
        raise ValueError("Provide at least one Blender search result")
    if not set(targets).issubset(context.selectable_objects):
        raise ValueError("Each Blender search result must be selectable in the current view layer")

    original = {obj for obj in objects if obj.select_get(view_layer=view_layer)}
    original_active = view_layer.objects.active
    expected = set(targets)
    try:
        for obj in original ^ expected:
            obj.select_set(obj in expected, view_layer=view_layer)
        view_layer.objects.active = targets[0]
        selected = [obj for obj in objects if obj.select_get(view_layer=view_layer)]
        if set(selected) != expected or view_layer.objects.active != targets[0]:
            raise RuntimeError("Blender selection readback did not match the search results")
    except Exception:
        for obj in objects:
            if obj.select_get(view_layer=view_layer) != (obj in original):
                obj.select_set(obj in original, view_layer=view_layer)
        view_layer.objects.active = original_active
        raise
    return selected


def check_navigation(bpy, rows):
    """Select by stored identity and isolate visible group members, restoring the view."""
    view = bpy.context.view_layer
    objects = list(view.objects)
    original_hidden = {obj: obj.hide_get() for obj in objects}
    original_selection = {obj: obj.select_get() for obj in objects}
    active = view.objects.active
    try:
        for row in rows:
            found = [obj for obj in objects if obj.get("navigation_id") == row["id"]]
            if len(found) != 1 or found[0].name != row["label"]:
                raise ValueError(f"cannot resolve original occurrence: {row['id']}")
            selected = found[0]
            for obj in objects:
                obj.select_set(obj == selected)
            if [obj for obj in objects if obj.select_get()] != [selected]:
                raise ValueError(f"selection mismatch: {row['id']}")
        for name in sorted({row["layer"] for row in rows}):
            members = set(bpy.data.collections[name].all_objects)
            visible = {obj for obj in objects if obj.visible_get()}
            if not members & visible:
                raise ValueError(f"collection has no visible members: {name}")
            for obj in visible - members:
                obj.hide_set(True)
            if {obj for obj in objects if obj.visible_get()} != members & visible:
                raise ValueError(f"isolation mismatch: {name}")
            for obj in visible - members:
                obj.hide_set(False)
    finally:
        for obj in objects:
            obj.hide_set(original_hidden[obj])
            obj.select_set(original_selection[obj])
        view.objects.active = active


def repair(source, mapping, target):
    import bpy
    config = json.loads(mapping.read_text())
    if source.suffix.lower() != ".blend" or target.suffix.lower() != ".blend" or target.exists():
        raise ValueError("expected native Blender input and a new .blend destination")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if config["source_sha256"] != digest:
        raise ValueError("mapping belongs to another source revision")
    _open_blend(bpy, source)
    resource_paths = set(bpy.utils.blend_paths(absolute=True, packed=False))
    if any(not Path(p).exists() for p in resource_paths):
        raise ValueError("resolve missing external resources before repair")
    rows = config["objects"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("nonempty object mapping required")
    for field in ("id", "label", "source_name", "role", "layer"):
        values = [r[field] for r in rows]
        if any(not isinstance(v, str) or not v.strip() for v in values):
            raise ValueError(f"missing {field}")
        if field in ("id", "label", "source_name") and len(set(values)) != len(values):
            raise ValueError(f"ambiguous {field}")
    # Resolve all targets against the unedited scene before mutating any object.
    resolved = {}
    for row in rows:
        matches = [o for o in bpy.context.scene.objects if o.get("navigation_id") == row["id"]]
        original = bpy.context.scene.objects.get(row["source_name"])
        if len(matches) > 1 or (matches and original and original != matches[0]):
            raise ValueError(f"ambiguous identity: {row['id']}")
        obj = matches[0] if matches else original
        if obj is None or obj.type != "MESH" or obj.library:
            raise ValueError(f"expected local mesh: {row['source_name']}")
        resolved[row["id"]] = obj
    if len({o.name for o in resolved.values()}) != len(rows):
        raise ValueError("multiple assignments target the same object")
    renamed = {resolved[r["id"]].name: r["label"] for r in rows}
    before = {}
    for obj in bpy.data.objects:
        name = renamed.get(obj.name, obj.name)
        parent = renamed.get(obj.parent.name, obj.parent.name) if obj.parent else None
        before[name] = (fingerprint(obj), parent, {c.name for c in obj.users_collection})
    for row in rows:
        obj = resolved[row["id"]]
        if any(other != obj and (other.name == row["label"] or other.get("navigation_id") == row["id"])
               for other in bpy.data.objects):
            raise ValueError(f"conflicting label or identity: {row['id']}")
        if obj.get("navigation_id", row["id"]) != row["id"]:
            raise ValueError("existing identity differs from proposed identity")
        obj.name = row["label"]
        obj["navigation_id"] = row["id"]
        obj["navigation_role"] = row["role"]
        layer = bpy.data.collections.get(row["layer"])
        if layer is None:
            layer = bpy.data.collections.new(row["layer"])
            bpy.context.scene.collection.children.link(layer)
        if layer not in bpy.context.scene.collection.children_recursive:
            raise ValueError("collection is outside the active scene")
        if obj.name not in layer.objects:
            layer.objects.link(obj)
        before[row["label"]][2].add(row["layer"])
    with _staged_blend(bpy, target) as staged:
        _open_blend(bpy, staged)
        after = {o.name: (fingerprint(o), o.parent.name if o.parent else None,
                          {c.name for c in o.users_collection}) for o in bpy.data.objects}
        if set(bpy.utils.blend_paths(absolute=True, packed=False)) != resource_paths:
            raise ValueError("external resource bindings changed")
        if before != after:
            raise ValueError("geometry, placement, parenting, membership or inventory changed")
        for row in rows:
            obj = bpy.data.objects[row["label"]]
            if (obj.get("navigation_id"), obj.get("navigation_role")) != (row["id"], row["role"]):
                raise ValueError(f"reopened identity/role differs for {row['label']}")
        check_navigation(bpy, rows)
        if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
            raise ValueError("original changed during repair")
        os.link(staged, target)


def _material_object(bpy, source, name, navigation_id):
    if source.suffix.lower() != ".blend":
        raise ValueError("Provide a native .blend input")
    _open_blend(bpy, source)
    scene_objects = bpy.context.scene.objects
    obj = scene_objects.get(name)
    if obj is not None and obj.library:
        # A linked object can precede a local object with the same name.
        local = bpy.data.objects.get((name, None))
        if local is not None and any(candidate == local for candidate in scene_objects):
            obj = local
    if obj is None or obj.type != "MESH" or obj.library or obj.override_library:
        raise ValueError(f"Expected a local mesh named {name!r} in the active scene")
    if navigation_id is not None and (not navigation_id.strip() or obj.get("navigation_id") != navigation_id):
        raise ValueError(f"Navigation ID does not match mesh {name!r}")
    return obj


def _validate_catalogue_fields(values, text_fields):
    if any(not isinstance(values[key], str) or not values[key].strip() for key in text_fields):
        raise ValueError("Provide nonempty catalogue identity fields")
    if type(values["revision"]) is not int or values["revision"] < 1:
        raise ValueError("Provide a positive reviewed catalogue revision")


def _material_reference(catalogue_directory, identity):
    from material_catalogue import IndexState, RecordIdentity, load_catalogue
    from material_catalogue_store import read_record_index

    _validate_catalogue_fields(identity, IDENTITY_FIELDS[:-1])
    selected = RecordIdentity(**identity)
    catalogue = load_catalogue()
    source = catalogue.get_source(selected.source_id)
    if source is None or catalogue.get_resource(selected.source_id, selected.resource_id) is None:
        raise ValueError("Unknown catalogue source or resource")
    index = read_record_index(
        catalogue_directory, source_id=selected.source_id, release=selected.release,
        resource_id=selected.resource_id, record_id=selected.source_record_id, revision=selected.revision,
    )
    if index.state != IndexState.AVAILABLE:
        raise ValueError(f"Local catalogue index is {index.state}")
    if index.diagnostics:
        raise ValueError(index.diagnostics[0])
    if len(index.records) != 1 or index.records[0].identity != selected:
        raise ValueError("Expected one exact reviewed catalogue record")
    return {"catalogue_name": source.title, **identity}


def assign_material(source, target, name, *, catalogue_directory,
                    source_id, release, resource_id, source_record_id, revision, navigation_id=None):
    """Save an exact reviewed catalogue reference on one Blender Object."""
    import bpy

    source, target = Path(source), Path(target)
    if target.suffix.lower() != ".blend" or not target.parent.is_dir():
        raise ValueError("Provide a .blend output path in an existing directory")
    if source.resolve() == target.resolve() or target.exists() or target.is_symlink():
        raise ValueError("Provide a new, distinct .blend output path")
    obj = _material_object(bpy, source, name, navigation_id)
    identity = dict(source_id=source_id, release=release, resource_id=resource_id,
                    source_record_id=source_record_id, revision=revision)
    reference = _material_reference(catalogue_directory, identity)
    obj[MATERIAL_PROPERTY] = reference
    with _staged_blend(bpy, target) as staged:
        os.link(staged, target)
    return reference


def inspect_material(source, name, *, navigation_id=None):
    """Read the stored reference from one Object in a saved .blend file."""
    import bpy
    from idprop.types import IDPropertyGroup

    obj = _material_object(bpy, Path(source), name, navigation_id)
    reference = obj.get(MATERIAL_PROPERTY)
    if reference is None:
        return None
    text_fields = ("catalogue_name", *IDENTITY_FIELDS[:-1])
    if not isinstance(reference, IDPropertyGroup) or set(reference.keys()) != {*text_fields, "revision"}:
        raise ValueError(f"Invalid catalogue reference on mesh {name!r}")
    _validate_catalogue_fields(reference, text_fields)
    return reference.to_dict()


def _material_cli(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    assign = commands.add_parser("assign-material")
    inspect = commands.add_parser("inspect-material")
    for command in (assign, inspect):
        command.add_argument("source", type=Path)
        if command is assign:
            command.add_argument("target", type=Path)
        command.add_argument("--object", dest="name", required=True)
        command.add_argument("--navigation-id")
    assign.add_argument("--catalogue-scripts", type=Path, required=True)
    assign.add_argument("--catalogue-directory", type=Path, required=True)
    for flag, field in zip(("--source-id", "--release", "--resource-id", "--entry-id", "--revision"),
                           IDENTITY_FIELDS):
        assign.add_argument(flag, dest=field, type=int if field == "revision" else str, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "assign-material":
            scripts = args.catalogue_scripts.absolute()
            if not all((scripts / module).is_file()
                       for module in ("material_catalogue.py", "material_catalogue_store.py")):
                raise ValueError("Provide the installed material-catalogue scripts directory")
            sys.path.insert(0, str(scripts))
            reference = assign_material(
                args.source.absolute(), args.target.absolute(), args.name, navigation_id=args.navigation_id,
                catalogue_directory=args.catalogue_directory,
                **{field: getattr(args, field) for field in IDENTITY_FIELDS},
            )
        else:
            reference = inspect_material(args.source.absolute(), args.name, navigation_id=args.navigation_id)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps({"object": args.name, "assignment": reference}))


if __name__ == "__main__":
    arguments = sys.argv[sys.argv.index("--") + 1:]
    if arguments and arguments[0] in ("assign-material", "inspect-material"):
        # Blender's embedded Python can write caches into the installed catalogue package.
        sys.dont_write_bytecode = True
        _material_cli(arguments)
    else:
        repair(*(Path(value).absolute() for value in arguments))
