"""Checks that every program file we ship for Windows was built with the usual memory protections.

    python scripts/pe_check.py <folder>

Reads the header of each .exe/.dll/.pyd: ASLR (DYNAMICBASE), 64-bit ASLR (HIGHENTROPYVA) and DEP (NXCOMPAT) are required for native
64-bit code; Control Flow Guard is only reported, because most Python packages are not built with it. Pure .NET files are listed apart:
the .NET runtime applies its own protections to them.
"""
import struct
import sys
from pathlib import Path

NEED = {"DYNAMICBASE": 0x0040, "HIGHENTROPYVA": 0x0020, "NXCOMPAT": 0x0100}
CFG = 0x4000


def flags(path):
    """(machine, DllCharacteristics, is .NET) or None if it is not a PE file. Every offset is checked against the file size."""
    b = path.read_bytes()
    if len(b) < 0x40 or b[:2] != b"MZ":
        return None
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    if pe + 24 + 96 > len(b) or b[pe:pe + 4] != b"PE\0\0":
        return None
    machine, opt = struct.unpack_from("<H", b, pe + 4)[0], pe + 24
    plus = struct.unpack_from("<H", b, opt)[0] == 0x20B
    dirs = opt + (112 if plus else 96)
    clr = struct.unpack_from("<I", b, dirs + 14 * 8)[0] if dirs + 15 * 8 <= len(b) else 0
    return machine, struct.unpack_from("<H", b, opt + 70)[0], bool(clr)


def main():
    root = Path(sys.argv[1])
    bad, native, net, cfg, other = [], 0, 0, 0, []
    for f in sorted(p for p in root.rglob("*") if p.suffix.lower() in (".exe", ".dll", ".pyd")):
        r = flags(f)
        rel = f.relative_to(root).as_posix()
        if r is None:
            bad.append(f"{rel}: not a program file")
            continue
        machine, ch, clr = r
        if clr:
            net += 1
            continue
        if machine != 0x8664:
            other.append(rel)
            continue
        native += 1
        cfg += bool(ch & CFG)
        miss = [k for k, v in NEED.items() if not ch & v]
        if miss:
            bad.append(f"{rel}: missing {', '.join(miss)}")
    print(f"{native} native 64-bit files ({cfg} also with Control Flow Guard), {net} .NET files, {len(other)} for other processors: {', '.join(other) or '-'}")
    for x in bad:
        print("FAIL", x)
    return 1 if bad or not native else 0


if __name__ == "__main__":
    sys.exit(main())
