#!/usr/bin/env python3
import os, json, time, shutil, struct, wave, subprocess, tempfile, threading
from collections import Counter
from datetime import datetime
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio

SAVE_DIR = os.path.expanduser("~/Music/QuickNSimpleAudio")
os.makedirs(SAVE_DIR, exist_ok=True)
AUDIO_EXTS = {".mp3", ".m4a", ".flac", ".ogg", ".wav"}

CSS_NORMAL = b"""
box button, grid button, notebook button, scrolledwindow button { padding: 6px 10px; border-radius: 7px; font-weight: 600; }
.big-title { font-size: 17px; font-weight: 700; }
.status-bar { font-size: 14px; font-weight: 600; padding: 4px; }
"""

CSS_HIGH_CONTRAST = b"""
window, box, notebook, scrolledwindow { background-color: #0b0d12; color: #ffffff; font-size: 17px; }
entry, spinbutton, treeview { background-color: #141821; color: #ffeb3b; font-size: 17px; }
button { background: #1f2636; color: #ffffff; border: 2px solid #ffeb3b; padding: 9px 12px; border-radius: 9px; font-weight: 700; }
button.suggested-action { background: #ffeb3b; color: #000000; }
label { color: #ffffff; }
.big-title { font-size: 20px; font-weight: 800; color: #ffeb3b; }
"""

def _decode_id3_text(raw):
    if not raw: return ""
    enc, body = raw[0], raw[1:]
    try:
        dec = "utf-16" if enc == 1 else ("utf-16-be" if enc == 2 else ("utf-8" if enc == 3 else "latin-1"))
        return body.decode(dec, errors="ignore").replace("\x00", "").strip()
    except Exception:
        return body.decode("latin-1", errors="ignore").replace("\x00", "").strip()

def read_clean_tags(fp, allow_ffprobe=False):
    tags = {}
    if os.path.splitext(fp)[1].lower() == ".mp3":
        try:
            with open(fp, "rb") as f:
                hdr = f.read(10)
                if len(hdr) == 10 and hdr[:3] == b"ID3":
                    ver = hdr[3]
                    tag_len = ((hdr[6]&0x7f)<<21)|((hdr[7]&0x7f)<<14)|((hdr[8]&0x7f)<<7)|(hdr[9]&0x7f)
                    end = 10 + tag_len
                    if ver == 2:
                        fmap2 = {b"TT2": "title", b"TP1": "artist", b"TP2": "album_artist", b"TAL": "album"}
                        while f.tell() + 6 <= end and len(tags) < 4:
                            fh = f.read(6)
                            if len(fh) < 6 or fh[:3] == b"\x00\x00\x00": break
                            fid = fh[:3]
                            fsz = int.from_bytes(fh[3:6], "big")
                            if fsz <= 0 or f.tell() + fsz > end: break
                            if fid in fmap2:
                                val = _decode_id3_text(f.read(fsz))
                                if val: tags[fmap2[fid]] = val
                            else:
                                f.seek(fsz, os.SEEK_CUR)
                    else:
                        fmap = {b"TIT2": "title", b"TPE1": "artist", b"TPE2": "album_artist", b"TALB": "album"}
                        while f.tell() + 10 <= end and len(tags) < 4:
                            fh = f.read(10)
                            if len(fh) < 10: break
                            fid = fh[:4]
                            if fid == b"\x00\x00\x00\x00": break
                            fsz = (((fh[4]&0x7f)<<21)|((fh[5]&0x7f)<<14)|((fh[6]&0x7f)<<7)|(fh[7]&0x7f)) if ver == 4 else int.from_bytes(fh[4:8], "big")
                            if fsz <= 0 or f.tell() + fsz > end: break
                            if fid in fmap:
                                val = _decode_id3_text(f.read(fsz))
                                if val: tags[fmap[fid]] = val
                            else:
                                f.seek(fsz, os.SEEK_CUR)
                if not tags:
                    f.seek(0, os.SEEK_END)
                    if f.tell() >= 128:
                        f.seek(-128, os.SEEK_END)
                        t1 = f.read(128)
                        if t1[:3] == b"TAG":
                            t = t1[3:33].decode("latin-1", errors="ignore").replace("\x00", "").strip()
                            a = t1[33:63].decode("latin-1", errors="ignore").replace("\x00", "").strip()
                            al = t1[63:93].decode("latin-1", errors="ignore").replace("\x00", "").strip()
                            if t: tags["title"] = t
                            if a: tags["artist"] = a
                            if al: tags["album"] = al
        except Exception:
            pass
    if tags or not allow_ffprobe:
        return tags
    r = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format_tags=title,artist,album_artist,album", "-of", "json", fp], capture_output=True, text=True)
    try:
        return {k.lower(): v.strip() for k, v in json.loads(r.stdout or "{}").get("format", {}).get("tags", {}).items() if v and v.strip()}
    except Exception:
        return {}

def detect_phone_music_dirs():
    found = []
    gv = f"/run/user/{os.getuid()}/gvfs"
    if os.path.isdir(gv):
        for dev in sorted(os.listdir(gv)):
            if "mtp:" in dev or "gphoto2:" in dev:
                base = os.path.join(gv, dev)
                for sub in sorted(os.listdir(base)):
                    sp = os.path.join(base, sub)
                    if os.path.isdir(sp):
                        mus = os.path.join(sp, "Music")
                        found.append((f"Phone ({sub})", mus if os.path.isdir(mus) else sp))
    media_u = f"/media/{os.environ.get('USER', '')}"
    if os.path.isdir(media_u):
        for drv in sorted(os.listdir(media_u)):
            dp = os.path.join(media_u, drv)
            if os.path.isdir(dp):
                mus = os.path.join(dp, "Music")
                found.append((f"SD / USB ({drv})", mus if os.path.isdir(mus) else dp))
    return found

def _guess_split_from_filenames(r_dir, audio_files):
    prefixes = set()
    alb_low = os.path.basename(r_dir).lower()
    art_low = os.path.basename(os.path.dirname(r_dir)).lower()
    for fn in (os.path.basename(f) for f in audio_files):
        stem = os.path.splitext(fn)[0]
        parts = [p.strip() for p in stem.split(" - ") if p.strip()]
        if len(parts) == 3 and parts[0].isdigit() and len(parts[0]) <= 3:
            mid = parts[1].lower()
            if mid != alb_low and mid != art_low:
                prefixes.add(mid)
    if len(prefixes) > 1:
        return (r_dir, os.path.basename(os.path.dirname(r_dir)), os.path.basename(r_dir), len(audio_files), f"{len(prefixes)} artists in filenames")
    return None

def _guess_artist_from_path(r_dir):
    base = os.path.basename(r_dir)
    low = base.lower()
    # Handle Double-CD subfolders like "Disc 2", "CD 2", "Disk 1"
    if any(low.startswith(k) for k in ("disc ", "disc", "cd ", "cd", "disk ")) and len(base) <= 10:
        alb_dir = os.path.dirname(r_dir)
        return os.path.basename(os.path.dirname(alb_dir)), f"{os.path.basename(alb_dir)} ({base})"
    return os.path.basename(os.path.dirname(r_dir)), base

def scan_broken_albums(root_folder, progress_cb=None, is_cancelled=None, quick_mode=True):
    skip_dirs = {"android", ".thumbnails", "ringtones", "notifications", "alarms", "podcasts", ".trash", "dcim", "pictures", "movies"}
    album_dirs = []
    stack = [root_folder]
    seen = 0
    while stack:
        if is_cancelled and is_cancelled():
            return []
        cur = stack.pop()
        seen += 1
        if progress_cb and seen % 25 == 1:
            GLib.idle_add(progress_cb, -1.0, f"Listing folders ({seen})...")
        audio_files = []
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith("."): continue
                    if entry.is_dir(follow_symlinks=False):
                        if name.lower() not in skip_dirs:
                            stack.append(entry.path)
                    elif os.path.splitext(name)[1].lower() in AUDIO_EXTS:
                        audio_files.append(entry.path)
        except Exception:
            continue
        if len(audio_files) >= 1:
            album_dirs.append((cur, sorted(audio_files)))

    broken = []
    total = len(album_dirs)
    t0 = time.time()
    bad_names = {"", "unknown", "unknown artist", "various", "various artists", "artist", "none"}
    for idx, (r_dir, audio_files) in enumerate(album_dirs, 1):
        if is_cancelled and is_cancelled():
            return []
        folder_art, folder_alb = _guess_artist_from_path(r_dir)
        if quick_mode:
            if progress_cb and (idx % 40 == 1 or idx == total):
                GLib.idle_add(progress_cb, idx / max(1, total), f"Quick scan {idx}/{total} ({len(broken)} split)...")
            hit = _guess_split_from_filenames(r_dir, audio_files)
            if hit:
                broken.append((r_dir, folder_art, folder_alb, len(audio_files), hit[4]))
        else:
            if progress_cb and (idx % 5 == 1 or idx == total):
                eta = int((total - idx) / max(0.2, idx / max(0.1, time.time() - t0)))
                GLib.idle_add(progress_cb, idx / max(1, total), f"Deep scan {idx}/{total} (~{eta}s, {len(broken)} found): {os.path.basename(r_dir)}")
            artists, album_artists, albums = [], set(), set()
            blank_count = 0
            for fp in audio_files:
                tags = read_clean_tags(fp, allow_ffprobe=False)
                a = tags.get("artist", "").strip()
                if a and a.lower() not in bad_names:
                    artists.append(a)
                else:
                    blank_count += 1
                aa = tags.get("album_artist", "").strip()
                if aa and aa.lower() not in bad_names:
                    album_artists.add(aa.lower())
                if tags.get("album"):
                    albums.add(tags["album"].strip().lower())
            unique_artists = set(a.lower() for a in artists)
            has_unknown_tracks = (blank_count > 0 and len(album_artists) == 0)
            split_by_artist = (len(unique_artists) > 1 and len(album_artists) != 1)
            split_by_album = (len(albums) > 1)
            if has_unknown_tracks or split_by_artist or split_by_album:
                guess_artist = Counter(artists).most_common(1)[0][0] if artists else folder_art
                reason = f"{blank_count} Unknown Artist track(s)" if has_unknown_tracks else (f"{len(unique_artists)} track artists" if split_by_artist else f"{len(albums)} album titles")
                broken.append((r_dir, guess_artist, folder_alb, len(audio_files), reason))
    return broken

def fix_album_tags_in_folder(folder_path, main_artist, album_name, move_guest_to_title=True, stop_flag=None):
    try:
        entries = sorted(os.listdir(folder_path))
    except Exception:
        return 0
    targets = [os.path.join(folder_path, fn) for fn in entries
               if os.path.isfile(os.path.join(folder_path, fn)) and os.path.splitext(fn)[1].lower() in AUDIO_EXTS]
    fixed = 0
    tmp_dir = tempfile.mkdtemp(prefix="qnsa_tags_")
    try:
        for fp in targets:
            if stop_flag and stop_flag.is_set():
                break
            ext = os.path.splitext(fp)[1]
            lin = os.path.join(tmp_dir, "in" + ext)
            lout = os.path.join(tmp_dir, "out" + ext)
            try:
                shutil.copy2(fp, lin)
            except Exception:
                continue
            tags = read_clean_tags(lin, allow_ffprobe=True)
            orig_title = tags.get("title") or os.path.splitext(os.path.basename(fp))[0]
            orig_artist = tags.get("artist") or ""
            use_album = album_name.strip() or tags.get("album") or os.path.basename(folder_path)
            new_title = orig_title
            if move_guest_to_title and orig_artist and main_artist and orig_artist.lower() != main_artist.lower():
                if orig_artist.lower() not in orig_title.lower():
                    new_title = f"{orig_title} (feat. {orig_artist})"
            cmd = ["ffmpeg", "-y", "-i", lin, "-c", "copy",
                   "-metadata", f"artist={main_artist}",
                   "-metadata", f"album_artist={main_artist}",
                   "-metadata", f"album={use_album}",
                   "-metadata", f"title={new_title}", lout]
            if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 and os.path.exists(lout):
                try:
                    shutil.copyfile(lout, fp)
                    fixed += 1
                except Exception:
                    pass
            for rm in (lin, lout):
                if os.path.exists(rm): os.remove(rm)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return fixed

def make_folder_gapless_mp3(folder_path):
    targets = [os.path.join(folder_path, fn) for fn in sorted(os.listdir(folder_path))
               if os.path.isfile(os.path.join(folder_path, fn)) and os.path.splitext(fn)[1].lower() in AUDIO_EXTS]
    fixed = 0
    tmp_d = tempfile.mkdtemp(prefix="qnsa_gap_")
    mp3_args = ["-c:a", "libmp3lame", "-q:a", "1", "-joint_stereo", "1", "-id3v2_version", "3"]
    tight_af = ["-af", "silenceremove=start_periods=1:start_threshold=-58dB:stop_periods=-1:stop_duration=0.12:stop_threshold=-58dB"]
    try:
        for fp in targets:
            lin = os.path.join(tmp_d, "in" + os.path.splitext(fp)[1])
            lout = os.path.join(tmp_d, "out.mp3")
            shutil.copy2(fp, lin)
            if subprocess.run(["ffmpeg", "-y", "-i", lin, "-map_metadata", "0", *tight_af, *mp3_args, lout], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 and os.path.exists(lout):
                dst = os.path.splitext(fp)[0] + ".mp3"
                shutil.copyfile(lout, dst)
                if dst != fp and os.path.exists(fp): os.remove(fp)
                fixed += 1
            for rm in (lin, lout):
                if os.path.exists(rm): os.remove(rm)
    finally:
        shutil.rmtree(tmp_d, ignore_errors=True)
    return fixed

def join_audio_files_mp3(file_list, out_mp3):
    tmp_d = tempfile.mkdtemp(prefix="qnsa_join_")
    try:
        list_txt = os.path.join(tmp_d, "join.txt")
        with open(list_txt, "w") as lf:
            for idx, fp in enumerate(file_list):
                loc = os.path.join(tmp_d, f"part_{idx}{os.path.splitext(fp)[1]}")
                shutil.copy2(fp, loc)
                lf.write(f"file '{loc}'\n")
        cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_txt, "-c:a", "libmp3lame", "-q:a", "1", "-joint_stereo", "1", "-id3v2_version", "3", out_mp3]
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    finally:
        shutil.rmtree(tmp_d, ignore_errors=True)

def rip_cd_mp3(out_dir, artist, album, join_seamless=False, progress_cb=None):
    os.makedirs(out_dir, exist_ok=True)
    has_libcdio = "libcdio" in subprocess.run(["ffmpeg", "-hide_banner", "-formats"], capture_output=True, text=True).stdout
    mp3_args = ["-c:a", "libmp3lame", "-q:a", "1", "-joint_stereo", "1", "-id3v2_version", "3"]
    tight_af = ["-af", "silenceremove=start_periods=1:start_threshold=-58dB:stop_periods=-1:stop_duration=0.12:stop_threshold=-58dB"]
    tmp_d = tempfile.mkdtemp(prefix="qnsa_cd_")
    wavs = []
    try:
        if has_libcdio:
            for trk in range(1, 50):
                if progress_cb: GLib.idle_add(progress_cb, f"Reading CD Track {trk:02d}...")
                w_fp = os.path.join(tmp_d, f"track_{trk:02d}.wav")
                r = subprocess.run(["ffmpeg", "-y", "-f", "libcdio", "-i", "/dev/sr0", "-map", f"0:a:{trk-1}", w_fp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if r.returncode != 0 or not os.path.exists(w_fp) or os.path.getsize(w_fp) < 4096:
                    if os.path.exists(w_fp): os.remove(w_fp)
                    break
                wavs.append(w_fp)
        elif shutil.which("cdparanoia"):
            if progress_cb: GLib.idle_add(progress_cb, "Reading CD with cdparanoia...")
            subprocess.run(["cdparanoia", "-B"], cwd=tmp_d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wavs = [os.path.join(tmp_d, fn) for fn in sorted(os.listdir(tmp_d)) if fn.endswith(".wav")]
        if not wavs: return 0
        if join_seamless:
            if progress_cb: GLib.idle_add(progress_cb, f"Joining {len(wavs)} tracks into 1 seamless MP3...")
            list_txt = os.path.join(tmp_d, "concat.txt")
            with open(list_txt, "w") as lf:
                for w in wavs: lf.write(f"file '{w}'\n")
            out_fp = os.path.join(out_dir, f"{album or 'Full_CD'} (Seamless).mp3")
            cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_txt, *mp3_args,
                   "-metadata", f"artist={artist}", "-metadata", f"album_artist={artist}",
                   "-metadata", f"album={album}", "-metadata", f"title={album or 'Full CD'}", out_fp]
            return len(wavs) if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 else 0
        ripped = 0
        for idx, w_fp in enumerate(wavs, 1):
            if progress_cb: GLib.idle_add(progress_cb, f"Encoding Track {idx:02d}/{len(wavs)}...")
            out_fp = os.path.join(out_dir, f"{idx:02d} - Track {idx:02d}.mp3")
            cmd = ["ffmpeg", "-y", "-i", w_fp, *tight_af, *mp3_args,
                   "-metadata", f"artist={artist}", "-metadata", f"album_artist={artist}",
                   "-metadata", f"album={album}", "-metadata", f"title=Track {idx:02d}",
                   "-metadata", f"track={idx}/{len(wavs)}", out_fp]
            if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                ripped += 1
        return ripped
    finally:
        shutil.rmtree(tmp_d, ignore_errors=True)

class QuickNSimpleAudio(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="QuickNSimpleAudio v2.7")
        _hb = Gtk.HeaderBar(show_close_button=True)
        _hb.set_decoration_layout("menu:minimize,maximize,close")
        _hb.set_title("QuickNSimpleAudio v2.7")
        self.set_titlebar(_hb)
        self.set_default_size(700, 520)
        self.high_contrast = False
        self.speech_proc = None
        self.work_wav = None
        self.peaks = [0.08] * 140
        self.play_proc = None
        self.rec_proc = None
        self.stop_batch = threading.Event()
        self.scan_gen = 0

        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(CSS_NORMAL)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._build_ui()
        self.show_all()

    def _speak_text(self, text):
        self._stop_speech()
        clean = " ".join((text or "").split())
        if shutil.which("spd-say"): self.speech_proc = subprocess.Popen(["spd-say", "-r", "-10", clean[:4000]])
        elif shutil.which("espeak-ng"): self.speech_proc = subprocess.Popen(["espeak-ng", "-s", "150", clean[:4000]])
        elif shutil.which("espeak"): self.speech_proc = subprocess.Popen(["espeak", "-s", "150", clean[:4000]])

    def _stop_speech(self, _b=None):
        if shutil.which("spd-say"): subprocess.run(["spd-say", "-C"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if self.speech_proc and self.speech_proc.poll() is None: self.speech_proc.terminate()
        self.speech_proc = None

    def _on_read_aloud(self, _b):
        self._speak_text(self.status_lbl.get_text())

    def _on_toggle_contrast(self, btn):
        self.high_contrast = btn.get_active()
        self.css_provider.load_from_data(CSS_HIGH_CONTRAST if self.high_contrast else CSS_NORMAL)

    def _info(self, title, msg):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK, text=title)
        d.format_secondary_text(msg)
        d.run()
        d.destroy()

    def _build_ui(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.set_margin_top(8); outer.set_margin_bottom(8)
        outer.set_margin_start(10); outer.set_margin_end(10)
        self.add(outer)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        brand = Gtk.Label(label="QuickNSimpleAudio")
        brand.get_style_context().add_class("big-title")
        top.pack_start(brand, False, False, 2)

        stop_v = Gtk.Button(label="⏹ Stop")
        stop_v.connect("clicked", self._stop_speech)
        top.pack_end(stop_v, False, False, 0)

        read_v = Gtk.Button(label="🔊 Read Aloud")
        read_v.get_style_context().add_class("suggested-action")
        read_v.connect("clicked", self._on_read_aloud)
        top.pack_end(read_v, False, False, 0)

        hc_b = Gtk.ToggleButton(label="🔍 Big Text")
        hc_b.connect("toggled", self._on_toggle_contrast)
        top.pack_end(hc_b, False, False, 0)
        outer.pack_start(top, False, False, 0)

        nb = Gtk.Notebook()
        outer.pack_start(nb, True, True, 0)

        # TAB 1: COMPACT SPLIT-ALBUM & PHONE/SD TAG FIXER
        t1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        t1.set_margin_top(6); t1.set_margin_bottom(6); t1.set_margin_start(6); t1.set_margin_end(6)

        r1a = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.scan_dir_ent = Gtk.Entry()
        self.scan_dir_ent.set_text(os.path.expanduser("~/Music"))
        r1a.pack_start(self.scan_dir_ent, True, True, 0)

        pick_pc = Gtk.Button(label="📂 Folder...")
        pick_pc.connect("clicked", self._on_pick_scan_dir)
        r1a.pack_start(pick_pc, False, False, 0)

        pick_ph = Gtk.Button(label="📱 Phone / SD")
        pick_ph.connect("clicked", self._on_detect_phone)
        r1a.pack_start(pick_ph, False, False, 0)

        fix_one_b = Gtk.Button(label="✨ Fix THIS Folder")
        fix_one_b.get_style_context().add_class("suggested-action")
        fix_one_b.connect("clicked", self._on_fix_single_folder)
        r1a.pack_start(fix_one_b, False, False, 0)
        t1.pack_start(r1a, False, False, 0)

        r1b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        qscan_b = Gtk.Button(label="⚡ Quick Scan (2 Sec)")
        qscan_b.get_style_context().add_class("suggested-action")
        qscan_b.connect("clicked", lambda _w: self._on_scan_albums(None, True))
        r1b.pack_start(qscan_b, False, False, 0)

        dscan_b = Gtk.Button(label="🔍 Deep Scan")
        dscan_b.connect("clicked", lambda _w: self._on_scan_albums(None, False))
        r1b.pack_start(dscan_b, False, False, 0)

        stop_s = Gtk.Button(label="⏹ Stop")
        stop_s.connect("clicked", lambda _w: self.stop_batch.set())
        r1b.pack_start(stop_s, False, False, 0)

        unchk_b = Gtk.Button(label="☐ None")
        unchk_b.connect("clicked", lambda _w: [r.__setitem__(0, False) for r in self.album_store])
        r1b.pack_end(unchk_b, False, False, 0)

        chk_b = Gtk.Button(label="☑ All")
        chk_b.connect("clicked", lambda _w: [r.__setitem__(0, True) for r in self.album_store])
        r1b.pack_end(chk_b, False, False, 0)
        t1.pack_start(r1b, False, False, 0)

        self.album_store = Gtk.ListStore(bool, str, str, str, int, str)
        self.album_tree = Gtk.TreeView(model=self.album_store)
        tog = Gtk.CellRendererToggle()
        tog.connect("toggled", self._on_tog_album)
        self.album_tree.append_column(Gtk.TreeViewColumn("Fix", tog, active=0))
        for idx, title, w in ((2, "Artist (Edit)", 125), (3, "Album (Edit)", 145), (4, "#", 40), (5, "Issue", 130), (1, "Folder", 160)):
            r = Gtk.CellRendererText()
            r.set_property("ellipsize", 3)
            if idx in (2, 3):
                r.set_property("editable", True)
                r.connect("edited", self._on_edit_album_cell, idx)
            col = Gtk.TreeViewColumn(title, r, text=idx)
            col.set_resizable(True); col.set_fixed_width(w); col.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            self.album_tree.append_column(col)

        sw1 = Gtk.ScrolledWindow()
        sw1.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw1.set_size_request(-1, 145)
        sw1.add(self.album_tree)
        t1.pack_start(sw1, True, True, 0)

        self.guest_chk = Gtk.CheckButton(label="Move Guest Artist into Title: 'Song (feat. Guest)'")
        self.guest_chk.set_active(True)
        t1.pack_start(self.guest_chk, False, False, 0)

        r2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        fix_b = Gtk.Button(label="✨ Fix Checked Albums")
        fix_b.get_style_context().add_class("suggested-action")
        fix_b.connect("clicked", self._on_fix_checked)
        r2.pack_start(fix_b, False, False, 0)

        gap_b = Gtk.Button(label="⚡ Make Folder Gapless")
        gap_b.connect("clicked", self._on_make_gapless)
        r2.pack_start(gap_b, False, False, 0)

        join_b = Gtk.Button(label="🔗 Join Songs...")
        join_b.connect("clicked", self._on_join_songs)
        r2.pack_end(join_b, False, False, 0)
        t1.pack_start(r2, False, False, 0)
        nb.append_page(t1, Gtk.Label(label="1. Fix Tags & Gapless"))

        # TAB 2: CD RIPPER
        t2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        t2.set_margin_top(10); t2.set_margin_start(12); t2.set_margin_end(12)
        self.cd_artist = Gtk.Entry(); self.cd_artist.set_placeholder_text("Main Album Artist")
        self.cd_album = Gtk.Entry(); self.cd_album.set_placeholder_text("Album Title")
        self.cd_join_chk = Gtk.CheckButton(label="🔗 Join Entire CD into 1 Seamless MP3 (Zero-Pause Car Mode)")
        rip_b = Gtk.Button(label="💿 Rip CD to Transparent Gapless MP3")
        rip_b.get_style_context().add_class("suggested-action")
        rip_b.connect("clicked", self._on_rip_cd)
        t2.pack_start(Gtk.Label(label="Main Artist:", xalign=0), False, False, 0); t2.pack_start(self.cd_artist, False, False, 0)
        t2.pack_start(Gtk.Label(label="Album Title:", xalign=0), False, False, 0); t2.pack_start(self.cd_album, False, False, 0)
        t2.pack_start(self.cd_join_chk, False, False, 0); t2.pack_start(rip_b, False, False, 0)
        nb.append_page(t2, Gtk.Label(label="2. CD Ripper"))

        # TAB 3: RECORDER & TRIMMER
        t3 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        t3.set_margin_top(8); t3.set_margin_start(10); t3.set_margin_end(10)
        bar3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl, cb, pri in (
            ("📂 Open...", self._on_open_audio, False),
            ("🎙 Record", self._on_rec_start, True),
            ("⏹ Stop", self._on_stop_av, False),
            ("▶ Play", self._on_play_audio, False),
            ("🔊 +50%", self._on_boost_audio, False),
            ("💾 Save MP3...", self._on_save_audio, True),
        ):
            b = Gtk.Button(label=lbl)
            if pri: b.get_style_context().add_class("suggested-action")
            b.connect("clicked", cb)
            bar3.pack_start(b, False, False, 0)
        t3.pack_start(bar3, False, False, 0)

        trim_r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.trim_s = Gtk.SpinButton.new_with_range(0, 36000, 0.5)
        self.trim_e = Gtk.SpinButton.new_with_range(0, 36000, 0.5)
        trim_b = Gtk.Button(label="✂ Keep Start-to-End")
        trim_b.connect("clicked", self._on_trim_audio)
        trim_r.pack_start(Gtk.Label(label="From (s):"), False, False, 0); trim_r.pack_start(self.trim_s, False, False, 0)
        trim_r.pack_start(Gtk.Label(label="To (s):"), False, False, 0); trim_r.pack_start(self.trim_e, False, False, 0)
        trim_r.pack_start(trim_b, False, False, 0)
        t3.pack_start(trim_r, False, False, 0)

        self.wave_da = Gtk.DrawingArea()
        self.wave_da.set_size_request(580, 150)
        self.wave_da.connect("draw", self._on_draw_wave)
        t3.pack_start(self.wave_da, True, True, 0)
        nb.append_page(t3, Gtk.Label(label="3. Recorder & Trimmer"))

        # TAB 4: BEGINNER GUIDE
        sw4 = Gtk.ScrolledWindow()
        gl = Gtk.Label(xalign=0, yalign=0)
        gl.set_line_wrap(True); gl.set_selectable(True)
        gl.set_margin_top(12); gl.set_margin_start(12); gl.set_margin_end(12)
        gl.set_markup(
            "<b>QuickNSimpleAudio v2.7 — Plain-English Guide</b>\n\n"
            "• <b>⚡ Quick Scan (2 Sec):</b> Scans thousands of folders on your PC, phone, or microSD card in ~2 seconds without downloading audio files over USB.\n"
            "• <b>🔍 Deep Scan:</b> Reads ID3 tag headers inside MP3s to catch split albums whose filenames look normal.\n"
            "• <b>✨ Fix Checked Albums:</b> Moves guest credits into song titles (<tt>Song (feat. Guest)</tt>) and sets one unified <b>Album Artist</b>."
        )
        sw4.add(gl); nb.append_page(sw4, Gtk.Label(label="4. Guide"))

        self.prog_bar = Gtk.ProgressBar()
        self.prog_bar.set_show_text(True)
        self.prog_bar.set_text("Idle")
        outer.pack_start(self.prog_bar, False, False, 0)

        self.status_lbl = Gtk.Label(label="Ready — Pick folder or Phone/SD card, then click Quick Scan.", xalign=0)
        self.status_lbl.set_ellipsize(3)
        self.status_lbl.get_style_context().add_class("status-bar")
        outer.pack_start(self.status_lbl, False, False, 0)

    def _update_prog(self, frac, msg):
        if frac < 0: self.prog_bar.pulse()
        else: self.prog_bar.set_fraction(max(0.0, min(1.0, frac)))
        self.prog_bar.set_text(msg[:52])
        self.status_lbl.set_text(msg)

    def _on_pick_scan_dir(self, _b):
        dlg = Gtk.FileChooserDialog(title="Select Music Folder", parent=self, action=Gtk.FileChooserAction.SELECT_FOLDER)
        dlg.set_local_only(False)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename() or (Gio.File.new_for_uri(dlg.get_uri()).get_path() if dlg.get_uri() else None)
            if p: self.scan_dir_ent.set_text(p)
        dlg.destroy()

    def _on_detect_phone(self, _b):
        devs = detect_phone_music_dirs()
        if not devs:
            self._info("No Phone or SD Card Found", "Plug in your phone via USB ('File Transfer / MTP') or insert an SD card.")
            return
        if len(devs) == 1:
            self.scan_dir_ent.set_text(devs[0][1])
            self.status_lbl.set_text(f"Selected {devs[0][0]}")
            return
        dlg = Gtk.Dialog(title="Choose Phone or SD Storage", transient_for=self, modal=True)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_margin_top(10); box.set_margin_start(12); box.set_margin_end(12)
        cb = Gtk.ComboBoxText()
        for idx, (lbl, path) in enumerate(devs): cb.append(str(idx), f"{lbl} — {path}")
        cb.set_active(0); box.add(cb); dlg.show_all()
        if dlg.run() == Gtk.ResponseType.OK and cb.get_active_id() is not None:
            sel = devs[int(cb.get_active_id())]
            self.scan_dir_ent.set_text(sel[1]); self.status_lbl.set_text(f"Selected {sel[0]}")
        dlg.destroy()

    def _on_scan_albums(self, _b, quick_mode=True):
        root = self.scan_dir_ent.get_text().strip()
        if not root or not os.path.isdir(root):
            self._info("Invalid Folder", "Pick a valid Music, Phone, or SD card folder first.")
            return
        self.scan_gen += 1
        my_gen = self.scan_gen
        self.stop_batch.clear()
        self.album_store.clear()
        self._update_prog(-1.0, "Quick Scan running..." if quick_mode else "Deep Scan running...")
        def _is_dead(): return self.stop_batch.is_set() or (self.scan_gen != my_gen)
        def _prog(frac, msg):
            if self.scan_gen == my_gen: self._update_prog(frac, msg)
        def _work():
            res = scan_broken_albums(root, _prog, _is_dead, quick_mode=quick_mode)
            def _done():
                if self.scan_gen != my_gen: return
                for folder, art, alb, cnt, reason in res:
                    self.album_store.append([True, folder, art, alb, cnt, reason])
                self.prog_bar.set_fraction(1.0)
                self.prog_bar.set_text(f"Done — {len(res)} split album(s)")
                self.status_lbl.set_text(f"Scan complete: {len(res)} split album(s) found.")
            GLib.idle_add(_done)
        threading.Thread(target=_work, daemon=True).start()

    def _on_fix_single_folder(self, _b):
        folder = self.scan_dir_ent.get_text().strip()
        if not folder or not os.path.isdir(folder):
            self._info("Pick Folder First", "Click '📂 Folder...' and choose the album folder first.")
            return
        dlg = Gtk.Dialog(title="Fix Single Album Folder", transient_for=self, modal=True)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Fix Album Now", Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_spacing(6); box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(12); box.set_margin_end(12)
        g_art, g_alb = _guess_artist_from_path(folder)
        art_ent = Gtk.Entry(); art_ent.set_text(g_art)
        alb_ent = Gtk.Entry(); alb_ent.set_text(g_alb)
        box.add(Gtk.Label(label=f"Folder: {os.path.basename(folder)}", xalign=0))
        box.add(Gtk.Label(label="Main Artist:", xalign=0)); box.add(art_ent)
        box.add(Gtk.Label(label="Album Title:", xalign=0)); box.add(alb_ent)
        dlg.show_all()
        if dlg.run() == Gtk.ResponseType.OK and art_ent.get_text().strip():
            art = art_ent.get_text().strip()
            alb = alb_ent.get_text().strip() or os.path.basename(folder)
            mv_guest = self.guest_chk.get_active()
            self._update_prog(-1.0, f"Fixing {alb}...")
            def _work():
                cnt = fix_album_tags_in_folder(folder, art, alb, mv_guest)
                GLib.idle_add(lambda: self._update_prog(1.0, f"Fixed {cnt} track(s) in {alb}"))
                GLib.idle_add(lambda: self._info("Album Fixed!", f"Repaired {cnt} song(s) in '{alb}' under '{art}'!"))
            threading.Thread(target=_work, daemon=True).start()
        dlg.destroy()

    def _on_tog_album(self, _c, path):
        self.album_store[path][0] = not self.album_store[path][0]

    def _on_edit_album_cell(self, _r, path, new_txt, col_i):
        self.album_store[path][col_i] = new_txt

    def _on_fix_checked(self, _b):
        rows = [(i, r[1], r[2], r[3]) for i, r in enumerate(self.album_store) if r[0]]
        if not rows:
            self._info("Nothing Checked", "Scan for split albums first and keep at least one checked.")
            return
        self.stop_batch.clear()
        mv_guest = self.guest_chk.get_active()
        total_alb = len(rows)
        self._update_prog(0.0, f"Fixing {total_alb} album(s)...")
        def _work():
            tot_tracks, done_alb = 0, 0
            for idx, (row_i, folder, art, alb) in enumerate(rows, 1):
                if self.stop_batch.is_set(): break
                GLib.idle_add(self._update_prog, (idx - 1) / total_alb, f"Fixing {idx}/{total_alb}: {alb}...")
                tot_tracks += fix_album_tags_in_folder(folder, art, alb, mv_guest, self.stop_batch)
                done_alb += 1
                GLib.idle_add(lambda ri=row_i: self.album_store.__setitem__((ri, 0), False))
            stopped = self.stop_batch.is_set()
            def _fin():
                self.prog_bar.set_fraction(1.0 if not stopped else done_alb / max(1, total_alb))
                msg = f"{'Stopped' if stopped else 'Done'}: fixed {tot_tracks} track(s) in {done_alb}/{total_alb} album(s)."
                self.prog_bar.set_text(msg[:52]); self.status_lbl.set_text(msg)
                self._info("Repair Complete", msg)
            GLib.idle_add(_fin)
        threading.Thread(target=_work, daemon=True).start()

    def _on_make_gapless(self, _b):
        model, it = self.album_tree.get_selection().get_selected()
        folder = model[it][1] if it else self.scan_dir_ent.get_text().strip()
        if not folder or not os.path.isdir(folder):
            self._info("Select Folder", "Highlight an album row or enter a folder path first.")
            return
        self._update_prog(-1.0, f"Making {os.path.basename(folder)} gapless...")
        def _work():
            cnt = make_folder_gapless_mp3(folder)
            GLib.idle_add(lambda: self._update_prog(1.0, f"Gapless complete ({cnt} tracks)"))
            GLib.idle_add(lambda: self._info("Gapless Complete!", f"Converted/trimmed {cnt} track(s) in:\n{folder}"))
        threading.Thread(target=_work, daemon=True).start()

    def _on_join_songs(self, _b):
        dlg = Gtk.FileChooserDialog(title="Select 2+ Songs to Join into One MP3", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.set_select_multiple(True); dlg.set_local_only(False)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Join Songs", Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK and len(dlg.get_filenames()) >= 2:
            files = sorted(dlg.get_filenames())
            out = os.path.join(os.path.dirname(files[0]), f"{os.path.splitext(os.path.basename(files[0]))[0]} (Joined).mp3")
            ok = join_audio_files_mp3(files, out)
            self._info("Songs Joined!" if ok else "Join Failed", f"Saved to:\n{out}" if ok else "Could not join selected files.")
        dlg.destroy()

    def _on_rip_cd(self, _b):
        art = self.cd_artist.get_text().strip() or "Unknown Artist"
        alb = self.cd_album.get_text().strip() or f"CD_Rip_{datetime.now().strftime('%Y%m%d_%H%M')}"
        out_dir = os.path.join(SAVE_DIR, art, alb)
        join_all = self.cd_join_chk.get_active()
        self._update_prog(-1.0, "Ripping CD...")
        def _work():
            cnt = rip_cd_mp3(out_dir, art, alb, join_all, lambda m: self._update_prog(-1.0, m))
            GLib.idle_add(lambda: self._update_prog(1.0, f"Ripped {cnt} track(s)" if cnt else "No CD found"))
            GLib.idle_add(lambda: self._info("CD Rip Done" if cnt else "No CD Found", f"Saved {cnt} track(s) to:\n{out_dir}" if cnt else "Insert an audio CD into /dev/sr0 and retry."))
        threading.Thread(target=_work, daemon=True).start()

    def _load_wav_work(self, src_path):
        fd, wpath = tempfile.mkstemp(prefix="qnsa_work_", suffix=".wav"); os.close(fd)
        if subprocess.run(["ffmpeg", "-y", "-i", src_path, "-ar", "44100", "-ac", "2", wpath], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            self.work_wav = wpath
            with wave.open(wpath, "rb") as wf:
                nf, ch = wf.getnframes(), wf.getnchannels()
                dur = nf / float(wf.getframerate() or 44100)
                step = max(1, nf // 140); pks = []
                for _ in range(140):
                    raw = wf.readframes(step)
                    if not raw: pks.append(0.05); continue
                    vals = struct.unpack(f"<{len(raw)//2}h", raw[:(len(raw)//2)*2])
                    pks.append(max(0.05, min(1.0, max((abs(v) for v in vals[::max(1, ch*4)]), default=0) / 32768.0)))
                self.peaks = pks
            self.trim_s.set_value(0.0); self.trim_e.set_value(round(dur, 1))
            self.wave_da.queue_draw(); self.status_lbl.set_text(f"Loaded audio ({dur:.1f}s)")

    def _on_open_audio(self, _b):
        dlg = Gtk.FileChooserDialog(title="Open Audio", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK: self._load_wav_work(dlg.get_filename())
        dlg.destroy()

    def _on_rec_start(self, _b):
        self._on_stop_av(None)
        fd, rpath = tempfile.mkstemp(prefix="qnsa_rec_", suffix=".wav"); os.close(fd)
        self._rec_target = rpath
        self.rec_proc = subprocess.Popen(["ffmpeg", "-y", "-f", "pulse", "-i", "default", rpath], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.status_lbl.set_text("🎙 Recording... Click Stop when done.")

    def _on_stop_av(self, _b):
        if self.play_proc and self.play_proc.poll() is None: self.play_proc.terminate(); self.play_proc = None
        if self.rec_proc and self.rec_proc.poll() is None:
            self.rec_proc.terminate(); self.rec_proc.wait(timeout=3); self.rec_proc = None
            if hasattr(self, "_rec_target") and os.path.exists(self._rec_target): self._load_wav_work(self._rec_target)

    def _on_play_audio(self, _b):
        if not self.work_wav or not os.path.exists(self.work_wav): return
        self._on_stop_av(None)
        if shutil.which("ffplay"): self.play_proc = subprocess.Popen(["ffplay", "-nodisp", "-autoexit", self.work_wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("aplay"): self.play_proc = subprocess.Popen(["aplay", self.work_wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _on_boost_audio(self, _b):
        if not self.work_wav: return
        fd, out_w = tempfile.mkstemp(prefix="qnsa_boost_", suffix=".wav"); os.close(fd)
        if subprocess.run(["ffmpeg", "-y", "-i", self.work_wav, "-af", "volume=1.5", out_w], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            self._load_wav_work(out_w); self.status_lbl.set_text("Boosted +50%!")

    def _on_trim_audio(self, _b):
        if not self.work_wav: return
        s, e = self.trim_s.get_value(), self.trim_e.get_value()
        if e <= s: return
        fd, out_w = tempfile.mkstemp(prefix="qnsa_trim_", suffix=".wav"); os.close(fd)
        if subprocess.run(["ffmpeg", "-y", "-ss", str(s), "-to", str(e), "-i", self.work_wav, out_w], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            self._load_wav_work(out_w); self.status_lbl.set_text(f"Trimmed {s:.1f}s - {e:.1f}s!")

    def _on_save_audio(self, _b):
        if not self.work_wav: return
        dlg = Gtk.FileChooserDialog(title="Save MP3", parent=self, action=Gtk.FileChooserAction.SAVE)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dlg.set_current_folder(SAVE_DIR); dlg.set_current_name(f"Audio_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp3")
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            if not p.lower().endswith(".mp3"): p += ".mp3"
            subprocess.run(["ffmpeg", "-y", "-i", self.work_wav, "-c:a", "libmp3lame", "-q:a", "1", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._info("Saved!", f"Saved MP3 to:\n{p}")
        dlg.destroy()

    def _on_draw_wave(self, widget, cr):
        alloc = widget.get_allocation()
        w, h = alloc.width, alloc.height
        cr.set_source_rgb(0.11, 0.14, 0.20); cr.paint()
        cr.set_source_rgb(0.22, 0.62, 0.98)
        bw = max(2.0, w / max(1, len(self.peaks)))
        for i, pk in enumerate(self.peaks):
            bh = max(4.0, pk * (h * 0.82))
            cr.rectangle(i * bw, (h - bh) / 2.0, max(1.5, bw - 1.5), bh); cr.fill()

class QuickNSimpleAudioApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.bbosak.QuickNSimpleAudio", flags=Gio.ApplicationFlags.NON_UNIQUE)
    def do_activate(self):
        (self.get_active_window() or QuickNSimpleAudio(self)).present()

if __name__ == "__main__":
    QuickNSimpleAudioApp().run(None)
