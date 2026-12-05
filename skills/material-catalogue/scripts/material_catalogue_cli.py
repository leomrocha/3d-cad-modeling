#!/usr/bin/env python3
"""Download one selected material source file or register a local original."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__:
    from .material_catalogue import Catalogue, Resource, Route, Source, load_catalogue
    from .material_catalogue_download import (
        AcquisitionStatus, DownloadError, RouteUnavailable, fetch_resource, register_original,
    )
else:
    from material_catalogue import Catalogue, Resource, Route, Source, load_catalogue
    from material_catalogue_download import (
        AcquisitionStatus, DownloadError, RouteUnavailable, fetch_resource, register_original,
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
            "--release", required=True, help="recorded resource release, or UNKNOWN when unavailable",
        )
        acquisition.add_argument("--destination", type=Path, required=True, metavar="DIRECTORY")
    register.add_argument("--file", type=Path, required=True, help="original file to register")
    return parser


def _selected_release(source: Source, resource: Resource, requested: str) -> str | None:
    expected = resource.release or "UNKNOWN"
    if requested != expected:
        raise ValueError(
            f"Resource {source.id}/{resource.id} records release {expected!r}, "
            f"requested release {requested!r}."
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


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if len(args.resource) != 1:
        parser.error(f"{args.command} requires exactly one --resource ID")
    try:
        return _acquire(load_catalogue(), args)
    except (DownloadError, OSError, RuntimeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
