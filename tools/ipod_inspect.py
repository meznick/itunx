#!/usr/bin/env python3
"""iPod Video (5g/5.5g) database inspector — research spike tool.

Reads the on-device iTunesDB and ArtworkDB/ithmb data. Read-only, never
writes to its inputs. Layouts verified against libgpod 0.8.3 headers
(db-itunes-parser.h) and cross-checked on a real 5.5g device (2026-11-08).

Usage:
  ipod_inspect.py mhbd [--tree-root PATH]
  ipod_inspect.py census [--tree-root PATH]
  ipod_inspect.py artdb [--tree-root PATH] [--limit N]
  ipod_inspect.py art --art-id N [--tree-root PATH] [--out FILE.bmp]
"""

import argparse
import struct
import sys
from pathlib import Path

# --------------------------------------------------------------------------
# little-endian struct helpers
# --------------------------------------------------------------------------


def u32(b: bytes, off: int) -> int:
    return struct.unpack_from("<I", b, off)[0]


def i32(b: bytes, off: int) -> int:
    return struct.unpack_from("<i", b, off)[0]


def u16(b: bytes, off: int) -> int:
    return struct.unpack_from("<H", b, off)[0]


def i16(b: bytes, off: int) -> int:
    return struct.unpack_from("<h", b, off)[0]


def u64(b: bytes, off: int) -> int:
    return struct.unpack_from("<Q", b, off)[0]


def hex8(b: bytes, off: int) -> str:
    return b[off : off + 8].hex()


def hex8_be(b: bytes, off: int) -> str:
    """Same 8 bytes displayed big-endian (matches itl-inspect's id style)."""
    return b[off : off + 8][::-1].hex().upper()


def cstr(b: bytes, off: int, length: int, enc: int) -> str:
    raw = b[off : off + length]
    if enc in (0, 1):
        return raw.decode("utf-8", "replace")
    if enc == 2:
        return raw.decode("utf-16-le", "replace")
    return repr(raw)


# --------------------------------------------------------------------------
# iTunesDB
# --------------------------------------------------------------------------

MHBD_HEADER_LEN = 244
MHSD_TRACK_LIST = 1
MHSD_PLAYLIST_LIST = 2


def parse_mhbd(data: bytes) -> dict:
    f = {
        "magic": data[0:4],
        "header_len": u32(data, 4),
        "total_len": u32(data, 8),
        "unknown1": u32(data, 0x0C),
        "version": u32(data, 0x10),
        "num_children": u32(data, 0x14),
        "db_id": hex8(data, 0x18),
        "platform": u16(data, 0x20),
        "unk_0x22": u16(data, 0x22),
        "id_0x24": hex8(data, 0x24),
        "id_0x24_be": hex8_be(data, 0x24),
        "unk_0x2c": u32(data, 0x2C),
        "hashing": u16(data, 0x30),
        "unk_0x32": u16(data, 0x32),
        "lang": data[0x46:0x48].decode("ascii", "replace"),
        "pid": hex8(data, 0x48),
        "unk_0x50": u32(data, 0x50),
        "unk_0x54": u32(data, 0x54),
        "hash58": data[0x58:0x6C].hex(),
        "tzoffset": i32(data, 0x6C),
        "checksum_type": u16(data, 0x70),
        "hash72": u16(data, 0x72),
        "audio_lang": u16(data, 0xA0),
        "subtitle_lang": u16(data, 0xA2),
        "unk_0xa4": u16(data, 0xA4),
        "unk_0xa6": u16(data, 0xA6),
        "unk_0xa8": u16(data, 0xA8),
    }
    return f


def walk_itunesdb(data: bytes) -> list:
    """Census of the mhsd lists under mhbd (no full mhit parse yet)."""
    mhbd = parse_mhbd(data)
    if mhbd["magic"] != b"mhbd":
        raise ValueError("not an iTunesDB (mhbd magic missing)")
    lists = []
    off = MHBD_HEADER_LEN
    end = mhbd["total_len"]
    while off + 8 <= end:
        magic = data[off : off + 4]
        if magic != b"mhsd":
            break
        hlen = u32(data, off + 4)
        tlen = u32(data, off + 8)
        idx = u32(data, off + 0x0C)  # iTunesDB: u32 index
        child_off = off + hlen
        child = {"magic": data[child_off : child_off + 4], "count": None}
        if idx == MHSD_TRACK_LIST and child["magic"] == b"mhlt":
            child["count"] = u32(data, child_off + 8)
        elif idx == MHSD_PLAYLIST_LIST and child["magic"] == b"mhlp":
            child["count"] = u32(data, child_off + 8)
        lists.append({"index": idx, "total_len": tlen, "child": child})
        off += tlen
    return mhbd, lists


# --------------------------------------------------------------------------
# ArtworkDB
# --------------------------------------------------------------------------

MHFD_HEADER_LEN = 0x84
MHSD_IMAGE_LIST = 1
MHSD_ALBUM_LIST = 2
MHSD_FILE_LIST = 3
MHOD_TYPE_ALBUM_NAME = 1
MHOD_TYPE_THUMBNAIL = 2
MHOD_TYPE_FILE_NAME = 3
MHOD_TYPE_IMAGE = 5

# libgpod ipod_video_cover_art_info
VIDEO_FORMATS = {1028: (100, 100), 1029: (200, 200)}


def walk_artdb(data: bytes) -> tuple:
    if data[0:4] != b"mhfd":
        raise ValueError("not an ArtworkDB (mhfd magic missing)")
    mhfd = {
        "header_len": u32(data, 4),
        "total_len": u32(data, 8),
        "unknown1": u32(data, 0x0C),
        "unknown2": u32(data, 0x10),
        "num_children": u32(data, 0x14),
        "unknown3": u32(data, 0x18),
        "next_id": u32(data, 0x1C),
        "flags": data[0x2C:0x30].hex(),
        "unknown8": u32(data, 0x30),
    }
    entries = []
    off = MHFD_HEADER_LEN
    end = mhfd["total_len"]
    while off + 8 <= end:
        magic = data[off : off + 4]
        if magic != b"mhsd":
            break
        hlen = u32(data, off + 4)
        tlen = u32(data, off + 8)
        idx = u16(data, off + 0x0C)  # ArtworkDB: u16 index!
        if idx in (MHSD_IMAGE_LIST, MHSD_ALBUM_LIST):
            entries.extend(_walk_mhli(data, off + hlen, off + tlen))
        off += tlen
    return mhfd, entries


def _walk_mhli(data: bytes, start: int, end: int) -> list:
    """Inside an mhsd: mhli list → mhii entries."""
    out = []
    off = start
    while off + 8 <= end:
        if data[off : off + 4] != b"mhli":
            break
        hlen = u32(data, off + 4)
        n_children = u32(data, off + 8)
        child_off = off + hlen
        for _ in range(n_children):
            if data[child_off : child_off + 4] != b"mhii":
                break
            entry, child_off = _parse_mhii(data, child_off)
            if entry:
                out.append(entry)
        off = child_off
        if off >= end:
            break
    return out


def _parse_mhii(data: bytes, off: int) -> tuple:
    hlen = u32(data, off + 4)
    tlen = u32(data, off + 8)
    n_children = u32(data, off + 0x0C)
    entry = {
        "image_id": i32(data, off + 0x10),
        "song_id": u64(data, off + 0x14),
        "rating": i32(data, off + 0x20),
        "orig_date": u32(data, off + 0x28),
        "digitized_date": u32(data, off + 0x2C),
        "orig_img_size": u32(data, off + 0x30),
        "ithmb": None,
        "thumbs": [],
    }
    child_off = off + hlen
    for _ in range(n_children):
        if data[child_off : child_off + 4] != b"mhod":
            break
        mhod_hlen = u32(data, child_off + 4)
        mhod_tlen = u32(data, child_off + 8)
        mhod_type = u16(data, child_off + 0x0C)
        if mhod_type == MHOD_TYPE_FILE_NAME:
            s_len = i32(data, child_off + 0x18)
            enc = data[child_off + 0x1C]
            entry["ithmb"] = cstr(data, child_off + 0x24, s_len, enc)
        elif mhod_type == MHOD_TYPE_THUMBNAIL:
            thumbs = _walk_mhni(data, child_off + mhod_hlen, child_off + mhod_tlen)
            entry["thumbs"].extend(thumbs)
            if thumbs and not entry["ithmb"]:
                entry["ithmb"] = thumbs[0]["ithmb"]
        child_off += mhod_tlen
    return entry, child_off


def _walk_mhni(data: bytes, start: int, end: int) -> tuple:
    """Walk mhni blocks; each may contain mhod children (type 3 = filename)."""
    thumbs = []
    filenames = []
    off = start
    while off + 8 <= end:
        if data[off : off + 4] != b"mhni":
            break
        hlen = u32(data, off + 4)
        tlen = u32(data, off + 8)
        thumb = {
            "format_id": i32(data, off + 0x10),
            "ithmb_offset": u32(data, off + 0x14),
            "image_size": u32(data, off + 0x18),
            "vpad": i16(data, off + 0x1C),
            "hpad": i16(data, off + 0x1E),
            "height": i16(data, off + 0x20),
            "width": i16(data, off + 0x22),
            "ithmb": None,
        }
        # mhni's own children: mhod strings (the ithmb filename)
        child_off = off + hlen
        child_end = off + tlen
        while child_off + 8 <= child_end:
            if data[child_off : child_off + 4] != b"mhod":
                break
            mhod_tlen = u32(data, child_off + 8)
            mhod_type = u16(data, child_off + 0x0C)
            if mhod_type == MHOD_TYPE_FILE_NAME:
                s_len = i32(data, child_off + 0x18)
                enc = data[child_off + 0x1C]
                thumb["ithmb"] = cstr(data, child_off + 0x24, s_len, enc)
            child_off += mhod_tlen
        thumbs.append(thumb)
        off += tlen
    return thumbs


# --------------------------------------------------------------------------
# ithmb decode: RGB565 little-endian (video cover formats 1028/1029)
# --------------------------------------------------------------------------


def decode_rgb565_le(raw: bytes, w: int, h: int, hpad: int, vpad: int) -> list:
    """Decode one ithmb image block. iTunes always allocates the full fixed
    block (100x100x2 or 200x200x2); w/h/pad describe the real content area
    inside it, trailing bytes in the block are padding to ignore."""
    stride = (w + hpad) * 2
    rows = h + vpad
    available = len(raw) // stride
    if available < rows:
        print(
            f"  (note: block holds {available} rows, {rows} declared; clamping)",
            file=sys.stderr,
        )
        rows = available
    pixels = []
    for row in range(h):
        line = []
        base = row * stride
        for x in range(w):
            p = struct.unpack_from("<H", raw, base + x * 2)[0]
            r = (p >> 11) & 0x1F
            g = (p >> 5) & 0x3F
            b = p & 0x1F
            line.append((r << 3, g << 2, b << 3))
        pixels.append(line)
    return pixels


def write_bmp(path: Path, pixels: list, w: int, h: int) -> None:
    row_size = (w * 3 + 3) & ~3
    pixel_bytes = row_size * h
    file_size = 54 + pixel_bytes
    header = b"".join(
        [
            b"BM",
            struct.pack("<I", file_size),
            struct.pack("<I", 0),
            struct.pack("<I", 54),
            struct.pack("<I", 40),  # BITMAPINFOHEADER
            struct.pack("<i", w),
            struct.pack("<i", h),
            struct.pack("<H", 1),
            struct.pack("<H", 24),
            struct.pack("<I", 0),
            struct.pack("<I", pixel_bytes),
            struct.pack("<i", 2835),
            struct.pack("<i", 2835),
            struct.pack("<I", 0),
            struct.pack("<I", 0),
        ]
    )
    with open(path, "wb") as fh:
        fh.write(header)
        for row in reversed(pixels):  # BMP is bottom-up
            # BMP pixel order is BGR, our tuples are (r, g, b)
            fh.write(b"".join(bytes((px[2], px[1], px[0])) for px in row))
            fh.write(b"\x00" * (row_size - w * 3))


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def tree_root_arg(args) -> Path:
    if args.tree_root:
        return Path(args.tree_root)
    hint = "ipod/tree/iPod_Control"
    if not Path(hint).is_dir():
        sys.exit(
            "no default tree copy (ipod/tree/ was dropped; data lives in the "
            "images now). Pass --tree-root: either the mounted device "
            "(/run/media/meznick/'IPOD USER'/iPod_Control) or a loop-mounted "
            "test-device image (mount p2, point at <mount>/iPod_Control)."
        )
    return Path(hint)


def cmd_mhbd(args) -> None:
    data = Path(tree_root_arg(args), "iTunes", "iTunesDB").read_bytes()
    f = parse_mhbd(data)
    if f["magic"] != b"mhbd":
        sys.exit("not an iTunesDB")
    print("== iTunesDB mhbd ==")
    print(f"  file size        {len(data)}")
    print(f"  header_len       {f['header_len']}")
    print(f"  total_len        {f['total_len']}")
    print(f"  unknown1         {f['unknown1']}")
    print(f"  version          0x{f['version']:02x} ({f['version']})")
    print(f"  num_children     {f['num_children']}  (mhsd lists)")
    print(f"  db_id (device)   {f['db_id']}")
    print(f"  platform         {f['platform']} ({'Windows' if f['platform']==2 else 'MacOS' if f['platform']==1 else '?'})")
    print(f"  unk_0x22         0x{f['unk_0x22']:04x} ({f['unk_0x22']})")
    print(f"  id_0x24          {f['id_0x24']}  (LE bytes)")
    print(f"  id_0x24 BE       {f['id_0x24_be']}  (== .itl library persistent id)")
    print(f"  lang             {f['lang']!r}")
    print(f"  pid @0x48        {f['pid']}")
    print(f"  unk_0x50         0x{f['unk_0x50']:08x}")
    print(f"  unk_0x54         0x{f['unk_0x54']:08x}")
    print(f"  hash58           {f['hash58'][:32]}...")
    print(f"  tzoffset         {f['tzoffset']}  (={f['tzoffset']/3600:+.1f}h)")
    print(f"  checksum_type    {f['checksum_type']} (0=hash58,2=hash72,4=hashAB)")
    print(f"  audio/subtitles  {f['audio_lang']}/{f['subtitle_lang']}")
    print(f"  unk_0xa4/a6/a8   {f['unk_0xa4']}/{f['unk_0xa6']}/{f['unk_0xa8']}")


def cmd_census(args) -> None:
    data = Path(tree_root_arg(args), "iTunes", "iTunesDB").read_bytes()
    mhbd, lists = walk_itunesdb(data)
    print("== iTunesDB census ==")
    print(f"  mhbd children (mhsd lists): {mhbd['num_children']}, walked: {len(lists)}")
    total_tracks = 0
    total_pls = 0
    for i, lst in enumerate(lists):
        kind = {1: "tracks", 2: "playlists"}.get(lst["index"], f"type={lst['index']}")
        c = lst["child"]
        print(f"  [{i:3}] mhsd type={lst['index']:>2} ({kind:9}) len={lst['total_len']:>9} child={c['magic'].decode()} count={c['count']}")
        if lst["index"] == MHSD_TRACK_LIST:
            total_tracks += c["count"] or 0
        elif lst["index"] == MHSD_PLAYLIST_LIST:
            total_pls += c["count"] or 0
    print(f"  total tracks: {total_tracks}, total playlists: {total_pls}")


def cmd_artdb(args) -> None:
    root = tree_root_arg(args)
    data = Path(root, "Artwork", "ArtworkDB").read_bytes()
    mhfd, entries = walk_artdb(data)
    print("== ArtworkDB ==")
    print(f"  file size      {len(data)}")
    print(f"  header_len     0x{mhfd['header_len']:x}")
    print(f"  total_len      {mhfd['total_len']}")
    print(f"  unknown1       {mhfd['unknown1']}")
    print(f"  unknown2       {mhfd['unknown2']}")
    print(f"  num_children   {mhfd['num_children']}  (mhii entries declared)")
    print(f"  next_id        {mhfd['next_id']}")
    print(f"  parsed mhii    {len(entries)}")
    per_file = {}
    per_fmt = {}
    for e in entries:
        per_file[e["ithmb"]] = per_file.get(e["ithmb"], 0) + 1
        for t in e["thumbs"]:
            per_fmt[t["format_id"]] = per_fmt.get(t["format_id"], 0) + 1
    print(f"  entries per ithmb: {per_file}")
    print(f"  thumbs per format_id: {per_fmt}")
    limit = args.limit or 8
    print(f"== first {limit} entries ==")
    for e in entries[:limit]:
        print(
            f"  image_id={e['image_id']:<6} song_id=0x{e['song_id']:016x} "
            f"ithmb={e['ithmb']} thumbs={len(e['thumbs'])}"
        )
        for t in e["thumbs"]:
            print(
                f"      fmt={t['format_id']} off={t['ithmb_offset']:<10} "
                f"size={t['image_size']:<8} {t['width']}x{t['height']} "
                f"pad={t['hpad']},{t['vpad']} {t['ithmb']}"
            )


def cmd_art(args) -> None:
    root = tree_root_arg(args)
    data = Path(root, "Artwork", "ArtworkDB").read_bytes()
    _, entries = walk_artdb(data)
    # --art-id addresses the mhii image_id (starts at 0x64), not the list index
    e = next((x for x in entries if x["image_id"] == args.art_id), None)
    if e is None:
        sys.exit(f"no entry with image_id={args.art_id}")
    thumb = e["thumbs"][0] if e["thumbs"] else None
    if not thumb:
        sys.exit("entry has no thumbnail")
    ithmb_name = (thumb["ithmb"] or "").lstrip(":")
    if not ithmb_name:
        sys.exit("entry has no ithmb filename")
    ithmb_path = Path(root, "Artwork", ithmb_name)
    raw = ithmb_path.read_bytes()[
        thumb["ithmb_offset"] : thumb["ithmb_offset"] + thumb["image_size"]
    ]
    expected = {1028: "100x100", 1029: "200x200"}.get(thumb["format_id"], "?")
    print(
        f"image_id={e['image_id']} song_id=0x{e['song_id']:016x} "
        f"fmt={thumb['format_id']} ({expected}) {thumb['width']}x{thumb['height']} "
        f"from {e['ithmb']} @{thumb['ithmb_offset']}"
    )
    pixels = decode_rgb565_le(
        raw, thumb["width"], thumb["height"], thumb["hpad"], thumb["vpad"]
    )
    out = Path(args.out) if args.out else Path(f"/tmp/opencode/ipod-art-{args.art_id}.bmp")
    write_bmp(out, pixels, thumb["width"], thumb["height"])
    print(f"wrote {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description="iPod Video DB inspector")
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--tree-root",
        help="path to iPod_Control (default ipod/tree/iPod_Control if present)",
    )
    sub = ap.add_subparsers(dest="mode", required=True)
    for name in ("mhbd", "census", "artdb"):
        sub.add_parser(name, parents=[parent])
    p = sub.add_parser("art", parents=[parent])
    p.add_argument("--art-id", type=int, required=True, help="mhii image_id")
    p.add_argument("--out")
    for name in ("artdb",):
        sub.choices[name].add_argument("--limit", type=int)
    args = ap.parse_args()
    {"mhbd": cmd_mhbd, "census": cmd_census, "artdb": cmd_artdb, "art": cmd_art}[
        args.mode
    ](args)


if __name__ == "__main__":
    main()
