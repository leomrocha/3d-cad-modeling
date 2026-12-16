"""Create a new CAD derivative. Each command declares its source and target representation."""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import runpy
import sys
import subprocess
import tempfile

from scad_source import translate


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_stl(path, *, include_mesh=False):
    """Read oriented ASCII triangles, check watertight edges, extents and signed volume."""
    # OCCT's ASCII writer can use CRLF and whitespace; each facet has exactly three vertices.
    lines = iter(
        line.strip().split()
        for line in path.read_text(encoding="ascii").splitlines()
        if line.strip()
    )
    if next(lines, [])[:1] != ["solid"]:
        raise ValueError("Expected an ASCII STL solid")
    edges = Counter()
    vertex_ids = {}
    faces = []
    low, high = [math.inf] * 3, [-math.inf] * 3
    count, volume = 0, 0.0
    while True:
        head = next(lines, [])
        if head[:1] == ["endsolid"]:
            break
        if head[:2] != ["facet", "normal"] or next(lines, []) != ["outer", "loop"]:
            raise ValueError("Malformed STL facet")
        points = []
        for _ in range(3):
            item = next(lines, [])
            if len(item) != 4 or item[0] != "vertex":
                raise ValueError("Missing STL vertex")
            point = tuple(map(float, item[1:]))
            if not all(map(math.isfinite, point)):
                raise ValueError("Nonfinite STL coordinates")
            points.append(point)
            low = list(map(min, low, point))
            high = list(map(max, high, point))
        if next(lines, []) != ["endloop"] or next(lines, []) != ["endfacet"]:
            raise ValueError("Incomplete STL facet")
        a, b, c = points
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        cross = [
            u[1] * v[2] - u[2] * v[1],
            u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0],
        ]
        if not any(cross):
            raise ValueError("Degenerate triangle")
        faces.append([vertex_ids.setdefault(point, len(vertex_ids)) for point in points])
        volume += sum(a[i] * cross[i] for i in range(3)) / 6
        edges.update(zip(points, points[1:] + points[:1]))
        count += 1
    if next(lines, None) is not None or not count or volume <= 0:
        raise ValueError("Expected one closed positive-volume STL")
    if any(n != 1 or edges[b, a] != 1 for (a, b), n in edges.items()):
        raise ValueError("Open, duplicated or nonmanifold mesh edges")
    # The source checkout keeps shared helpers in scripts/. Installed packages
    # place them beside this command.
    if Path(__file__).parent.name == "format_translation":
        helper_dir = str(Path(__file__).resolve().parents[1] / "scripts")
        if helper_dir not in sys.path:
            sys.path.append(helper_dir)
    from mesh_topology import noncycle_vertex_links
    if noncycle_vertex_links(faces):
        raise ValueError("Nonmanifold mesh vertex links")
    result = dict(triangles=count, bounds_mm=[low, high], signed_volume_mm3=volume)
    if include_mesh:
        result.update(vertices=list(vertex_ids), faces=faces)
    return result


def render_scad(source, target, log=None):
    subprocess.run(
        ["openscad", "--hardwarnings", "--export-format", "asciistl", "-o", target, source],
        check=True, stdout=log, stderr=subprocess.STDOUT if log is not None else None,
    )


def export_scad_ifc(source, target, positions, position_id, name, tags, *, trusted=False):
    """Render one reviewed local-frame SCAD object at an explicit saved position."""
    from blend_exchange import IFC_TAGS, METRES, write_ifc_mesh

    source, target = Path(source).resolve(), Path(target).absolute()
    with tempfile.NamedTemporaryFile(mode="w", prefix="scad-ifc-", suffix=".log", delete=False) as log:
        print(f"OpenSCAD → IFC4: {source} | {name} | {positions} #{position_id} → {target}", file=log)
        try:
            if (source.suffix.lower(), target.suffix.lower()) != (".scad", ".ifc"):
                raise ValueError("Provide a .scad source and a new .ifc destination")
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"Destination already exists: {target}")
            if not trusted:
                raise ValueError("Review the generator and its dependencies, then pass --trusted-source")
            if not name.strip() or any(not tags.get(tag, "").strip() for tag in IFC_TAGS):
                raise ValueError("Provide the object name and authored type, level and thermal-zone tags")
            record = json.loads(Path(positions).read_text())
            metres = METRES.get(record["unit"])
            if metres is None:
                raise ValueError("Saved positions must declare mm, cm, m, in or ft")
            matches = [row for row in record["positions"] if row["id"] == position_id]
            if len(matches) != 1:
                raise ValueError("Select one saved position by its exact ID")
            import numpy as np

            transform = matches[0]["world_transform"]
            world = np.asarray(transform, dtype=float)
            if world.shape != (4, 4) or not np.isfinite(world).all() or not all(
                type(value) in (int, float) for row in transform for value in row
            ):
                raise ValueError("Saved placement must be a finite 4×4 numeric matrix")
            rotation = world[:3, :3].copy()
            # Match the saved position generator's tolerance for unit-scale frames.
            if not np.allclose(world[3], [0, 0, 0, 1], atol=1e-7, rtol=0) or not np.allclose(
                rotation.T @ rotation, np.eye(3), atol=1e-7, rtol=0
            ):
                raise ValueError("Saved placement must have orthonormal axes and an affine last row")
            if np.linalg.det(rotation) < 0:
                rotation[:, 1] *= -1
            print(f"Placement reference: {record['reference']} | length unit: {record['unit']}", file=log)
            log.flush()
            with tempfile.TemporaryDirectory(dir=target.parent) as temp:
                mesh = Path(temp) / "local.stl"
                staged = Path(temp) / target.name
                render_scad(source, mesh, log)
                geometry = inspect_stl(mesh, include_mesh=True)
                global_id = write_ifc_mesh(dict(
                    name=name, navigation_id=position_id, tags=tags, material=None,
                    metres=metres, matrix=world, rotation=rotation,
                    vertices=geometry["vertices"], faces=geometry["faces"],
                ), staged)
                os.link(staged, target)
            print(f"Exported IFC object {global_id}", file=log)
        except Exception as error:
            print(f"Export failed: {error}", file=log)
            raise ValueError(f"{error} (export log: {log.name})") from error
        return global_id, Path(log.name)


def cq_shape(workplane):
    import cadquery as cq

    if isinstance(workplane, cq.Workplane):
        shapes = workplane.vals()
        if shapes and all(isinstance(s, cq.Shape) for s in shapes):
            return cq.Compound.makeCompound(shapes) if len(shapes) > 1 else shapes[0]
    if isinstance(workplane, cq.Shape):
        return workplane
    raise ValueError("Expected a CadQuery model Shape or Workplane of shapes")


def load_python_model(source):
    original_path = sys.path[:]
    try:
        sys.path.insert(0, str(source.parent))
        return runpy.run_path(str(source)).get("model")
    finally:
        sys.path[:] = original_path


def body_reports(shape):
    """Inspect disjoint topology children; all measurements use the component frame."""
    if shape.ShapeType() in ("Compound", "CompSolid"):
        children = [body for child in shape for body in body_reports(child)]
        if children:
            return children
    faces = shape.Faces()
    kind = shape.ShapeType()
    closed = (kind == "Solid" and shape.isValid() and bool(shape.Shells())
              and all(shell.Closed() for shell in shape.Shells()))
    volume = shape.Volume() if closed else None
    if closed and math.isfinite(volume) and volume > 0:
        status = "closed solid"
    elif not faces:
        status = "no usable geometry"
    elif kind in ("Shell", "Face") and shape.isValid() and not shape.Closed():
        status = "surface geometry"
    else:
        status = "closure unknown"
    planes = []
    for face in faces:
        if face.isValid() and face.geomType() == "PLANE":
            planes.append(dict(centre_mm=list(face.Center().toTuple()),
                               normal=list(face.normalAt().toTuple())))
    report = dict(kind=kind, classification=status, face_count=len(faces), planes=planes)
    if status == "closed solid":
        report["volume_mm3"] = volume
    return [report]


def step_representation_units(model):
    """Read the length units referenced by shape representation contexts."""
    from OCP.StepBasic import StepBasic_ConversionBasedUnitAndLengthUnit, StepBasic_SiUnitAndLengthUnit
    from OCP.StepShape import StepShape_ShapeRepresentation

    names = set()
    missing = 0
    for index in range(1, model.NbEntities() + 1):
        shape_rep = model.Value(index)
        if not isinstance(shape_rep, StepShape_ShapeRepresentation):
            continue
        context = shape_rep.ContextOfItems()
        declared = set()
        if hasattr(context, "NbUnits"):
            for position in range(1, context.NbUnits() + 1):
                unit = context.UnitsValue(position)
                if isinstance(unit, StepBasic_SiUnitAndLengthUnit):
                    prefix = unit.Prefix().name.removeprefix("StepBasic_sp") if unit.HasPrefix() else ""
                    declared.add((prefix + unit.Name().name.removeprefix("StepBasic_sun")).lower())
                elif isinstance(unit, StepBasic_ConversionBasedUnitAndLengthUnit):
                    name = unit.Name()
                    if name and name.ToCString().strip():
                        declared.add(name.ToCString().strip())
        if not declared:
            missing += 1
        names.update(declared)
    return sorted(names), missing


def inspect_step(source):
    import cadquery as cq

    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    original = sha(source)
    reader = STEPControl_Reader()
    if reader.ReadFile(str(source)) != IFSelect_RetDone:
        raise ValueError("Unable to read STEP representation units")
    declared_units, missing_units = step_representation_units(reader.StepModel())
    root = cq.Assembly.load(str(source), importType="STEP")
    rows = []

    def visit(node, parent, parent_location):
        path = [*parent, node.name]
        location = parent_location * node.loc
        if node.obj is not None:
            rows.append(dict(occurrence=path, bodies=body_reports(cq_shape(node.obj)),
                             component_to_world=[*cadquery_location_rows(location), [0, 0, 0, 1]]))
        for child in node.children:
            visit(child, path, location)

    visit(root, [], cq.Location())
    if sha(source) != original:
        raise ValueError("STEP source changed during inspection")
    return dict(source_sha256=original, units="mm", frame="component-local", components=rows,
                source_length_units=declared_units,
                shape_representations_without_length_unit=missing_units)


def measures(shape):
    bb = shape.BoundingBox()
    bodies = body_reports(shape)
    if not shape.isValid() or not bodies or any(b["classification"] != "closed solid" for b in bodies):
        raise ValueError("Expected valid solid geometry")
    return dict(
        bodies=bodies, solids=len(shape.Solids()),
        volume_mm3=shape.Volume(),
        bounds_mm=[[bb.xmin, bb.ymin, bb.zmin], [bb.xmax, bb.ymax, bb.zmax]],
        cylinder_radii_mm=sorted(
            face._geomAdaptor().Cylinder().Radius()
            for face in shape.Faces()
            if face.geomType() == "CYLINDER"
        ),
    )


def same_geometry(before, after):
    def values(row):
        return [
            row["volume_mm3"],
            *row["bounds_mm"][0],
            *row["bounds_mm"][1],
            *row["cylinder_radii_mm"],
        ]

    left, right = values(before), values(after)
    if (
        before["solids"] != after["solids"]
        or len(left) != len(right)
        or not all(
            math.isclose(a, b, abs_tol=1e-6, rel_tol=1e-7) for a, b in zip(left, right)
        )
    ):
        raise ValueError(
            "STEP round-trip bounds, cylinder radii, volume or solid count differ"
        )


def assembly_paths(node, ancestors=()):
    path = (*ancestors, node)
    yield path
    for child in node.children:
        yield from assembly_paths(child, path)


def cadquery_location_rows(location):
    transform = location.wrapped.Transformation()
    return [[transform.Value(i, j) for j in range(1, 5)] for i in range(1, 4)]


def assembly_nodes(assembly):
    result = {}
    for path in assembly_paths(assembly):
        node = path[-1]
        matrix = [value for row in cadquery_location_rows(node.loc) for value in row]
        result[tuple(part.name for part in path)] = (
            matrix, measures(cq_shape(node.obj)) if node.obj is not None else None,
        )
    return result


def export_cadquery_ifc(source, target, occurrence, units, tolerance, *,
                        angular_tolerance=0.1, trusted=False):
    """Export one selected CadQuery assembly occurrence as an IFC4 mesh."""
    from blend_exchange import IFC_TAGS, METRES, write_ifc_mesh

    source, target = Path(source).resolve(), Path(target).absolute()
    with tempfile.NamedTemporaryFile(mode="w", prefix="cadquery-ifc-", suffix=".log", delete=False) as log:
        print(f"CadQuery → IFC4: {source} | {occurrence} → {target}", file=log)
        try:
            if (source.suffix.lower(), target.suffix.lower()) != (".py", ".ifc"):
                raise ValueError("Provide a CadQuery .py source and a new .ifc destination")
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"Destination already exists: {target}")
            if not trusted:
                raise ValueError("Review the generator and its dependencies, then pass --trusted-source")
            metres = METRES.get(units)
            if metres is None:
                raise ValueError("Declare the source length unit as mm, cm, m, in or ft")
            for label, value in (("Linear tolerance", tolerance), ("Angular tolerance", angular_tolerance)):
                if not math.isfinite(value) or value <= 0:
                    raise ValueError(f"{label} must be positive and finite")
            print(f"Source unit: {units} | Relative tessellation tolerance: {tolerance} | "
                  f"Angular tolerance: {angular_tolerance} rad", file=log)

            import cadquery as cq
            import numpy as np

            initial = sha(source)
            try:
                model = load_python_model(source)
            except SystemExit:
                raise ValueError("CadQuery source exited before supplying its model") from None
            if not isinstance(model, cq.Assembly):
                raise ValueError("The source must expose its CadQuery Assembly as model")
            matches = [path for path in assembly_paths(model)
                       if "/".join(node.name for node in path) == occurrence]
            if len(matches) != 1 or matches[0][-1].obj is None:
                raise ValueError("Select one shape-bearing CadQuery occurrence by its full assembly path")
            path, = matches
            node = path[-1]
            tags = {tag: node.metadata.get(tag) for tag in IFC_TAGS}
            for tag, value in tags.items():
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"CadQuery occurrence {occurrence!r} has no text metadata for {tag!r}")
            location = path[0].loc
            for child in path[1:]:
                location = location * child.loc
            world = np.array([*cadquery_location_rows(location), [0, 0, 0, 1]])
            x, z = world[:3, 0], world[:3, 2]
            y = np.cross(z, x)
            rotation = np.column_stack((x, y, z))
            axis_lengths = np.linalg.norm(rotation, axis=0)
            if not np.isfinite(axis_lengths).all() or np.any(axis_lengths == 0):
                raise ValueError(f"CadQuery occurrence {occurrence!r} has an invalid placement frame")
            # The shared writer keeps the proper rotation in placement and applies
            # any remaining native linear transform to the mesh and its winding.
            rotation /= axis_lengths
            vertices, faces = cq_shape(node.obj).tessellate(tolerance, angular_tolerance)
            if not vertices or not faces:
                raise ValueError(f"CadQuery occurrence {occurrence!r} has no mesh faces")
            with tempfile.TemporaryDirectory(dir=target.parent) as temp:
                staged = Path(temp) / target.name
                global_id = write_ifc_mesh(dict(
                    name=node.name, navigation_id=occurrence, tags=tags, material=None,
                    metres=metres, matrix=world, rotation=rotation,
                    vertices=[vertex.toTuple() for vertex in vertices], faces=faces,
                ), staged)
                if sha(source) != initial:
                    raise ValueError("Source changed during conversion")
                os.link(staged, target)
            print(f"Exported IFC object {global_id}", file=log)
        except Exception as error:
            print(f"Export failed: {error}", file=log)
            raise ValueError(f"{error} (export log: {log.name})") from error
        return global_id, Path(log.name)


def export_model(model, path, cq):
    if isinstance(model, cq.Assembly):
        before = assembly_nodes(model)
        model.export(str(path), exportType="STEP", mode="default")
        after = assembly_nodes(cq.Assembly.load(str(path), importType="STEP"))
        if before.keys() != after.keys():
            raise ValueError("STEP assembly hierarchy or labels differ")
        for key, (matrix, geometry) in before.items():
            observed, solid = after[key]
            if not all(
                math.isclose(a, b, abs_tol=1e-7) for a, b in zip(matrix, observed)
            ):
                raise ValueError(f"Assembly placement changed at {key}")
            if (geometry is None) != (solid is None):
                raise ValueError(f"Assembly shape ownership changed at {key}")
            if geometry is not None:
                same_geometry(geometry, solid)
        return dict(assembly_paths=[list(key) for key in after], placements="PASS")
    shape = cq_shape(model)
    original = measures(shape)
    cq.exporters.export(shape, str(path))
    checks = measures(cq_shape(cq.importers.importStep(str(path))))
    same_geometry(original, checks)
    return checks


def convert(
    mode, source, destination, *, trusted=False, analytic=False, dependencies=()
):
    source, destination = Path(source).resolve(), Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Destination already exists: {destination}")
    extensions = {
        "scad-stl": ((".scad",), ".stl"),
        "scad-python": ((".scad",), ".py"),
        "python-step": ((".py",), ".step"),
        "step-inspect": ((".step", ".stp"), ".json"),
        "step-stl": ((".step", ".stp"), ".stl"),
    }
    src_ext, dest_ext = extensions[mode]
    if source.suffix.lower() not in src_ext or destination.suffix.lower() not in (
        (".step", ".stp") if dest_ext == ".step" else (dest_ext,)
    ):
        raise ValueError("File extensions disagree with the selected route")
    if analytic and mode != "scad-python":
        raise ValueError("Analytic cylinders apply only to SCAD source translation")
    if mode in ("scad-stl", "python-step") and not trusted:
        raise ValueError(
            "Review the generator and its dependencies, then pass --trusted-source"
        )
    dependencies = [Path(p).resolve() for p in dependencies]
    pins = {p: sha(p) for p in dependencies}
    initial = sha(source)
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        out = Path(folder) / ("derivative" + dest_ext)
        if mode == "scad-python":
            program = translate(source.read_text(), source.name, analytic)
            compile(program, source.name, "exec")
            out.write_text(program)
            checks = dict(
                python_syntax="PASS", cylinders="analytic" if analytic else "polygonal"
            )
            version = "bounded SCAD grammar 1"
        elif mode == "scad-stl":
            version = subprocess.run(
                ["openscad", "--version"], capture_output=True, text=True, check=True
            )
            version = (version.stdout + version.stderr).strip()
            render_scad(source, out)
            checks = inspect_stl(out)
        else:
            import cadquery as cq

            version = cq.__version__
            if mode == "step-inspect":
                checks = inspect_step(source)
                out.write_text(json.dumps(checks, indent=2, allow_nan=False))
            elif mode == "python-step":
                checks = export_model(load_python_model(source), out, cq)
            else:
                shape = cq_shape(cq.importers.importStep(str(source)))
                original = measures(shape)
                if not shape.exportStl(
                    str(out), tolerance=0.01, angularTolerance=0.1, ascii=True
                ):
                    raise ValueError("STL writer failed")
                checks = inspect_stl(out)
                checks["input_geometry"] = original
                if not math.isclose(
                    original["volume_mm3"], checks["signed_volume_mm3"], rel_tol=0.01
                ):
                    raise ValueError("Mesh volume differs from input by more than 1%")
        if sha(source) != initial or any(sha(p) != value for p, value in pins.items()):
            raise ValueError("Source changed during conversion")
        result = dict(
            route=mode,
            source_sha256=initial,
            dependencies=[
                {"name": p.name, "sha256": value} for p, value in pins.items()
            ],
            output_sha256=sha(out),
            tool_version=version,
            units="mm convention",
            checks=checks,
        )
        os.link(out, destination)  # Atomic no-replace publication on this filesystem.
    return result


def scad_ifc_main(argv):
    parser = argparse.ArgumentParser(description="Export one placed OpenSCAD object to IFC4.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--positions", required=True, type=Path)
    parser.add_argument("--position", required=True)
    parser.add_argument("--object", required=True)
    parser.add_argument("--type-tag", required=True)
    parser.add_argument("--level-tag", required=True)
    parser.add_argument("--thermal-zone-tag", required=True)
    parser.add_argument("--trusted-source", action="store_true")
    args = parser.parse_args(argv)
    tags = {"type": args.type_tag, "level": args.level_tag, "thermal-zone": args.thermal_zone_tag}
    try:
        global_id, log = export_scad_ifc(args.source, args.output, args.positions, args.position,
                                        args.object, tags, trusted=args.trusted_source)
    except (ImportError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Exported IFC object {global_id}. Export log: {log}")


def cadquery_ifc_main(argv):
    from blend_exchange import METRES

    parser = argparse.ArgumentParser(description="Export one CadQuery assembly occurrence to IFC4.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--object", required=True, help="Full assembly path including the root name")
    parser.add_argument("--unit", required=True, choices=METRES, help="Unit of the CAD coordinates")
    parser.add_argument("--tessellation-tolerance", required=True, type=float,
                        help="CadQuery linear deflection factor relative to source edge size")
    parser.add_argument("--angular-tolerance", type=float, default=0.1,
                        help="CadQuery angular deflection in radians (default: 0.1)")
    parser.add_argument("--trusted-source", action="store_true")
    args = parser.parse_args(argv)
    try:
        global_id, log = export_cadquery_ifc(
            args.source, args.output, args.object, args.unit, args.tessellation_tolerance,
            angular_tolerance=args.angular_tolerance, trusted=args.trusted_source,
        )
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(f"Exported IFC object {global_id}. Export log: {log}")


def main(argv):
    if argv[:1] == ["scad-ifc"]:
        return scad_ifc_main(argv[1:])
    if argv[:1] == ["python-ifc"]:
        return cadquery_ifc_main(argv[1:])
    if argv[:1] == ["fusion-ifc"]:
        from fusion_exchange import write_capture

        parser = argparse.ArgumentParser(description="Write IFC4 from a captured Fusion body on stdin.")
        parser.add_argument("output", type=Path)
        parser.add_argument("--catalogue-directory", type=Path)
        args = parser.parse_args(argv[1:])
        try:
            global_id, log = write_capture(
                lambda: json.loads(sys.stdin.buffer.read().decode("utf-8")),
                args.output, args.catalogue_directory,
            )
        except ValueError as error:
            parser.exit(1, f"{error}\n")
        print(f"Exported IFC object {global_id}. Export log: {log}")
        return
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="For IFC4 export, see scad-ifc, python-ifc or fusion-ifc --help.")
    parser.add_argument(
        "route", choices=("scad-stl", "scad-python", "python-step", "step-stl", "step-inspect")
    )
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument(
        "--dependency",
        type=Path,
        action="append",
        default=[],
        help="Pin a reviewed input dependency; repeat for each file",
    )
    parser.add_argument("--trusted-source", action="store_true")
    parser.add_argument("--analytic-cylinders", action="store_true")
    args = parser.parse_args(argv)
    try:
        print(
            json.dumps(
                convert(
                    args.route,
                    args.source,
                    args.output,
                    trusted=args.trusted_source,
                    analytic=args.analytic_cylinders,
                    dependencies=args.dependency,
                ),
                indent=2,
                allow_nan=False,
            )
        )
    except (
        KeyError,
        OSError,
        ValueError,
        ImportError,
        subprocess.SubprocessError,
    ) as exc:
        parser.exit(1, f"Conversion failed: {exc}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
