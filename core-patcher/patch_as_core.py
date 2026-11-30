"""Local ARMv7 ELF patcher for StellaVita as_core (Samsung NX1 only).

Reads the user's own stock `as_core` binary (verified by exact SHA-256) and
appends a read-execute PT_LOAD segment containing two small ARMv7 leaves
matching only the exact 11-byte model string "Samsung NX1":
  1. Host-Bulb scalar getter & missing-catalogue priority branch (predicates.S)
  2. Nominal 3.63 um pixel pitch getter for star-map FOV (pixel35.S)

All other camera models immediately branch back to the original handlers.
No vendor binaries are distributed with this tool.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FIELDS = ("type", "offset", "vaddr", "paddr", "filesz", "memsz", "flags", "align")

PREDICATES_SHA = "b53229e29986d7385029aa4ad960818abf06798c44e85d45cd7a428b058448a6"
PIXEL_SHA = "e5da21e18f77c2c7b44aab95ad8abee68f2b1234a602587f5125179aadab490f"

# Exact A32 machine code assembled from predicates.S and pixel35.S (verified by SHA-256).
PREDICATES_BYTES = bytes.fromhex(
    "0c1090e50b0051e32300001a08c090e50010dce5530051e31f00001a0110dce5"
    "610051e31c00001a0210dce56d0051e31900001a0310dce5730051e31600001a"
    "0410dce5750051e31300001a0510dce56e0051e31000001a0610dce5670051e3"
    "0d00001a0710dce5200051e30a00001a0810dce54e0051e30700001a0910dce5"
    "580051e30400001a0a10dce5310051e30100001a0100a0e31eff2fe104f01fe5"
    "000000000c0096e50b0050e32400001a08c096e50000dce5530050e32000001a"
    "0100dce5610050e31d00001a0200dce56d0050e31a00001a0300dce5730050e3"
    "1700001a0400dce5750050e31400001a0500dce56e0050e31100001a0600dce5"
    "670050e30e00001a0700dce5200050e30b00001a0800dce54e0050e30800001a"
    "0900dce5580050e30500001a0a00dce5310050e30200001a0300a0e10030a0e3"
    "08f09fe50300a0e1030050e100f09fe50000000000000000"
)
PIXEL_BYTES = bytes.fromhex(
    "0c1090e50b0051e32300001a08c090e50010dce5530051e31f00001a0110dce5"
    "610051e31c00001a0210dce56d0051e31900001a0310dce5730051e31600001a"
    "0410dce5750051e31300001a0510dce56e0051e31000001a0610dce5670051e3"
    "0d00001a0710dce5200051e30a00001a0810dce54e0051e30700001a0910dce5"
    "580051e30400001a0a10dce5310051e30100001a030b9fed1eff2fe104f01fe5"
    "88a5070000f020e30ad7a3703d0a0d40"
)

BUILDS = {
    "old2036": {
        "input_bytes": 3073544,
        "input_sha256": "77874f56dcb45b926a0d78ad462e64117febf6dc03d78a7fa41285b65da9ed18",
        "output_bytes": 3149824,
        "output_sha256": "4206da8a3e2602e688efd4577e13eb5cd1dddca91697ee3d40455ea0e19d11cb",
        "e_phoff": 0x300000,
        "phdr_va": 0x310000,
        "new_file_end": 0x301000,
        "scalar_slot_va": 0x2A7A84,
        "scalar_slot_off": 0x297A84,
        "scalar_orig": 0x7A63C,
        "pixel_slot_va": 0x2A7960,
        "pixel_slot_off": 0x297960,
        "pixel_orig": 0x7A588,
        "priority_va": 0x83680,
        "priority_off": 0x73680,
        "priority_orig_word": 0x0A000141,
        "priority_normal_tail": 0x83688,
        "priority_miss_tail": 0x83B8C,
    },
    "new2036": {
        "input_bytes": 3098120,
        "input_sha256": "ec7c9c6e1c410baafa451813309ab50c5ecac2915782950bb31555b10929979d",
        "output_bytes": 3215360,
        "output_sha256": "2e8009d8a3bc07ce71ad6d372d8853df34629bb3010184ddd67b9f4062166466",
        "e_phoff": 0x310000,
        "phdr_va": 0x320000,
        "new_file_end": 0x311000,
        "scalar_slot_va": 0x2AC6FC,
        "scalar_slot_off": 0x29C6FC,
        "scalar_orig": 0x7A71C,
        "pixel_slot_va": 0x2AC5D8,
        "pixel_slot_off": 0x29C5D8,
        "pixel_orig": 0x7A668,
        "priority_va": 0x83760,
        "priority_off": 0x73760,
        "priority_orig_word": 0x0A000141,
        "priority_normal_tail": 0x83768,
        "priority_miss_tail": 0x83C6C,
    },
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def need(condition, message):
    if not condition:
        raise ValueError(message)


def align(value, size):
    need(size > 0 and (size & (size - 1)) == 0, "Invalid alignment")
    return (value + size - 1) & -size


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def branch_word(site, destination, condition=0, link=False):
    delta = destination - site - 8
    need(not (site & 3) and not (destination & 3) and -(1 << 25) <= delta <= (1 << 25) - 4,
         "A32 branch out of range or misaligned")
    return (condition << 28) | 0x0A000000 | (int(link) << 24) | ((delta >> 2) & 0xFFFFFF)


class ElfView:
    def __init__(self, raw):
        self.raw = raw
        need(len(raw) >= 52 and raw[:16] == bytes.fromhex("7f454c46010101000000000000000000"),
             "Not a 32-bit little-endian ELF")
        self.h = struct.unpack_from("<16sHHIIIIIHHHHHH", raw)
        need(self.h[1:4] == (2, 40, 1) and self.h[7] == 0x05000400, "Not an ARMv7 hard-float executable")
        self.ph = [dict(zip(FIELDS, struct.unpack_from("<8I", raw, self.h[5] + i * 32)))
                   for i in range(self.h[10])]
        self.loads = [p for p in self.ph if p["type"] == 1]
        self.sh = [struct.unpack_from("<10I", raw, self.h[6] + i * 40) for i in range(self.h[12])]
        names = self.sh[self.h[13]]
        self.sections = {}
        for s in self.sh:
            name = self.cstring(names[4] + s[0], names[4] + names[5])
            self.sections[name] = {"type": s[1], "vaddr": s[3], "offset": s[4], "bytes": s[5], "entsize": s[9]}

    def slice(self, start, size):
        need(0 <= start <= start + size <= len(self.raw), "ELF slice out of bounds")
        return self.raw[start:start + size]

    def offset(self, va, size):
        found = [p["offset"] + va - p["vaddr"] for p in self.loads
                 if p["vaddr"] <= va and va + size <= p["vaddr"] + p["filesz"]]
        need(len(found) == 1, "Ambiguous or unmapped virtual address")
        return found[0]

    def read(self, va, size):
        return self.slice(self.offset(va, size), size)

    def cstring(self, at, end):
        chunk = self.slice(at, end - at)
        need(b"\0" in chunk, "Unterminated ELF string")
        return chunk.split(b"\0", 1)[0].decode("ascii")

    def relocations(self):
        dynamic = next(p for p in self.ph if p["type"] == 2)
        tags = {}
        for at in range(dynamic["offset"], dynamic["offset"] + dynamic["filesz"], 8):
            tag, value = struct.unpack("<II", self.slice(at, 8))
            tags[tag] = value
            if tag == 0:
                break
        need(tags.get(19) == 8 and tags.get(20) == 17 and tags.get(11) == 16, "Unexpected relocation format")
        need(22 not in tags and not (tags.get(30, 0) & 4), "Unexpected TEXTREL")
        rows = []
        valid_types = {19, 20, 21, 22}
        for address, size, name in ((tags[17], tags[18], ".rel.dyn"), (tags[23], tags[2], ".rel.plt")):
            s = self.sections[name]
            need((s["vaddr"], s["bytes"], s["entsize"], s["type"]) == (address, size, 8, 9),
                 "Dynamic/section relocation mismatch")
            for n in range(0, size, 8):
                dest, info = struct.unpack("<II", self.read(address + n, 8))
                typ, sym = info & 255, info >> 8
                need(typ in valid_types, "Unsupported ARM relocation type")
                symbol = struct.unpack("<IIIBBH", self.read(tags[6] + 16 * sym, 16))
                width = symbol[2] if typ == 20 else 4
                need(width > 0, "Invalid relocation width")
                rows.append((dest, dest + width))
        return rows


def plan_layout(view):
    alignment = max(p["align"] for p in view.loads)
    bias = view.loads[0]["vaddr"] - view.loads[0]["offset"]
    old_end = max(p["vaddr"] + p["memsz"] for p in view.loads)
    new_offset = align(max(len(view.raw), align(old_end, alignment) - bias), alignment)
    new_va = new_offset + bias
    count = len(view.ph) + 1
    table_bytes = count * 32
    reservation = 4096
    added = {"type": 1, "offset": new_offset, "vaddr": new_va, "paddr": new_va,
             "filesz": reservation, "memsz": reservation, "flags": 5, "align": alignment}
    headers = [dict(p) for p in view.ph]
    for p in headers:
        if p["type"] == 6:
            p.update(offset=new_offset, vaddr=new_va, paddr=new_va, filesz=table_bytes, memsz=table_bytes)
    headers.append(added)
    for page in (4096, 16384, 65536):
        added_span = (new_va & -page, align(new_va + reservation, page))
        for p in view.loads:
            need(not overlaps(added_span, (p["vaddr"] & -page, align(p["vaddr"] + p["memsz"], page))),
                 "Added PT_LOAD overlaps original mapping")
    return {"e_phoff": new_offset, "e_phnum": count, "phdr_va": new_va,
            "new_file_end": new_offset + reservation, "headers": headers}


def assemble_leaves(gcc="arm-linux-gnueabihf-gcc", objcopy="arm-linux-gnueabihf-objcopy"):
    with tempfile.TemporaryDirectory(prefix="nx1-leaves-") as tmp:
        d = Path(tmp)
        subprocess.run([gcc, "-marm", "-c", str(HERE / "predicates.S"), "-o", str(d / "pred.o")], check=True)
        subprocess.run([objcopy, "-O", "binary", "--only-section=.text.own_predicates",
                        str(d / "pred.o"), str(d / "pred.bin")], check=True)
        subprocess.run([gcc, "-marm", "-mfpu=vfpv3-d16", "-c", str(HERE / "pixel35.S"),
                        "-o", str(d / "pix.o")], check=True)
        subprocess.run([objcopy, "-O", "binary", "--only-section=.text.nx1_pixel_size",
                        str(d / "pix.o"), str(d / "pix.bin")], check=True)
        pred, pix = (d / "pred.bin").read_bytes(), (d / "pix.bin").read_bytes()
    need(sha(pred) == PREDICATES_SHA and sha(pix) == PIXEL_SHA, "Assembled leaves differ from pinned SHA-256")
    return pred, pix


def detect_build(core):
    digest = sha(core)
    for name, spec in BUILDS.items():
        if len(core) == spec["input_bytes"] and digest == spec["input_sha256"]:
            return name, spec
    raise ValueError(f"Unsupported as_core binary (bytes={len(core)}, sha256={digest}). "
                     "Only verified official 2.0.36 old2036 and new2036 builds are supported.")


def patch_core(core, predicates=PREDICATES_BYTES, pixel=PIXEL_BYTES):
    need(len(predicates) == 344 and sha(predicates) == PREDICATES_SHA, "Predicate leaf SHA-256 mismatch")
    need(len(pixel) == 176 and sha(pixel) == PIXEL_SHA, "Pixel leaf SHA-256 mismatch")
    build_name, spec = detect_build(core)
    view = ElfView(core)
    need(view.read(spec["scalar_slot_va"], 4) == struct.pack("<I", spec["scalar_orig"]), "Scalar vtable slot mismatch")
    need(view.read(spec["pixel_slot_va"], 4) == struct.pack("<I", spec["pixel_orig"]), "Pixel vtable slot mismatch")
    need(view.read(spec["priority_va"], 4) == struct.pack("<I", spec["priority_orig_word"]), "Priority branch mismatch")

    plan = plan_layout(view)
    need((plan["e_phoff"], plan["phdr_va"], plan["new_file_end"]) ==
         (spec["e_phoff"], spec["phdr_va"], spec["new_file_end"]), "Unexpected ELF geometry")

    protected = (
        (spec["priority_va"], spec["priority_va"] + 4),
        (spec["pixel_slot_va"], spec["pixel_slot_va"] + 4),
        (spec["scalar_slot_va"], spec["scalar_slot_va"] + 4),
        (spec["phdr_va"], spec["phdr_va"] + 0x1000),
    )
    rels = view.relocations()
    need(not any(overlaps(span, p) for span in rels for p in protected),
         "Dynamic relocation overlaps a patch site or added segment")

    out = bytearray(plan["new_file_end"])
    out[:len(core)] = core
    struct.pack_into("<I", out, 28, plan["e_phoff"])
    struct.pack_into("<H", out, 44, plan["e_phnum"])
    struct.pack_into("<I", out, spec["scalar_slot_off"], spec["phdr_va"] + 0x200)
    struct.pack_into("<I", out, spec["pixel_slot_off"], spec["phdr_va"] + 0x600)
    struct.pack_into("<I", out, spec["priority_off"], branch_word(spec["priority_va"], spec["phdr_va"] + 0x400))

    phoff = spec["e_phoff"]
    table = b"".join(struct.pack("<8I", *(row[k] for k in FIELDS)) for row in plan["headers"])
    out[phoff:phoff + len(table)] = table
    out[phoff + 0x200:phoff + 0x2A4] = predicates[:164]
    out[phoff + 0x400:phoff + 0x4B4] = predicates[164:]
    out[phoff + 0x600:phoff + 0x6B0] = pixel
    struct.pack_into("<I", out, phoff + 0x2A0, spec["scalar_orig"])
    struct.pack_into("<II", out, phoff + 0x4AC, spec["priority_normal_tail"], spec["priority_miss_tail"])
    struct.pack_into("<I", out, phoff + 0x6A0, spec["pixel_orig"])

    patched = bytes(out)
    patched_view = ElfView(patched)
    need(patched_view.relocations() == rels, "Patched binary relocations changed")
    need(len(patched) == spec["output_bytes"] and sha(patched) == spec["output_sha256"],
         "Patched output SHA-256 verification failed")
    return build_name, patched


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Path to your stock StellaVita as_core")
    parser.add_argument("--output", required=True, type=Path, help="Destination path for patched as_core")
    parser.add_argument("--assemble", action="store_true",
                        help="Re-assemble predicates.S and pixel35.S via arm-linux-gnueabihf-gcc")
    args = parser.parse_args()
    pred, pix = assemble_leaves() if args.assemble else (PREDICATES_BYTES, PIXEL_BYTES)
    build_name, patched = patch_core(args.input.read_bytes(), pred, pix)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(patched)
    print(json.dumps({"build": build_name, "output": str(args.output),
                      "bytes": len(patched), "sha256": sha(patched)}, indent=2))


if __name__ == "__main__":
    main()
