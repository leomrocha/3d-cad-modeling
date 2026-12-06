"""Verify the assignment route with a native transport fixture and real catalogue store."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "scripts"), str(ROOT / "skills/material-catalogue/scripts")]

import ocs_control
import ocs_material_assignment as material
from cadtools.runtime import CadError, Client, Journal
from material_catalogue import load_catalogue
from material_catalogue_store import review_candidate, stage_manual_candidate


IDENTITY = dict(source_id="002", resource_id="soil", release="15.0.0",
                source_record_id="Soil.Concrete", revision=1)
REFERENCE = dict(IDENTITY, catalogue_name="LBNL Modelica Buildings Library material and soil records, version 15.0.0")


class NativeTransport:
    READ_OPS = ocs_control.READ_OPS

    def __init__(self):
        self.document_id = 7
        self.revision = 3
        self.source = None
        self.updated = 1
        self.accept_save = False
        self.lose_assign_reply = False
        self.state_after_assign = None
        self.source_after_assign = None
        self.pending = {}
        self.record = None
        self.calls = []

    def state(self):
        return {"ok": True, "document_id": self.document_id, "revision": self.revision,
                "geometry_revision": 9, "documents": [{"id": self.document_id, "path": self.source}]}

    def completed(self, payload, result):
        return {"ok": True, "status": "completed", "request_id": payload["request_id"],
                "result": result, "state": self.state()}

    def request(self, descriptor, payload, timeout):
        self.calls.append(payload)
        op = payload["op"]
        if op == "state":
            return self.state()
        if op == "records":
            return {"ok": True, "records": [self.record]}
        if op == "operation":
            return self.pending.pop(payload["request_id"])
        if op == "xdata_set":
            self.revision += 1
            response = self.completed(payload, {"updated": self.updated, "app": payload["app"]})
            if self.state_after_assign is not None:
                self.document_id = self.state_after_assign
            if self.source_after_assign is not None:
                self.source = self.source_after_assign
                self.revision += 1
            if self.lose_assign_reply:
                self.pending[payload["request_id"]] = response
                raise TimeoutError
            return response
        if op == "save":
            response = self.completed(payload, {"saved": payload["path"], "target_format": payload["target_format"],
                                                "target_version": "provider-default"})
            if self.accept_save:
                self.pending[payload["request_id"]] = response
                return {"ok": True, "status": "accepted"}
            return response
        raise AssertionError(f"Unexpected operation {op}")

    def execute_checked(self, descriptor, payload, allow_write, timeout):
        return ocs_control.execute_checked(descriptor, payload, allow_write, timeout, transport=self.request)


class OCSMaterialAssignment(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.catalogue = self.directory / "catalogue"
        manual = self.directory / "concrete.json"
        manual.write_text(json.dumps({
            "identity": IDENTITY, "material": "Concrete",
            "values": [{
                "property_id": "thermal_conductivity", "property_name": "Thermal conductivity",
                "original_value": "1.1", "original_unit": "W/(m.K)", "evidence_status": "library-default",
                "source_locator": {"location": "concrete row", "publication_title": "Fixture data"},
            }],
        }), encoding="utf-8")
        catalogue = load_catalogue()
        candidate = stage_manual_candidate(self.catalogue, "002", manual, catalogue=catalogue)
        review_candidate(catalogue, self.catalogue, candidate.sha256, "Checked fixture")
        self.transport = NativeTransport()

    def client(self, prefix="fixture", allow_write=True):
        return Client(self.transport, {"session_id": "native-fixture"}, 7, prefix,
                      Journal(self.directory / "requests.jsonl"), allow_write=allow_write)

    def assign(self, handle="2a", prefix="fixture", allow_write=True, **options):
        return material.assign(self.client(prefix, allow_write), handle, catalogue_directory=self.catalogue,
                               **{**IDENTITY, **options})

    def operations(self):
        return [call["op"] for call in self.transport.calls]

    def test_exact_native_reference_and_no_implicit_reads_or_save(self):
        result = self.assign()
        self.assertEqual(result, {"document_id": 7, "handle": "2A", "assignment": REFERENCE,
                                  "request_id": "fixture:assign"})
        self.assertEqual(self.operations(), ["state", "state", "xdata_set"])
        mutation = self.transport.calls[-1]
        self.assertEqual(mutation, {"op": "xdata_set", "document_id": 7, "revision": 3,
                                   "request_id": "fixture:assign", "app": "CADTOOLS_MATERIAL_V1",
                                   "handles": ["2A"], "data": mutation["data"]})
        self.assertTrue(all(tag["code"] == 1000 and tag["value"].isascii() and len(tag["value"]) <= 100
                            for tag in mutation["data"]))
        self.assertEqual(json.loads("".join(tag["value"] for tag in mutation["data"])), REFERENCE)

    def test_wrong_document_invalid_handle_and_unreviewed_revision_never_write(self):
        with self.assertRaisesRegex(ValueError, "one nonzero native entity handle"):
            self.assign(handle="2A,2B")
        with self.assertRaisesRegex(ValueError, "exact reviewed catalogue record"):
            self.assign(revision=2)
        with self.assertRaisesRegex(CadError, "allow-write"):
            self.assign(allow_write=False)
        self.assertEqual(self.operations(), [])
        self.transport.document_id = 8
        with self.assertRaisesRegex(CadError, "Active document changed"):
            self.assign()
        self.assertEqual(self.operations(), ["state"])

    def test_missing_handle_receipt_stops_before_save(self):
        self.transport.updated = 0
        with self.assertRaisesRegex(CadError, "handle 2A"):
            self.assign(save_as=self.directory / "output.dwg")
        self.assertEqual(self.operations(), ["state", "state", "xdata_set"])

    def test_dwg_and_dxf_optional_save_use_the_provider_default(self):
        for suffix in ("dwg", "dxf"):
            with self.subTest(suffix=suffix):
                self.transport.calls.clear()
                source = self.directory / f"source.{suffix}"
                source.write_text("original")
                output = self.directory / f"output.{suffix}"
                self.transport.source = str(source)
                self.transport.revision = 3
                self.transport.accept_save = True
                result = self.assign(prefix=suffix, save_as=output)
                self.assertEqual(self.operations(), ["state", "state", "xdata_set", "state", "state",
                                                    "save", "operation"])
                self.assertEqual(self.transport.calls[-2], {"op": "save", "document_id": 7, "revision": 4,
                                                            "request_id": f"{suffix}:save", "path": str(output),
                                                            "target_format": suffix})
                self.assertEqual(self.transport.calls[-1], {"op": "operation", "document_id": 7,
                                                            "request_id": f"{suffix}:save"})
                self.assertEqual(result["save"], {"saved": str(output), "target_format": suffix,
                                                  "target_version": "provider-default", "request_id": f"{suffix}:save"})
                self.assertEqual(source.read_text(), "original")

    def test_unsaved_document_can_save_a_new_native_file(self):
        output = self.directory / "new.DXF"
        result = self.assign(save_as=output)
        self.assertEqual(result["save"]["saved"], str(output))
        self.assertEqual(self.transport.calls[-1]["target_format"], "dxf")

    def test_save_uses_exact_document_and_new_same_format_path(self):
        existing = self.directory / "original.dwg"
        existing.touch()
        with self.assertRaisesRegex(ValueError, "new native output path"):
            self.assign(save_as=existing)
        self.assertEqual(self.operations(), [])
        self.transport.source = str(existing)
        with self.assertRaisesRegex(CadError, "existing drawing's native format"):
            self.assign(save_as=self.directory / "output.dxf")
        self.assertEqual(self.operations(), ["state", "state", "xdata_set"])
        self.transport.calls.clear()
        self.transport.state_after_assign = 8
        with self.assertRaisesRegex(CadError, "Active document changed"):
            self.assign(prefix="switched", save_as=self.directory / "output.dwg")
        self.assertEqual(self.operations(), ["state", "state", "xdata_set", "state"])

    def test_save_does_not_follow_a_newer_revision_of_the_assigned_document(self):
        self.transport.source = str(self.directory / "original.dwg")
        self.transport.source_after_assign = str(self.directory / "concurrent.dxf")
        with self.assertRaisesRegex(CadError, "Assignment completed in request fixture:assign.*"
                                              "revision changed from 4 to 5; mutation not sent"):
            self.assign(save_as=self.directory / "output.dwg")
        self.assertEqual(self.operations(), ["state", "state", "xdata_set", "state"])
        self.assertEqual(set(self.client().journal.requests), {"fixture:assign"})

    def test_unavailable_assignment_reply_is_recovered_without_replay(self):
        self.transport.lose_assign_reply = True
        self.assertEqual(self.assign()["assignment"], REFERENCE)
        self.assertEqual(self.operations(), ["state", "state", "xdata_set", "operation"])
        self.assertEqual(self.transport.calls[-1]["request_id"], "fixture:assign")
        with self.assertRaisesRegex(CadError, "already journalled"):
            self.assign()
        self.assertEqual(self.operations().count("xdata_set"), 1)

    def test_explicit_inspection_uses_native_record_for_the_exact_handle(self):
        common = {"extended_data": {"records": [
            {"application_name": "CADTOOLS_SOURCE", "values": [{"String": "original source"}]},
        ]}}
        self.transport.record = {"handle": "2A", "properties": {"common": common}}
        self.assertIsNone(material.inspect(self.client(), "2A"))
        common["extended_data"]["records"].append({
            "application_name": "CADTOOLS_MATERIAL_V1",
            "values": [{"String": chunk} for chunk in (json.dumps(REFERENCE)[:100], json.dumps(REFERENCE)[100:])],
        })
        self.assertEqual(material.inspect(self.client(), "2a"), REFERENCE)
        self.assertEqual(self.operations(), ["state", "records", "state"] * 2)
        self.assertEqual(self.transport.calls[-2]["handles"], ["2A"])
        self.assertEqual(self.transport.calls[-2]["limit"], 1)
        self.transport.record["handle"] = "2B"
        with self.assertRaisesRegex(CadError, "Exact native handle"):
            material.inspect(self.client(), "2A")


if __name__ == "__main__":
    unittest.main()
