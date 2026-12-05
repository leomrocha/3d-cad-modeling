"""Verify the shipped source directory and the read-only indexed-record contract."""

import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

SKILL_ROOT = Path(__file__).resolve().parents[1] / "skills" / "material-catalogue"
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from material_catalogue import (
    IndexState,
    MaterialRecord,
    PropertyValue,
    RecordIdentity,
    RecordIndex,
    Route,
    SourceLocator,
    ValueState,
    load_catalogue,
    parse_catalogue,
)


class MaterialCatalogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = load_catalogue()

    def test_source_order_titles_and_anchors(self):
        order = (1, 2, 27, 3, 4, 28, *range(5, 27), *range(29, 49))
        ordered_ids = tuple(f"{source_id:03d}" for source_id in order)
        self.assertEqual(tuple(source.id for source in self.catalogue.sources), ordered_ids)
        ordered_titles = "".join(f"{source.id}\t{source.title}\n" for source in self.catalogue.sources)
        # Recorded from the 48 original source headings before moving the Markdown.
        self.assertEqual(
            hashlib.sha256(ordered_titles.encode()).hexdigest(),
            "92e23643448ce28c32c20d2d7954e97608cf94f25d9c156dd89f86564ece9dc4",
        )
        self.assertEqual(
            self.catalogue.digest,
            hashlib.sha256(self.catalogue.markdown.encode()).hexdigest(),
        )
        self.assertEqual(self.catalogue.schema_version, 1)
        self.assertEqual(self.catalogue.observation_date, "2026-12-04")
        for source in self.catalogue.sources:
            with self.subTest(source=source.id):
                self.assertEqual(source.anchor, f"material-source-{source.id}")
                self.assertIn(f"](#{source.anchor})", self.catalogue.markdown)
                self.assertIn(f"### Material source {source.id}\n", source.markdown)
                self.assertTrue(source.links)
                self.assertEqual(len(source.resources), len({resource.id for resource in source.resources}))
                self.assertTrue(all(resource.url in {link.url for link in source.links}
                                    for resource in source.resources))

    def test_hannover_csv_resources(self):
        resources = [self.catalogue.get_resource("001", resource_id)
                     for resource_id in ("materials", "brdf-am15g", "brdf-spectral")]
        self.assertEqual([resource.filename for resource in resources],
                         ["materials.csv", "brdf_data_am15g.csv", "brdf_data_spectral.csv"])
        self.assertEqual([resource.size_bytes for resource in resources], [2703, 560553, 9087189])
        self.assertEqual(len({resource.url for resource in resources}), 3)
        for resource in resources:
            self.assertEqual(resource.route, Route.DIRECT)
            self.assertEqual(resource.release, "1.0")
            self.assertIsNone(resource.checksum)
            self.assertTrue(resource.url.startswith("https://data.uni-hannover.de/dataset/"))
            self.assertTrue(resource.url.endswith(f"/download/{resource.filename}"))

    def test_pinned_lbnl_and_published_digest(self):
        for resource_id, filename in (("solids", "Solids.mo"), ("soil", "Soil.mo"),
                                      ("base-classes", "BaseClasses.mo")):
            resource = self.catalogue.get_resource("002", resource_id)
            self.assertEqual(resource.release, "15.0.0")
            self.assertEqual(resource.filename, filename)
            self.assertIn("/78ae06419462eeed5f882db4e10bd1e6345ba034/", resource.url)
            self.assertEqual(resource.route, Route.DIRECT)
        resource = self.catalogue.get_resource("027", "readme")
        self.assertEqual(resource.size_bytes, 4093)
        self.assertEqual(resource.checksum_algorithm, "md5")
        self.assertEqual(resource.checksum, "cec776b199bb2f0ea4b0dc7a9c099af3")

    def test_manual_resource_and_term_evidence(self):
        resource = self.catalogue.get_resource("019", "query-json")
        self.assertEqual(resource.route, Route.MANUAL)
        self.assertEqual(resource.url, "https://srdata.nist.gov/insulation/Home/Instructions")
        self.assertIn("Download JSON", resource.manual_procedure)
        source = self.catalogue.get_source("008")
        findings = {term.term: term for term in source.licence_terms}
        self.assertIn("500 materials", findings["Local storage"].finding)
        self.assertIn("UNKNOWN", findings["Redistribution"].finding)
        self.assertEqual(findings["Local storage"].evidence.url, "https://www.matweb.com/reference/terms.aspx")
        self.assertIsNone(self.catalogue.get_source("049"))
        self.assertIsNone(self.catalogue.get_resource("001", "not-a-resource"))

    def test_directory_can_include_source_without_resources(self):
        original = self.catalogue.markdown
        sparse, replaced = re.subn(
            r"(?m)^1\. \*\*solar-protection-table\*\* .+\n(?:^ {4}.+\n)*", "", original,
        )
        self.assertEqual(replaced, 1)
        sparse_catalogue = parse_catalogue(sparse.encode())
        self.assertEqual(len(sparse_catalogue.sources), 48)
        self.assertEqual(sparse_catalogue.get_source("048").resources, ())
        result = sparse_catalogue.search(source="048")
        self.assertEqual([match.source.id for match in result.sources], ["048"])
        self.assertEqual(result.sources[0].index_state, IndexState.UNINDEXED)
        self.assertEqual(result.records, ())

    def test_directory_search_does_not_infer_values(self):
        result = self.catalogue.search(
            source="001", publisher="Hannover", material="roofing tiles",
            grade="Creaton Visio", property="BRDF", format="CSV",
        )
        self.assertEqual([match.source.id for match in result.sources], ["001"])
        self.assertEqual(result.records, ())
        self.assertEqual(result.index_state, IndexState.UNINDEXED)
        self.assertEqual(result.digest, self.catalogue.digest)
        self.assertEqual(self.catalogue.search(source="001", property="density").sources, ())
        self.assertEqual([match.source.id for match in self.catalogue.search(grade="Optitherm S3").sources],
                         ["040"])
        self.assertEqual([match.source.id for match in self.catalogue.search(format="ETBX").sources],
                         ["008"])

    def test_indexed_records_keep_exact_values_and_unavailable_states(self):
        locator = SourceLocator("row 2, BRDF column", filename="brdf_data_am15g.csv")
        brdf = PropertyValue(
            "brdf", "Bidirectional reflectance distribution function", "0.0412", "sr⁻¹",
            "measured", locator, conditions=(("incident zenith", "0°"), ("outgoing zenith", "9°")),
        )
        record = MaterialRecord(
            RecordIdentity("001", "1.0", "brdf-am15g", "roofing_tiles:2", 1),
            "Roofing tiles", (brdf,), grade="Creaton Visio",
        )
        index = RecordIndex(IndexState.AVAILABLE, (record,))
        found = self.catalogue.search(material="roofing tiles", property="BRDF", format="CSV", index=index)
        self.assertEqual(found.index_state, IndexState.AVAILABLE)
        self.assertEqual(found.sources[0].index_state, IndexState.AVAILABLE)
        self.assertEqual(found.records[0].record.identity, record.identity)
        self.assertEqual(found.records[0].values, (brdf,))
        self.assertEqual(found.records[0].value_state, ValueState.AVAILABLE)

        absent_value = self.catalogue.search(source="001", property="density", index=index)
        self.assertEqual(absent_value.records[0].values, ())
        self.assertEqual(absent_value.records[0].value_state, ValueState.UNAVAILABLE)
        self.assertEqual(self.catalogue.search(source="002", index=index).sources[0].index_state,
                         IndexState.UNINDEXED)

        failed_index = self.catalogue.search(index=RecordIndex(IndexState.UNAVAILABLE))
        self.assertEqual(len(failed_index.sources), 48)
        self.assertEqual(failed_index.sources[0].index_state, IndexState.UNAVAILABLE)
        self.assertEqual(failed_index.records, ())

    def test_invalid_resource_url_and_duplicate_id_identify_source(self):
        original = self.catalogue.markdown
        invalid = original.replace(
            "[source-001-link-2]: https://", "[source-001-link-2]: javascript:", 1,
        )
        with self.assertRaisesRegex(ValueError, "Invalid materials source 001: Invalid catalogue URL"):
            parse_catalogue(invalid.encode())
        duplicate = original.replace("**brdf-spectral**", "**brdf-am15g**", 1)
        with self.assertRaisesRegex(ValueError, "Invalid materials source 001: Invalid or duplicate resource ID"):
            parse_catalogue(duplicate.encode())

    def test_public_markdown_has_no_private_plan_link(self):
        markdown = self.catalogue.markdown
        inline_destinations = re.findall(r"(?<!\\)\[[^\]\n]+\]\(\s*<?([^\s)>]+)>?", markdown)
        reference_destinations = re.findall(
            r"^ {0,3}\[[^\]\n]+\]:[ \t]*(?:\r?\n[ \t]*)?<?([^\s>]+)>?", markdown, re.M
        )
        for destination in inline_destinations + reference_destinations:
            path = unquote(urlsplit(destination).path)
            self.assertNotIn("_local", path.split("/"), destination)
        self.assertIn("`<project_root>/_local/catalogues`", markdown)
        self.assertIn("`<checkout>/_local/catalogues`", markdown)

    def test_index_must_list_every_source_heading_and_title(self):
        original = self.catalogue.markdown
        replacements = (
            ("### Material source 048", "### Material source 48"),
            ("#### 4.34 Sunbrella solar-protection property table", "#### 4.34 Unmatched title"),
        )
        for heading, replacement in replacements:
            with self.subTest(heading=heading), self.assertRaisesRegex(
                ValueError, "Materials source IDs and titles in the index do not match"
            ):
                parse_catalogue(original.replace(heading, replacement, 1).encode())
        invalid_anchor = original.replace("](#material-source-048)", "](#material-source-999)", 1)
        with self.assertRaisesRegex(ValueError, "source index must contain 48 valid entries"):
            parse_catalogue(invalid_anchor.encode())

    def test_crlf_input_and_unsupported_schema(self):
        original = self.catalogue.markdown
        crlf = original.replace("\n", "\r\n")
        parsed = parse_catalogue(crlf.encode())
        self.assertEqual(parsed.sources, self.catalogue.sources)
        self.assertEqual(parsed.markdown, crlf)
        self.assertEqual(parsed.digest, hashlib.sha256(crlf.encode()).hexdigest())
        with self.assertRaisesRegex(ValueError, "Unsupported catalogue schema '2'"):
            parse_catalogue(original.replace("**Catalogue schema** 1", "**Catalogue schema** 2", 1).encode())

    def test_glazing_resource_releases(self):
        igdb = self.catalogue.get_source("024")
        self.assertEqual(igdb.release, "114 (IGDB release); 1.0 (IGSDB API documentation)")
        self.assertEqual(self.catalogue.get_resource("024", "igdb-releases").release, "114")
        self.assertEqual(self.catalogue.get_resource("024", "igsdb-api").release, "1.0")
        self.assertIsNone(self.catalogue.get_resource("024", "window-software").release)
        self.assertEqual(self.catalogue.get_source("025").release, "39")
        self.assertEqual(self.catalogue.get_resource("025", "cgdb-installer").release, "39")

    def test_licence_scope_and_original_acquisition(self):
        spader = self.catalogue.get_source("027")
        terms = {term.term: term for term in spader.licence_terms}
        self.assertEqual(terms["Data licence"].finding, "CC BY 4.0")
        self.assertEqual(terms["Software licence"].finding, "GPL-3.0")
        self.assertEqual(terms["Software licence"].evidence.url, "https://zenodo.org/records/23645807")
        self.assertNotEqual(terms["Software licence"].scope, terms["Data licence"].scope)
        self.assertIn("Inspected", spader.evidence_status)
        self.assertIn("Database was not downloaded", spader.original_acquisition)
        csic = self.catalogue.get_source("028")
        storage = next(term for term in csic.licence_terms if term.term == "Local storage")
        self.assertIn("non-commercial", storage.finding)
        self.assertIn("No local original retained", csic.original_acquisition)
        self.assertIn("Three original CSVs acquired", self.catalogue.get_source("001").original_acquisition)

    def test_reader_uses_only_its_skill_files(self):
        with tempfile.TemporaryDirectory() as folder:
            isolated = Path(folder)
            for relative_path in (
                "scripts/material_catalogue.py",
                "references/materials-catalogue-sources.md",
            ):
                target = isolated / relative_path
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(SKILL_ROOT / relative_path, target)
            script = """
import sys
from unittest.mock import patch

sys.path.insert(0, "scripts")
from material_catalogue import IndexState, load_catalogue

with patch("socket.socket", side_effect=AssertionError("network access")):
    catalogue = load_catalogue()
    assert len(catalogue.sources) == 48
    result = catalogue.search("ＢＲＤＦ", material="roofing tiles", grade="Creaton Visio")
    assert [match.source.id for match in result.sources] == ["001"]
    assert result.sources[0].index_state == IndexState.UNINDEXED
    assert result.index_state == IndexState.UNINDEXED
    assert result.records == ()
    print(catalogue.digest)
"""
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-c", script],
                cwd=isolated,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), self.catalogue.digest)


if __name__ == "__main__":
    unittest.main()
