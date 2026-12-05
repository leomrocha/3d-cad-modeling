"""Assign or inspect a reviewed catalogue reference on one R2010 DXF 3DSOLID."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from operation_catalogue import file_digest


APPID = "CADTOOLS_MATERIAL_V1"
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
    return {"catalogue_name": source.title, **identity}


def _drawing(path):
    import ezdxf
    from ezdxf.lldxf.const import DXF2010

    if path.suffix.lower() != ".dxf":
        raise ValueError("Provide a DXF drawing")
    doc = ezdxf.readfile(path)
    if doc.dxfversion != DXF2010:
        raise ValueError("Provide an R2010 DXF drawing")
    return doc


def _solid(doc, handle):
    entity = doc.entitydb.get(handle.upper())
    modelspace = doc.modelspace()
    if (entity is None or entity.dxftype() != "3DSOLID"
            or entity.dxf.owner != modelspace.block_record_handle or entity not in modelspace):
        raise ValueError(f"Expected a modelspace 3DSOLID at handle {handle}")
    return entity


def _reference(doc, entity):
    # DXF table names are case-insensitive, while ezdxf XDATA lookup is case-sensitive.
    if APPID in doc.appids and doc.appids.get(APPID).dxf.name != APPID:
        raise ValueError(f"Conflicting DXF APPID spelling for {APPID}")
    if entity.xdata is not None and any(
        name.upper() == APPID and name != APPID for name in entity.xdata.data
    ):
        raise ValueError(f"Conflicting entity XDATA spelling for {APPID}")
    if not entity.has_xdata(APPID):
        return None
    tags = entity.get_xdata(APPID)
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
    """Read the identity on the saved object, or return None for an unassigned solid."""
    doc = _drawing(Path(source))
    return _reference(doc, _solid(doc, handle))


def _entity_tags(doc):
    from ezdxf.document import EZDXF_META, WRITTEN_BY_EZDXF
    from ezdxf.lldxf.tagwriter import TagCollector

    stamp = doc.rootdict[EZDXF_META][WRITTEN_BY_EZDXF].dxf.handle
    records = {}
    for handle, entity in doc.entitydb.items():
        tags = TagCollector.dxftags(entity, dxfversion=doc.dxfversion)
        # The writer updates table counts and its own timestamp on each save.
        if entity.dxftype() == "TABLE":
            tags = [tag for tag in tags if tag.code != 70]
        if handle == stamp:
            tags = [tag for tag in tags if tag.code != 1]
        records[handle] = tags
    return records


def assign(source, target, handle, *, source_sha256, catalogue_directory,
           source_id, release, resource_id, source_record_id, revision):
    """Resolve the reviewed record, then verify and publish a new drawing without replacing files."""
    from ezdxf.document import WRITTEN_BY_EZDXF

    source, target = Path(source), Path(target)
    if target.suffix.lower() != ".dxf" or not target.parent.is_dir():
        raise ValueError("Provide a DXF output path in an existing directory")
    if source.resolve() == target.resolve() or target.exists() or target.is_symlink():
        raise ValueError("Provide a new, distinct DXF output path")
    if file_digest(source) != source_sha256:
        raise ValueError("Source DXF SHA-256 differs")
    doc = _drawing(source)
    entity = _solid(doc, handle)
    previous = _reference(doc, entity)
    identity = dict(source_id=source_id, release=release, resource_id=resource_id,
                    source_record_id=source_record_id, revision=revision)
    reference = _resolve_reference(catalogue_directory, identity)
    payload = json.dumps(reference, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("Catalogue identity exceeds the DXF XDATA size limit")
    if APPID not in doc.appids:
        doc.appids.new(APPID)
    entity.set_xdata(APPID, [(1000, payload[start:start + CHUNK_SIZE])
                            for start in range(0, len(payload), CHUNK_SIZE)])
    # Account for the writer's provenance record when the source comes from another application.
    metadata = doc.ezdxf_metadata()
    if WRITTEN_BY_EZDXF not in metadata:
        metadata[WRITTEN_BY_EZDXF] = ""
    expected_tags = _entity_tags(doc)
    custom_properties = tuple(doc.header.custom_vars)
    with TemporaryDirectory(prefix=".dxf-material-", dir=target.parent) as stage:
        staged = Path(stage) / "result.dxf"
        doc.saveas(staged)
        readback = _drawing(staged)
        if (_reference(readback, _solid(readback, entity.dxf.handle)) != reference
                or readback.units != doc.units or tuple(readback.header.custom_vars) != custom_properties
                or _entity_tags(readback) != expected_tags):
            raise ValueError("DXF readback differs from the intended entity data")
        if file_digest(source) != source_sha256:
            raise ValueError("Source DXF changed during assignment")
        result_sha256 = file_digest(staged)
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        # Publish on the same filesystem and refuse a concurrently created destination.
        os.link(staged, target)
    return {
        "handle": entity.dxf.handle, "source_sha256": source_sha256, "result_sha256": result_sha256,
        "layer": entity.dxf.layer, "previous_assignment": previous, "assignment": reference,
    }


def main(argv=None):
    from ezdxf.lldxf.const import DXFError

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    read = commands.add_parser("inspect", help="Read the assignment from a saved DXF")
    write = commands.add_parser("assign", help="Verify and save a new DXF with the selected assignment")
    for command in (read, write):
        command.add_argument("source", type=Path)
        command.add_argument("--handle", required=True)
    write.add_argument("target", type=Path)
    write.add_argument("--source-sha256", required=True)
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
                args.source, args.target, args.handle, source_sha256=args.source_sha256,
                catalogue_directory=args.catalogue_directory,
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
