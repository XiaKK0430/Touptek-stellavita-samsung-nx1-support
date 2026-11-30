"""Verified, bounded SSH payload transport. Never executes an .aspkg shell envelope."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

BASE_MEMBERS = ("portable37.py", "fs37.py", "select38.py", "profile-old2036.json",
                "profile-new2036.json", "core-old2036", "core-new2036", "init", "package.tgz", "pc42.py")
OPTIONAL_CUSTOM = ("profile-custom.json", "core-custom")
ALLOWED_MEMBERS = set(BASE_MEMBERS) | set(OPTIONAL_CUSTOM)
TX = Path("/var/lib/stellavita-nx1-pc42")


def expected_members(manifest):
    keys = set(manifest["payload"])
    need(set(BASE_MEMBERS).issubset(keys) and keys.issubset(ALLOWED_MEMBERS), "Unexpected payload member set")
    has_custom = ("profile-custom.json" in keys) or ("core-custom" in keys)
    if has_custom:
        need(set(OPTIONAL_CUSTOM).issubset(keys), "Incomplete custom build members")
    return tuple(sorted(keys))


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify(data, pin):
    need(type(pin["bytes"]) is int and len(data) == pin["bytes"] and
         hashlib.sha256(data).hexdigest() == pin["sha256"], "Payload checksum/size mismatch")


def materialize(destination, payload, manifest):
    need(manifest["format"] == "NX1-PC42-R2", "Unsupported computer package")
    members = expected_members(manifest)
    need(set(payload) == set(members), "Unexpected payload member set")
    need(destination.is_absolute() and destination.resolve() == destination and
         destination.is_dir() and not list(destination.iterdir()), "Destination is not empty/canonical")
    decoded = {}
    for name in members:
        data = base64.b64decode(payload[name], validate=True)
        verify(data, manifest["payload"][name])
        decoded[name] = data
    for name, data in decoded.items():
        with (destination / name).open("xb") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(data)


def confirm(request, serial, core_sha):
    need(request.get("confirmed_serial") == serial and request.get("confirmed_core_sha256") == core_sha,
         "Device/Core changed or explicit confirmation is missing; run Check again")


def validate_units(bundle, pc, portable):
    folder = bundle / "unit-verification"
    folder.mkdir(mode=0o700)
    units = []
    definitions = (pc.hooks(), portable.hooks())
    for entries in definitions:
        for relative, blob in entries.items():
            path = folder / Path(relative).name
            if path.suffix == ".conf":
                continue
            with path.open("xb") as output:
                output.write(blob)
            units.append(str(path))
    for name in ("as.service", "rc-local.service"):
        original = Path("/etc/systemd/system/as.service") if name == "as.service" else Path("/lib/systemd/system/rc-local.service")
        blob = original.read_bytes() + b"\n"
        for entries in definitions:
            for relative, value in entries.items():
                if "/" + name + ".d/" in relative:
                    blob += value + b"\n"
        (folder / name).write_bytes(blob)
        units.append(str(folder / name))
    subprocess.run(["/usr/bin/systemd-analyze", "verify", "--man=no", *units],
                   check=True, capture_output=True, timeout=30)


def main(request):
    need(request["action"] in ("check", "install", "status", "commit", "restore"), "Unknown action")
    need(request["manifest"]["format"] == "NX1-PC42-R2", "Unknown package format")
    expected_members(request["manifest"])
    need(os.geteuid() == 0 and os.uname().machine == "armv7l", "Requires root on the supported ARMv7 box")
    serial = Path("/proc/device-tree/serial-number").read_bytes().rstrip(b"\0").decode("ascii")
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    core = Path("/usr/local/astrostation/bin/as_core")
    core_sha = hashlib.sha256(core.read_bytes()).hexdigest()
    action = request["action"]
    if action in ("status", "commit", "restore"):
        need(not request["payload"], "Runtime actions do not accept replacement payloads")
        if not TX.exists() and action == "status":
            print(json.dumps({"phase": "NOT_INSTALLED", "serial": serial, "boot": boot,
                              "core_sha256": core_sha}), flush=True)
            return
        need(TX.is_dir() and TX.resolve() == TX, "No canonical PC installation transaction")
        for name in ("pc42.py", "portable37.py", "fs37.py"):
            verify((TX / name).read_bytes(), request["manifest"]["payload"][name])
        profile_bytes = (TX / "profile.json").read_bytes()
        profile_names = [n for n in ("profile-old2036.json", "profile-new2036.json", "profile-custom.json")
                         if n in request["manifest"]["payload"]]
        need(any(hashlib.sha256(profile_bytes).hexdigest() == request["manifest"]["payload"][name]["sha256"]
                 for name in profile_names), "Unknown installed profile")
        sys.path.insert(0, str(TX))
        import pc42
        fx = pc42.NativeEffects()
        guard = pc42.Guard(Path("/"), TX, json.loads(profile_bytes), fx)
        if action == "status":
            state = guard.status()
            print(json.dumps({"phase": state["phase"], "serial": serial, "boot": boot,
                              "core_sha256": core_sha, "reboots_requested": state["reboots_requested"],
                              "trial_boot": state.get("trial_boot"),
                              "seconds_remaining": max(0, state.get("deadline", fx.clock) - fx.clock)}), flush=True)
            return
        confirm(request, serial, core_sha)
        subprocess.run(["/usr/bin/python3", "-I", "-B", str(TX / "pc42.py"), action],
                       check=True, timeout=110)
        return
    with tempfile.TemporaryDirectory(prefix="nx1-pc42-input-") as temporary:
        bundle = Path(temporary)
        materialize(bundle, request["payload"], request["manifest"])
        sys.path.insert(0, str(bundle))
        import select38
        import portable37
        import pc42
        build = select38.prepare(Path("/"), bundle)
        profile = json.loads((bundle / "profile.json").read_bytes())
        fx = pc42.NativeEffects()
        checked = portable37.Installer(Path("/"), bundle, profile, fx).check()
        result = {"phase": checked["phase"], "serial": serial, "boot": boot, "core_sha256": core_sha,
                  "selected_build": build, "dependency_files": len(profile["baseline"]),
                  "existing_PC_transaction": TX.exists()}
        if action == "check":
            print(json.dumps(result), flush=True)
            return
        confirm(request, serial, core_sha)
        need(result["phase"] == "ELIGIBLE" and not TX.exists(), "Existing installation cannot be rearmed")
        need(not list(Path("/etc/systemd/system/as.service.d").glob("*.conf")),
             "Unexpected capture-service override; do not install over another customization")
        validate_units(bundle, pc42, portable37)
        subprocess.run(["/usr/bin/python3", "-I", "-B", str(bundle / "pc42.py"), "stage"],
                       check=True, timeout=110)
