"""Owned Linux filesystem tests. No system commands, devices or network calls."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent


def pin(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class Effects:
    def __init__(self):
        self.stopped = True
        self.calls = []

    def require_stopped(self, *args):
        if not self.stopped:
            raise RuntimeError("Capture services are still running")

    def reload(self):
        self.calls.append("reload")


class PowerLoss(BaseException):
    pass


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((HERE / "portable37.py").exists(), "Portable installer is not implemented")
        spec = importlib.util.spec_from_file_location("portable37", HERE / "portable37.py")
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)
        base = Path(os.environ["NX1_TEST_ROOT"])
        self.temp = tempfile.TemporaryDirectory(dir=base, prefix="portable37-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "root"
        self.root.mkdir()
        self.bundle = Path(self.temp.name) / "bundle"
        self.bundle.mkdir()
        self.original = {}
        for key, relative in dict(self.m.TARGETS, daemon=self.m.DAEMON, service=self.m.SERVICE).items():
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if key == "package":
                target.mkdir()
            else:
                data = ("stock-" + key).encode()
                target.write_bytes(data)
                target.chmod(0o755 if key != "service" else 0o644)
                self.original[key] = pin(data)
        self.config = self.root / "home/pi/.as/config/settings.json"
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(b'{"private_setting":"leave untouched"}')
        self.photo = self.root / "home/pi/AstroStation/dslr/image/old.SRW"
        self.photo.parent.mkdir(parents=True)
        self.photo.write_bytes(b"unchanged user RAW")
        (self.bundle / "core").write_bytes(b"candidate-core")
        (self.bundle / "init").write_bytes(b"candidate-init")
        data = b"qualified-camlib"
        member = "opt/stellavita-nx1/backends/ptp2-nx1.so"
        with tarfile.open(self.bundle / "package.tgz", "w:gz") as archive:
            info = tarfile.TarInfo(member)
            info.size = len(data)
            info.mode = 0o600
            info.mtime = info.uid = info.gid = 0
            archive.addfile(info, io.BytesIO(data))
        members = [dict(pin(data), member=member, metadata={
            "uid": 0, "gid": 0, "mode": 0o600, "mtime": 0, "linkname": "", "uname": "", "gname": ""})]
        self.profile = {
            "format": 1, "release": "NX1-R1", "architecture": "armv7l",
            "stock_core": self.original["core"], "stock_init": self.original["init"],
            "daemon": self.original["daemon"], "service": self.original["service"],
            "core": pin(b"candidate-core"), "init": pin(b"candidate-init"),
            "archive": pin((self.bundle / "package.tgz").read_bytes()), "members": members, "baseline": []}
        (self.bundle / "profile.json").write_text(json.dumps(self.profile))
        for name in ("portable37.py", "fs37.py"):
            (self.bundle / name).write_bytes((HERE / name).read_bytes())
        self.fx = Effects()
        self.install = self.m.Installer(self.root, self.bundle, self.profile, self.fx)

    def test_install_then_restore_exact_original_object_identities(self):
        before = {k: self.m.fs.tree(self.root / p) for k, p in self.m.TARGETS.items()}
        result = self.install.install()
        self.assertEqual(result["phase"], "INSTALLED")
        self.assertEqual((self.root / self.m.TARGETS["core"]).read_bytes(), b"candidate-core")
        self.assertEqual((self.root / self.m.TARGETS["init"]).read_bytes(), b"candidate-init")
        self.assertEqual(self.install.restore()["phase"], "RESTORED")
        self.assertEqual({k: self.m.fs.tree(self.root / p) for k, p in self.m.TARGETS.items()}, before)

    def test_other_box_identity_does_not_appear_in_installer_profile(self):
        data = json.dumps(self.profile)
        for word in ("serial", "nonce", "boot", "inode", "WiFi", "ssh"):
            self.assertNotIn(word, data)
        self.assertEqual(self.install.install()["phase"], "INSTALLED")

    def test_config_photos_and_daemon_unchanged(self):
        before = {p: (p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns)
                  for p in (self.config, self.photo, self.root / self.m.DAEMON)}
        self.install.install()
        self.assertEqual({p: (p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns) for p in before}, before)

    def test_same_version_label_but_changed_Core_refused_before_staging(self):
        (self.root / self.m.TARGETS["core"]).write_bytes(b"other 2.0.36 build")
        with self.assertRaises(RuntimeError):
            self.install.install()
        self.assertFalse((self.root / self.m.TX).exists())
        self.assertEqual((self.root / self.m.TARGETS["init"]).read_bytes(), b"stock-init")
        self.assertEqual(self.fx.calls, [])

    def test_busy_capture_process_refuses_before_staging(self):
        self.fx.stopped = False
        with self.assertRaises(RuntimeError):
            self.install.install()
        self.assertFalse((self.root / self.m.TX).exists())

    def test_readonly_eligibility_check_does_not_stop_services_or_write(self):
        self.fx.stopped = False
        self.assertTrue(callable(getattr(self.install, "check", None)), "Read-only eligibility check is missing")
        result = self.install.check()
        self.assertEqual(result["phase"], "ELIGIBLE")
        self.assertFalse((self.root / self.m.TX).exists())
        self.assertEqual(self.fx.calls, [])

    def test_existing_experimental_transaction_is_not_adopted(self):
        old = self.root / "var/lib/nx1-reversible-sensor2036"
        old.mkdir(parents=True)
        with self.assertRaises(RuntimeError):
            self.install.install()
        self.assertFalse((self.root / self.m.TX).exists())

    def test_modified_dependency_refuses_before_staging(self):
        self.profile["baseline"] = [{"path": "/usr/lib/important.so", **pin(b"expected")}]
        path = self.root / "usr/lib/important.so"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            self.install.install()
        self.assertFalse((self.root / self.m.TX).exists())

    def test_repeated_install_is_idempotent_and_preserves_backups(self):
        self.install.install()
        before = self.m.fs.tree(self.root / self.m.TX / "slots")
        self.assertEqual(self.install.install()["phase"], "INSTALLED")
        self.assertEqual(self.m.fs.tree(self.root / self.m.TX / "slots"), before)

    def test_power_loss_after_each_exchange_is_recovered_before_next_start(self):
        original = self.m.fs.exchange
        for cutoff in (1, 2, 3):
            with self.subTest(cutoff=cutoff):
                # Each interrupted install is recovered to the same original objects before the next run.
                before = {k: self.m.fs.tree(self.root / p) for k, p in self.m.TARGETS.items()}
                calls = 0
                def crash_after_exchange(a, b):
                    nonlocal calls
                    original(a, b)
                    calls += 1
                    if calls == cutoff:
                        raise PowerLoss()
                with patch.object(self.m.fs, "exchange", crash_after_exchange):
                    with self.assertRaises(PowerLoss):
                        self.install.install()
                state = self.install.recover()
                self.assertEqual(state["phase"], "RESTORED")
                self.assertEqual({k: self.m.fs.tree(self.root / p) for k, p in self.m.TARGETS.items()}, before)

    def test_unknown_active_object_blocks_restore_instead_of_overwriting(self):
        self.install.install()
        (self.root / self.m.TARGETS["core"]).write_bytes(b"unrelated later update")
        with self.assertRaises(RuntimeError):
            self.install.restore()
        self.assertEqual((self.root / self.m.TARGETS["core"]).read_bytes(), b"unrelated later update")

    def test_symlink_target_refused(self):
        core = self.root / self.m.TARGETS["core"]
        other = core.with_name("other")
        core.rename(other)
        core.symlink_to(other)
        with self.assertRaises(RuntimeError):
            self.install.install()
        self.assertFalse((self.root / self.m.TX).exists())

    def test_added_archive_member_refused_even_after_new_archive_digest(self):
        source = self.bundle / "package.tgz"
        original = source.read_bytes()
        with tarfile.open(fileobj=io.BytesIO(original), mode="r:gz") as old:
            with tarfile.open(source, "w:gz") as new:
                for entry in old.getmembers():
                    new.addfile(entry, old.extractfile(entry))
                member = tarfile.TarInfo("opt/stellavita-nx1/unexpected")
                member.size = 1
                new.addfile(member, io.BytesIO(b"x"))
        self.profile["archive"] = pin(source.read_bytes())
        with self.assertRaises(RuntimeError):
            self.install.install()
        self.assertEqual((self.root / self.m.TARGETS["core"]).read_bytes(), b"stock-core")

    def test_same_version_changed_daemon_or_service_is_not_implicitly_supported(self):
        for relative in (self.m.DAEMON, self.m.SERVICE):
            with self.subTest(path=relative):
                target = self.root / relative
                original = target.read_bytes()
                target.write_bytes(original + b"-other-2.0.36")
                with self.assertRaises(RuntimeError):
                    self.install.check()
                self.assertFalse((self.root / self.m.TX).exists())
                target.write_bytes(original)

    def test_power_loss_while_writing_hooks_leaves_originals_recoverable(self):
        before = {k: self.m.fs.tree(self.root / p) for k, p in self.m.TARGETS.items()}
        original = self.m.fs.write_new
        def interrupted_hook(path, *args, **kwargs):
            original(path, *args, **kwargs)
            if str(path).endswith(self.m.DROPINS[0]):
                raise PowerLoss()
        with patch.object(self.m.fs, "write_new", interrupted_hook):
            with self.assertRaises(PowerLoss):
                self.install.install()
        self.assertEqual({k: self.m.fs.tree(self.root / p) for k, p in self.m.TARGETS.items()}, before)
        self.assertEqual(self.install.recover()["phase"], "RESTORED")
        self.assertFalse(any((self.root / p).exists() for p in self.m.hooks()))

    def test_durable_commit_before_hook_cleanup_is_recovered_as_installed(self):
        original = self.m.fs.record
        def interrupted_commit(path, value):
            original(path, value)
            if value["phase"] == "INSTALLED":
                raise PowerLoss()
        with patch.object(self.m.fs, "record", interrupted_commit):
            with self.assertRaises(PowerLoss):
                self.install.install()
        self.assertEqual(self.install.recover()["phase"], "INSTALLED")
        self.assertFalse(any((self.root / p).exists() for p in self.m.hooks()))
        self.assertEqual((self.root / self.m.TARGETS["core"]).read_bytes(), b"candidate-core")

    def test_foreign_recovery_hook_is_never_overwritten(self):
        hook = self.root / self.m.UNIT
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_bytes(b"foreign unit")
        with self.assertRaises(RuntimeError):
            self.install.check()
        self.assertEqual(hook.read_bytes(), b"foreign unit")
        self.assertFalse((self.root / self.m.TX).exists())

    def test_modified_persisted_installer_refuses_recovery(self):
        self.install.install()
        runtime = self.root / self.m.TX / "portable37.py"
        runtime.write_bytes(runtime.read_bytes() + b"\n# changed\n")
        with self.assertRaises(RuntimeError):
            self.install.recover()

    def test_missing_package_directory_is_supported_without_touching_configuration(self):
        (self.root / self.m.TARGETS["package"]).rmdir()
        self.assertEqual(self.install.check()["phase"], "ELIGIBLE")
        self.assertEqual(self.install.install()["phase"], "INSTALLED")
        self.assertEqual(self.install.restore()["phase"], "RESTORED")
        # The managed empty placeholder is retained for object-identity checked reinstallation.
        self.assertEqual(list((self.root / self.m.TARGETS["package"]).iterdir()), [])
        self.assertEqual(self.install.install()["phase"], "INSTALLED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
