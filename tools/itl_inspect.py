#!/usr/bin/env python3
"""
CLI over the ``app.parser`` parser: dump an iTunes Library.itl file and
optionally cross-check it against the iTunes Library.xml export.

All .itl parsing lives in ``app.parser`` and ``app.sections`` (the
envelope, the msdh section walk, the mith/mhoh track records and the
verified field map in ``app.__init__``); this file only formats the parsed
data for the terminal. The XML side of the
cross-check (a plist export iTunes never reads back) is handled here.

Offsets marked VERIFIED in the field map were confirmed against the XML
export (or, for Sound Check, against the iTunNORM tag inside the audio
files) on a real library (iTunes 12.13.10.3, Windows); NOTES.md §3 has the
details.
"""

import argparse
import plistlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.parser import ITL
from app.utils import mac_epoch_to_dt  # noqa: E402


def cmd_info(itl):
    h = itl.header
    info = {
        "file_size": itl.header_len + len(itl.compressed_body),
        "header_size": itl.header_len,
        "version": h.itunes_version,
        "persistent_id": f"{h.library_pid:016X}",
        "crypt_size": h.crypt_len,
        "compressed_size": len(itl.compressed_body),
        "decompressed_size": len(itl.body),
    }
    print("== header ==")
    for k, v in info.items():
        print(f"  {k:18} {v}")
    print("\n== sections ==")
    for sec in itl.inner_sections:
        print(
            f"  @0x{sec.offset:<9x} len={sec.total_len:<9} "
            f"child={sec.child!r:<8} hlen={sec.child_header_len!s:<5} "
            f"count={sec.item_count}"
        )


def cmd_tracks(tracks, limit):
    print(f"== tracks: {len(tracks)} ==")
    for track in tracks[:limit]:
        f = track.values
        added = f.get("date_added")
        played = f.get("play_date")
        print(
            f"  #{f['track_id']:<6} pc={f['play_count']:<3} rating={f['rating']:<3} "
            f"skip={f['skip_count']:<2} cr={f['content_rating']:#04x} "
            f"added={mac_epoch_to_dt(added) if added else '-'} "
            f"played={mac_epoch_to_dt(played) if played else '-'} "
            f"{f.get('artist', '?')} - {f.get('name', '?')}"
        )


def cmd_verify(tracks, xml_path):
    xml = plistlib.load(open(xml_path, "rb"))["Tracks"]
    # the .itl keeps a second list (purchased items) that duplicates tracks
    # from the first one; dedupe by track_id so the numbers stay comparable
    seen, unique = set(), []
    for track in tracks:
        track_id = track.fields["track_id"]
        if track_id not in seen:
            seen.add(track_id)
            unique.append(track)
    tracks = unique
    checks = {
        "play_count": ("Play Count", "play_count"),
        "rating": ("Rating", "rating"),
        "skip_count": ("Skip Count", "skip_count"),
        "play_date": ("Play Date", "play_date"),
    }
    print(f"== cross-check vs {xml_path} ==")
    print(f"  xml tracks: {len(xml)}   itl tracks: {len(tracks)}")
    for label, (xml_key, itl_key) in checks.items():
        ok = bad = 0
        for track in tracks:
            x = xml.get(str(track.fields["track_id"]))
            if not x or xml_key not in x:
                continue
            if track.fields[itl_key] == x[xml_key]:
                ok += 1
            else:
                bad += 1
        print(f"  {label:12} ok={ok:<5} bad={bad}")

    itl_ids = {track.fields["track_id"] for track in tracks}
    xml_ids = {int(k) for k in xml}
    print(f"  ids only in itl: {sorted(itl_ids - xml_ids)[:10]}")
    print(f"  ids only in xml: {sorted(xml_ids - itl_ids)[:10]}")


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("itl", help="path to 'iTunes Library.itl'")
    ap.add_argument("--xml", help="path to 'iTunes Library.xml' for cross-check")
    ap.add_argument("--limit", type=int, default=10, help="how many tracks to print")
    args = ap.parse_args()

    itl = ITL(open(args.itl, "rb").read())
    cmd_info(itl)
    tracks = itl.tracks()
    print()
    cmd_tracks(tracks, args.limit)
    if args.xml:
        print()
        cmd_verify(tracks, args.xml)


if __name__ == "__main__":
    sys.exit(main())
