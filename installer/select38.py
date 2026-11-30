"""Select one exact Core/daemon pair without changing any target-box files."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fs37 as fs

BUILDS = ("old2036", "new2036", "custom")
CORE = "usr/local/astrostation/bin/as_core"
DAEMON = "usr/local/astrostation/bin/as_daemon"


def choose(root, bundle):
    root, bundle = Path(root), Path(bundle)
    fs.identity(root / CORE)
    fs.identity(root / DAEMON)
    core, daemon = (root / CORE).read_bytes(), (root / DAEMON).read_bytes()
    actual_core = {"bytes": len(core), "sha256": fs.sha(core)}
    actual_daemon = {"bytes": len(daemon), "sha256": fs.sha(daemon)}
    matches = []
    for build in BUILDS:
        path = bundle / ("profile-" + build + ".json")
        if build == "custom" and not path.exists():
            continue
        fs.identity(path)
        profile = json.loads(path.read_bytes())
        if actual_core in (profile["stock_core"], profile["core"]) and actual_daemon == profile["daemon"]:
            matches.append(build)
    fs.need(len(matches) == 1, "No unique exact supported Core/daemon pair; version labels alone are insufficient")
    return matches[0]


def prepare(root, bundle):
    bundle = Path(bundle)
    build = choose(root, bundle)
    profile_path = bundle / ("profile-" + build + ".json")
    profile_bytes = profile_path.read_bytes()
    profile = json.loads(profile_bytes)
    core_path = bundle / ("core-" + build)
    fs.identity(core_path)
    core = fs.pin(core_path, profile["core"])
    if (bundle / "core").exists() or (bundle / "profile.json").exists():
        raise FileExistsError("Selected inputs already exist; refusing to overwrite")
    fs.write_new(bundle / "core", core)
    fs.write_new(bundle / "profile.json", profile_bytes)
    return build


if __name__ == "__main__":
    fs.need(len(sys.argv) == 1, "Selector accepts no path overrides")
    print(json.dumps({"selected_exact_build": prepare(Path("/"), HERE)}), flush=True)
