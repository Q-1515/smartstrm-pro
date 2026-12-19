#!/usr/bin/env python3
"""Patch SmartStrm v0.5.3 Nuitka onefile binaries so Pro is fully unlocked.

Variants (both amd64 Linux ELF, Nuitka onefile, zstd payload):
  fnos   : server/SmartStrm from SmartStrm_0.5.3_x86.fpk   (glibc build)
  docker : /app/SmartStrm from cp0204/smartstrm:v0.5.3     (musl build)

Patches:
  1. LicenseManager.is_licensed(): force the Py_True return path.
  2. Embedded templates/index.html: force license.valid = true so the web UI
     unlocks the 302 proxy toggle and hides the "免费版" state.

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

# Extra function-entry stubs: `lea rax, [rip+disp]; ret`
# - _load_offline_license   -> return None (skip LOCAL/LICENSE parsing)
# - _request_online_license -> return None (never contact licenserver.0x69.win)
# - Telemetry.is_enable     -> return Py_False (hard-disable telemetry)
EXTRA = {
    "fnos": [
        (0x1478F10, bytes.fromhex("41 57 41 56 41 55 41 54"), bytes.fromhex("48 8D 05 39 26 17 03 C3")),
        (0x147F8B0, bytes.fromhex("41 57 41 56 41 55 41 54"), bytes.fromhex("48 8D 05 99 BC 16 03 C3")),
        (0x154F2B0, bytes.fromhex("41 57 41 56 41 55 41 54"), bytes.fromhex("48 8D 05 09 59 05 03 C3")),
    ],
    "docker": [
        (0x14F5600, bytes.fromhex("41 57 41 56 41 55 41 54"), bytes.fromhex("48 8D 05 59 0A 22 03 C3")),
        (0x14FD800, bytes.fromhex("41 57 41 56 41 55 41 54"), bytes.fromhex("48 8D 05 59 88 21 03 C3")),
        (0x15D43E0, bytes.fromhex("41 56 41 55 41 54 55 48"), bytes.fromhex("48 8D 05 19 17 14 03 C3")),
    ],
}

# License log strings inside the inner ELF .rodata (same byte length).
LOGS = {
    "fnos": [
        (0x40516CB, "未加载到许可信息，可使用免费版", "✅许可校验通过，专业功能已启用"),
        (0x405168B, "正在验证许可证...", "初始化本地许可..."),
    ],
    "docker": [
        (0x41E5E09, "未加载到许可信息，可使用免费版", "✅许可校验通过，专业功能已启用"),
        (0x41E5DC9, "正在验证许可证...", "初始化本地许可..."),
    ],
}

UI_OLD = b"this.license = licenseRes.data;"
UI_NEW = (
    b"this.license = Object.assign({}, licenseRes.data, "
    b"{valid:true,plan:'pro',email:licenseRes.data.email||'pro@local',"
    b"expires_str:licenseRes.data.expires_str||'2099-12-31 23:59:59'});"
)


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


def patch_ui(payload: bytes) -> bytes:
    """Rewrite templates/index.html inside the Nuitka payload and fix its size field."""
    pos = 0
    count = 0
    while pos < len(payload):
        z = payload.find(b"\x00", pos)
        if z < 0 or z - pos > 512:
            break
        name = payload[pos:z]
        if z + 10 > len(payload):
            break
        size = struct.unpack_from("<Q", payload, z + 2)[0]
        ds = z + 10
        if ds + size > len(payload):
            break
        if name == b"templates/index.html":
            content = payload[ds:ds + size]
            if UI_OLD in content:
                content = content.replace(UI_OLD, UI_NEW, 1)
                payload = payload[:ds] + content + payload[ds + size:]
                # size field is at z+2; mutate a bytearray copy for the write.
                ba = bytearray(payload)
                struct.pack_into("<Q", ba, z + 2, len(content))
                payload = bytes(ba)
                print(f"[+] UI patched: templates/index.html {size} -> {len(content)} bytes")
                count += 1
            elif UI_NEW in content:
                print("[=] UI already patched")
                count += 1
            else:
                raise SystemExit("UI license assignment not found in templates/index.html")
            break
        pos = ds + size
    if count == 0:
        raise SystemExit("templates/index.html entry not found in payload")
    return payload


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

    for xoff, before, after in EXTRA[v]:
        p = elf + xoff
        cur = payload[p:p + len(before)]
        if cur == before:
            payload = payload[:p] + after + payload[p + len(after):]
            print(f"[+] hard patch {hex(p)}: {before.hex(' ')} -> {after.hex(' ')}")
        elif cur == after:
            print(f"[=] hard patch {hex(p)}: already applied")
        else:
            raise SystemExit(f"unexpected bytes at hard patch {hex(p)}: {cur.hex(' ')}")

    for xoff, old_text, new_text in LOGS[v]:
        old_b = old_text.encode("utf-8")
        new_b = new_text.encode("utf-8")
        assert len(old_b) == len(new_b), (len(old_b), len(new_b))
        p = elf + xoff
        cur = payload[p:p + len(old_b)]
        if cur == old_b:
            payload = payload[:p] + new_b + payload[p + len(new_b):]
            print(f"[+] log text {hex(p)} patched ({len(new_b)} bytes)")
        elif cur == new_b:
            print(f"[=] log text {hex(p)} already patched")
        else:
            raise SystemExit(f"unexpected log string at {hex(p)}: {cur.hex(' ')}")

    payload = patch_ui(payload)

    comp = compress_payload(payload)
    new_outer = outer[:payload_start] + b"KAY" + comp + struct.pack("<Q", len(comp) + 3)
    with open(dst, "wb") as f:
        f.write(new_outer)
    os.chmod(dst, 0o755)
    print(f"[+] wrote {dst}: {len(new_outer)} bytes (payload {len(comp) + 3})")

    # Self-check: re-read, unpack, verify ELF patch bytes and UI override.
    chk = open(dst, "rb").read()
    n2 = struct.unpack_from("<Q", chk, len(chk) - 8)[0]
    s2 = len(chk) - 8 - n2
    assert chk[s2:s2 + 3] == b"KAY"
    p2 = decompress_payload(chk[s2 + 3:len(chk) - 8])
    e2 = p2.find(b"\x7fELF")
    assert p2[e2 + off:e2 + off + len(new)] == new
    for xoff, _before, xafter in EXTRA[v]:
        assert p2[e2 + xoff:e2 + xoff + len(xafter)] == xafter
    for xoff, _old_text, new_text in LOGS[v]:
        nb = new_text.encode("utf-8")
        assert p2[e2 + xoff:e2 + xoff + len(nb)] == nb
    assert UI_NEW in p2
    print("[+] self-check OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
