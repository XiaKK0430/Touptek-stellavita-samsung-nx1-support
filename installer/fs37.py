import ctypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tarfile
import uuid

class Refusal(RuntimeError):
    pass

def need(value, message):
    if not value:
        raise Refusal(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def pin(path, expected):
    data = Path(path).read_bytes()
    need(len(data) == expected["bytes"] and sha(data) == expected["sha256"], "byte pin: " + str(path))
    return data

def identity(path):
    p = Path(path)
    need(p.is_absolute() and p.resolve() == p, "noncanonical/symlink path: " + str(p))
    s = p.lstat()
    need(stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode), "special object")
    if stat.S_ISREG(s.st_mode):
        need(s.st_nlink == 1, "hard-linked file")
    return dict(dev=s.st_dev, ino=s.st_ino, uid=s.st_uid, gid=s.st_gid,
                mode=stat.S_IMODE(s.st_mode))

def tree(path):
    path = Path(path)
    result = {"identity": identity(path)}
    if path.is_dir():
        result["children"] = {p.name: tree(p) for p in sorted(path.iterdir())}
    else:
        data = path.read_bytes()
        result.update(bytes=len(data), sha256=sha(data))
    return result

def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def mkdir_synced(path, mode=0o700, exist_ok=True):
    path = Path(path)
    need(path.is_absolute() and path.resolve() == path, "noncanonical directory")
    if os.path.lexists(path):
        need(exist_ok and path.is_dir(), "directory already exists or is not a directory")
        identity(path)
        sync(path)
        sync(path.parent)
        return
    mkdir_synced(path.parent, mode)
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.mkdir(path.name, mode, dir_fd=parent)
        child = os.open(path.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            os.fchmod(child, mode)
            os.fsync(child)
        finally:
            os.close(child)
        os.fsync(parent)
    finally:
        os.close(parent)

def write_new(path, data, mode=0o600, owner=None, mtime_ns=None):
    path = Path(path)
    identity(path.parent)
    need(path.resolve() == path, "symlink output path")
    with path.open("xb") as stream:
        if owner:
            os.fchown(stream.fileno(), owner["uid"], owner["gid"])
        os.fchmod(stream.fileno(), mode)
        stream.write(data)
        stream.flush()
        if mtime_ns is not None:
            os.utime(stream.fileno(), ns=(mtime_ns, mtime_ns))
        os.fsync(stream.fileno())
    sync(path.parent)

def record(path, value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    need(len(data) <= 131072, "transaction record too large")
    next_path = path.with_name("record-next-" + uuid.uuid4().hex)
    write_new(next_path, data)
    os.replace(next_path, path)
    sync(path.parent)

def exchange(a, b):
    need(identity(a)["dev"] == identity(b)["dev"], "cross-filesystem exchange refused")
    libc = ctypes.CDLL(None, use_errno=True)
    call = libc.renameat2
    call.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    call.restype = ctypes.c_int
    if call(-100, os.fsencode(a), -100, os.fsencode(b), 2):
        raise OSError(ctypes.get_errno(), "RENAME_EXCHANGE")
    sync(Path(a).parent)
    sync(Path(b).parent)

def extract_package(archive, destination, profile):
    pin(archive, profile["archive"])
    expected = {item["member"]: item for item in profile["members"]}
    with tarfile.open(archive, "r:gz") as source:
        entries = source.getmembers()
        need(len(entries) == len(expected) and {x.name for x in entries} == set(expected),
             "package member set")
        for item in entries:
            row = expected[item.name]
            meta = row["metadata"]
            need(item.isfile() and not item.issym() and not item.islnk() and
                 (item.uid, item.gid, item.mode, item.mtime, item.linkname, item.uname, item.gname) ==
                 (meta["uid"], meta["gid"], meta["mode"], meta["mtime"], meta["linkname"],
                  meta["uname"], meta["gname"]), "package member metadata")
            relative = PurePosixPath(item.name).relative_to("opt/stellavita-nx1")
            need(".." not in relative.parts and not relative.is_absolute(), "package traversal")
            blob = source.extractfile(item).read()
            need(len(blob) == row["bytes"] and sha(blob) == row["sha256"], "package member pin")
            target = destination.joinpath(*relative.parts)
            mkdir_synced(target.parent, 0o755)
            write_new(target, blob, meta["mode"], meta, meta["mtime"] * 1000000000)
    for path in sorted(destination.rglob("*"), reverse=True):
        if path.is_dir():
            sync(path)
    sync(destination)
