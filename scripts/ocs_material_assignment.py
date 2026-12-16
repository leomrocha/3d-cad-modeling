"""Assign or inspect a reviewed catalogue reference on one native OpenCADStudio object."""

import argparse
import json
from pathlib import Path
import re

import ocs_control
from cadtools.records import read_stable_entity
from cadtools.runtime import CadError, Client, Journal, RecoveringClient, Uncertain
from dxf_material_assignment import (
    APPID, CHUNK_SIZE, IDENTITY_FIELDS, MAX_PAYLOAD, TEXT_FIELDS, _validate_fields,
)


def _handle(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9A-Fa-f]{1,16}", value) or int(value, 16) == 0:
        raise ValueError("Provide one nonzero native entity handle in hexadecimal")
    return format(int(value, 16), "X")


def _new_save_path(value):
    path = Path(value)
    if path.suffix.lower() not in {".dwg", ".dxf"} or not path.parent.is_dir():
        raise ValueError("Provide a native DWG or DXF output path in an existing directory")
    if path.exists() or path.is_symlink():
        raise ValueError("Provide a new native output path")
    return path.resolve()


def _mutate(client, label, operation, **fields):
    try:
        return client.mutate(label, operation, **fields)
    except Uncertain as error:
        raise Uncertain(f"Recover request {client.namespace}:{label}. {error}") from error


def assign(client, handle, *, catalogue_directory,
           source_id, release, resource_id, source_record_id, revision, save_as=None):
    """Write the reviewed reference to a known local object, with an optional native save."""
    handle = _handle(handle)
    destination = _new_save_path(save_as) if save_as is not None else None
    identity = dict(source_id=source_id, release=release, resource_id=resource_id,
                    source_record_id=source_record_id, revision=revision)
    from material_catalogue_store import resolve_reviewed_material
    reference, _ = resolve_reviewed_material(catalogue_directory, identity)
    payload = json.dumps(reference, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("Catalogue identity exceeds the DXF XDATA size limit")
    # Match the native metadata sender's ASCII chunk size.
    chunk_size = 100
    data = [{"code": 1000, "value": payload[start:start + chunk_size]}
            for start in range(0, len(payload), chunk_size)]

    writer = RecoveringClient(client)
    response = _mutate(writer, "assign", "xdata_set", handles=[handle], app=APPID, data=data)
    receipt = response["result"]
    if receipt.get("updated") != 1 or receipt.get("app") != APPID:
        raise CadError(f"OpenCADStudio did not confirm one {APPID} update for handle {handle}")

    result = {"document_id": client.document_id, "handle": handle, "assignment": reference,
              "request_id": response["request_id"]}
    if destination is not None:
        try:
            path = _new_save_path(destination)
            state = response["state"]
            documents = [row for row in state["documents"] if row["id"] == client.document_id]
            if state["document_id"] != client.document_id or len(documents) != 1:
                raise CadError("Assigned document is not the active document")
            source = documents[0]["path"]
            if source:
                source = Path(source)
                if source.resolve() == path:
                    raise ValueError("Use a new path distinct from the existing drawing")
                if source.suffix.lower() != path.suffix.lower():
                    raise ValueError("Use the existing drawing's native format for the output")
            saved = _mutate(writer, "save", "save", path=str(path), target_format=path.suffix[1:].lower(),
                            expected_revision=state["revision"])
        except (CadError, OSError, ValueError) as error:
            raise CadError(f"Assignment completed in request {result['request_id']}. Save: {error}") from error
        result["save"] = {"request_id": saved["request_id"], **saved["result"]}
    return result


def inspect(client, handle):
    """Read the selected entity record and return its exact catalogue reference."""
    handle = _handle(handle)
    row, _ = read_stable_entity(client, handle)
    common = row["properties"]["common"]
    records = (common.get("extended_data") or {}).get("records", [])
    entries = [entry for entry in records if entry["application_name"].upper() == APPID]
    if not entries:
        return None
    if len(entries) != 1:
        raise ValueError(f"Ambiguous catalogue XDATA for {APPID}")
    values = entries[0]["values"]
    chunks = [item.get("String") for item in values]
    if not chunks or any(not isinstance(chunk, str) or not chunk.isascii()
                         or not 1 <= len(chunk) <= CHUNK_SIZE for chunk in chunks):
        raise ValueError(f"Invalid catalogue XDATA for {APPID}")
    payload = "".join(chunks)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"Catalogue XDATA exceeds size limit for {APPID}")
    reference = json.loads(payload)
    if not isinstance(reference, dict) or reference.keys() != {*TEXT_FIELDS, "revision"}:
        raise ValueError(f"Invalid catalogue XDATA fields for {APPID}")
    _validate_fields(reference, TEXT_FIELDS)
    return reference


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("assign", help="Assign to one known native entity handle")
    read = commands.add_parser("inspect", help="Read one native entity's catalogue reference")
    recover = commands.add_parser("recover", help="Query an original journalled request")
    for command in (read, write, recover):
        command.add_argument("--descriptor", type=Path, required=True)
        command.add_argument("--document-id", type=int, required=True)
        command.add_argument("--timeout", type=float, default=15)
    for command in (read, write):
        command.add_argument("--handle", required=True)
    for command in (write, recover):
        command.add_argument("--journal", type=Path, required=True)
    recover.add_argument("--request-id", required=True)
    write.add_argument("--request-prefix", required=True)
    write.add_argument("--allow-write", action="store_true", required=True)
    write.add_argument("--save-as", type=Path)
    write.add_argument("--catalogue-directory", type=Path, required=True)
    for flag, field in zip(("--source-id", "--release", "--resource-id", "--entry-id", "--revision"),
                           IDENTITY_FIELDS, strict=True):
        write.add_argument(flag, dest=field, type=int if field == "revision" else str, required=True)
    args = parser.parse_args(argv)
    try:
        descriptor = ocs_control.load_descriptor(args.descriptor)
        journal = Journal(args.journal) if args.command != "inspect" else None
        client = Client(ocs_control, descriptor, args.document_id, getattr(args, "request_prefix", "material"),
                        journal, allow_write=args.command == "assign", timeout=args.timeout,
                        poll_interval=0.25, max_queries=20, recovery_deadline=args.timeout)
        if args.command == "inspect":
            result = {"assignment": inspect(client, args.handle)}
        elif args.command == "recover":
            result = client.recover(args.request_id)
        else:
            result = assign(client, args.handle, catalogue_directory=args.catalogue_directory, save_as=args.save_as,
                            **{field: getattr(args, field) for field in IDENTITY_FIELDS})
    except ModuleNotFoundError as error:
        if error.name not in {"material_catalogue", "material_catalogue_store"}:
            raise
        parser.exit(2, "Include the installed material-catalogue scripts directory on PYTHONPATH.\n")
    except (CadError, ocs_control.ControlError, OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
