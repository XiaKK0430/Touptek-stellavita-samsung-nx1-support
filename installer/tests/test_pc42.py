import importlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

INSTALLER_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(INSTALLER_DIR))
import test_portable37 as fixture


class Effects(fixture.Effects):
    boot = "original-boot"
    serial = "test-device"
    wall = 10000.0
    clock = 20.0
    timer = False
    reboots = 0
    timer_starts = 0
    running_verified = True

    def start_timer(self):
        self.timer = True
        self.timer_starts += 1

    def stop_timer(self):
        self.timer = False

    def timer_active(self):
        return self.timer

    def stop_capture(self):
        self.stopped = True

    def start_capture(self):
        self.stopped = False

    def verify_running(self, profile):
        if self.stopped or not self.running_verified:
            raise RuntimeError("Candidate is not verified running")

    def reboot(self):
        self.reboots += 1


class PCTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((INSTALLER_DIR / "pc42.py").exists(),
                        "The bounded computer installation guard is not implemented")
        self.m = importlib.import_module("pc42")
        temporary = tempfile.TemporaryDirectory(prefix="pc42-fixture-")
        self.addCleanup(temporary.cleanup)
        with patch.dict(os.environ, {"NX1_TEST_ROOT": temporary.name}):
            self.f = fixture.PortableTests()
            self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.root, self.bundle, self.profile = self.f.root, self.f.bundle, self.f.profile
        (self.bundle / "pc42.py").write_bytes(Path(self.m.__file__).read_bytes())
        self.fx = Effects()
        self.fx.stopped = False
        self.c = self.m.Guard(self.root, self.bundle, self.profile, self.fx)
        self.original = {name: self.m.fs.tree(self.root / path)
                         for name, path in self.m.portable.TARGETS.items()}

    def trial(self):
        self.c.arm()
        self.c.install()
        self.assertEqual(self.fx.reboots, 1)
        self.fx.boot = "trial-boot"
        self.fx.wall += 20
        self.fx.timer = False
        self.c.prepare()
        self.fx.stopped = False

    def restored(self):
        self.assertEqual({name: self.m.fs.tree(self.root / path)
                          for name, path in self.m.portable.TARGETS.items()}, self.original)
        self.assertTrue(all(not (self.root / p).exists() for p in self.m.hooks()))
        self.assertEqual(self.f.config.read_bytes(), b'{"private_setting":"leave untouched"}')
        self.assertEqual(self.f.photo.read_bytes(), b"unchanged user RAW")

    def test_arm_copies_inputs_and_backups_without_stopping_original(self):
        state = self.c.arm()
        self.assertEqual(state["phase"], "ARMED")
        self.assertFalse(self.fx.stopped)
        self.assertEqual(self.fx.reboots, 0)
        self.assertEqual((self.c.tx / "backups/core").read_bytes(), b"stock-core")
        self.assertFalse((self.root / self.m.portable.TX).exists())

    def test_complete_trial_and_expiry_restore_exact_original_objects(self):
        self.trial()
        self.assertEqual(self.c.status()["phase"], "TRIAL")
        self.assertTrue(self.fx.timer)
        self.c.restore()
        self.restored()
        self.assertEqual(self.fx.reboots, 2)
        self.c.restore()
        self.assertEqual(self.fx.reboots, 2)

    def test_explicit_commit_disarms_return_and_survives_later_boot(self):
        self.trial()
        self.c.commit()
        self.assertEqual(self.c.status()["phase"], "COMMITTED")
        self.assertFalse(self.fx.timer)
        self.assertTrue(all(not (self.root / p).exists() for p in self.m.hooks()))
        self.fx.boot = "later-normal-boot"
        self.fx.stopped = True
        self.c.prepare()
        self.assertEqual(self.c.status()["phase"], "COMMITTED")
        self.assertEqual(set(self.c.portable().positions(self.c.portable().status()).values()), {"candidate"})
        self.assertEqual(self.fx.reboots, 1)

    def test_return_timer_callback_never_undoes_a_committed_install(self):
        self.trial()
        self.c.commit()
        self.c.expire()
        self.assertEqual(self.c.status()["phase"], "COMMITTED")
        self.assertEqual(self.fx.reboots, 1)

    def test_explicit_restore_after_commit_is_available(self):
        self.trial()
        self.c.commit()
        self.c.restore()
        self.restored()
        self.assertEqual(self.fx.reboots, 2)

    def test_stale_arm_cannot_start_installation(self):
        self.c.arm()
        self.fx.wall += 121
        with self.assertRaises(RuntimeError):
            self.c.install()
        self.assertFalse((self.root / self.m.portable.TX).exists())
        self.assertFalse(self.fx.stopped)

    def test_timer_is_required_before_service_stop_or_install(self):
        self.c.arm()
        with patch.object(self.fx, "start_timer", return_value=None):
            with self.assertRaises(RuntimeError):
                self.c.install()
        self.assertFalse(self.fx.stopped)
        self.assertFalse((self.root / self.m.portable.TX).exists())

    def test_departure_budget_is_persistent_before_reboot_and_cannot_replay(self):
        self.c.arm()
        with patch.object(self.fx, "reboot", side_effect=fixture.PowerLoss):
            with self.assertRaises(fixture.PowerLoss):
                self.c.install()
        self.assertEqual(self.c.status()["reboots_requested"], 1)
        with self.assertRaises(RuntimeError):
            self.c.install()

    def test_partial_installer_exchange_recovers_before_next_boot_service_start(self):
        self.c.arm()
        real = self.m.fs.exchange
        def crash(a, b):
            real(a, b)
            raise fixture.PowerLoss()
        with patch.object(self.m.fs, "exchange", side_effect=crash):
            with self.assertRaises(fixture.PowerLoss):
                self.c.install()
        self.fx.boot = "recovery-boot"
        self.fx.stopped = True
        self.c.prepare()
        self.restored()
        self.assertEqual(self.fx.reboots, 0)

    def test_partial_return_recovers_without_an_extra_requested_reboot(self):
        self.trial()
        real = self.m.fs.exchange
        def crash(a, b):
            real(a, b)
            raise fixture.PowerLoss()
        with patch.object(self.m.fs, "exchange", side_effect=crash):
            with self.assertRaises(fixture.PowerLoss):
                self.c.restore()
        self.fx.boot = "recovery-boot"
        self.fx.stopped = True
        self.c.prepare()
        self.restored()
        self.assertEqual(self.fx.reboots, 1)

    def test_trial_boot_reentry_does_not_extend_deadline(self):
        self.trial()
        deadline = self.c.status()["deadline"]
        starts = self.fx.timer_starts
        self.fx.clock += 100
        self.c.prepare()
        self.assertEqual(self.c.status()["deadline"], deadline)
        self.assertEqual(self.fx.timer_starts, starts)

    def test_unexpected_second_boot_returns_instead_of_rearming_trial(self):
        self.trial()
        self.fx.boot = "unexpected-boot"
        self.fx.stopped = True
        self.c.prepare()
        self.restored()
        self.assertEqual(self.fx.reboots, 1)

    def test_expired_or_nonrunning_candidate_cannot_be_committed(self):
        self.trial()
        self.fx.running_verified = False
        with self.assertRaises(RuntimeError):
            self.c.commit()
        self.fx.running_verified = True
        self.fx.clock = self.c.status()["deadline"]
        with self.assertRaises(RuntimeError):
            self.c.commit()
        self.assertEqual(self.c.status()["phase"], "TRIAL")

    def test_modified_runtime_refuses_without_changing_programs(self):
        self.c.arm()
        (self.c.tx / "pc42.py").write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            self.c.install()
        self.assertFalse(self.fx.stopped)

    def test_foreign_hooks_refuse_before_creating_guard(self):
        p = self.root / next(iter(self.m.hooks()))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"foreign")
        with self.assertRaises(RuntimeError):
            self.c.arm()
        self.assertFalse(self.c.tx.exists())

    def test_unknown_rollback_object_is_not_overwritten(self):
        self.trial()
        (self.root / self.m.portable.TX / "slots/core").write_bytes(b"foreign")
        with self.assertRaises(RuntimeError):
            self.c.restore()
        self.assertEqual((self.root / self.m.portable.TARGETS["core"]).read_bytes(), b"candidate-core")

    def test_different_device_or_unowned_boot_never_activates(self):
        self.c.arm()
        self.fx.serial = "other-device"
        with self.assertRaises(RuntimeError):
            self.c.install()
        self.fx.serial = "test-device"
        self.fx.boot = "unrequested-boot"
        self.fx.stopped = True
        self.c.prepare()
        self.restored()
        self.assertEqual(self.fx.reboots, 0)

    def test_dispatched_install_waits_for_the_stage_process_to_release_its_lock(self):
        import fcntl
        import sys
        class CheckedLock(BaseException):
            pass
        fd = os.open(self.root / "owned-lock", os.O_CREAT | os.O_RDWR, 0o600)
        def check_lock(actual_fd, flags):
            self.assertEqual(actual_fd, fd)
            self.assertEqual(flags, fcntl.LOCK_EX,
                             "A newly dispatched install must wait, not fail while stage still holds the lock")
            raise CheckedLock()
        with patch.object(self.m, "HERE", self.bundle), \
             patch.object(self.m, "NativeEffects", return_value=self.fx), \
             patch.object(self.m.os, "open", return_value=fd), \
             patch.object(fcntl, "flock", side_effect=check_lock), \
             patch.object(sys, "argv", ["pc42.py", "install"]):
            with self.assertRaises(CheckedLock):
                self.m.main()

    def test_new_boot_has_return_timer_before_candidate_checks_can_fail(self):
        self.c.arm()
        self.c.install()
        self.fx.boot = "trial-boot"
        self.fx.wall += 10
        self.fx.timer = False
        with patch.object(self.c, "candidate", side_effect=RuntimeError("admission failed")):
            with self.assertRaises(RuntimeError):
                self.c.prepare()
        self.assertTrue(self.fx.timer, "Failed boot admission must not strand an unprotected candidate")

    def test_prepare_failure_schedules_return_even_when_timer_start_fails(self):
        unit = self.m.hooks()["etc/systemd/system/" + self.m.PREPARE]
        self.assertIn(("OnFailure=" + self.m.RETURN + "\n").encode(), unit)

    def test_wall_clock_change_cannot_extend_the_same_boot_arm_lease(self):
        self.c.arm()
        self.fx.clock += 121
        with self.assertRaises(RuntimeError):
            self.c.install()
        self.assertFalse(self.fx.stopped)


if __name__ == "__main__":
    unittest.main()
