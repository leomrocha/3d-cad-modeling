"""Extract scalar library defaults from the pinned LBNL solid and soil records."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from pathlib import Path

if "." in __package__:
    from ..material_catalogue import MaterialRecord, PropertyValue, RecordIdentity, Source, SourceLocator, load_catalogue
    from ..material_catalogue_download import ArtifactManifest, DownloadError, resolve_original_path
else:
    from material_catalogue import MaterialRecord, PropertyValue, RecordIdentity, Source, SourceLocator, load_catalogue
    from material_catalogue_download import ArtifactManifest, DownloadError, resolve_original_path


_SOURCE_ID = "002"
_NAMESPACE = "Buildings.HeatTransfer.Data"
_RECORD_FAMILIES = {"solids": ("Solids", "Material"), "soil": ("Soil", "ThermalProperties")}
_FIELDS = {
    "k": ("thermal_conductivity", "Thermal conductivity", "ThermalConductivity", "W/(m.K)"),
    "d": ("density", "Density", "Density", "kg/m3"),
    "c": ("specific_heat_capacity", "Specific heat capacity", "SpecificHeatCapacity", "J/(kg.K)"),
}
_IDENTIFIER = r"[A-Za-z_][A-Za-z_0-9]*"
_STRING = r'"(?:\\.|[^"\\])*"'
_LEXICAL = re.compile(rf"(?P<comment>//[^\n]*|/\*.*?\*/)|{_STRING}", re.S)
_RECORD = re.compile(rf"\brecord\s+(?P<name>{_IDENTIFIER})(?:\s*=\s*(?P<base>{_IDENTIFIER}(?:\.{_IDENTIFIER})*))?\b")
_BINDING = re.compile(rf"\s*(?:each\s+|final\s+)*(?P<name>{_IDENTIFIER})\s*=")
_NUMBER = r"[+-]?[ \t]*(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"


class ModelicaExtractionError(ValueError):
    """The selected artifact or package cannot be read as a supported input."""


def _read_artifact(destination: Path, manifest: ArtifactManifest, source: Source, resource_id: str) -> str:
    resource = next((resource for resource in source.resources if resource.id == resource_id), None)
    if resource is None or (
        manifest.source_id, manifest.resource_id, manifest.release, manifest.publisher_url
    ) != (_SOURCE_ID, resource_id, resource.release, resource.url):
        raise ModelicaExtractionError(f"Expected pinned LBNL Modelica resource {_SOURCE_ID}/{resource_id}")

    try:
        path = resolve_original_path(destination, manifest)
        if not path.is_file():
            raise ModelicaExtractionError(f"Modelica artifact is not a regular file in the catalogue folder: {path}")
        data = path.read_bytes()
        if len(data) != manifest.size_bytes or hashlib.sha256(data).hexdigest() != manifest.sha256:
            raise ModelicaExtractionError(f"Modelica artifact SHA-256 or size differs from the manifest: {path}")
        return data.decode("utf-8")
    except (DownloadError, OSError, UnicodeDecodeError) as exc:
        raise ModelicaExtractionError(f"Cannot read Modelica artifact {manifest.local_path}: {exc}") from exc


def _erase(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match[0])


def _package(text: str, package: str) -> tuple[str, str]:
    # Keep offsets and line numbers while excluding comments and descriptions from code matching.
    code = _LEXICAL.sub(_erase, text)
    header = rf"\A\s*within\s+{re.escape(_NAMESPACE)}\s*;\s*package\s+{package}\b"
    if not re.match(header, code) or not re.search(rf"\bend\s+{package}\s*;\s*\Z", code):
        raise ModelicaExtractionError(f"Expected Modelica package {_NAMESPACE}.{package}")
    without_comments = _LEXICAL.sub(lambda match: _erase(match) if match["comment"] else match[0], text)
    return code, without_comments


def _location(code: str, offset: int, name: str) -> str:
    line = code.count("\n", 0, offset) + 1
    return f"line {line}, {name}"


def _record_body(code: str, name: str) -> tuple[int, str]:
    record = re.search(rf"\brecord\s+{name}\b(?P<body>.*?)\bend\s+{name}\s*;", code, re.S)
    if record is None:
        raise ModelicaExtractionError(f"Missing Modelica record definition {name}")
    return record.start("body"), record["body"]


def _declared_units(code: str, base_record: str) -> dict[str, tuple[str, str]]:
    start, body = _record_body(code, base_record)
    units = {}
    for symbol, (_, _, si_type, unit) in _FIELDS.items():
        declaration = rf"\bparameter\s+Modelica\.Units\.SI\.{si_type}\s+{symbol}\b"
        declarations = list(re.finditer(declaration, body))
        if len(declarations) == 1:
            location = _location(code, start + declarations[0].start(), f"BaseClasses.{base_record}.{symbol}")
            units[symbol] = unit, location
    return units


def _modifier_spans(code: str, start: int) -> tuple[list[tuple[int, int]], int] | None:
    """Find comma-delimited modifiers inside a record constructor."""
    opening = re.match(r"\s*\(", code[start:])
    if opening is None:
        return None
    left = start + opening.end()
    closers = [")"]
    parts = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    for token in re.finditer(r"[()\[\]{},;]", code[left:]):
        index = start + opening.end() + token.start()
        char = token[0]
        if char in pairs:
            closers.append(pairs[char])
        elif char == ";":
            return None
        elif char == "," and len(closers) == 1:
            parts.append((left, index))
            left = index + 1
        elif char != ",":
            if char != closers.pop():
                return None
            if not closers:
                parts.append((left, index))
                return parts, index + 1
    return None


def _bindings(code: str, text: str, spans: list[tuple[int, int]]) -> dict[str, list[tuple[int, str]]]:
    bindings: dict[str, list[tuple[int, str]]] = {}
    for start, end in spans:
        assignment = _BINDING.match(code, start, end)
        if assignment is not None:
            bindings.setdefault(assignment["name"], []).append(
                (assignment.start("name"), text[assignment.end():end].strip())
            )
    return bindings


def _numeric_literal(expression: str) -> float | None:
    if not re.fullmatch(_NUMBER, expression):
        return None
    value = float(expression.replace(" ", "").replace("\t", ""))
    return value if math.isfinite(value) else None


def _extract_record(
    code: str, text: str, match: re.Match[str], material: ArtifactManifest,
    base_classes: ArtifactManifest, package: str, base: str, units: dict[str, tuple[str, str]],
    diagnostics: list[str], publication_title: str, manifest_conflicts: tuple[tuple[str, str], ...],
) -> MaterialRecord | None:
    name = match["name"]
    grade = f"{package}.{name}"
    record_id = f"{_NAMESPACE}.{grade}"
    record_location = _location(code, match.start(), record_id)
    if match["base"] != f"{_NAMESPACE}.{package}.Generic":
        diagnostics.append(f"{material.original_filename}, {record_location}: unsupported Modelica record type")
        return None

    constructor = _modifier_spans(code, match.end())
    spans, end = constructor if constructor is not None else ([], match.end())
    bindings = _bindings(code, text, spans)
    description = re.match(rf"\s*(?P<description>{_STRING})", text[end:])
    native_description = description["description"][1:-1] if description else None
    conditions = (("Modelica base record", f"{_NAMESPACE}.BaseClasses.{base}"),) + manifest_conflicts
    if native_description:
        conditions += (("Modelica record description", native_description),)
    available_evidence = "library-default (manifest conflict)" if manifest_conflicts else "library-default"
    values = []
    for symbol, (property_id, property_name, _, _) in _FIELDS.items():
        unit, unit_location = units.get(symbol, (None, None))
        location = record_location
        assignments = bindings.get(symbol, [])
        literal, number, problem = None, None, None
        if constructor is None:
            problem = "unsupported or malformed constructor"
        elif not assignments:
            problem = "parameter assignment is missing"
        elif len(assignments) > 1:
            problem = "multiple parameter assignments"
        else:
            offset, expression = assignments[0]
            location = _location(code, offset, f"{record_id}.{symbol}")
            number = _numeric_literal(expression)
            if number is None:
                problem = f"unsupported numeric expression {expression!r}"
            else:
                literal = expression
        if problem:
            diagnostics.append(f"{material.original_filename}, {location}, {symbol}: {problem}")
        value_conditions = conditions
        if unit is None:
            diagnostics.append(f"{material.original_filename}, {location}, {symbol}: unresolved BaseClasses unit")
        else:
            value_conditions += ((
                "Modelica unit declaration",
                f"{base_classes.original_filename}, {unit_location}, SHA-256 {base_classes.sha256}",
            ),)
        if number is not None and native_description:
            labelled = re.search(rf"\b{symbol}\s*=\s*({_NUMBER})(?=\s*[),]|\s*$)", native_description)
            if labelled is not None and _numeric_literal(labelled[1]) != number:
                conflict = f"record description gives {symbol}={labelled[1]} and parameter binding gives {symbol}={literal}"
                diagnostics.append(f"{material.original_filename}, {location}: {conflict}")
                value_conditions += (("Modelica source conflict", conflict),)
        available = number is not None and unit is not None
        values.append(PropertyValue(
            property_id, property_name, literal, unit, available_evidence if available else "unavailable",
            SourceLocator(location, material.original_filename, material.sha256, publication_title, material.publisher_url),
            number if available else None, unit if available else None, value_conditions,
        ))
    identity = RecordIdentity(_SOURCE_ID, material.release, material.resource_id, record_id, 1)
    material_name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ")
    return MaterialRecord(identity, material_name, tuple(values), grade)


def extract_modelica(
    *, destination: Path, material: ArtifactManifest, base_classes: ArtifactManifest,
) -> tuple[tuple[MaterialRecord, ...], tuple[str, ...]]:
    """Return records and diagnostics for local Solids or Soil bytes checked against their manifests."""
    family = _RECORD_FAMILIES.get(material.resource_id)
    if family is None:
        raise ModelicaExtractionError(f"Unsupported material resource {material.resource_id!r}")
    source = load_catalogue().get_source(_SOURCE_ID)
    if source is None or source.release is None:
        raise ModelicaExtractionError(f"Missing pinned LBNL Modelica source {_SOURCE_ID}")
    package, base = family
    destination = destination.resolve()
    code, text = _package(_read_artifact(destination, material, source, material.resource_id), package)
    base_code, _ = _package(_read_artifact(destination, base_classes, source, "base-classes"), "BaseClasses")
    _, generic = _record_body(code, "Generic")
    base_type = re.escape(f"{_NAMESPACE}.BaseClasses.{base}")
    if not re.search(rf"\bextends\s+{base_type}\s*[;(]", generic):
        raise ModelicaExtractionError(f"Unsupported base type of {_NAMESPACE}.{package}.Generic")
    units = _declared_units(base_code, base)

    matches = [match for match in _RECORD.finditer(code) if match["name"] != "Generic"]
    counts = Counter(match["name"] for match in matches)
    manifest_conflicts = tuple(
        (f"Modelica {role} manifest conflict",
         f"{artifact.original_filename} ({artifact.source_id}/{artifact.resource_id}, "
         f"SHA-256 {artifact.sha256}): {artifact.conflict}")
        for role, artifact in (("material", material), ("BaseClasses", base_classes))
        if artifact.conflict
    )
    diagnostics = [f"{label}: {finding}" for label, finding in manifest_conflicts]
    records = []
    for match in matches:
        if counts[match["name"]] > 1:
            location = _location(code, match.start(), f"{_NAMESPACE}.{package}.{match['name']}")
            diagnostics.append(f"{material.original_filename}, {location}: duplicate record name")
            continue
        record = _extract_record(code, text, match, material, base_classes, package, base, units,
                                 diagnostics, source.title, manifest_conflicts)
        if record is not None:
            records.append(record)
    if not records:
        diagnostics.append(f"{material.original_filename}: no supported material records")
    return tuple(records), tuple(diagnostics)
