/* libgpod read-only function check against the post-restore test device.
 * Build: see docs/LIBGPOD.md.  Never point this at a live device. */
#include <gpod/itdb.h>

#include <locale.h>
#include <stdio.h>
#include <gdk-pixbuf/gdk-pixbuf.h>

static void
report_db (Itdb_iTunesDB *db, const gchar *mp)
{
    Itdb_Device *dev = db->device;

    g_print ("== itdb_parse OK ==\n");
    g_print ("  version     : 0x%x\n", db->version);
    g_print ("  id          : %016" G_GINT64_MODIFIER "x\n", db->id);
    g_print ("  tzoffset    : %d\n", db->tzoffset);
    g_print ("  tracks      : %u\n", g_list_length (db->tracks));
    g_print ("  playlists   : %u\n", g_list_length (db->playlists));
    g_print ("  uuid        : %s\n", itdb_device_get_uuid (dev));
    g_print ("  model sysinfo ModelNumStr: %s\n",
             itdb_device_get_sysinfo (dev, "ModelNumStr"));
    g_print ("  model sysinfo SerialNumber: %s\n",
             itdb_device_get_sysinfo (dev, "SerialNumber"));
    {
        const Itdb_IpodInfo *info = itdb_device_get_ipod_info (dev);
        g_print ("  ipod_info   : %s\n", info ? "present" : "NULL");
        if (info)
            g_print ("    model_number=%s ipod_model=%d generation=%d musicdirs=%u\n",
                     info->model_number ? info->model_number : "(null)",
                     info->ipod_model, info->ipod_generation, info->musicdirs);
    }
    g_print ("  mountpoint set: %s\n", mp);
}

static void
report_stats (Itdb_iTunesDB *db)
{
    GList *it;
    guint with_art = 0, with_rating = 0, with_sc = 0, with_vol = 0, with_plc = 0;

    for (it = db->tracks; it != NULL; it = it->next) {
        Itdb_Track *t = it->data;
        if (t->artwork && t->artwork->thumbnail)
            with_art++;
        if (t->rating)
            with_rating++;
        if (t->soundcheck)
            with_sc++;
        if (t->volume)
            with_vol++;
        if (t->playcount)
            with_plc++;
    }
    g_print ("== track stats coverage ==\n");
    g_print ("  with artwork thumbnails: %u\n", with_art);
    g_print ("  rating!=0: %u  soundcheck!=0: %u  volume!=0: %u  playcount!=0: %u\n",
             with_rating, with_sc, with_vol, with_plc);

    /* spot-check: print the first 3 tracks fully + a few fields */
    it = db->tracks;
    for (guint i = 0; it != NULL && i < 3; it = it->next, i++) {
        Itdb_Track *t = it->data;
        g_print ("  [%u] dbid=%016" G_GINT64_MODIFIER "x\n", i, t->dbid);
        g_print ("      %s - %s - %s\n", t->artist ? t->artist : "?",
                 t->album ? t->album : "?", t->title ? t->title : "?");
        g_print ("      rating=%u playcount=%u playcount2=%u recent_playcount=%u "
                 "skipcount=%u recent_skipcount=%u\n",
                 t->rating, t->playcount, t->playcount2, t->recent_playcount,
                 t->skipcount, t->recent_skipcount);
        g_print ("      soundcheck=%u volume=%d lastplayed=%u explicit=%d "
                 "size=%llu length=%u\n",
                 t->soundcheck, t->volume,
                 (guint)t->time_played, t->explicit_flag,
                 (unsigned long long)t->size, t->tracklen);
        g_print ("      artwork=%s\n",
                 t->artwork && t->artwork->thumbnail ? "yes" : "no");
    }
}

static void
decode_one_cover (Itdb_iTunesDB *db, const gchar *outpath)
{
    GList *it;

    for (it = db->tracks; it != NULL; it = it->next) {
        Itdb_Track *t = it->data;
        GList *thumbs;

        if (!t->artwork || !t->artwork->thumbnail)
            continue;
        thumbs = itdb_thumb_to_pixbufs (db->device, t->artwork->thumbnail);
        if (thumbs) {
            GdkPixbuf *pb = thumbs->data;
            gint w = 0, h = 0;
            g_object_get (G_OBJECT (pb), "width", &w, "height", &h, NULL);
            g_print ("== cover decode ==\n");
            g_print ("  track dbid=%016" G_GINT64_MODIFIER "x %s - %s\n",
                     t->dbid, t->artist ? t->artist : "?",
                     t->title ? t->title : "?");
            g_print ("  thumbnails decoded: %u, first is %dx%d\n",
                     g_list_length (thumbs), w, h);
            gdk_pixbuf_save (pb, outpath, "png", NULL, NULL);
            g_print ("  saved %s\n", outpath);
            g_list_free_full (thumbs, g_object_unref);
            return;
        }
    }
    g_print ("== cover decode == no track with decodable thumbnails\n");
}

static void
report_playlists (Itdb_iTunesDB *db)
{
    GList *it;

    g_print ("== playlists ==\n");
    for (it = db->playlists; it != NULL; it = it->next) {
        Itdb_Playlist *pl = it->data;
        g_print ("  \"%s\" type=%d spl=%s members=%u\n",
                 pl->name ? pl->name : "?",
                 pl->type, pl->is_spl ? "yes" : "no",
                 pl->members ? g_list_length (pl->members) : 0);
    }
}

int
main (int argc, char **argv)
{
    Itdb_iTunesDB *db;
    GError *error = NULL;

    if (argc < 3) {
        g_print ("usage: %s <iTunesDB-unused> <mountpoint-dir>\n", argv[0]);
        return 1;
    }

    setlocale (LC_ALL, "");
    db = itdb_parse (argv[2], &error);
    if (db == NULL) {
        g_print ("itdb_parse failed: %s\n",
                 error ? error->message : "unknown error");
        return 1;
    }

    report_db (db, argv[2]);
    report_playlists (db);
    report_stats (db);
    decode_one_cover (db, argc > 3 ? argv[3] : "/tmp/opencode/libgpod-check/cover.png");

    itdb_free (db);
    return 0;
}
