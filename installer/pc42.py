"""Bounded computer-install lifecycle around the unchanged exact-build R2 installer."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fs37 as fs
import portable37 as portable

TX = "var/lib/stellavita-nx1-pc42"
NAME = "stellavita-nx1-pc42"
PREPARE = NAME + "-prepare.service"
INSTALL = NAME + "-install.service"
RETURN = NAME + "-return.service"
TIMER = NAME + "-expiry.timer"
INPUTS = ("pc42.py", "portable37.py", "fs37.py", "profile.json", "core", "init", "package.tgz")
need = fs.need


def hooks():
    dependency = ("[Unit]\nRequires=" + PREPARE + "\nAfter=" + PREPARE + "\n").encode()
    result = {"etc/systemd/system/" + name + ".d/70-nx1-pc42.conf": dependency
              for name in ("as.service", "rc-local.service")}
    command = "/usr/bin/python3 -I -B /" + TX + "/pc42.py "
    result["etc/systemd/system/" + PREPARE] = (
        "[Unit]\nDescription=NX1 PC installation boot gate\nAfter=local-fs.target\n"
        "Before=as.service rc-local.service stellavita-nx1-recovery.service\nOnFailure=" + RETURN + "\n\n"
        "[Service]\nType=oneshot\nTimeoutStartSec=120\nExecStart=" + command + "prepare\n").encode()
    result["etc/systemd/system/" + INSTALL] = (
        "[Unit]\nDescription=Bounded NX1 computer installation\nOnFailure=" + RETURN +
        "\n\n[Service]\nType=oneshot\nTimeoutStartSec=180\nExecStart=" + command + "install\n").encode()
    result["etc/systemd/system/" + RETURN] = (
        "[Unit]\nDescription=Return unconfirmed NX1 PC installation\nAfter=" + PREPARE +
        "\n\n[Service]\nType=oneshot\nTimeoutStartSec=120\nExecStart=" + command + "expire\n").encode()
    result["etc/systemd/system/" + TIMER] = (
        "[Unit]\nDescription=NX1 PC installation ten-minute return deadline\n\n"
        "[Timer]\nOnActiveSec=600s\nAccuracySec=1s\nUnit=" + RETURN + "\n").encode()
    return result


class Guard:
    def __init__(self, root, bundle, profile, effects):
        self.root, self.bundle, self.profile, self.fx = Path(root), Path(bundle), profile, effects
        need(self.root.is_absolute() and self.root.resolve() == self.root, "Noncanonical root")
        self.tx = self.root / TX
        self.record = self.tx / "record.json"

    def portable(self):
        return portable.Installer(self.root, self.tx if self.record.exists() else self.bundle,
                                  self.profile, self.fx)

    def arm(self):
        need(not os.path.lexists(self.tx), "An existing PC transaction cannot be rearmed")
        need(not os.path.lexists(self.root / portable.TX), "Existing NX1 installation requires its own status/restore")
        need(not os.path.lexists(self.root / "home/pi/init.sh"), "Pending first-boot installer")
        for relative in hooks():
            need(not os.path.lexists(self.root / relative), "Foreign PC recovery hook")
        need(self.portable().check()["phase"] == "ELIGIBLE", "Not at an eligible original build")
        for name in INPUTS:
            fs.identity(self.bundle / name)
        need(json.loads((self.bundle / "profile.json").read_bytes()) == self.profile, "Profile mismatch")
        fs.mkdir_synced(self.tx, exist_ok=False)
        fs.mkdir_synced(self.tx / "backups")
        originals = {}
        for name in ("core", "init"):
            path = self.root / portable.TARGETS[name]
            originals[name] = fs.tree(path)
            fs.write_new(self.tx / "backups" / name, path.read_bytes())
            need(fs.tree(path) == originals[name], "Original changed during backup")
        for name in INPUTS:
            fs.write_new(self.tx / name, (self.bundle / name).read_bytes())
        state = {"phase": "ARMED", "serial": self.fx.serial, "stage_boot": self.fx.boot,
                 "arm_expires": self.fx.wall + 120, "arm_clock_expires": self.fx.clock + 120,
                 "reboots_requested": 0,
                 "capture_stop_started": False, "originals": originals,
                 "inputs": {name: fs.tree(self.tx / name) for name in INPUTS},
                 "backups": {name: fs.tree(self.tx / "backups" / name) for name in originals}}
        fs.record(self.record, state)
        for relative, blob in hooks().items():
            path = self.root / relative
            fs.mkdir_synced(path.parent, 0o755)
            fs.write_new(path, blob, 0o644)
        self.fx.reload()
        return state

    def status(self):
        state = json.loads(self.record.read_bytes())
        need(state["phase"] in ("ARMED", "INSTALLING", "BOOT_PENDING", "TRIAL",
                                "COMMITTED", "RETURNING", "RESTORED"), "Unknown PC phase")
        need(state["serial"] == self.fx.serial, "Different target device")
        need(type(state["reboots_requested"]) is int and 0 <= state["reboots_requested"] <= 2,
             "Invalid reboot budget")
        need(set(state["inputs"]) == set(INPUTS), "Incomplete input binding")
        for name, expected in state["inputs"].items():
            need(fs.tree(self.tx / name) == expected, "Changed PC runtime/input: " + name)
        need(json.loads((self.tx / "profile.json").read_bytes()) == self.profile, "Changed profile")
        for name, expected in state["backups"].items():
            need(fs.tree(self.tx / "backups" / name) == expected, "Changed byte backup")
        return state

    def check_hooks(self, allow_missing=False):
        for relative, blob in hooks().items():
            path = self.root / relative
            if allow_missing and not os.path.lexists(path):
                continue
            fs.identity(path)
            need(path.read_bytes() == blob, "Changed PC recovery hook")

    def cleanup(self):
        self.check_hooks(allow_missing=True)
        self.fx.stop_timer()
        for relative in hooks():
            path = self.root / relative
            if path.exists():
                path.unlink()
                fs.sync(path.parent)
        self.fx.reload()

    def originals(self, state):
        for name, expected in state["originals"].items():
            need(fs.tree(self.root / portable.TARGETS[name]) == expected, "Original object not restored")
        self.portable().dependencies()

    def candidate(self):
        installer = self.portable()
        state = installer.status()
        need(state["phase"] == "INSTALLED", "Installer has not completed")
        installer.unchanged(state)
        need(set(installer.positions(state).values()) == {"candidate"}, "Candidate objects changed")

    def install(self):
        state = self.status()
        need(state["phase"] == "ARMED" and self.fx.boot == state["stage_boot"] and
             state["reboots_requested"] == 0 and self.fx.wall <= state["arm_expires"] and
             self.fx.clock <= state["arm_clock_expires"],
             "Installation authority is stale or consumed")
        need(not os.path.lexists(self.root / "home/pi/init.sh"), "Pending first-boot installer")
        self.check_hooks()
        self.originals(state)
        self.fx.start_timer()
        need(self.fx.timer_active(), "Return timer is not active; service will not be stopped")
        state.update(phase="INSTALLING", capture_stop_started=True)
        fs.record(self.record, state)
        try:
            self.fx.stop_capture()
            self.portable().install()
            self.candidate()
            state.update(phase="BOOT_PENDING", reboots_requested=1,
                         issued_wall=self.fx.wall, activation_expires=self.fx.wall + 120)
            fs.record(self.record, state)
            self.fx.reboot()
        except Exception:
            self.restore()
            raise
        return state

    def prepare(self):
        state = self.status()
        if state["phase"] == "COMMITTED":
            self.candidate()
            self.cleanup()
            return state
        if state["phase"] == "RESTORED":
            self.originals(state)
            self.cleanup()
            return state
        if state["phase"] == "ARMED" and self.fx.boot == state["stage_boot"]:
            return state
        if (state["phase"] == "BOOT_PENDING" and self.fx.boot != state["stage_boot"] and
                state["reboots_requested"] == 1 and
                state["issued_wall"] - 5 <= self.fx.wall <= state["activation_expires"]):
            state.update(phase="TRIAL", trial_boot=self.fx.boot, deadline=self.fx.clock + 600)
            fs.record(self.record, state)
            self.fx.start_timer()
            need(self.fx.timer_active(), "Trial return timer is inactive")
            self.fx.require_stopped()
            self.candidate()
            return state
        if (state["phase"] == "TRIAL" and self.fx.boot == state["trial_boot"]
                and self.fx.clock < state["deadline"] and self.fx.timer_active()):
            self.candidate()
            return state
        return self.restore(at_boot=True)

    def commit(self):
        state = self.status()
        need(state["phase"] == "TRIAL" and self.fx.boot == state["trial_boot"] and
             self.fx.clock < state["deadline"] and self.fx.timer_active(), "No live bounded trial to commit")
        self.check_hooks()
        self.candidate()
        self.fx.verify_running(self.profile)
        need(self.fx.clock < state["deadline"], "Trial expired during verification")
        state.update(phase="COMMITTED", committed_boot=self.fx.boot)
        fs.record(self.record, state)
        self.cleanup()
        return state

    def expire(self):
        state = self.status()
        if state["phase"] == "COMMITTED":
            self.candidate()
            self.cleanup()
            return state
        return self.restore()

    def restore(self, at_boot=False):
        state = self.status()
        if state["phase"] == "RESTORED":
            self.originals(state)
            self.cleanup()
            return state
        installer = self.portable()
        installed = installer.record.exists()
        if installed:
            installer.positions(installer.status())
        else:
            need(not os.path.lexists(installer.tx), "Unrecognized incomplete installer directory")
            self.originals(state)
        if at_boot:
            self.fx.require_stopped()
        elif installed or state["capture_stop_started"]:
            self.fx.stop_capture()
        state["phase"] = "RETURNING"
        fs.record(self.record, state)
        if installed:
            installer.restore()
        self.originals(state)
        state["phase"] = "RESTORED"
        fs.record(self.record, state)
        self.cleanup()
        if not at_boot:
            if state["reboots_requested"] == 1:
                state["reboots_requested"] = 2
                fs.record(self.record, state)
                self.fx.reboot()
            elif state["capture_stop_started"]:
                self.fx.start_capture()
        return state


class NativeEffects(portable.NativeEffects):
    @property
    def serial(self):
        value = Path("/proc/device-tree/serial-number").read_bytes().rstrip(b"\0").decode("ascii")
        need(value and all(c in "0123456789abcdef" for c in value), "Missing physical device identity")
        return value

    @property
    def boot(self):
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()

    @property
    def wall(self):
        return time.time()

    @property
    def clock(self):
        return time.monotonic()

    def command(self, *args):
        return subprocess.run(["/bin/systemctl", *args], check=True, capture_output=True,
                              text=True, timeout=45).stdout.strip()

    def stop_capture(self):
        self.command("stop", "as.service")
        self.require_stopped()

    def start_capture(self):
        self.command("start", "as.service")

    def start_timer(self):
        self.command("start", TIMER)

    def stop_timer(self):
        if Path("/etc/systemd/system", TIMER).exists():
            self.command("stop", TIMER)

    def timer_active(self):
        return self.command("show", TIMER, "--property=ActiveState", "--value") == "active"

    def verify_running(self, profile):
        expected = {"/" + portable.TARGETS["core"]: profile["core"],
                    "/" + portable.DAEMON: profile["daemon"]}
        found = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                path = os.readlink(entry / "exe")
                if path not in expected:
                    continue
                active, running = Path(path).stat(), (entry / "exe").stat()
                need((active.st_dev, active.st_ino) == (running.st_dev, running.st_ino),
                     "Running executable is not the active object")
                fs.pin(entry / "exe", expected[path])
                found.append(path)
            except FileNotFoundError:
                continue
        need(sorted(found) == sorted(expected), "Expected candidate Core/official daemon pair is not running")

    def reboot(self):
        print(json.dumps({"ordinary_reboot_requested": True}), flush=True)
        self.command("reboot")


def main():
    import fcntl
    import stat
    operations = ("stage", "install", "prepare", "status", "commit", "restore", "expire")
    need(len(sys.argv) == 2 and sys.argv[1] in operations, "Unknown PC operation")
    action = sys.argv[1]
    fx = NativeEffects()
    profile = json.loads((HERE / "profile.json").read_bytes())
    fd = os.open("/run/lock/stellavita-nx1-pc42.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        need(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1, "Untrusted PC lock")
        flags = fcntl.LOCK_EX if action in ("install", "prepare", "expire") else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(fd, flags)
        guard = Guard(Path("/"), HERE, profile, fx)
        state = guard.arm() if action == "stage" else getattr(guard, action)()
        if action == "stage":
            fx.command("start", "--no-block", INSTALL)
        print(json.dumps({"phase": state["phase"], "reboots_requested": state["reboots_requested"],
                          "boot": fx.boot, "trial_boot": state.get("trial_boot"),
                          "deadline": state.get("deadline"), "monotonic": fx.clock,
                          "serial": fx.serial}), flush=True)
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
