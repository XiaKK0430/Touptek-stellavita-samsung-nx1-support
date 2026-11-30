"""Assemble a local verified Windows install bundle from user-owned stock files + open-source drivers.

No Touptek binaries are shipped in this repository. Run this script locally after
extracting your own StellaVita's stock `as_core`, `/etc/init.d/as`, and stock
libgphoto2 camlib directory, alongside our open-source `ptp2-nx1.so`,
`nx1-only.so`, and `stock-ptp.so` (built from source or downloaded from Release).
"""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "core-patcher"))
import patch_as_core as core_patcher

STOCK_INIT_SHA = "d48c5ef8591c37d3ea1e93cf5a665cd6c872f6f3935c9332e1e938662bfca1b9"
PATCHED_INIT_SHA = "663e2275cb2385729888b4f496187da29baaafcb51896788e4497aeeead1700a"
PAYLOAD_NAMES = (
    "portable37.py", "fs37.py", "select38.py",
    "profile-old2036.json", "profile-new2036.json",
    "core-old2036", "core-new2036", "init", "package.tgz", "pc42.py",
)
EXTRA_NAMES = ("bootstrap42.py", "Install-NX1.ps1")


def pin(raw):
    return {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def patch_init_script(stock_init_bytes):
    target = b"      sudo $ASDIR/as_daemon &\n"
    replacement = b'      sudo /usr/bin/env CAMLIBS=/opt/stellavita-nx1/camlibs "$ASDIR/as_daemon" &\n'
    if stock_init_bytes.count(target) != 1:
        raise ValueError("Could not uniquely locate 'sudo $ASDIR/as_daemon &' in /etc/init.d/as")
    patched = stock_init_bytes.replace(target, replacement, 1)
    if hashlib.sha256(stock_init_bytes).hexdigest() == STOCK_INIT_SHA:
        if hashlib.sha256(patched).hexdigest() != PATCHED_INIT_SHA:
            raise ValueError("Patched init script SHA-256 verification failed")
    return patched


def build_package_tgz(drivers_dir, stock_camlibs_dir):
    entries = []
    ptp2_nx1 = (drivers_dir / "ptp2-nx1.so").read_bytes()
    nx1_only = (drivers_dir / "nx1-only.so").read_bytes()
    stock_ptp = (drivers_dir / "stock-ptp.so").read_bytes()
    entries.append(("opt/stellavita-nx1/backends/ptp2-nx1.so", ptp2_nx1, 0o644))
    entries.append(("opt/stellavita-nx1/camlibs/nx1-only.so", nx1_only, 0o644))
    entries.append(("opt/stellavita-nx1/camlibs/stock-ptp.so", stock_ptp, 0o644))

    for path in sorted(stock_camlibs_dir.glob("*.so")):
        if path.name in ("ptp2.so", "nx1-only.so", "stock-ptp.so"):
            continue
        entries.append((f"opt/stellavita-nx1/camlibs/{path.name}", path.read_bytes(), 0o644))

    entries.sort(key=lambda item: item[0])
    tar_buf = io.BytesIO()
    members_meta = []
    with tarfile.open(fileobj=tar_buf, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for member_name, data, mode in entries:
            info = tarfile.TarInfo(member_name)
            info.size = len(data)
            info.mode = mode
            info.uid = 0
            info.gid = 0
            info.mtime = 0
            info.uname = ""
            info.gname = ""
            tar.addfile(info, io.BytesIO(data))
            members_meta.append({
                "member": member_name,
                **pin(data),
                "metadata": {
                    "uid": 0, "gid": 0, "mode": mode, "mtime": 0,
                    "linkname": "", "uname": "", "gname": "",
                },
            })
    gz_buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz_buf, compresslevel=9, mtime=0) as gz:
        gz.write(tar_buf.getvalue())
    archive_bytes = gz_buf.getvalue()
    return archive_bytes, members_meta


def prepare_bundle(output_dir, stock_core_path, stock_init_path, drivers_dir, stock_camlibs_dir,
                   other_stock_core_path=None, box_meta_path=None):
    stock_core_bytes = stock_core_path.read_bytes()
    stock_init_bytes = stock_init_path.read_bytes()
    build_name, patched_core = core_patcher.patch_core(stock_core_bytes)
    patched_cores = {build_name: patched_core}
    if other_stock_core_path:
        other_name, other_patched = core_patcher.patch_core(other_stock_core_path.read_bytes())
        patched_cores[other_name] = other_patched

    patched_init = patch_init_script(stock_init_bytes)
    archive_bytes, members_meta = build_package_tgz(drivers_dir, stock_camlibs_dir)
    archive_pin = pin(archive_bytes)

    files = {}
    for name in ("portable37.py", "fs37.py", "select38.py", "pc42.py", "bootstrap42.py", "Install-NX1.ps1"):
        files[name] = (HERE / name).read_bytes()
    files["init"] = patched_init
    files["package.tgz"] = archive_bytes

    payload_names = list(PAYLOAD_NAMES)
    for name in ("old2036", "new2036"):
        profile = json.loads((HERE / "profiles" / f"profile-{name}.json").read_bytes())
        profile["archive"] = archive_pin
        profile["members"] = members_meta
        files[f"profile-{name}.json"] = (json.dumps(profile, indent=2) + "\n").encode("utf-8")
        if name in patched_cores:
            files[f"core-{name}"] = patched_cores[name]
        else:
            files[f"core-{name}"] = b"NOT_SUPPLIED_FOR_" + name.encode("ascii")

    if "custom" in patched_cores:
        if not box_meta_path:
            raise ValueError(
                "Detected a compatible non-2.0.36 ARMv7 as_core; supply --box-meta (or use Prepare-FromBox.ps1) "
                "so the installer can pin your box's exact as_daemon, as.service, and shared library hashes."
            )
        meta = json.loads(box_meta_path.read_bytes())
        custom_profile = {
            "format": 1,
            "release": "NX1-R2-custom",
            "architecture": "armv7l",
            "stock_core": pin(stock_core_bytes),
            "core": pin(patched_cores["custom"]),
            "stock_init": pin(stock_init_bytes),
            "init": pin(patched_init),
            "daemon": meta["daemon"],
            "service": meta["service"],
            "archive": archive_pin,
            "members": members_meta,
            "baseline": meta.get("baseline", []),
        }
        files["profile-custom.json"] = (json.dumps(custom_profile, indent=2) + "\n").encode("utf-8")
        files["core-custom"] = patched_cores["custom"]
        payload_names.extend(["profile-custom.json", "core-custom"])

    manifest = {
        "format": "NX1-PC42-R2",
        "payload": {name: pin(files[name]) for name in payload_names},
        "files": {name: pin(files[name]) for name in payload_names + list(EXTRA_NAMES)},
        "assembled_builds": sorted(patched_cores.keys()),
        "target_specific_files_credentials_or_authority_included": False,
        "required_target": "ARMv7 Linux, systemd, compatible StellaVita 2.x build, authorized SSH and passwordless sudo",
    }
    files["manifest42.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")

    output_dir.mkdir(parents=True, exist_ok=True)
    for name, raw in files.items():
        (output_dir / name).write_bytes(raw)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-core", required=True, type=Path,
                        help="Path to your box's stock /usr/local/astrostation/bin/as_core")
    parser.add_argument("--other-stock-core", type=Path, default=None,
                        help="Optional second stock as_core if bundling multiple builds")
    parser.add_argument("--stock-init", required=True, type=Path,
                        help="Path to your box's stock /etc/init.d/as")
    parser.add_argument("--drivers-dir", required=True, type=Path,
                        help="Directory containing ptp2-nx1.so, nx1-only.so, stock-ptp.so")
    parser.add_argument("--stock-camlibs", required=True, type=Path,
                        help="Directory containing your box's stock libgphoto2 camlib *.so files")
    parser.add_argument("--box-meta", type=Path, default=None,
                        help="Optional JSON metadata (daemon/service/baseline pins) for non-2.0.36 compatible builds")
    parser.add_argument("--output", default=HERE / "dist", type=Path,
                        help="Output directory ready for Install-NX1.ps1 (default: installer/dist)")
    args = parser.parse_args()
    manifest = prepare_bundle(
        args.output, args.stock_core, args.stock_init, args.drivers_dir,
        args.stock_camlibs, args.other_stock_core, args.box_meta,
    )
    print(json.dumps({
        "output": str(args.output),
        "assembled_builds": manifest["assembled_builds"],
        "files": len(manifest["files"]) + 1,
    }, indent=2))


if __name__ == "__main__":
    main()
