import base64
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

INSTALLER_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(INSTALLER_DIR))
MEMBERS = ("portable37.py", "fs37.py", "select38.py", "profile-old2036.json",
           "profile-new2036.json", "core-old2036", "core-new2036", "init", "package.tgz", "pc42.py")


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((INSTALLER_DIR / "bootstrap42.py").exists(), "The verified Windows transport bootstrap is missing")
        self.m = importlib.import_module("bootstrap42")
        self.tmp = tempfile.TemporaryDirectory(prefix="pc42-bootstrap-")
        self.addCleanup(self.tmp.cleanup)
        self.destination = Path(self.tmp.name)
        data = {}
        for name in MEMBERS:
            if (INSTALLER_DIR / name).exists():
                data[name] = (INSTALLER_DIR / name).read_bytes()
            elif (INSTALLER_DIR / "profiles" / name).exists():
                data[name] = (INSTALLER_DIR / "profiles" / name).read_bytes()
            else:
                data[name] = ("synthetic-" + name).encode("utf-8")
        self.data = data
        self.payload = {name: base64.b64encode(value).decode() for name, value in data.items()}
        self.manifest = {"format": "NX1-PC42-R2", "payload": {
            name: {"bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
            for name, value in data.items()}}

    def test_exact_payload_is_materialized_without_executing_firmware(self):
        self.m.materialize(self.destination, self.payload, self.manifest)
        self.assertEqual({p.name for p in self.destination.iterdir()}, set(MEMBERS))
        self.assertEqual((self.destination / "core-new2036").read_bytes(), self.data["core-new2036"])

    def test_corruption_is_rejected_before_any_member_is_written(self):
        self.payload["core-new2036"] = base64.b64encode(b"corrupted").decode()
        with self.assertRaises(RuntimeError):
            self.m.materialize(self.destination, self.payload, self.manifest)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_extra_or_traversal_member_is_rejected(self):
        self.payload["../foreign"] = base64.b64encode(b"wrong").decode()
        with self.assertRaises(RuntimeError):
            self.m.materialize(self.destination, self.payload, self.manifest)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_existing_destination_member_is_not_overwritten(self):
        (self.destination / "pc42.py").write_bytes(b"user-content")
        with self.assertRaises(RuntimeError):
            self.m.materialize(self.destination, self.payload, self.manifest)
        self.assertEqual((self.destination / "pc42.py").read_bytes(), b"user-content")

    def test_confirmation_is_bound_to_both_device_and_current_core(self):
        self.m.confirm({"confirmed_serial": "device-1", "confirmed_core_sha256": "core-1"},
                       "device-1", "core-1")
        for serial, core in (("device-2", "core-1"), ("device-1", "core-2")):
            with self.assertRaises(RuntimeError):
                self.m.confirm({"confirmed_serial": "device-1", "confirmed_core_sha256": "core-1"},
                               serial, core)

    def test_payload_uses_two_complete_matching_profiles(self):
        self.m.materialize(self.destination, self.payload, self.manifest)
        for build, count in (("old2036", 88), ("new2036", 100)):
            profile = json.loads((self.destination / ("profile-" + build + ".json")).read_bytes())
            self.assertEqual(len(profile["baseline"]), count)
            self.assertIn("core", profile)
            self.assertIn("stock_core", profile)

    def test_custom_build_pair_is_accepted_and_incomplete_custom_is_rejected(self):
        extra = {"profile-custom.json": b'{"format":1}', "core-custom": b"custom-core"}
        for name, val in extra.items():
            self.payload[name] = base64.b64encode(val).decode()
            self.manifest["payload"][name] = {"bytes": len(val), "sha256": hashlib.sha256(val).hexdigest()}
        self.m.materialize(self.destination, self.payload, self.manifest)
        self.assertEqual((self.destination / "core-custom").read_bytes(), b"custom-core")

        # Incomplete custom pair (missing core-custom) must be rejected
        del self.payload["core-custom"]
        del self.manifest["payload"]["core-custom"]
        with tempfile.TemporaryDirectory() as d2:
            with self.assertRaises(RuntimeError):
                self.m.materialize(Path(d2), self.payload, self.manifest)


if __name__ == "__main__":
    unittest.main()
