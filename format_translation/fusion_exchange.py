"""Export an explicitly selected Fusion solid through the shared IFC4 writer."""

import json
import os
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from .blend_exchange import IFC_TAGS, MATERIAL_PROPERTY, METRES, write_ifc_mesh
else:
    from blend_exchange import IFC_TAGS, MATERIAL_PROPERTY, METRES, write_ifc_mesh


def _coordinates(point):
    return point.x, point.y, point.z


def capture_mesh(design, body, attribute_group, attribute_name, *, attribute_on_occurrence=False):
    """Read one selected Fusion BRepBody without changing the open design."""
    if body is None or body.objectType != "adsk::fusion::BRepBody" or not body.isSolid:
        raise ValueError("Select one solid Fusion BRepBody")
    root = design.rootComponent
    occurrence = body.assemblyContext
    native = body if occurrence is None else body.nativeObject
    if occurrence is None:
        if native.parentComponent != root:
            raise ValueError("Select the body in the root component or its direct occurrence")
        origin = (0, 0, 0)
        axes = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    else:
        if (occurrence.assemblyContext is not None
                or root.occurrences.itemByName(occurrence.name) != occurrence
                or native is None or native.parentComponent != occurrence.component):
            raise ValueError("Select a body in a direct occurrence of the Fusion root component")
        transform = occurrence.transform2
        origin = _coordinates(transform.translation)
        axes = tuple(tuple(transform.getCell(row, column) for row in range(3)) for column in range(3))

    owner = occurrence if attribute_on_occurrence else native
    if owner is None:
        raise ValueError("The selected Fusion root body has no occurrence for its attribute")
    attribute = owner.attributes.itemByName(attribute_group, attribute_name)
    if attribute is None:
        raise ValueError(f"Fusion attribute {attribute_group!r}/{attribute_name!r} is absent on the selected owner")
    values = json.loads(attribute.value)
    if not isinstance(values, dict):
        raise ValueError("The Fusion attribute must contain a JSON object with the authored tags")
    tags = {tag: values.get(tag) for tag in IFC_TAGS}
    for tag, value in tags.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Fusion attribute {attribute_group!r}/{attribute_name!r} has no text value for {tag!r}")

    # Native geometry is in component space. Matrix3D supplies the axes and
    # origin in the selected direct occurrence's root assembly context.
    linear = list(zip(*axes))
    matrix = [[*row, offset] for row, offset in zip(linear, origin)] + [[0, 0, 0, 1]]
    x, _, z = axes
    y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
    rotation = list(zip(x, y, z))
    mesh = native.meshManager.createMeshCalculator().calculate()
    if mesh is None or not mesh.triangleCount:
        raise ValueError(f"Fusion produced no mesh triangles for {native.name!r}")
    vertices = [_coordinates(point) for point in mesh.nodeCoordinates]
    indices = mesh.nodeIndices
    faces = [indices[index:index + 3] for index in range(0, len(indices), 3)]

    identity = native.entityToken
    if occurrence is not None:
        identity = f"{occurrence.fullPathName} | {occurrence.entityToken} | {identity}"
    return dict(name=native.name, navigation_id=identity, tags=tags,
                material=values.get(MATERIAL_PROPERTY), metres=METRES["cm"],
                matrix=matrix, rotation=rotation, vertices=vertices, faces=faces)


def write_capture(read_capture, target, catalogue_directory=None):
    """Write a captured mesh to a new IFC destination and keep the export log."""
    target = Path(target).absolute()
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="fusion-ifc-",
                                     suffix=".log", delete=False) as log:
        print(f"Fusion Design → IFC4: {target}", file=log)
        try:
            if target.suffix.lower() != ".ifc":
                raise ValueError("Provide a new .ifc destination")
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"Destination already exists: {target}")
            data = read_capture()
            print(f"Body: {data['name']} | Fusion Design length unit: cm", file=log)
            with tempfile.TemporaryDirectory(dir=target.parent) as temp:
                staged = Path(temp) / target.name
                global_id = write_ifc_mesh(data, staged, catalogue_directory)
                os.link(staged, target)
            print(f"Exported IFC object {global_id}", file=log)
        except Exception as error:
            print(f"Export failed: {error}", file=log)
            raise ValueError(f"{error} (export log: {log.name})") from error
        return global_id, Path(log.name)


def export_selected_body(design, body, attribute_group, attribute_name, target, *,
                         attribute_on_occurrence=False, catalogue_directory=None, python=None):
    """Call from a Fusion script. Pass an existing IFC writer interpreter if needed."""
    def read_capture():
        return capture_mesh(design, body, attribute_group, attribute_name,
                            attribute_on_occurrence=attribute_on_occurrence)

    if python is None:
        global_id, log = write_capture(read_capture, target, catalogue_directory)
        return f"Exported IFC object {global_id}. Export log: {log}"

    try:
        payload = json.dumps(read_capture(), allow_nan=False)
        command = [str(python), "-B", str(Path(__file__).with_name("convert.py")),
                   "fusion-ifc", str(Path(target).absolute())]
        if catalogue_directory is not None:
            command.extend(("--catalogue-directory", str(Path(catalogue_directory).absolute())))
        result = subprocess.run(command, input=payload, encoding="utf-8", capture_output=True)
    except Exception as error:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="fusion-ifc-",
                                         suffix=".log", delete=False) as log:
            print(f"Fusion Design → IFC4: {target}", file=log)
            print(f"Export failed: {error}", file=log)
            raise ValueError(f"{error} (export log: {log.name})") from error
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"Fusion IFC writer exited with status {result.returncode}")
    return result.stdout.strip()
