"""Portable exact-build installer; user configuration and images are never installation inputs."""
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fs37 as fs

TX = "var/lib/stellavita-nx1-update"
TARGETS = {"package": "opt/stellavita-nx1", "init": "etc/init.d/as",
           "core": "usr/local/astrostation/bin/as_core"}
DAEMON = "usr/local/astrostation/bin/as_daemon"
SERVICE = "etc/systemd/system/as.service"
RECEIPT = "usr/local/astrostation/bin/as_upgrade.check"
RUNTIME = ("portable37.py", "fs37.py", "profile.json")
UNIT = "etc/systemd/system/stellavita-nx1-recovery.service"
DROPINS = ("etc/systemd/system/as.service.d/68-nx1-sd-recovery.conf",
           "etc/systemd/system/rc-local.service.d/68-nx1-sd-recovery.conf")
need = fs.need


def profile_digest(value):
    return fs.sha(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def hooks():
    dependency = "[Unit]\nRequires=stellavita-nx1-recovery.service\nAfter=stellavita-nx1-recovery.service\n"
    result = {path: dependency.encode() for path in DROPINS}
    result[UNIT] = (
        "[Unit]\nDescription=Recover an interrupted NX1 SD update before capture services start\n"
        "After=local-fs.target\nBefore=as.service rc-local.service\n\n"
        "[Service]\nType=oneshot\nTimeoutStartSec=120\n"
        "ExecStart=/usr/bin/python3 -I -B /" + TX + "/portable37.py recover\n").encode()
    return result


class Installer:
    def __init__(self, root, bundle, profile, effects):
        self.root, self.bundle = Path(root), Path(bundle)
        self.profile, self.fx = profile, effects
        need(self.root.is_absolute() and self.root.resolve() == self.root, "Noncanonical installation root")
        self.tx = self.root / TX
        self.record = self.tx / "record.json"

    def status(self):
        state = json.loads(self.record.read_bytes())
        need(state["profile_sha256"] == profile_digest(self.profile), "Different installation profile")
        for name, expected in state["runtime"].items():
            need(fs.tree(self.tx / name) == expected, "Installer runtime changed: " + name)
        return state

    def dependencies(self):
        for key, relative in (("daemon", DAEMON), ("service", SERVICE)):
            fs.pin(self.root / relative, self.profile[key])
            fs.identity(self.root / relative)
        for row in self.profile["baseline"]:
            fs.pin(self.root / row["path"].lstrip("/"), row)

    def check(self):
        need(not os.path.lexists(self.tx) or self.record.is_file(), "Incomplete or foreign installation directory")
        if self.record.exists():
            state = self.status()
            if state["phase"] == "INSTALLED":
                self.unchanged(state)
                need(set(self.positions(state).values()) == {"candidate"}, "Installed objects changed")
                return {"phase": "ALREADY_INSTALLED"}
            need(state["phase"] == "RESTORED", "Interrupted installation must recover first")
        self.dependencies()
        for name, key in (("core", "stock_core"), ("init", "stock_init")):
            path = self.root / TARGETS[name]
            fs.identity(path)
            fs.pin(path, self.profile[key])
        for name in ("core", "init"):
            fs.pin(self.bundle / name, self.profile[name])
        fs.pin(self.bundle / "package.tgz", self.profile["archive"])
        for name in RUNTIME:
            fs.identity(self.bundle / name)
        var = self.root / "var/lib"
        if var.exists():
            need(not any(p.name.startswith(("nx1-reversible", "nx1-cold")) for p in var.iterdir()),
                 "An experimental NX1 transaction exists; do not overwrite its rollback identities")
        package = self.root / TARGETS["package"]
        if os.path.lexists(package):
            fs.identity(package)
            need(package.is_dir() and not list(package.iterdir()), "Existing NX1 package is not empty")
        for relative in hooks():
            need(not os.path.lexists(self.root / relative), "Existing recovery hook: " + relative)
        return {"phase": "ELIGIBLE"}

    def preflight(self):
        self.fx.require_stopped()
        self.check()

    def stage(self):
        self.preflight()
        fs.mkdir_synced(self.tx.parent)
        stage = Path(tempfile.mkdtemp(prefix=".nx1-sd-stage-", dir=str(self.tx.parent)))
        fs.sync(stage.parent)
        fs.mkdir_synced(stage / "slots")
        package = self.root / TARGETS["package"]
        fs.mkdir_synced(package, 0o755)
        originals = {name: fs.tree(self.root / relative) for name, relative in TARGETS.items()}
        for name in ("core", "init"):
            owner = originals[name]["identity"]
            fs.write_new(stage / "slots" / name, fs.pin(self.bundle / name, self.profile[name]),
                         owner["mode"], owner)
        fs.mkdir_synced(stage / "slots/package", 0o755)
        fs.extract_package(self.bundle / "package.tgz", stage / "slots/package", self.profile)
        for name in RUNTIME:
            fs.write_new(stage / name, (self.bundle / name).read_bytes())
        state = {"format": 1, "phase": "STAGED", "profile_sha256": profile_digest(self.profile),
                 "runtime": {name: fs.tree(stage / name) for name in RUNTIME},
                 "pairs": {name: {"original": originals[name], "candidate": fs.tree(stage / "slots" / name)}
                           for name in TARGETS},
                 "unchanged": {relative: fs.tree(self.root / relative) for relative in (DAEMON, SERVICE)}}
        for name, relative in TARGETS.items():
            need(fs.tree(self.root / relative) == originals[name], "Target changed during staging")
            need(originals[name]["identity"]["dev"] == state["pairs"][name]["candidate"]["identity"]["dev"],
                 "Cross-filesystem installation is not supported")
        fs.record(stage / "record.json", state)
        need(not os.path.lexists(self.tx), "Installation appeared concurrently")
        os.rename(stage, self.tx)
        fs.sync(self.tx.parent)
        return state

    def positions(self, state):
        positions = {}
        for name, relative in TARGETS.items():
            active, slot = fs.tree(self.root / relative), fs.tree(self.tx / "slots" / name)
            pair = state["pairs"][name]
            if active == pair["original"] and slot == pair["candidate"]:
                positions[name] = "original"
            elif active == pair["candidate"] and slot == pair["original"]:
                positions[name] = "candidate"
            else:
                raise fs.Refusal("Unknown active/backup object: " + name)
        return positions

    def unchanged(self, state):
        self.dependencies()
        for relative, expected in state["unchanged"].items():
            need(fs.tree(self.root / relative) == expected, "Preserved runtime changed: " + relative)

    def set_hooks(self, enabled):
        for relative, blob in hooks().items():
            path = self.root / relative
            if path.exists():
                fs.identity(path)
                need(path.read_bytes() == blob, "Foreign recovery hook")
                if not enabled:
                    path.unlink()
                    fs.sync(path.parent)
            elif enabled:
                fs.mkdir_synced(path.parent, 0o755)
                fs.write_new(path, blob, 0o644)
            else:
                need(not os.path.lexists(path), "Dangling recovery-hook symlink")
        self.fx.reload()

    def install(self):
        if self.record.exists():
            state = self.status()
            if state["phase"] == "INSTALLED":
                self.unchanged(state)
                need(set(self.positions(state).values()) == {"candidate"}, "Installed objects changed")
                return state
            need(state["phase"] == "RESTORED", "Interrupted installation must recover first")
            self.preflight()
            need(set(self.positions(state).values()) == {"original"}, "Restored objects changed")
        else:
            need(not os.path.lexists(self.tx), "Incomplete or foreign installation directory")
            state = self.stage()
        self.set_hooks(True)
        try:
            self.fx.require_stopped(state["pairs"])
            self.unchanged(state)
            need(set(self.positions(state).values()) == {"original"}, "Pre-install pairs changed")
            state["phase"] = "INSTALLING"
            fs.record(self.record, state)
            for name, relative in TARGETS.items():
                self.fx.require_stopped(state["pairs"])
                self.positions(state)
                fs.exchange(self.root / relative, self.tx / "slots" / name)
            need(set(self.positions(state).values()) == {"candidate"}, "Candidate readback differs")
            self.unchanged(state)
            state["phase"] = "INSTALLED"
            fs.record(self.record, state)
        except Exception:
            self.restore()
            raise
        self.set_hooks(False)
        return state

    def restore(self):
        state = self.status()
        self.fx.require_stopped(state["pairs"])
        self.unchanged(state)
        positions = self.positions(state)
        self.set_hooks(True)
        state["phase"] = "RESTORING"
        fs.record(self.record, state)
        for name in reversed(tuple(TARGETS)):
            self.fx.require_stopped(state["pairs"])
            if positions[name] == "candidate":
                self.positions(state)
                fs.exchange(self.root / TARGETS[name], self.tx / "slots" / name)
        need(set(self.positions(state).values()) == {"original"}, "Original readback differs")
        state["phase"] = "RESTORED"
        fs.record(self.record, state)
        self.set_hooks(False)
        return state

    def recover(self):
        state = self.status()
        if state["phase"] == "INSTALLED":
            self.unchanged(state)
            need(set(self.positions(state).values()) == {"candidate"}, "Installed objects changed")
            self.set_hooks(False)
            return state
        need(state["phase"] in ("STAGED", "INSTALLING", "RESTORING", "RESTORED"), "Unknown transaction phase")
        return self.restore()


class NativeEffects:
    def __init__(self):
        need(os.geteuid() == 0 and platform.system() == "Linux" and platform.machine() == "armv7l",
             "This exact firmware build requires root on ARMv7 Linux")
        need(Path("/proc/1/comm").read_text().strip() == "systemd", "PID1 is not systemd")

    def require_stopped(self, pairs=None):
        identities = set()
        if pairs:
            for side in pairs["core"].values():
                identity = side["identity"]
                identities.add((identity["dev"], identity["ino"]))
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                target = os.readlink(entry / "exe").removesuffix(" (deleted)")
                info = (entry / "exe").stat()
            except FileNotFoundError:
                continue
            need(target not in ("/" + TARGETS["core"], "/" + DAEMON)
                 and (info.st_dev, info.st_ino) not in identities,
                 "Capture processes are running; use the normal stopped-service firmware update path")

    def reload(self):
        subprocess.run(["/bin/systemctl", "daemon-reload"], check=True, timeout=30)


def main():
    import fcntl
    need(len(sys.argv) == 2 and sys.argv[1] in ("check", "install", "recover", "restore"), "Unknown installer operation")
    effects = NativeEffects()
    profile = json.loads((HERE / "profile.json").read_bytes())
    need(profile["format"] == 1 and profile["architecture"] == "armv7l", "Unsupported package profile")
    if sys.argv[1] == "check":
        print(json.dumps(Installer(Path("/"), HERE, profile, effects).check()), flush=True)
        return
    lock = Path("/run/lock/stellavita-nx1-update.lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        need(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1,
             "Untrusted update lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        installer = Installer(Path("/"), HERE, profile, effects)
        state = getattr(installer, sys.argv[1])()
        print(json.dumps({"phase": state["phase"], "release": profile["release"],
                          "no_camera_commands": True}), flush=True)
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
