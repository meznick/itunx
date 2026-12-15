/* One-time sanity probe: prints sizeof/offsetof for the struct fields the
 * Rufin `ipod` crate session reads, compiled against the SAME installed
 * headers the bindgen layouts were generated from. Output is compared
 * against crates/ipod/src/ffi/layouts.rs (spot numbers recorded in that
 * file's header comment). Build: see docs/LIBGPOD.md (same recipe as
 * libgpod_check.c). This is a verification aid, not part of any build. */
#include <gpod/itdb.h>

#include <stddef.h>
#include <stdio.h>

#define P(T, f) printf("offsetof %-24s %s = %zu\n", #T, #f, offsetof(T, f))
#define S(T) printf("sizeof   %-24s   = %zu\n", #T, sizeof(T))

int
main (void)
{
    S(Itdb_iTunesDB);
    P(Itdb_iTunesDB, tracks);
    P(Itdb_iTunesDB, playlists);
    P(Itdb_iTunesDB, device);
    P(Itdb_iTunesDB, version);
    P(Itdb_iTunesDB, id);
    P(Itdb_iTunesDB, tzoffset);

    S(Itdb_Track);
    P(Itdb_Track, itdb);
    P(Itdb_Track, title);
    P(Itdb_Track, album);
    P(Itdb_Track, artist);
    P(Itdb_Track, genre);
    P(Itdb_Track, filetype);
    P(Itdb_Track, composer);
    P(Itdb_Track, albumartist);
    P(Itdb_Track, id);
    P(Itdb_Track, size);
    P(Itdb_Track, tracklen);
    P(Itdb_Track, cd_nr);
    P(Itdb_Track, cds);
    P(Itdb_Track, track_nr);
    P(Itdb_Track, tracks);
    P(Itdb_Track, bitrate);
    P(Itdb_Track, samplerate);
    P(Itdb_Track, year);
    P(Itdb_Track, volume);
    P(Itdb_Track, soundcheck);
    P(Itdb_Track, time_added);
    P(Itdb_Track, time_played);
    P(Itdb_Track, rating);
    P(Itdb_Track, playcount);
    P(Itdb_Track, playcount2);
    P(Itdb_Track, recent_playcount);
    P(Itdb_Track, BPM);
    P(Itdb_Track, dbid);
    P(Itdb_Track, explicit_flag);
    P(Itdb_Track, skipcount);
    P(Itdb_Track, recent_skipcount);
    P(Itdb_Track, has_artwork);
    P(Itdb_Track, artwork);
    P(Itdb_Track, mhii_link);

    S(Itdb_Playlist);
    P(Itdb_Playlist, name);
    P(Itdb_Playlist, type);
    P(Itdb_Playlist, members);
    P(Itdb_Playlist, is_spl);
    P(Itdb_Playlist, id);

    S(Itdb_Artwork);
    P(Itdb_Artwork, thumbnail);
    P(Itdb_Artwork, id);

    S(Itdb_IpodInfo);
    P(Itdb_IpodInfo, model_number);
    P(Itdb_IpodInfo, ipod_model);
    P(Itdb_IpodInfo, ipod_generation);
    P(Itdb_IpodInfo, musicdirs);

    S(GList);
    S(GError);
    return 0;
}
