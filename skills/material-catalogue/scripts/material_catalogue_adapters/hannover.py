"""Extract directional optical evidence from the Hannover urban-material CSVs."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path

if "." in __package__:
    from ..material_catalogue import MaterialRecord, PropertyValue, RecordIdentity, SourceLocator, load_catalogue
    from ..material_catalogue_download import ArtifactManifest, DownloadError, resolve_original_path
else:
    from material_catalogue import MaterialRecord, PropertyValue, RecordIdentity, SourceLocator, load_catalogue
    from material_catalogue_download import ArtifactManifest, DownloadError, resolve_original_path


_SOURCE_ID = "001"
_PUBLICATION = "University of Hannover (LUH) urban-material bidirectional reflectance dataset"
_ROOFING_TILE_RELEASE = "1.0"
_ROOFING_TILE_SAMPLE = "roofing_tiles"
_ANGLES = ("theta_in", "phi_in", "theta_out", "phi_out")
_MEASUREMENT_COLUMNS = ("material_name", *_ANGLES)
_MATERIAL_COLUMNS = ("material_name", "category", "description", "measurement_date")
_PROPERTIES = {
    "brdf-am15g": ("brdf_am15g", "AM1.5G-weighted bidirectional reflectance distribution function (BRDF)"),
    "brdf-spectral": ("brdf_spectral", "Spectral bidirectional reflectance distribution function (BRDF)"),
}
_BRDF_UNIT = "sr⁻¹"
_WAVELENGTH = re.compile(r"w([0-9]+(?:\.[0-9]+)?)")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


class HannoverExtractionError(ValueError):
    """A selected artifact or CSV header cannot be used for Hannover extraction."""


def _read_artifact(destination: Path, manifest: ArtifactManifest, resource_id: str) -> str:
    if (manifest.source_id, manifest.resource_id) != (_SOURCE_ID, resource_id):
        raise HannoverExtractionError(f"Expected Hannover resource {_SOURCE_ID}/{resource_id}")

    try:
        path = resolve_original_path(destination, manifest)
        if not path.is_file():
            raise HannoverExtractionError(f"Hannover artifact is not a regular file in the catalogue folder: {path}")
        data = path.read_bytes()
        if len(data) != manifest.size_bytes or hashlib.sha256(data).hexdigest() != manifest.sha256:
            raise HannoverExtractionError(f"Hannover artifact SHA-256 or size differs from the manifest: {path}")
        return data.decode("utf-8-sig")
    except (DownloadError, OSError, UnicodeDecodeError) as exc:
        raise HannoverExtractionError(f"Cannot read Hannover artifact {manifest.local_path}: {exc}") from exc


def _line(start: int, end: int) -> str:
    return f"line {start}" if start == end else f"lines {start}–{end}"


def _measurement_rows(stream: io.StringIO) -> Iterator[tuple[str, list[str] | csv.Error]]:
    # Each angular observation in both measurement resources occupies one physical line.
    for number, line in enumerate(stream, 1):
        try:
            row = next(csv.reader([line], strict=True))
        except csv.Error as exc:
            yield f"line {number}", exc
        else:
            yield f"line {number}", row


def _metadata_rows(stream: io.StringIO) -> Iterator[tuple[str, list[str] | csv.Error]]:
    reader = csv.reader(stream, strict=True)
    while True:
        start = reader.line_num + 1
        try:
            row = next(reader)
        except StopIteration:
            return
        except csv.Error as exc:
            yield _line(start, reader.line_num), exc
        else:
            yield _line(start, reader.line_num), row


def _csv_rows(
    text: str, filename: str, diagnostics: list[str], *, measurement: bool = False,
) -> tuple[tuple[str, ...], Iterator[tuple[str, list[str]]]]:
    stream = io.StringIO(text, newline="")
    records = _measurement_rows(stream) if measurement else _metadata_rows(stream)
    try:
        location, first = next(records)
    except StopIteration as exc:
        raise HannoverExtractionError(f"{filename}, line 1: missing or invalid CSV header") from exc
    if isinstance(first, csv.Error):
        raise HannoverExtractionError(f"{filename}, {location}: invalid CSV header: {first}") from first
    header = tuple(first)
    if not header or len(set(header)) != len(header):
        raise HannoverExtractionError(f"{filename}, {location}: missing or duplicate CSV columns")

    def rows() -> Iterator[tuple[str, list[str]]]:
        for location, row in records:
            if isinstance(row, csv.Error):
                diagnostics.append(f"{filename}, {location}: invalid CSV syntax: {row}. Skipped this CSV line span.")
                continue
            if not row:
                continue
            if len(row) != len(header):
                diagnostics.append(f"{filename}, {location}: expected {len(header)} fields, found {len(row)}. Skipped this CSV row.")
                continue
            yield location, row

    return header, rows()


def _location(artifact: ArtifactManifest, location: str) -> str:
    return f"{artifact.original_filename}, {location}, SHA-256 {artifact.sha256}"


def _material_conditions(
    text: str, artifact: ArtifactManifest, diagnostics: list[str],
) -> dict[str, tuple[tuple[tuple[str, str], ...], bool]]:
    filename = artifact.original_filename
    header, rows = _csv_rows(text, filename, diagnostics)
    if not set(_MATERIAL_COLUMNS).issubset(header):
        raise HannoverExtractionError(f"{filename}, line 1: expected material_name, category, description, measurement_date")
    samples = defaultdict(list)
    for location, cells in rows:
        row = dict(zip(header, cells, strict=True))
        name, category, description, measured = (row[column] for column in _MATERIAL_COLUMNS)
        if not name.strip():
            diagnostics.append(f"{filename}, {location}: missing material_name")
            continue
        if not category.strip() or not description.strip():
            diagnostics.append(f"{filename}, {location}, {name}: missing sample category or description")
        try:
            date.fromisoformat(measured)
        except ValueError:
            diagnostics.append(f"{filename}, {location}, {name}: invalid measurement_date {measured!r}")
        samples[name].append((location, category, description, measured))

    materials = {}
    for name, entries in samples.items():
        locations = "; ".join(_location(artifact, entry[0]) for entry in entries)
        conditions = (("Hannover material metadata", locations),)
        conflicting = len({entry[1:] for entry in entries}) > 1
        if conflicting:
            finding = f"{filename}, {name}: conflicting material metadata at {locations}"
            diagnostics.append(finding)
            conditions += (("Hannover material metadata conflict", finding),)
            conditions += tuple(
                (f"Sample metadata ({location})", f"category={category!r}, description={description!r}, measurement_date={measured!r}")
                for location, category, description, measured in entries
            )
        else:
            _, category, description, measured = entries[0]
            conditions += (("Sample category", category), ("Sample description", description), ("Measurement date", measured))
        materials[name] = conditions, conflicting
    return materials


def _number(literal: str) -> float | None:
    if _NUMBER.fullmatch(literal):
        number = float(literal)
        if math.isfinite(number):
            return number
    return None


def _measurement_columns(
    header: tuple[str, ...], artifact: ArtifactManifest,
) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...], str]:
    filename = artifact.original_filename
    if not set(_MEASUREMENT_COLUMNS).issubset(header):
        raise HannoverExtractionError(f"{filename}, line 1: expected material_name and four BRDF angle columns")
    if artifact.resource_id == "brdf-am15g":
        if "brdf" not in header:
            raise HannoverExtractionError(f"{filename}, line 1: expected broadband brdf column")
        return ("brdf",), (("Spectral weighting", "AM1.5G"),), "column brdf"

    columns = tuple(column for column in header if column not in _MEASUREMENT_COLUMNS)
    wavelengths = []
    for column in columns:
        match = _WAVELENGTH.fullmatch(column)
        wavelength = _number(match[1]) if match is not None else None
        if wavelength is None or wavelength <= 0:
            raise HannoverExtractionError(f"{filename}, line 1: invalid wavelength column {column!r}")
        wavelengths.append(int(wavelength) if wavelength.is_integer() else wavelength)
    if not columns or len(set(wavelengths)) != len(wavelengths):
        raise HannoverExtractionError(f"{filename}, line 1: missing or duplicate wavelength values")
    axis = json.dumps(wavelengths, separators=(",", ":"))
    conditions = (("Wavelength axis (nm)", axis), ("Wavelength source", "CSV header (line 1), in column order"))
    return columns, conditions, "wavelength columns (see line 1)"


def _manifest_conflicts(*artifacts: ArtifactManifest) -> dict[str, tuple[str, str]]:
    return {
        artifact.resource_id: (
            f"Hannover {artifact.resource_id} manifest conflict",
            f"{_location(artifact, f'{artifact.source_id}/{artifact.resource_id}')}: {artifact.conflict}",
        )
        for artifact in artifacts if artifact.conflict
    }


def _measurement_value(
    row: dict[str, str], location: str, artifact: ArtifactManifest, columns: tuple[str, ...],
    profile_conditions: tuple[tuple[str, str], ...], column_locator: str, publication_title: str,
    conditions: tuple[tuple[str, str], ...], conflicts: tuple[tuple[str, str], ...], diagnostics: list[str],
) -> PropertyValue:
    spectral = artifact.resource_id == "brdf-spectral"
    values = [row[column] if _number(row[column]) is not None else None for column in columns]
    invalid = [column for column, value in zip(columns, values, strict=True) if value is None]
    name = row["material_name"]
    if invalid:
        diagnostics.append(f"{artifact.original_filename}, {location}, {name}: missing or invalid BRDF at {', '.join(invalid)}")
    available = len(invalid) < len(columns)
    if not available:
        status = "unavailable"
    else:
        status = "measured" if spectral else "AM1.5G-weighted"
        if invalid:
            status += " (partial)"
        if conflicts:
            status += f" ({'manifest conflict' if all('manifest conflict' in label for label, _ in conflicts) else 'conflict'})"

    original = json.dumps(values, separators=(",", ":")) if spectral and available else values[0]
    scalar = _number(original) if not spectral and original is not None else None
    locator = SourceLocator(
        f"{location}, material_name={name}, {column_locator}", artifact.original_filename,
        artifact.sha256, publication_title, artifact.publisher_url,
    )
    return PropertyValue(
        *_PROPERTIES[artifact.resource_id], original, _BRDF_UNIT, status, locator,
        scalar, _BRDF_UNIT if scalar is not None else None, conditions + profile_conditions + conflicts,
    )


def _mark_angular_conflicts(
    properties: list[PropertyValue], duplicates: list[int], artifact: ArtifactManifest, diagnostics: list[str],
) -> None:
    values = [properties[index] for index in duplicates if properties[index].original_value is not None]
    if len(values) < 2:
        return
    if artifact.resource_id == "brdf-spectral":
        readings = [tuple(None if value is None else float(value) for value in json.loads(prop.original_value))
                    for prop in values]
        comparable = zip(*readings, strict=True)
    else:
        comparable = ([prop.normalized_value for prop in values],)
    if not any(len({value for value in column if value is not None}) > 1 for column in comparable):
        return
    locations = "; ".join(prop.source_locator.location for prop in values)
    finding = f"{_location(artifact, locations)}: conflicting BRDF values for one angular configuration"
    diagnostics.append(finding)
    for index in duplicates:
        prop = properties[index]
        status = prop.evidence_status + " (source conflict)" if prop.original_value is not None else prop.evidence_status
        properties[index] = replace(
            prop, evidence_status=status, conditions=prop.conditions + (("Hannover angular measurement conflict", finding),),
        )


def extract_hannover(
    *, destination: Path, materials: ArtifactManifest, measurements: ArtifactManifest,
) -> tuple[tuple[MaterialRecord, ...], tuple[str, ...]]:
    """Join verified material metadata to one BRDF resource and report row-level problems.

    Spectral values are arrays of original CSV literals in header wavelength order.
    A null array element means that the sample at that wavelength is unavailable.
    """
    resource_id = measurements.resource_id
    if resource_id not in _PROPERTIES:
        raise HannoverExtractionError(f"Unsupported Hannover measurement resource {resource_id!r}")
    release = measurements.release
    if not isinstance(release, str) or not release.strip() or materials.release != release:
        raise HannoverExtractionError("Hannover measurements and materials CSV must share a publisher release")
    publication_title = f"{_PUBLICATION}, version {release}"
    destination = destination.resolve()
    conflicts = _manifest_conflicts(materials, measurements)
    diagnostics = [f"{label}: {finding}" for label, finding in conflicts.values()]
    samples = _material_conditions(_read_artifact(destination, materials, "materials"), materials, diagnostics)
    measurement_text = _read_artifact(destination, measurements, resource_id)
    filename = measurements.original_filename
    header, rows = _csv_rows(measurement_text, filename, diagnostics, measurement=True)
    columns, profile_conditions, column_locator = _measurement_columns(header, measurements)

    properties_by_material = defaultdict(list)
    angle_rows = defaultdict(list)
    for location, cells in rows:
        row = dict(zip(header, cells, strict=True))
        name = row["material_name"]
        if name not in samples:
            diagnostics.append(f"{filename}, {location}: material_name {name!r} has no materials CSV row")
            continue
        angles = tuple(_number(row[angle]) for angle in _ANGLES)
        invalid = [angle for angle, value in zip(_ANGLES, angles, strict=True) if value is None]
        if invalid:
            diagnostics.append(f"{filename}, {location}, {name}: missing or invalid angle at {', '.join(invalid)}")
            continue
        metadata, metadata_conflict = samples[name]
        conditions = tuple((f"{angle} (°)", row[angle]) for angle in _ANGLES) + metadata
        row_conflicts = tuple(conflicts.values())
        if metadata_conflict:
            row_conflicts += tuple(entry for entry in metadata if entry[0] == "Hannover material metadata conflict")
            conditions = tuple(entry for entry in conditions if entry[0] != "Hannover material metadata conflict")
        properties = properties_by_material[name]
        angle_rows[name, angles].append(len(properties))
        properties.append(_measurement_value(
            row, location, measurements, columns, profile_conditions, column_locator, publication_title,
            conditions, row_conflicts, diagnostics,
        ))

    for (name, _), indices in angle_rows.items():
        if len(indices) > 1:
            _mark_angular_conflicts(properties_by_material[name], indices, measurements, diagnostics)
    if not properties_by_material:
        diagnostics.append(f"{filename}: no supported material measurements joined")

    roofing_tile_grade = None
    if release == _ROOFING_TILE_RELEASE and _ROOFING_TILE_SAMPLE in samples:
        metadata, _ = samples[_ROOFING_TILE_SAMPLE]
        description = dict(metadata).get("Sample description", "")
        # The sample description identifies the measured product in parentheses.
        source = load_catalogue().get_source(_SOURCE_ID)
        if source is not None:
            grades = [grade for grade in source.grades if f"({grade})" in description]
            if len(grades) == 1:
                roofing_tile_grade = grades[0]
    records = tuple(
        MaterialRecord(
            RecordIdentity(_SOURCE_ID, release, resource_id, name, 1),
            name.replace("_", " "), tuple(properties),
            grade=roofing_tile_grade if name == _ROOFING_TILE_SAMPLE else None,
        )
        for name, properties in properties_by_material.items()
    )
    return records, tuple(diagnostics)
