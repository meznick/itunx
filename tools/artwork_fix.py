#!/usr/bin/env python3
"""Artwork gap repair for the iTunes library (b018, task #1, slice S1).

Finds tracks that have no embedded cover in their media file (Rufin renders
embedded art only, so these show no cover even though iTunes displays one
from its cache/store), groups them by album, and proposes covers in the
fixed order of the owner decision D-2:

  1. Deezer API (artist + album, keyless)
  2. manual download (a row the owner fills in the report)
  3. the track's own .itc2 cache art (decoded per docs/FUNDAMENTALS.md §9)

The cache is read-only for us — never modified. The .itl is never
written by this tool either; only the report, preview downloads and (on
apply) the media files' tags.

Usage:
  python3 tools/artwork_fix.py enumerate "<iTunes Library.itl>" \
      [--media-folder PATH] [--work-dir DIR] [--limit N]
      # scans, queries Deezer, downloads previews, writes
      # <work-dir>/report.json — the dry run to approve (A1).
      # For albums where Deezer guessed wrong or came up empty: drop an
      # image file into <work-dir>/previews/ and set that album's
      # "manual" field in report.json to the file name. For albums where
      # no original art exists at all (mashups, niche releases): set
      # "skip": 1 — verify counts them separately and apply leaves them
      # alone.

  python3 tools/artwork_fix.py verify --report <work-dir>/report.json
      # pre-flight: checks every manual image is present and readable,
      # every album resolves to a source, and all target files still
      # exist. Exit 0 = ready for apply, 1 = issues to fix.

  python3 tools/artwork_fix.py apply "<iTunes Library.itl>" \
      --report <work-dir>/report.json [--dry-run]
      # embeds the approved covers into the artless tracks' files
      # (mutagen), logs to <work-dir>/applied.log. Source per album:
      # manual (report field) > Deezer preview > cache preview.
"""

import argparse
import json
import os
import struct
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.parser import ITL  # noqa: E402  (parser, read-only here)

UA = {"User-Agent": "rufin-artwork-fix/0.1"}
DEEZER = "https://api.deezer.com/search/album?limit=1&q={q}"

# Only audio containers are artwork candidates. Non-music items iTunes
# also keeps (digital booklets in Books/, etc.) have no embedded-art
# pipeline and must not show up as artless.
AUDIO_EXTS = (".mp3", ".m4a", ".m4b", ".mp4", ".m4v", ".flac")


# ---------------------------------------------------------------- parsing

def guest_media_folder(itl):
    """mhgh field type 511: a bare UTF-16LE Windows path (verified
    vs the XML Music Folder key). The mhgh element carries its own
    header before the mhoh-style fields."""
    body = itl.body
    for sec in itl.inner_sections:
        if sec.kind != "mhgh" or sec.child is None:
            continue
        off = sec.offset + sec.header_len + sec.child_header_len
        end = sec.end
        while off + 12 <= end:
            ftype = struct.unpack_from("<I", body, off + 0x0C)[0]
            ftlen = struct.unpack_from("<I", body, off + 8)[0]
            if ftype == 0x01FF:
                ohlen = struct.unpack_from("<I", body, off + 4)[0]
                raw = body[off + ohlen : off + ftlen]
                if len(raw) % 2 == 0:
                    text = raw.decode("utf-16-le", "replace").rstrip("\x00")
                    if text:
                        return text
            off += ftlen
    return None


def windows_to_uri(windows):
    """\\10.0.2.4\\qemu\\iTunes -> //10.0.2.4/qemu/iTunes (UNC keeps both
    leading slashes)."""
    return windows.strip().replace("\\", "/")


def map_local_path(local_root, uri_prefix, track_fields):
    """Map a track's location to a host path. URI form is authoritative;
    the type-13 form is a latin-1-recovered fallback (itl-sync paths.rs
    convention)."""
    uri = track_fields.get("location_uri")
    if uri:
        path = urllib.parse.unquote(uri)
        if path.startswith("file://localhost"):
            path = path[len("file://localhost") :]
        elif path.startswith("file://"):
            path = urllib.parse.urlparse(uri).path
        if path.startswith(uri_prefix):
            return os.path.normpath(os.path.join(local_root, path[len(uri_prefix) :].lstrip("/")))
        return None
    win = track_fields.get("location_path")
    if win:
        rel = win.replace("\\", "/").lstrip("/")
        if rel.lower().startswith(uri_prefix.lower()):
            return os.path.normpath(os.path.join(local_root, rel[len(uri_prefix) :].lstrip("/")))
    return None


def track_fields(itl):
    """All text fields + mith scalars of every track, deduped by pid."""
    tracks = {}
    for item in itl.tracks():
        fields = dict(item.values)
        pid = fields.get("artwork_key", 0)  # mith @0x80 = PID (VERIFIED)
        fields["pid"] = pid
        # keep the located copy (mirrors the survey's duplicate rule)
        if pid not in tracks or fields.get("location_uri"):
            tracks[pid] = fields
    return tracks


# ------------------------------------------------------------- embedded art

def has_embedded_art(path):
    try:
        from mutagen.mp3 import MP3
        from mutagen.mp4 import MP4
        from mutagen.flac import FLAC
    except ImportError:
        raise SystemExit("mutagen is required")
    lower = path.lower()
    try:
        if lower.endswith((".mp3",)):
            tags = MP3(path).tags
            return bool(tags and any(k.startswith("APIC") for k in tags.keys()))
        if lower.endswith((".m4a", ".m4b", ".mp4")):
            return bool(MP4(path).tags and "covr" in MP4(path).tags)
        if lower.endswith(".flac"):
            return bool(FLAC(path).pictures)
    except Exception as exc:
        return "error:" + str(exc)[:80]
    return False  # unknown container: report as artless? -> False


# ------------------------------------------------------------- .itc2 decode

def find_itc2(artwork_root, lib_pid, key_hex):
    """Cache/<lib_pid>/xx/xx/xx/<lib_pid>-<key>.itc2; glob fallback."""
    cache_dir = os.path.join(artwork_root, "Cache", f"{lib_pid:x}")
    if not os.path.isdir(cache_dir):
        return None
    want = f"{lib_pid:x}-{key_hex}.itc2"
    for root, _dirs, files in os.walk(cache_dir):
        for name in files:
            if name.lower() == want.lower():
                return os.path.join(root, name)
    return None


def decode_itc2(path):
    """Decode the largest cover in an .itc2 file (docs/FUNDAMENTALS.md §9):
    big-endian
    atoms, itch header then item atoms carrying raw BGRA. Returns
    (width, height, bytes) as RGBA, or None."""
    try:
        from PIL import Image
    except ImportError:
        return None
    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 0x11C + 8 or data[:4] != b"itch":
        return None
    best = None
    off = 0x11C
    while off + 8 <= len(data):
        size, tag = struct.unpack_from(">I4s", data, off)
        if size < 8 or off + size > len(data):
            break
        if tag == b"item" and size > 40:
            # payload: lib PID (8 LE), track key (8 LE), 'locl', 'bGRA',
            # then width/height u32s (try LE then BE) + raw BGRA raster
            for order in ("<", ">"):
                w, h = struct.unpack_from(order + "II", data, off + 32)
                if w * h * 4 == size - 40:
                    raster = data[off + 40 : off + size]
                    if w in (128, 256, 400) and h in (128, 256, 400):
                        img = Image.frombytes("RGBA", (w, h), raster, "raw", "BGRA")
                        if best is None or w * h > best[0] * best[1]:
                            best = (img, w, h)
                    break
        off += size
    return best


# ---------------------------------------------------------------- Deezer

def deezer_candidates(artist, album):
    query = f'artist:"{artist}" album:"{album}"'
    url = DEEZER.format(q=urllib.parse.quote(query))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
            payload = json.load(r)
    except Exception as exc:
        return {"query": query, "status": f"error: {exc}"}
    if not payload.get("data"):
        return {"query": query, "status": "no results"}
    # /search/album returns album objects directly
    hit = payload["data"][0]
    cover = hit.get("cover_xl") or hit.get("cover_big") or hit.get("cover")
    return {
        "query": query,
        "status": "ok",
        "deezer_album": hit.get("title"),
        "deezer_artist": hit.get("artist", {}).get("name"),
        "cover_url": cover,
    }


def download(url, path):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            data = r.read()
        with open(path, "wb") as fh:
            fh.write(data)
        return path
    except Exception as exc:
        return f"error: {exc}"


# ---------------------------------------------------------------- report

def enumerate_command(args):
    itl = ITL(Path(args.lib).read_bytes())
    local_root = os.path.abspath(args.media_folder) if args.media_folder else os.path.dirname(
        os.path.abspath(args.lib)
    )
    work_dir = os.path.abspath(args.work_dir)
    os.makedirs(os.path.join(work_dir, "previews"), exist_ok=True)

    guest = guest_media_folder(itl)
    if guest is None:
        raise SystemExit("no mhgh field 511 in this library — cannot map paths")
    uri_prefix = windows_to_uri(guest)
    lib_pid = itl.header.library_pid
    print(f"guest media folder: {guest!r}  local root: {local_root}")

    artless = {}  # album key -> list of track dicts
    missing = []
    skipped_non_audio = []
    scanned = 0
    for pid, fields in track_fields(itl).items():
        scanned += 1
        path = map_local_path(local_root, uri_prefix, fields)
        if not path:
            continue
        if not path.lower().endswith(AUDIO_EXTS):
            skipped_non_audio.append(
                {"pid": f"{pid:016x}", "title": fields.get("name"), "path": path}
            )
            continue
        if not os.path.isfile(path):
            missing.append({"pid": pid, "title": fields.get("name"), "path": path})
            continue
        art = has_embedded_art(path)
        if art is not False and not isinstance(art, str):
            continue
        if isinstance(art, str):
            missing.append({"pid": pid, "title": fields.get("name"), "path": path, "error": art})
            continue
        album_key = (
            fields.get("album_artist") or fields.get("artist") or "<unknown>",
            fields.get("album") or "<unknown album>",
        )
        artless.setdefault(album_key, []).append(
            {
                "pid": f"{pid:016x}",
                "title": fields.get("name"),
                "artist": fields.get("artist"),
                "path": path,
                "key_hex": f"{pid:016x}",
            }
        )
        if args.limit and len(artless) >= args.limit:
            break

    albums = []
    for (album_artist, album), tracks in sorted(artless.items()):
        entry = {
            "index": len(albums),
            "album_artist": album_artist,
            "album": album,
            "artless_tracks": tracks,
            "deezer": deezer_candidates(album_artist, album),
            "cache_previews": [],
            "manual": None,
            "skip": 0,
        }
        if entry["deezer"].get("cover_url"):
            dest = os.path.join(work_dir, "previews", f"{len(albums):03d}-deezer.jpg")
            result = download(entry["deezer"]["cover_url"], dest)
            entry["deezer"]["preview"] = dest if isinstance(result, str) and result == dest else result
        for track in tracks:
            itc2 = find_itc2(
                os.path.join(local_root, "Album Artwork"), lib_pid, track["key_hex"]
            )
            if itc2:
                decoded = decode_itc2(itc2)
                if decoded:
                    img, w, h = decoded
                    dest = os.path.join(work_dir, "previews", f"{len(albums):03d}-cache-{w}.png")
                    img.save(dest)
                    entry["cache_previews"].append(
                        {"track": track["title"], "size": f"{w}x{h}", "preview": dest}
                    )
        albums.append(entry)

    report = {
        "library": args.lib,
        "local_root": local_root,
        "guest_media_folder": guest,
        "tracks_scanned": scanned,
        "artless_albums": len(albums),
        "artless_tracks": sum(len(a["artless_tracks"]) for a in albums),
        "missing_files": missing,
        "skipped_non_audio": skipped_non_audio,
        "albums": albums,
    }
    report_path = os.path.join(work_dir, "report.json")
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"report: {report_path}")
    print(
        f"artless albums: {len(albums)}, artless tracks: {report['artless_tracks']}, "
        f"missing files: {len(missing)}, skipped non-audio: {len(skipped_non_audio)}"
    )
    for album in albums:
        src = "manual" if album["manual"] else (
            f"deezer({album['deezer'].get('status')})" if album["deezer"].get("status") == "ok"
            else f"cache({len(album['cache_previews'])})"
        )
        print(
            f"  [{album['index']:3d}] {album['album_artist']!r} — {album['album']!r}: "
            f"{len(album['artless_tracks'])} artless, source: {src}"
        )


def normalized_name(path):
    return os.path.splitext(os.path.basename(path))[0] + ".normalized.jpg"


MAX_COVER_PX = 600


def normalize_image(src, dst):
    """Prepare a cover for embedding: convert to RGB, downscale to at
    most 600px on the longest side (LANCZOS — never upscales), save as
    JPEG quality 90. One uniform step for manual, Deezer and cache
    sources, so every embedded cover has the same shape and size class
    (iTunes' own embedded art is typically 300-600px)."""
    try:
        from PIL import Image

        with Image.open(src) as img:
            img = img.convert("RGB")
            if max(img.size) > MAX_COVER_PX:
                img.thumbnail((MAX_COVER_PX, MAX_COVER_PX), Image.Resampling.LANCZOS)
            img.save(dst, "JPEG", quality=90)
        return True
    except Exception:
        return False


def image_readable(path):
    try:
        from PIL import Image

        with Image.open(path) as img:
            img.verify()
        return True
    except Exception:
        return False


def verify_command(args):
    """Pre-flight for the report: every album must resolve to a source,
    every manual image must be present and readable, every target file
    must still exist. Read-only (no normalization written)."""
    try:
        with open(args.report, encoding="utf-8") as fh:
            report = json.load(fh)
    except Exception as exc:
        raise SystemExit(f"cannot read report: {exc}")
    if "albums" not in report:
        raise SystemExit("report has no 'albums' list — not a valid enumerate report")

    previews_dir = os.path.join(os.path.dirname(os.path.abspath(args.report)), "previews")
    issues = 0
    warnings = 0
    skipped = 0
    manual_names = set()
    generated_names = set()

    for album in report["albums"]:
        label = f"[{album['index']:3d}] {album['album_artist']!r} — {album['album']!r}"
        if album.get("skip"):
            skipped += 1
            print(f"  {label}: skipped (skip=1)")
            continue
        manual = album.get("manual")
        if manual:
            manual_names.add(os.path.basename(manual) if os.path.isabs(manual) else manual)
            path = manual if os.path.isabs(manual) else os.path.join(previews_dir, manual)
            if not os.path.isfile(path):
                print(f"  {label}: manual file missing: {manual}")
                issues += 1
            elif not image_readable(path):
                print(f"  {label}: manual file not a readable image: {manual}")
                issues += 1
            else:
                print(f"  {label}: manual OK ({manual})")
        elif album["deezer"].get("preview"):
            generated_names.add(os.path.basename(album["deezer"]["preview"]))
            if os.path.isfile(album["deezer"]["preview"]):
                print(f"  {label}: deezer preview OK")
            else:
                print(
                    f"  {label}: deezer preview missing — re-run enumerate or set \"manual\""
                )
                issues += 1
        elif album["cache_previews"]:
            generated_names.add(os.path.basename(album["cache_previews"][0]["preview"]))
            if os.path.isfile(album["cache_previews"][0]["preview"]):
                print(f"  {label}: cache preview OK")
            else:
                print(f"  {label}: cache preview missing — set \"manual\"")
                issues += 1
        else:
            print(f"  {label}: NO SOURCE — set \"manual\" in the report")
            issues += 1

        for track in album["artless_tracks"]:
            if not os.path.isfile(track["path"]):
                print(f"    ! target file missing: {track['path']}")
                issues += 1
            elif has_embedded_art(track["path"]) is True:
                print(
                    f"    ~ target gained embedded art since enumerate "
                    f"(will be replaced): {track['title']}"
                )
                warnings += 1

    if os.path.isdir(previews_dir):
        for name in sorted(os.listdir(previews_dir)):
            if name in manual_names or name in generated_names or name.endswith(".normalized.jpg"):
                continue
            print(f"  ? orphan file in previews (not referenced): {name}")
            warnings += 1

    print()
    print(f"verify: {issues} issue(s), {warnings} warning(s), {skipped} skipped")
    if issues:
        print("NOT READY — fix the issues above, then re-run verify")
        raise SystemExit(1)
    print("READY — run apply with --report " + args.report)


def apply_command(args):
    with open(args.report, encoding="utf-8") as fh:
        report = json.load(fh)
    previews_dir = os.path.join(os.path.dirname(os.path.abspath(args.report)), "previews")
    log_path = os.path.join(os.path.dirname(args.report), "applied.log")
    changed = []
    needs_manual = []
    skipped = 0
    for album in report["albums"]:
        if album.get("skip"):
            skipped += 1
            print(
                f"  [{album['index']}] {album['album_artist']} — {album['album']}: skipped (skip=1)"
            )
            continue
        source_path = None
        source_name = None
        manual = album.get("manual")
        if manual:
            source_path = manual if os.path.isabs(manual) else os.path.join(previews_dir, manual)
            source_name = "manual"
            normalized = os.path.join(previews_dir, normalized_name(manual))
            if os.path.isfile(source_path) and normalize_image(source_path, normalized):
                source_path = normalized
            elif not os.path.isfile(source_path):
                print(
                    f"  [{album['index']}] {album['album_artist']} — {album['album']}: "
                    f"manual file not found: {manual}"
                )
                continue
            else:
                print(
                    f"  [{album['index']}] {album['album_artist']} — {album['album']}: "
                    f"manual file is not a readable image: {manual}"
                )
                continue
        elif album["deezer"].get("preview") and os.path.isfile(album["deezer"]["preview"]):
            normalized = os.path.join(previews_dir, normalized_name(album["deezer"]["preview"]))
            if normalize_image(album["deezer"]["preview"], normalized):
                source_path, source_name = normalized, "deezer"
            else:
                print(
                    f"  [{album['index']}] {album['album_artist']} — {album['album']}: "
                    f"deezer preview not readable — set \"manual\""
                )
                needs_manual.append(
                    (
                        album["index"],
                        album["album_artist"],
                        album["album"],
                        len(album["artless_tracks"]),
                    )
                )
                continue
        elif album["cache_previews"]:
            normalized = os.path.join(
                previews_dir, normalized_name(album["cache_previews"][0]["preview"])
            )
            if normalize_image(album["cache_previews"][0]["preview"], normalized):
                source_path, source_name = normalized, "cache"
            else:
                print(
                    f"  [{album['index']}] {album['album_artist']} — {album['album']}: "
                    f"cache preview not readable — set \"manual\""
                )
                needs_manual.append(
                    (
                        album["index"],
                        album["album_artist"],
                        album["album"],
                        len(album["artless_tracks"]),
                    )
                )
                continue
        if not source_path or not os.path.isfile(source_path):
            needs_manual.append(
                (album["index"], album["album_artist"], album["album"], len(album["artless_tracks"]))
            )
            print(
                f"  [{album['index']}] {album['album_artist']} — {album['album']}: no source, skipped"
            )
            continue
        if args.dry_run:
            print(
                f"  [{album['index']}] dry-run: {len(album['artless_tracks'])} tracks "
                f"<- {source_name} {source_path}"
            )
            continue
        count = 0
        for track in album["artless_tracks"]:
            if embed_image(track["path"], source_path):
                changed.append((track["path"], source_path))
                count += 1
        print(
            f"  [{album['index']}] {album['album_artist']} — {album['album']}: "
            f"embedded into {count} files ({source_name})"
        )
    if needs_manual:
        print("\nalbums needing a manual cover (drop into previews/ and set \"manual\" in the report):")
        for idx, artist, album, n in needs_manual:
            print(f"  [{idx:3d}] {artist!r} — {album!r}: {n} artless tracks")
    with open(log_path, "a", encoding="utf-8") as fh:
        for track_path, src in changed:
            fh.write(f"{track_path}\t{src}\n")
    print(f"changed: {len(changed)} files, skipped albums: {skipped}, log: {log_path}")


def embed_image(path, image_path):
    from mutagen.mp3 import MP3
    from mutagen.id3 import APIC
    from mutagen.mp4 import MP4, MP4Cover

    with open(image_path, "rb") as fh:
        data = fh.read()
    lower = path.lower()
    try:
        if lower.endswith(".mp3"):
            audio = MP3(path)
            if audio.tags is None:
                audio.add_tags()
            audio.tags.add(
                APIC(encoding=3, mime="image/jpeg" if data[:3] == b"\xff\xd8\xff" else "image/png",
                     type=3, desc="Cover", data=data)
            )
            audio.save()
            return True
        if lower.endswith((".m4a", ".m4b", ".mp4")):
            audio = MP4(path)
            if audio.tags is None:
                audio.add_tags()
            fmt = MP4Cover.FORMAT_JPEG if data[:3] == b"\xff\xd8\xff" else MP4Cover.FORMAT_PNG
            audio.tags["covr"] = [MP4Cover(data, imageformat=fmt)]
            audio.save()
            return True
    except Exception as exc:
        print(f"    ! {path}: {exc}")
    return False


def main():
    parser = argparse.ArgumentParser(description="artwork gap repair (b018 S1)")
    sub = parser.add_subparsers(dest="command", required=True)
    en = sub.add_parser("enumerate")
    en.add_argument("lib")
    en.add_argument("--media-folder")
    en.add_argument("--work-dir", default="/tmp/opencode/artwork")
    en.add_argument("--limit", type=int)
    en.set_defaults(func=enumerate_command)
    ve = sub.add_parser("verify")
    ve.add_argument("--report", required=True)
    ve.set_defaults(func=verify_command)
    ap = sub.add_parser("apply")
    ap.add_argument("lib")
    ap.add_argument("--report", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.set_defaults(func=apply_command)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
