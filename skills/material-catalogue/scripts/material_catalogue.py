"""Read the packaged materials source directory and query optional local records."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit


CATALOGUE_PATH = ("references", "materials-catalogue-sources.md")
SCHEMA_VERSION = 1
_SECTION = re.compile(r"^## (?P<category>\d+\. .+)$|^### Material source (?P<id>\d{3})$", re.M)
_TITLE = re.compile(r"^#### \d+\.\d+ (.+)$", re.M)
_INDEX_HEADING = re.compile(r"^## Index of (\d+) named material sources\n", re.M)
_INDEX_ENTRY = re.compile(r"^\d+\. \[Source (\d{3}) — (.+)\]\(#material-source-\1\)$", re.M)
_LINK_REFERENCE = re.compile(r"^\[([a-z0-9-]+)\]: (\S+)$", re.M)
_REFERENCE_LINK = re.compile(r"\[([^\[\]\n]+)\]\[([a-z0-9-]+)\]")
_RESOURCE_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_LIST_ITEM = re.compile(r"( {4})?\d+\. \*\*([^*]+)\*\* (.+)")


class Route(StrEnum):
    DIRECT = "direct"
    PUBLISHER = "publisher"
    MANUAL = "manual"


class IndexState(StrEnum):
    UNINDEXED = "unindexed"
    UNAVAILABLE = "unavailable"
    AVAILABLE = "available"


class ValueState(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class Link:
    title: str
    url: str


@dataclass(frozen=True)
class Resource:
    id: str
    title: str
    url: str
    route: Route
    release: str | None = None
    filename: str | None = None
    format: str | None = None
    size_bytes: int | None = None
    checksum_algorithm: str | None = None
    checksum: str | None = None
    manual_procedure: str | None = None


@dataclass(frozen=True)
class LicenceTerm:
    term: str
    finding: str
    evidence: Link | str
    scope: str


@dataclass(frozen=True)
class Source:
    id: str
    title: str
    category: str
    publisher: str
    release: str | None
    materials: tuple[str, ...]
    grades: tuple[str, ...]
    properties: tuple[str, ...]
    formats: tuple[str, ...]
    links: tuple[Link, ...]
    resources: tuple[Resource, ...]
    licence_terms: tuple[LicenceTerm, ...]
    evidence_status: str | None
    original_acquisition: str | None
    markdown: str

    @property
    def anchor(self) -> str:
        return f"material-source-{self.id}"


@dataclass(frozen=True)
class RecordIdentity:
    source_id: str
    release: str
    resource_id: str
    source_record_id: str
    revision: int


@dataclass(frozen=True)
class SourceLocator:
    location: str
    filename: str | None = None
    artifact_sha256: str | None = None
    publication_title: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class PropertyValue:
    property_id: str
    property_name: str
    original_value: str | None
    original_unit: str | None
    evidence_status: str
    source_locator: SourceLocator
    normalized_value: float | None = None
    normalized_unit: str | None = None
    conditions: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class MaterialRecord:
    identity: RecordIdentity
    material: str
    values: tuple[PropertyValue, ...]
    grade: str | None = None


@dataclass(frozen=True)
class RecordIndex:
    """Snapshot supplied by a local store. Unindexed means no records were imported."""

    state: IndexState
    records: tuple[MaterialRecord, ...] = ()
    indexed_source_ids: frozenset[str] = frozenset()
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceMatch:
    source: Source
    index_state: IndexState


@dataclass(frozen=True)
class RecordMatch:
    record: MaterialRecord
    values: tuple[PropertyValue, ...]

    @property
    def value_state(self) -> ValueState:
        if any(value.original_value is not None and value.original_unit is not None for value in self.values):
            return ValueState.AVAILABLE
        return ValueState.UNAVAILABLE


@dataclass(frozen=True)
class SearchResult:
    digest: str
    index_state: IndexState
    sources: tuple[SourceMatch, ...]
    records: tuple[RecordMatch, ...]


def _search_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[^\w]+|_", " ", text).split())


def _matches(query: str | None, fields: tuple[str, ...]) -> bool:
    if query is None or not query.strip():
        return True
    normalized = _search_text(query)
    return bool(normalized) and any(normalized in _search_text(field) for field in fields)


def _values_matching(record: MaterialRecord, query: str | None) -> tuple[PropertyValue, ...]:
    return tuple(
        value for value in record.values
        if _matches(query, (value.property_id, value.property_name))
    )


@dataclass(frozen=True)
class Catalogue:
    sources: tuple[Source, ...]
    markdown: str
    digest: str
    edition: str
    schema_version: int
    observation_date: str

    def get_source(self, source_id: str) -> Source | None:
        return next((source for source in self.sources if source.id == source_id), None)

    def get_resource(self, source_id: str, resource_id: str) -> Resource | None:
        source = self.get_source(source_id)
        if source is None:
            return None
        return next((resource for resource in source.resources if resource.id == resource_id), None)

    def source_ids_matching(self, source=None, publisher=None):
        return tuple(entry.id for entry in self.sources
                     if _matches(source, (entry.id, entry.title, f"source {entry.id}", entry.anchor))
                     and _matches(publisher, (entry.publisher,)))

    def search(
        self,
        query: str = "",
        *,
        source: str | None = None,
        publisher: str | None = None,
        material: str | None = None,
        grade: str | None = None,
        property: str | None = None,
        format: str | None = None,
        index: RecordIndex | None = None,
    ) -> SearchResult:
        """Return source findings and indexed values in separate result collections."""
        index = index or RecordIndex(IndexState.UNINDEXED)
        records_by_source: dict[str, list[MaterialRecord]] = {}
        if index.state == IndexState.AVAILABLE:
            for record in index.records:
                records_by_source.setdefault(record.identity.source_id, []).append(record)

        source_matches = []
        record_matches = []
        for entry in self.sources:
            source_fields = (entry.id, entry.title, f"source {entry.id}", entry.anchor)
            if not _matches(source, source_fields) or not _matches(publisher, (entry.publisher,)):
                continue
            entry_records = records_by_source.get(entry.id, ())
            formats = entry.formats + tuple(
                resource.format for resource in entry.resources if resource.format
            )
            source_search_fields = source_fields + (entry.publisher,)
            directory_fields = source_search_fields + entry.materials + entry.grades + entry.properties + formats
            directory_match = (
                _matches(query, directory_fields)
                and _matches(material, entry.materials)
                and _matches(grade, entry.grades)
                and _matches(property, entry.properties)
                and _matches(format, formats)
            )
            matching_records = []
            resources = {resource.id: resource for resource in entry.resources}
            for record in entry_records:
                resource = resources.get(record.identity.resource_id)
                record_formats = (resource.format,) if resource and resource.format else ()
                record_fields = (record.material, record.grade or "", record.identity.source_record_id)
                identity_match = _matches(query, source_search_fields + record_fields + record_formats)
                query_values = _values_matching(record, query)
                if (
                    (identity_match or query_values)
                    and _matches(material, (record.material,))
                    and _matches(grade, (record.grade or "",))
                    and _matches(format, record_formats)
                ):
                    values = _values_matching(record, property)
                    if not identity_match:
                        values = tuple(value for value in values if value in query_values)
                    matching_records.append(RecordMatch(record, values))
            if directory_match or matching_records:
                source_state = index.state
                if index.state == IndexState.AVAILABLE and not (
                    entry_records or entry.id in index.indexed_source_ids
                ):
                    source_state = IndexState.UNINDEXED
                source_matches.append(SourceMatch(entry, source_state))
                record_matches.extend(matching_records)
        return SearchResult(self.digest, index.state, tuple(source_matches), tuple(record_matches))


def _numbered_entries(markdown: str, heading: str) -> list[tuple[str, str, dict[str, str]]]:
    """Read numbered entries and their nested fields from a Markdown subsection."""
    match = re.search(rf"^#### {re.escape(heading)}\n", markdown, re.M)
    if not match:
        raise ValueError(f"Missing catalogue subsection {heading!r}")
    body = re.split(r"^#### ", markdown[match.end():], maxsplit=1, flags=re.M)[0]
    entries = []
    for line in body.splitlines():
        if not line.strip():
            continue
        item = _LIST_ITEM.fullmatch(line)
        if item is None:
            raise ValueError(f"Invalid list entry in catalogue subsection {heading!r}: {line!r}")
        indent, field, value = item.groups()
        if indent:
            if not entries or field in entries[-1][2]:
                raise ValueError(f"Unexpected or duplicate field {field!r} in {heading!r}")
            entries[-1][2][field] = value
        else:
            entries.append((field, value, {}))
    return entries


def _link(reference: str, links: dict[str, str]) -> Link:
    match = _REFERENCE_LINK.fullmatch(reference)
    if not match or match[2] not in links:
        raise ValueError(f"Invalid catalogue link reference {reference!r}")
    url = links[match[2]]
    parsed = urlsplit(url)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username is not None:
        raise ValueError(f"Invalid catalogue URL {url!r}")
    return Link(match[1], url)


def _parse_resources(markdown: str, links: dict[str, str]) -> tuple[Resource, ...]:
    results = []
    ids = set()
    for resource_id, reference, fields in _numbered_entries(markdown, "Resource routes"):
        if not _RESOURCE_ID.fullmatch(resource_id) or resource_id in ids:
            raise ValueError(f"Invalid or duplicate resource ID {resource_id!r}")
        ids.add(resource_id)
        link = _link(reference, links)
        route = Route(fields["Route"])
        procedure = fields.get("Manual procedure")
        if route == Route.MANUAL and not procedure:
            raise ValueError(f"Manual procedure missing for {resource_id!r}")
        size = fields.get("Bytes")
        if size and (not size.isascii() or not size.isdecimal()):
            raise ValueError(f"Invalid byte count for {resource_id!r}")
        digest = fields.get("Published digest", "")
        algorithm, separator, checksum = digest.partition(":")
        if digest:
            try:
                digest_length = hashlib.new(algorithm).digest_size * 2
            except ValueError as exc:
                raise ValueError(f"Unknown checksum algorithm for {resource_id!r}") from exc
            if not separator or len(checksum) != digest_length or not re.fullmatch(r"[a-fA-F0-9]+", checksum):
                raise ValueError(f"Invalid published checksum for {resource_id!r}")
        results.append(Resource(
            resource_id, link.title, link.url, route, fields.get("Release"), fields.get("Filename"),
            fields.get("Format"), int(size) if size else None, algorithm or None, checksum.lower() or None,
            procedure,
        ))
    return tuple(results)


def _field_values(fields: dict[str, str], field: str) -> tuple[str, ...]:
    return tuple(item for part in fields[field].split(";") if (item := part.strip()) and item != "UNKNOWN")


def _parse_source(source_id: str, markdown: str, category: str) -> Source:
    title = _TITLE.search(markdown)
    if title is None:
        raise ValueError("Source title missing")
    fields = {field: value for field, value, _ in _numbered_entries(markdown, "Catalogue fields")}
    references = dict(_LINK_REFERENCE.findall(markdown))
    links = tuple(dict.fromkeys(_link(match[0], references) for match in _REFERENCE_LINK.finditer(markdown)))
    terms = []
    for term, finding, details in _numbered_entries(markdown, "Data licence findings"):
        evidence = details["Evidence"]
        terms.append(LicenceTerm(
            term, finding, _link(evidence, references) if evidence.startswith("[") else evidence, details["Scope"]
        ))
    return Source(
        id=source_id,
        title=title[1],
        category=category,
        publisher=fields["Publisher"],
        release=fields["Release"] if fields["Release"] != "UNKNOWN" else None,
        materials=_field_values(fields, "Materials"),
        grades=_field_values(fields, "Grades"),
        properties=_field_values(fields, "Properties"),
        formats=_field_values(fields, "Formats"),
        links=links,
        resources=_parse_resources(markdown, references),
        licence_terms=tuple(terms),
        evidence_status=fields["Evidence status"] if fields["Evidence status"] != "UNKNOWN" else None,
        original_acquisition=fields["Original acquisition"] if fields["Original acquisition"] != "UNKNOWN" else None,
        markdown=markdown,
    )


def parse_catalogue(data: bytes) -> Catalogue:
    original_markdown = data.decode("utf-8")
    markdown = original_markdown.replace("\r\n", "\n")

    def metadata(label: str) -> str:
        match = re.search(rf"^\*\*{label}\*\* ([^\n]+)$", markdown, re.M)
        if not match:
            raise ValueError(f"Missing {label.lower()}")
        return match[1].strip()

    schema = metadata("Catalogue schema")
    if schema != str(SCHEMA_VERSION):
        raise ValueError(f"Unsupported catalogue schema {schema!r}; expected {SCHEMA_VERSION}")

    headings = list(_SECTION.finditer(markdown))
    sources = []
    ids = set()
    category = ""
    for i, heading in enumerate(headings):
        if heading["category"]:
            category = heading["category"]
            continue
        source_id = heading["id"]
        if source_id in ids:
            raise ValueError(f"Duplicate materials source {source_id}")
        ids.add(source_id)
        end = headings[i + 1].start() if i + 1 < len(headings) else len(markdown)
        try:
            sources.append(_parse_source(source_id, markdown[heading.start():end], category))
        except (KeyError, ValueError) as exc:
            raise ValueError(f"Invalid materials source {source_id}: {exc}") from exc

    if not sources:
        raise ValueError("No materials source headings found")

    index_heading = _INDEX_HEADING.search(markdown, 0, headings[0].start())
    if index_heading is None:
        raise ValueError("Materials catalogue source index heading missing")
    indexed = _INDEX_ENTRY.findall(markdown, index_heading.end(), headings[0].start())
    if len(indexed) != int(index_heading[1]):
        raise ValueError(f"Materials source index must contain {index_heading[1]} valid entries")
    actual = [(source.id, source.title) for source in sources]
    if indexed != actual:
        raise ValueError("Materials source IDs and titles in the index do not match the ordered headings")

    return Catalogue(
        tuple(sources), original_markdown, hashlib.sha256(data).hexdigest(),
        metadata("Catalogue edition"), SCHEMA_VERSION, metadata("Source observation date"),
    )


def load_catalogue(path: Path | None = None) -> Catalogue:
    """Read the same canonical bytes from a checkout or installed package."""
    resource = path if path is not None else Path(__file__).resolve().parents[1].joinpath(*CATALOGUE_PATH)
    return parse_catalogue(resource.read_bytes())
