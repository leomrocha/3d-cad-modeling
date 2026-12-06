"""Assign or inspect a reviewed catalogue reference on one DXF 3DSOLID or MESH."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

APPID = "CADTOOLS_MATERIAL_V1"
MATERIAL_ENTITY_TYPES = ("3DSOLID", "MESH")
IDENTITY_FIELDS = ("source_id", "release", "resource_id", "source_record_id", "revision")
TEXT_FIELDS = ("catalogue_name", *IDENTITY_FIELDS[:-1])
CHUNK_SIZE = 255
# Leave room for the APPID and tag overhead within the DXF XDATA limit.
MAX_PAYLOAD = 15 * 1024


def _validate_fields(data, text_fields):
    if any(not isinstance(data[key], str) or not data[key].strip() for key in text_fields):
        raise ValueError("Provide nonempty catalogue identity fields")
    if type(data["revision"]) is not int or data["revision"] < 1:
        raise ValueError("Provide a positive reviewed catalogue revision")


def _resolve_reference(directory, identity):
    reference, _ = _resolve_reviewed_material(directory, identity)
    return reference


def _resolve_reviewed_material(directory, identity):
    # This package runs independently. The caller supplies the installed catalogue scripts path.
    from material_catalogue import IndexState, RecordIdentity, load_catalogue
    from material_catalogue_store import read_record_index

    _validate_fields(identity, IDENTITY_FIELDS[:-1])
    selected = RecordIdentity(**identity)
    catalogue = load_catalogue()
    source = catalogue.get_source(selected.source_id)
    if source is None or catalogue.get_resource(selected.source_id, selected.resource_id) is None:
        raise ValueError("Unknown catalogue source or resource")
    index = read_record_index(
        directory, source_id=selected.source_id, release=selected.release,
        resource_id=selected.resource_id, record_id=selected.source_record_id, revision=selected.revision,
    )
    if index.state != IndexState.AVAILABLE:
        raise ValueError(f"Local catalogue index is {index.state}")
    if index.diagnostics:
        raise ValueError(index.diagnostics[0])
    if len(index.records) != 1 or index.records[0].identity != selected:
        raise ValueError("Expected one exact reviewed catalogue record")
    return {"catalogue_name": source.title, **identity}, index.records[0]


def _drawing(path):
    import ezdxf

    if path.suffix.lower() != ".dxf":
        raise ValueError("Provide a DXF drawing")
    return ezdxf.readfile(path)


def _modelspace_entity(doc, handle, entity_types):
    entity = doc.entitydb.get(handle.upper())
    modelspace = doc.modelspace()
    if (entity is None or entity.dxftype() not in entity_types
            or entity.dxf.owner != modelspace.block_record_handle or entity not in modelspace):
        expected = " or ".join(entity_types)
        raise ValueError(f"Expected a modelspace {expected} at handle {handle}")
    return entity


def _solid(doc, handle):
    return _modelspace_entity(doc, handle, ("3DSOLID",))


def _assignment_keys(entity):
    # DXF APPID names are case-insensitive, while ezdxf XDATA lookup is case-sensitive.
    return [name for name in entity.xdata.data if name.upper() == APPID] if entity.xdata else []


def _reference(doc, entity):
    keys = _assignment_keys(entity)
    if not keys:
        return None
    if len(keys) != 1:
        raise ValueError(f"Ambiguous catalogue XDATA for {APPID}")
    tags = entity.get_xdata(keys[0])
    if APPID not in doc.appids or not tags or any(
        code != 1000 or not chunk.isascii() or not 1 <= len(chunk) <= CHUNK_SIZE for code, chunk in tags
    ):
        raise ValueError(f"Invalid catalogue XDATA for {APPID}")
    payload = "".join(chunk for _, chunk in tags)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"Catalogue XDATA exceeds size limit for {APPID}")
    data = json.loads(payload)
    if not isinstance(data, dict) or data.keys() != {*TEXT_FIELDS, "revision"}:
        raise ValueError(f"Invalid catalogue XDATA fields for {APPID}")
    _validate_fields(data, TEXT_FIELDS)
    return data


def inspect(source, handle):
    """Read the identity on the saved object, or return None if it is unassigned."""
    doc = _drawing(Path(source))
    return _reference(doc, _modelspace_entity(doc, handle, MATERIAL_ENTITY_TYPES))


def assign(source, target, handle, *, catalogue_directory,
           source_id, release, resource_id, source_record_id, revision):
    """Resolve the reviewed record and save it on the target object in a new drawing."""
    from ezdxf.lldxf.const import versions_supported_by_save
    from ezdxf.lldxf.tagwriter import TagCollector
    from ezdxf.lldxf.validator import is_binary_dxf_file

    source, target = Path(source), Path(target)
    if target.suffix.lower() != ".dxf" or not target.parent.is_dir():
        raise ValueError("Provide a DXF output path in an existing directory")
    if source.resolve() == target.resolve() or target.exists() or target.is_symlink():
        raise ValueError("Provide a new, distinct DXF output path")
    doc = _drawing(source)
    # Older input can be readable even when the provider cannot save its version.
    if doc.loaded_dxfversion != doc.dxfversion or doc.dxfversion not in versions_supported_by_save:
        raise ValueError(f"ezdxf cannot save the source DXF version {doc.loaded_dxfversion}")
    entity = _modelspace_entity(doc, handle, MATERIAL_ENTITY_TYPES)
    if doc.dxfversion < entity.MIN_DXF_VERSION_FOR_EXPORT:
        raise ValueError(f"ezdxf cannot save a {entity.dxftype()} in DXF version {doc.dxfversion}")
    # The writer silently omits a MESH without vertices or faces.
    if entity.dxftype() == "MESH" and not entity.preprocess_export(TagCollector(dxfversion=doc.dxfversion)):
        raise ValueError(f"ezdxf cannot save the MESH at handle {handle} without vertices and faces")
    identity = dict(source_id=source_id, release=release, resource_id=resource_id,
                    source_record_id=source_record_id, revision=revision)
    reference = _resolve_reference(catalogue_directory, identity)
    payload = json.dumps(reference, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("Catalogue identity exceeds the DXF XDATA size limit")
    appid_record = doc.appids.get(APPID) if APPID in doc.appids else doc.appids.new(APPID)
    for key in _assignment_keys(entity):
        entity.discard_xdata(key)
    entity.set_xdata(appid_record.dxf.name, [(1000, payload[start:start + CHUNK_SIZE])
                                            for start in range(0, len(payload), CHUNK_SIZE)])
    # Keep header drawing limits independent of the layout limits during the normal save.
    doc.update_limits = lambda: None
    fmt = "bin" if is_binary_dxf_file(source) else "asc"
    with TemporaryDirectory(prefix=".dxf-material-", dir=target.parent) as stage:
        staged = Path(stage) / "result.dxf"
        doc.saveas(staged, fmt=fmt)
        # Publish the completed write without replacing an existing drawing.
        os.link(staged, target)
    return {"handle": entity.dxf.handle, "assignment": reference}


def main(argv=None):
    from ezdxf.lldxf.const import DXFError

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    read = commands.add_parser("inspect", help="Read the assignment from a saved DXF")
    write = commands.add_parser("assign", help="Save a new DXF with the selected assignment")
    for command in (read, write):
        command.add_argument("source", type=Path)
        command.add_argument("--handle", required=True)
    write.add_argument("target", type=Path)
    write.add_argument("--catalogue-directory", type=Path, required=True)
    for flag, field in zip(("--source-id", "--release", "--resource-id", "--entry-id", "--revision"),
                           IDENTITY_FIELDS, strict=True):
        write.add_argument(flag, dest=field, type=int if field == "revision" else str, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            result = {"assignment": inspect(args.source, args.handle)}
        else:
            result = assign(
                args.source, args.target, args.handle, catalogue_directory=args.catalogue_directory,
                **{field: getattr(args, field) for field in IDENTITY_FIELDS},
            )
    except ModuleNotFoundError as error:
        if error.name not in {"material_catalogue", "material_catalogue_store"}:
            raise
        parser.exit(2, "Include the installed material-catalogue scripts directory on PYTHONPATH.\n")
    except (OSError, DXFError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
