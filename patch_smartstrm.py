#!/usr/bin/env python3
"""Patch SmartStrm v0.5.3 Nuitka onefile binaries so LicenseManager.is_licensed() returns True.

Variants (both amd64 Linux ELF, Nuitka onefile, zstd payload):
  fnos   : server/SmartStrm from SmartStrm_0.5.3_x86.fpk   (glibc build)
  docker : /app/SmartStrm from cp0204/smartstrm:v0.5.3     (musl build)

Usage:
  python patch_smartstrm.py <SmartStrm-original> <SmartStrm-patched> [fnos|docker|auto]

Requires Python 3.14+ (stdlib compression.zstd) or the `zstandard` package.
"""
import io
import os
import struct
import sys

try:
    from compression import zstd
except ImportError:  # Python < 3.14
    import zstandard as zstd

# (patch file offset in inner SmartStrm.bin, original bytes, replacement bytes)
# Each replaces `jne <Py_True path>` with `jmp <Py_True path>; nop`.
VARIANTS = {
    "fnos": (
        0x1474EBC,
        bytes.fromhex("0F 85 2E 03 00 00"),
        bytes.fromhex("E9 2F 03 00 00 90"),
    ),
    "docker": (
        0x14F2AD2,
        bytes.fromhex("0F 85 38 03 00 00"),
        bytes.fromhex("E9 39 03 00 00 90"),
    ),
}


def decompress_payload(raw: bytes) -> bytes:
    if hasattr(zstd, "ZstdFile"):
        with zstd.ZstdFile(io.BytesIO(raw), "rb") as f:
            return f.read()
    dctx = zstd.ZstdDecompressor()
    return dctx.decompress(raw, max_output_size=512 * 1024 * 1024)


def compress_payload(data: bytes) -> bytes:
    level = 6
    if getattr(zstd, "__name__", "") == "compression.zstd":
        # Python 3.14 stdlib: compress() must be followed by flush() to end the frame.
        c = zstd.ZstdCompressor(level=level)
        out = c.compress(data)
        if hasattr(c, "flush"):
            out += c.flush()
        return out
    return zstd.compress(data, level=level)


def main() -> int:
    if len(sys.argv) not in (3, 4):
        print("usage: python patch_smartstrm.py <SmartStrm-original> <SmartStrm-patched> [fnos|docker|auto]")
        return 2
    src, dst = sys.argv[1], sys.argv[2]
    want = sys.argv[3] if len(sys.argv) == 4 else "auto"
    outer = open(src, "rb").read()
    if outer[:4] != b"\x7fELF":
        raise SystemExit("outer file is not ELF")

    payload_size = struct.unpack_from("<Q", outer, len(outer) - 8)[0]
    payload_start = len(outer) - 8 - payload_size
    if outer[payload_start:payload_start + 3] != b"KAY":
        raise SystemExit("Nuitka payload magic not found (expected 'KAY')")
    payload = decompress_payload(outer[payload_start + 3:len(outer) - 8])
    print(f"[+] payload {len(payload)} bytes decompressed")

    elf = payload.find(b"\x7fELF")
    if elf < 0:
        raise SystemExit("inner ELF not found")
    name_end = payload.find(b"\x00", 0)
    name = payload[:name_end].decode(errors="replace")
    print(f"[+] first entry: {name}  inner ELF @ {hex(elf)}")
    if not name.startswith("SmartStrm.bin"):
        raise SystemExit("first payload entry is not SmartStrm.bin")

    names = [want] if want != "auto" else list(VARIANTS)
    chosen = None
    for v in names:
        off, orig, new = VARIANTS[v]
        pos = elf + off
        cur = payload[pos:pos + len(orig)]
        if cur == orig or cur == new:
            chosen = (v, pos, off, orig, new, cur == new)
            break
    if chosen is None:
        raise SystemExit("no known patch site matches; this is not v0.5.3 amd64 or it was modified")

    v, pos, off, orig, new, already = chosen
    if already:
        print(f"[=] variant {v}: already patched at {hex(pos)}")
    else:
        payload = payload[:pos] + new + payload[pos + len(new):]
        print(f"[+] variant {v}: patched {hex(pos)}: {orig.hex(' ')} -> {new.hex(' ')}")

    comp = compress_payload(payload)
    new_outer = outer[:payload_start] + b"KAY" + comp + struct.pack("<Q", len(comp) + 3)
    with open(dst, "wb") as f:
        f.write(new_outer)
    os.chmod(dst, 0o755)
    print(f"[+] wrote {dst}: {len(new_outer)} bytes (payload {len(comp) + 3})")

    # Self-check: re-read, unpack, verify magic and patch bytes.
    chk = open(dst, "rb").read()
    n2 = struct.unpack_from("<Q", chk, len(chk) - 8)[0]
    s2 = len(chk) - 8 - n2
    assert chk[s2:s2 + 3] == b"KAY"
    p2 = decompress_payload(chk[s2 + 3:len(chk) - 8])
    e2 = p2.find(b"\x7fELF")
    assert p2[e2 + off:e2 + off + len(new)] == new
    print("[+] self-check OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
