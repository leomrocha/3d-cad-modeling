#!/usr/bin/env python3
"""Acquire originals, compile and review a local material catalogue."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from .material_catalogue import Catalogue, IndexState, MaterialRecord, RecordIndex, Resource, Route, Source, load_catalogue
    from .material_catalogue_download import (
        AcquisitionStatus, DownloadError, RouteUnavailable, fetch_resource, register_original,
    )
    from .material_catalogue_store import (
        candidate_path, extract_candidate, read_candidate, read_record_index, recover_record_index,
        review_candidate, stage_manual_candidate, validate_candidate,
    )
else:
    from material_catalogue import Catalogue, IndexState, MaterialRecord, RecordIndex, Resource, Route, Source, load_catalogue
    from material_catalogue_download import (
        AcquisitionStatus, DownloadError, RouteUnavailable, fetch_resource, register_original,
    )
    from material_catalogue_store import (
        candidate_path, extract_candidate, read_candidate, read_record_index, recover_record_index,
        review_candidate, stage_manual_candidate, validate_candidate,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="download one selected direct resource")
    register = commands.add_parser("register", help="register one locally supplied original")
    for acquisition in (fetch, register):
        acquisition.add_argument("--source", required=True, metavar="ID")
        acquisition.add_argument("--resource", action="append", required=True, metavar="ID")
        acquisition.add_argument(
            "--release", required=True, help="release of the selected publisher file, or UNKNOWN when unavailable",
        )
        acquisition.add_argument("--destination", type=Path, required=True, metavar="DIRECTORY")
    register.add_argument("--file", type=Path, required=True, help="original file to register")
    search = commands.add_parser("find-materials", help="search the source directory and local material records")
    search.add_argument("query")
    for field in ("source", "publisher", "material", "grade", "property", "format"):
        search.add_argument(f"--{field}")
    extract = commands.add_parser("extract", help="stage records from a verified original or manual JSON")
    extract.add_argument("--source", required=True, metavar="ID")
    input_type = extract.add_mutually_exclusive_group(required=True)
    input_type.add_argument("--artifact", metavar="SHA256", help="SHA-256 of a registered original")
    input_type.add_argument("--manual", type=Path, metavar="FILE", help="MaterialRecord object or array in JSON")
    extract.add_argument("--resource", metavar="ID", help="identify the original's resource when the SHA-256 is ambiguous")
    extract.add_argument("--dependency", metavar="SHA256", help="select the registered BaseClasses or materials CSV")
    validate = commands.add_parser("validate", help="validate a staged record candidate")
    review = commands.add_parser("review", help="commit a validated candidate to the private local index")
    for command in (validate, review):
        command.add_argument("--candidate", required=True, metavar="SHA256")
    review.add_argument("--reason", required=True, help="record the review decision or correction reason")
    recover = commands.add_parser("recover-index", help="restore the last committed local record index")
    inspect = commands.add_parser("inspect-values", help="show original values, conditions and source locators")
    inspect.add_argument("--source", required=True, metavar="ID")
    inspect.add_argument("--record", required=True, metavar="RECORD")
    inspect.add_argument("--resource", metavar="ID")
    inspect.add_argument("--release")
    inspect.add_argument("--revision", type=int)
    inspect.add_argument("--property")
    for command in (search, extract, validate, review, recover, inspect):
        command.add_argument("--destination", type=Path, required=True, metavar="DIRECTORY")
    return parser


def _selected_release(source: Source, resource: Resource, requested: str) -> str | None:
    expected = resource.release or "UNKNOWN"
    if requested != expected:
        raise ValueError(
            f"Resource {source.id}/{resource.id} selects {resource.url} for release {expected!r}. "
            f"Release {requested!r} requires its own publisher URL. "
            "The command selects URLs by source and resource ID."
        )
    return resource.release


def _acquire(catalogue: Catalogue, args: argparse.Namespace) -> int:
    source = catalogue.get_source(args.source)
    if source is None:
        raise ValueError(f"Unknown catalogue source {args.source!r}.")
    resource_id, = args.resource
    selection = f"{source.id}/{resource_id}"
    resource = catalogue.get_resource(source.id, resource_id)
    if resource is None:
        raise ValueError(f"Unknown catalogue resource {selection}.")
    if args.command == "fetch" and resource.route != Route.DIRECT:
        raise RouteUnavailable(resource, f"Resource {selection} uses the {resource.route} route")

    release = _selected_release(source, resource, args.release)
    try:
        destination = args.destination.expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(f"Cannot resolve the destination for resource {selection}. {exc}") from exc
    print(f"Destination for {selection}: {destination}", flush=True)
    if args.command == "fetch":
        result = fetch_resource(
            source_id=source.id, release=release, resource=resource, destination=destination,
        )
    else:
        result = register_original(
            source_id=source.id, release=release, resource=resource,
            destination=destination, file=args.file.expanduser(),
        )
    print(f"Saved path: {result.path}")
    print(f"SHA-256: {result.sha256}")
    print(f"Registration status: {result.status}")
    if result.manifest_path:
        print(f"Manifest: {result.manifest_path}")
    if result.message:
        print(result.message)
    if result.status == AcquisitionStatus.UNREGISTERED:
        print("Retry registration with register and the displayed saved path and destination.")
    return 0 if result.status == AcquisitionStatus.REGISTERED else 1


def _print_source_line(source: Source) -> None:
    print(f"{source.id}  {source.title} ({source.publisher})")


def _index_status(index: RecordIndex) -> None:
    if index.state == IndexState.UNAVAILABLE:
        print("Index status: unavailable. Check the local destination or run recover-index.")
    elif index.state == IndexState.UNINDEXED:
        print("Index status: unindexed. Local material values are unavailable.")
    else:
        print("Index status: available.")
    for diagnostic in index.diagnostics:
        print(f"Index finding: {diagnostic}")


def _record_line(record: MaterialRecord) -> str:
    identity = record.identity
    grade = f" | Grade {record.grade}" if record.grade else ""
    return (
        f"{identity.source_id}/{identity.resource_id} | Release {identity.release} | "
        f"Record {identity.source_record_id} | Revision {identity.revision} | Material {record.material}{grade}"
    )


def _find_materials(catalogue: Catalogue, args: argparse.Namespace) -> None:
    ids = catalogue.source_ids_matching(args.source, args.publisher) if args.source or args.publisher else None
    index = read_record_index(args.destination.expanduser(), restrict_sources=ids)
    _index_status(index)
    fields = {name: getattr(args, name) for name in ("source", "publisher", "material", "grade", "property", "format")}
    matches = catalogue.search(args.query, index=index, **fields)
    if not matches.sources:
        print(f"No source directory findings or indexed materials match {args.query!r}.")
    for match in matches.sources:
        source = match.source
        _print_source_line(source)
        print(f"  Source index status: {match.index_state}")
        for resource in source.resources:
            print(f"  {resource.id} ({resource.route}): {resource.url}")
        if not source.resources:
            for link in source.links:
                print(f"  {link.title}: {link.url}")
    print(f"Indexed records matched: {len(matches.records)}")
    for match in matches.records:
        print(_record_line(match.record))
        properties = ", ".join(sorted({value.property_name for value in match.values}))
        print(f"  Matching observations: {len(match.values)} | Original values: {match.value_state} | "
              f"Properties: {properties or 'unavailable'}")


def _inspect_values(catalogue: Catalogue, args: argparse.Namespace) -> None:
    source = catalogue.get_source(args.source)
    if source is None:
        raise ValueError(f"Unknown catalogue source {args.source!r}.")
    if args.revision is not None and args.revision < 1:
        raise ValueError("Record revision must be at least 1")
    index = read_record_index(
        args.destination.expanduser(), source_id=source.id, resource_id=args.resource, release=args.release,
        record_id=args.record, revision=args.revision,
    )
    _print_source_line(source)
    _index_status(index)
    if index.state != IndexState.AVAILABLE:
        return
    if source.id not in index.indexed_source_ids:
        print(f"Source {source.id} is unindexed.")
        return
    matches = catalogue.search(index=index, property=args.property)
    if not matches.records:
        status = "readable indexed record" if index.diagnostics else "indexed record"
        print(f"No {status} {args.record!r} matches the selection for source {source.id}.")
    for match in matches.records:
        print(_record_line(match.record))
        print(f"Matching observations: {len(match.values)} of {len(match.record.values)} in this record revision")
        if not match.values:
            print(f"Property {args.property!r} unavailable." if args.property else "This record has no property observations.")
        for value in match.values:
            print(f"  {value.property_name} ({value.property_id}) | Evidence: {value.evidence_status}")
            print(f"    Original value: {value.original_value if value.original_value is not None else 'unavailable'}")
            print(f"    Original unit: {value.original_unit if value.original_unit is not None else 'unavailable'}")
            if value.normalized_value is not None:
                print(f"    Normalized value: {value.normalized_value} {value.normalized_unit}")
            locator = value.source_locator
            for label, item in (
                ("Publication", locator.publication_title), ("Source URL", locator.url),
                ("Original filename", locator.filename), ("Original SHA-256", locator.artifact_sha256),
                ("Source locator", locator.location),
            ):
                if item is not None:
                    print(f"    {label}: {item}")
            for name, condition in value.conditions:
                print(f"    {name}: {condition}")


def _local_review(catalogue: Catalogue, args: argparse.Namespace) -> int:
    destination = args.destination.expanduser().resolve()
    if args.command == "extract":
        if catalogue.get_source(args.source) is None:
            raise ValueError(f"Unknown catalogue source {args.source!r}.")
        if args.manual:
            if args.resource is not None or args.dependency is not None:
                raise ValueError("Manual record identity belongs in the JSON file. --resource and --dependency require --artifact.")
            candidate = stage_manual_candidate(
                destination, args.source, args.manual.expanduser(), catalogue=catalogue,
            )
        else:
            candidate = extract_candidate(
                catalogue, destination, source_id=args.source, artifact_sha256=args.artifact,
                resource_id=args.resource, dependency_sha256=args.dependency,
            )
        print(f"Candidate SHA-256: {candidate.sha256}")
        print(f"Candidate file: {candidate_path(destination, candidate.sha256)}")
        print(f"Staged material records: {len(candidate.records)}")
        for record in candidate.records:
            print(_record_line(record))
        for finding in candidate.diagnostics:
            print(f"Finding: {finding}")
    elif args.command == "validate":
        candidate = read_candidate(destination, args.candidate)
        result = validate_candidate(catalogue, destination, candidate)
        print(f"Validation status: {'failed' if result.errors else 'passed'} | Candidate SHA-256 {candidate.sha256}")
        for finding in result.findings:
            print(f"Finding: {finding}")
        for error in result.errors:
            print(f"Error: {error}")
        return int(bool(result.errors))
    elif args.command == "review":
        records = review_candidate(catalogue, destination, args.candidate, args.reason)
        print(f"Indexed material records: {len(records)} | Candidate SHA-256 {args.candidate}")
        for record in records:
            coverage = {}
            for value in record.values:
                coverage[value.property_id] = coverage.get(value.property_id, 0) + 1
            print(_record_line(record))
            print(f"  Observation counts by property: {json.dumps(coverage, sort_keys=True)}")
    else:
        print(f"Restored local record index: {recover_record_index(destination)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command in ("fetch", "register") and len(args.resource) != 1:
        parser.error(f"{args.command} requires exactly one --resource ID")
    try:
        catalogue = load_catalogue()
        if args.command in ("fetch", "register"):
            return _acquire(catalogue, args)
        if args.command == "find-materials":
            _find_materials(catalogue, args)
        elif args.command == "inspect-values":
            _inspect_values(catalogue, args)
        else:
            return _local_review(catalogue, args)
        return 0
    except (DownloadError, OSError, RuntimeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
