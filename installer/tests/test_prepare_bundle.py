import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

INSTALLER_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(INSTALLER_DIR))
import prepare_bundle as pb


class PrepareBundleTests(unittest.TestCase):
    def test_unknown_init_script_is_rejected(self):
        with self.assertRaises(ValueError):
            pb.patch_init_script(b"#!/bin/sh\necho unexpected\n")

    def test_build_package_tgz_excludes_stock_ptp2_and_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drivers = root / "drivers"
            camlibs = root / "camlibs"
            drivers.mkdir()
            camlibs.mkdir()
            (drivers / "ptp2-nx1.so").write_bytes(b"nx1-backend")
            (drivers / "nx1-only.so").write_bytes(b"nx1-adapter")
            (drivers / "stock-ptp.so").write_bytes(b"stock-adapter")
            (camlibs / "ptp2.so").write_bytes(b"should-be-excluded")
            (camlibs / "canon.so").write_bytes(b"canon-driver")
            a1, m1 = pb.build_package_tgz(drivers, camlibs)
            a2, m2 = pb.build_package_tgz(drivers, camlibs)
            self.assertEqual(a1, a2)
            self.assertEqual(m1, m2)
            names = [m["member"] for m in m1]
            self.assertEqual(names, [
                "opt/stellavita-nx1/backends/ptp2-nx1.so",
                "opt/stellavita-nx1/camlibs/canon.so",
                "opt/stellavita-nx1/camlibs/nx1-only.so",
                "opt/stellavita-nx1/camlibs/stock-ptp.so",
            ])


if __name__ == "__main__":
    unittest.main()
