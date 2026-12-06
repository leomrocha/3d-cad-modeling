"""Export an explicitly selected Fusion solid through the shared IFC4 writer."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .blend_exchange import IFC_TAGS, MATERIAL_PROPERTY, METRES, write_ifc_mesh
else:
    from blend_exchange import IFC_TAGS, MATERIAL_PROPERTY, METRES, write_ifc_mesh


def _coordinates(point):
    return point.x, point.y, point.z


def _read_metadata(owner, group, name):
    if group is None and name is None:
        return {}, None
    if group is None or name is None:
        raise ValueError("Provide both the Fusion attribute group and name")
    if owner is None:
        raise ValueError("The selected Fusion root body has no occurrence for its attribute")
    attribute = owner.attributes.itemByName(group, name)
    if attribute is None or not attribute.value.strip():
        return {}, None
    values = json.loads(attribute.value)
    if not isinstance(values, dict):
        raise ValueError(f"Fusion attribute {group!r}/{name!r} must contain a JSON object")
    tags = {tag: values[tag] for tag in IFC_TAGS if tag in values}
    for tag, value in tags.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Fusion attribute {group!r}/{name!r} requires nonblank text for {tag!r}")
    material = values.get(MATERIAL_PROPERTY)
    if material is not None and not isinstance(material, dict):
        raise ValueError(f"Fusion attribute {group!r}/{name!r} has an invalid catalogue reference")
    return tags, material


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
    tags, material = _read_metadata(owner, attribute_group, attribute_name)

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
                material=material, metres=METRES["cm"],
                matrix=matrix, rotation=rotation, vertices=vertices, faces=faces)


@contextmanager
def _export_log(target, source="Fusion Design"):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="fusion-ifc-",
                                     suffix=".log", delete=False) as log:
        print(f"{source} → IFC4: {target}", file=log)
        try:
            yield log
        except Exception as error:
            print(f"Export failed: {error}", file=log)
            raise ValueError(f"{error} (export log: {log.name})") from error


def write_capture(read_capture, target, catalogue_directory=None):
    """Write a captured mesh to a new IFC destination and keep the export log."""
    target = Path(target).absolute()
    with _export_log(target) as log:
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

    target = Path(target).absolute()
    try:
        data = read_capture()
        payload = json.dumps(data, allow_nan=False)
    except Exception:
        with _export_log(target):
            raise

    source = f"Fusion body {data['name']!r} ({data['navigation_id']!r})"
    command = [str(python), "-B", str(Path(__file__).with_name("convert.py")), "fusion-ifc", str(target)]
    if catalogue_directory is not None:
        command.extend(("--catalogue-directory", str(Path(catalogue_directory).absolute())))
    try:
        result = subprocess.run(command, input=payload, encoding="utf-8", capture_output=True)
    except (OSError, ValueError) as error:
        with _export_log(target, source):
            detail = f" (system error {error.errno})" if isinstance(error, OSError) and error.errno else ""
            raise ValueError(f"Could not launch the Fusion IFC writer{detail}") from None
    if result.returncode:
        message = result.stderr.strip()
        if re.search(r" \(export log: [^\r\n]+\)$", message):
            raise ValueError(message)
        with _export_log(target, source):
            raise ValueError(f"Fusion IFC writer exited with status {result.returncode} before reporting an export log")
    return result.stdout.strip()
