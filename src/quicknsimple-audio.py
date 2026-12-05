#!/usr/bin/env python3
import os, sys, json, shutil, struct, wave, subprocess, tempfile, threading
from collections import Counter
from datetime import datetime
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio

SAVE_DIR = os.path.expanduser("~/Music/QuickNSimpleAudio")
os.makedirs(SAVE_DIR, exist_ok=True)
AUDIO_EXTS = {".mp3", ".m4a", ".flac", ".ogg", ".wav"}

CSS_NORMAL = b"""
button { padding: 8px 13px; border-radius: 8px; font-weight: 600; }
.big-title { font-size: 18px; font-weight: 700; }
.status-bar { font-size: 15px; font-weight: 600; padding: 6px; }
"""

CSS_HIGH_CONTRAST = b"""
window, box, notebook, scrolledwindow { background-color: #0b0d12; color: #ffffff; font-size: 18px; }
entry, spinbutton, treeview { background-color: #141821; color: #ffeb3b; font-size: 18px; }
button { background: #1f2636; color: #ffffff; border: 2px solid #ffeb3b; padding: 11px 16px; border-radius: 10px; font-size: 16px; font-weight: 700; }
button.suggested-action { background: #ffeb3b; color: #000000; }
label { color: #ffffff; font-size: 17px; }
.big-title { font-size: 22px; font-weight: 800; color: #ffeb3b; }
"""

def probe_duration(path):
    if not path or not os.path.isfile(path):
        return 0.0
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return max(0.0, float((r.stdout or "0").strip()))
    except ValueError:
        return 0.0

def extract_peaks(wav_path, bins=160):
    if not wav_path or not os.path.isfile(wav_path):
        return [0.08] * bins
    try:
        with wave.open(wav_path, "rb") as wf:
            nframes, ch, sw = wf.getnframes(), wf.getnchannels(), wf.getsampwidth()
            if nframes == 0 or sw != 2:
                return [0.15] * bins
            step = max(1, nframes // bins)
            peaks = []
            for _ in range(bins):
                raw = wf.readframes(step)
                if not raw:
                    peaks.append(0.05); continue
                cnt = len(raw) // 2
                vals = struct.unpack(f"<{cnt}h", raw[:cnt * 2])
                mx = max((abs(v) for v in vals[::max(1, ch * 4)]), default=0)
                peaks.append(max(0.05, min(1.0, mx / 32768.0)))
            return peaks
    except Exception:
        return [0.15] * bins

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

def read_fast_tags(fp):
    tags = {}
    ext = os.path.splitext(fp)[1].lower()
    try:
        with open(fp, "rb") as f:
            head = f.read(65536)
            if ext == ".mp3" and head[:3] == b"ID3":
                pos = 10
                end = min(len(head), 10 + (((head[6]&0x7f)<<21)|((head[7]&0x7f)<<14)|((head[8]&0x7f)<<7)|(head[9]&0x7f)))
                fmap = {b"TIT2": "title", b"TPE1": "artist", b"TPE2": "album_artist", b"TALB": "album"}
                while pos + 10 <= end:
                    fid = head[pos:pos+4]
                    fsz = int.from_bytes(head[pos+4:pos+8], "big")
                    if fsz <= 0 or pos + 10 + fsz > end: break
                    if fid in fmap:
                        raw = head[pos+10:pos+10+fsz]
                        enc = raw[0] if raw else 0
                        body = raw[1:]
                        dec = "utf-16" if enc in (1, 2) else ("utf-8" if enc == 3 else "latin-1")
                        val = body.decode(dec, errors="ignore").replace("\x00", "").strip()
                        if val: tags[fmap[fid]] = val
                    pos += 10 + fsz
            if not tags:
                f.seek(0, os.SEEK_END)
                sz = f.tell()
                if sz >= 128:
                    f.seek(sz - 128)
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
    if tags:
        return tags
    r = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format_tags=title,artist,album_artist,album", "-of", "json", fp], capture_output=True, text=True)
    try:
        return {k.lower(): v.strip() for k, v in json.loads(r.stdout or "{}").get("format", {}).get("tags", {}).items() if v}
    except Exception:
        return {}

def scan_broken_albums(root_folder, progress_cb=None):
    skip_dirs = {"android", ".thumbnails", "ringtones", "notifications", "alarms", "podcasts", ".trash", "dcim", "pictures", "movies"}
    album_dirs = []
    seen = 0
    for r_dir, dirs, fnames in os.walk(root_folder):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in skip_dirs]
        seen += 1
        if progress_cb and seen % 3 == 1:
            GLib.idle_add(progress_cb, -1.0, f"Finding folders ({seen} checked): {os.path.basename(r_dir) or root_folder}...")
        audio_files = [os.path.join(r_dir, fn) for fn in sorted(fnames) if os.path.splitext(fn)[1].lower() in AUDIO_EXTS]
        if len(audio_files) >= 2:
            album_dirs.append((r_dir, audio_files))

    broken = []
    total = len(album_dirs)
    for idx, (r_dir, audio_files) in enumerate(album_dirs, 1):
        if progress_cb:
            GLib.idle_add(progress_cb, idx / max(1, total), f"Checking album {idx}/{total}: {os.path.basename(r_dir)}...")
        sample = audio_files if len(audio_files) <= 6 else (audio_files[:3] + audio_files[-3:])
        artists, album_artists, albums = [], set(), set()
        for fp in sample:
            tags = read_fast_tags(fp)
            if tags.get("artist"): artists.append(tags["artist"])
            if tags.get("album_artist"): album_artists.add(tags["album_artist"])
            if tags.get("album"): albums.add(tags["album"])
        unique_artists = set(a.lower() for a in artists)
        if len(unique_artists) > 1 or len(album_artists) != 1:
            if len(album_artists) == 1:
                guess_artist = next(iter(album_artists))
            elif artists:
                guess_artist = Counter(artists).most_common(1)[0][0]
            else:
                guess_artist = os.path.basename(os.path.dirname(r_dir))
            guess_album = next(iter(albums)) if len(albums) == 1 else os.path.basename(r_dir)
            reason = f"{len(unique_artists)} different track artists" if len(unique_artists) > 1 else "Missing Album Artist tag"
            broken.append((r_dir, guess_artist, guess_album, len(audio_files), reason))
    return broken

def fix_album_tags_in_folder(folder_path, main_artist, album_name, move_guest_to_title=True):
    targets = [os.path.join(folder_path, fn) for fn in sorted(os.listdir(folder_path))
               if os.path.isfile(os.path.join(folder_path, fn)) and os.path.splitext(fn)[1].lower() in AUDIO_EXTS]
    fixed = 0
    tmp_dir = tempfile.mkdtemp(prefix="qnsa_tags_")
    try:
        for fp in targets:
            ext = os.path.splitext(fp)[1]
            local_in = os.path.join(tmp_dir, "in" + ext)
            local_out = os.path.join(tmp_dir, "out" + ext)
            shutil.copy2(fp, local_in)
            p = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format_tags=title,artist,album", "-of", "json", local_in], capture_output=True, text=True)
            try:
                tags = {k.lower(): v.strip() for k, v in json.loads(p.stdout or "{}").get("format", {}).get("tags", {}).items() if v}
            except Exception:
                tags = {}
            orig_title = tags.get("title") or os.path.splitext(os.path.basename(fp))[0]
            orig_artist = tags.get("artist") or ""
            use_album = album_name.strip() or tags.get("album") or os.path.basename(folder_path)
            new_title = orig_title
            if move_guest_to_title and orig_artist and main_artist and orig_artist.lower() != main_artist.lower():
                if orig_artist.lower() not in orig_title.lower():
                    new_title = f"{orig_title} (feat. {orig_artist})"
            cmd = ["ffmpeg", "-y", "-i", local_in, "-c", "copy",
                   "-metadata", f"artist={main_artist}",
                   "-metadata", f"album_artist={main_artist}",
                   "-metadata", f"album={use_album}",
                   "-metadata", f"title={new_title}", local_out]
            if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 and os.path.exists(local_out):
                shutil.copyfile(local_out, fp)
                fixed += 1
            for f_rm in (local_in, local_out):
                if os.path.exists(f_rm):
                    os.remove(f_rm)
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
            ext = os.path.splitext(fp)[1]
            lin = os.path.join(tmp_d, "in" + ext)
            lout = os.path.join(tmp_d, "out.mp3")
            shutil.copy2(fp, lin)
            cmd = ["ffmpeg", "-y", "-i", lin, "-map_metadata", "0", *tight_af, *mp3_args, lout]
            if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 and os.path.exists(lout):
                dst_mp3 = os.path.splitext(fp)[0] + ".mp3"
                shutil.copyfile(lout, dst_mp3)
                if dst_mp3 != fp and os.path.exists(fp):
                    os.remove(fp)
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
        cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_txt,
               "-c:a", "libmp3lame", "-q:a", "1", "-joint_stereo", "1", "-id3v2_version", "3", out_mp3]
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    finally:
        shutil.rmtree(tmp_d, ignore_errors=True)

def make_folder_gapless_mp3(folder_path):
    targets = [os.path.join(folder_path, fn) for fn in sorted(os.listdir(folder_path))
               if os.path.isfile(os.path.join(folder_path, fn)) and os.path.splitext(fn)[1].lower() in AUDIO_EXTS]
    fixed = 0
    tmp_d = tempfile.mkdtemp(prefix="qnsa_gap_")
    mp3_args = ["-c:a", "libmp3lame", "-q:a", "1", "-joint_stereo", "1", "-id3v2_version", "3"]
    tight_af = ["-af", "silenceremove=start_periods=1:start_threshold=-58dB:stop_periods=-1:stop_duration=0.12:stop_threshold=-58dB"]
    try:
        for fp in targets:
            ext = os.path.splitext(fp)[1]
            lin = os.path.join(tmp_d, "in" + ext)
            lout = os.path.join(tmp_d, "out.mp3")
            shutil.copy2(fp, lin)
            cmd = ["ffmpeg", "-y", "-i", lin, "-map_metadata", "0", *tight_af, *mp3_args, lout]
            if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 and os.path.exists(lout):
                dst_mp3 = os.path.splitext(fp)[0] + ".mp3"
                shutil.copyfile(lout, dst_mp3)
                if dst_mp3 != fp and os.path.exists(fp):
                    os.remove(fp)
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
        cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_txt,
               "-c:a", "libmp3lame", "-q:a", "1", "-joint_stereo", "1", "-id3v2_version", "3", out_mp3]
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    finally:
        shutil.rmtree(tmp_d, ignore_errors=True)

def rip_cd_mp3(out_dir, artist, album, join_seamless=False, progress_cb=None):
    os.makedirs(out_dir, exist_ok=True)
    has_libcdio = "libcdio" in subprocess.run(["ffmpeg", "-hide_banner", "-formats"], capture_output=True, text=True).stdout
    # LAME VBR -q:a 1 (~220 kbps): true CD-transparent quality at ~35% smaller size than 320k CBR + exact Xing gapless tags
    mp3_args = ["-c:a", "libmp3lame", "-q:a", "1", "-joint_stereo", "1", "-id3v2_version", "3"]
    # Trim dead digital silence at track edges so car Bluetooth transitions as fast as a real CD player
    tight_af = ["-af", "silenceremove=start_periods=1:start_threshold=-58dB:stop_periods=-1:stop_duration=0.12:stop_threshold=-58dB"]

    tmp_d = tempfile.mkdtemp(prefix="qnsa_cd_")
    wavs = []
    try:
        if has_libcdio:
            for trk in range(1, 50):
                if progress_cb:
                    GLib.idle_add(progress_cb, f"Reading CD Track {trk:02d}...")
                w_fp = os.path.join(tmp_d, f"track_{trk:02d}.wav")
                r = subprocess.run(["ffmpeg", "-y", "-f", "libcdio", "-i", "/dev/sr0", "-map", f"0:a:{trk-1}", w_fp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if r.returncode != 0 or not os.path.exists(w_fp) or os.path.getsize(w_fp) < 4096:
                    if os.path.exists(w_fp): os.remove(w_fp)
                    break
                wavs.append(w_fp)
        elif shutil.which("cdparanoia"):
            if progress_cb:
                GLib.idle_add(progress_cb, "Reading CD tracks with cdparanoia...")
            subprocess.run(["cdparanoia", "-B"], cwd=tmp_d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wavs = [os.path.join(tmp_d, fn) for fn in sorted(os.listdir(tmp_d)) if fn.endswith(".wav")]

        if not wavs:
            return 0

        if join_seamless:
            if progress_cb:
                GLib.idle_add(progress_cb, f"Joining {len(wavs)} tracks into 1 zero-pause CD-quality MP3...")
            list_txt = os.path.join(tmp_d, "concat.txt")
            with open(list_txt, "w") as lf:
                for w in wavs:
                    lf.write(f"file '{w}'\n")
            out_fp = os.path.join(out_dir, f"{album or 'Full_CD'} (Seamless).mp3")
            cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_txt, *mp3_args,
                   "-metadata", f"artist={artist}", "-metadata", f"album_artist={artist}",
                   "-metadata", f"album={album}", "-metadata", f"title={album or 'Full CD'}", out_fp]
            return len(wavs) if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 else 0

        ripped = 0
        for idx, w_fp in enumerate(wavs, 1):
            if progress_cb:
                GLib.idle_add(progress_cb, f"Encoding Track {idx:02d}/{len(wavs)} (CD-Transparent Gapless MP3)...")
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
        super().__init__(application=app, title="QuickNSimpleAudio v1.2 — Easy Recorder, Trimmer & Split-Album Phone/CD Tag Fixer")
        self.set_default_size(1140, 740)
        self.high_contrast = False
        self.speech_proc = None
        self.work_wav = None
        self.history = []
        self.peaks = [0.08] * 160
        self.play_proc = None
        self.rec_proc = None

        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(CSS_NORMAL)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._build_ui()
        self.show_all()

    def _speak_text(self, text):
        self._stop_speech()
        clean = " ".join((text or "").split())
        if shutil.which("spd-say"):
            self.speech_proc = subprocess.Popen(["spd-say", "-r", "-10", clean[:4000]])
        elif shutil.which("espeak-ng"):
            self.speech_proc = subprocess.Popen(["espeak-ng", "-s", "150", clean[:4000]])
        elif shutil.which("espeak"):
            self.speech_proc = subprocess.Popen(["espeak", "-s", "150", clean[:4000]])

    def _stop_speech(self, _b=None):
        if shutil.which("spd-say"):
            subprocess.run(["spd-say", "-C"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if self.speech_proc and self.speech_proc.poll() is None:
            self.speech_proc.terminate()
        self.speech_proc = None

    def _on_read_aloud(self, _b):
        self._speak_text(self.status_lbl.get_text() + ". Tab 1 fixes split CD albums across your computer, phone, or microSD card. Tab 2 records, trims, and boosts audio.")

    def _on_toggle_contrast(self, btn):
        self.high_contrast = btn.get_active()
        self.css_provider.load_from_data(CSS_HIGH_CONTRAST if self.high_contrast else CSS_NORMAL)

    def _info(self, title, msg):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK, text=title)
        d.format_secondary_text(msg)
        d.run()
        d.destroy()

    def _build_ui(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_margin_top(10); outer.set_margin_bottom(10)
        outer.set_margin_start(12); outer.set_margin_end(12)
        self.add(outer)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        brand = Gtk.Label(label="QuickNSimpleAudio")
        brand.get_style_context().add_class("big-title")
        top.pack_start(brand, False, False, 4)

        stop_v = Gtk.Button(label="⏹ Stop Voice")
        stop_v.connect("clicked", self._stop_speech)
        top.pack_end(stop_v, False, False, 0)

        read_v = Gtk.Button(label="🔊 Read Aloud")
        read_v.get_style_context().add_class("suggested-action")
        read_v.connect("clicked", self._on_read_aloud)
        top.pack_end(read_v, False, False, 0)

        hc_b = Gtk.ToggleButton(label="🔍 Big Text & High Contrast")
        hc_b.connect("toggled", self._on_toggle_contrast)
        top.pack_end(hc_b, False, False, 0)
        outer.pack_start(top, False, False, 0)

        nb = Gtk.Notebook()
        outer.pack_start(nb, True, True, 0)

        # TAB 1: SPLIT-ALBUM & PHONE/SD TAG FIXER + GAPLESS REPAIR
        t1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        t1.set_margin_top(8); t1.set_margin_bottom(8); t1.set_margin_start(8); t1.set_margin_end(8)

        r1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.scan_dir_ent = Gtk.Entry()
        self.scan_dir_ent.set_text(os.path.expanduser("~/Music"))
        r1.pack_start(self.scan_dir_ent, True, True, 0)

        pick_pc = Gtk.Button(label="📂 Pick Folder...")
        pick_pc.connect("clicked", self._on_pick_scan_dir)
        r1.pack_start(pick_pc, False, False, 0)

        pick_ph = Gtk.Button(label="📱 Detect Phone / SD Card")
        pick_ph.connect("clicked", self._on_detect_phone)
        r1.pack_start(pick_ph, False, False, 0)

        scan_b = Gtk.Button(label="🔍 Scan for Split Albums")
        scan_b.get_style_context().add_class("suggested-action")
        scan_b.connect("clicked", self._on_scan_albums)
        r1.pack_start(scan_b, False, False, 0)
        t1.pack_start(r1, False, False, 0)

        self.album_store = Gtk.ListStore(bool, str, str, str, int, str)
        self.album_tree = Gtk.TreeView(model=self.album_store)
        tog = Gtk.CellRendererToggle()
        tog.connect("toggled", self._on_tog_album)
        self.album_tree.append_column(Gtk.TreeViewColumn("Fix", tog, active=0))
        for idx, title, w in ((2, "Main Artist (Editable)", 180), (3, "Album Name (Editable)", 200), (4, "Tracks", 70), (5, "Issue Found", 190), (1, "Folder Path", 260)):
            r = Gtk.CellRendererText()
            if idx in (2, 3):
                r.set_property("editable", True)
                r.connect("edited", self._on_edit_album_cell, idx)
            col = Gtk.TreeViewColumn(title, r, text=idx)
            col.set_resizable(True); col.set_min_width(w)
            self.album_tree.append_column(col)

        sw1 = Gtk.ScrolledWindow(); sw1.add(self.album_tree)
        t1.pack_start(sw1, True, True, 0)

        r2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.guest_chk = Gtk.CheckButton(label="Move Guest Artist into Song Title: 'Song (feat. Guest)'")
        self.guest_chk.set_active(True)
        r2.pack_start(self.guest_chk, False, False, 0)

        join_b = Gtk.Button(label="🔗 Join Flowing Songs...")
        join_b.connect("clicked", self._on_join_songs)
        r2.pack_end(join_b, False, False, 0)

        gap_b = Gtk.Button(label="⚡ Make Selected Folder Gapless")
        gap_b.connect("clicked", self._on_make_gapless)
        r2.pack_end(gap_b, False, False, 0)

        fix_b = Gtk.Button(label="✨ Fix All Checked Albums")
        fix_b.get_style_context().add_class("suggested-action")
        fix_b.connect("clicked", self._on_fix_checked)
        r2.pack_end(fix_b, False, False, 0)
        t1.pack_start(r2, False, False, 0)
        nb.append_page(t1, Gtk.Label(label="1. Fix Split CD & Phone Tags"))

        # TAB 2: CD RIPPER (CD-TRANSPARENT GAPLESS MP3)
        t2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        t2.set_margin_top(14); t2.set_margin_start(16); t2.set_margin_end(16)
        self.cd_artist = Gtk.Entry(); self.cd_artist.set_placeholder_text("Main Album Artist (e.g., Pink Floyd)")
        self.cd_album = Gtk.Entry(); self.cd_album.set_placeholder_text("Album Title (e.g., Dark Side of the Moon)")
        self.cd_join_chk = Gtk.CheckButton(label="🔗 Join Entire CD into 1 Seamless MP3 (Zero-Pause Live/Concept Car Mode)")
        rip_b = Gtk.Button(label="💿 Rip CD to Transparent Gapless MP3")
        rip_b.get_style_context().add_class("suggested-action")
        rip_b.connect("clicked", self._on_rip_cd)
        t2.pack_start(Gtk.Label(label="Main Artist:", xalign=0), False, False, 0); t2.pack_start(self.cd_artist, False, False, 0)
        t2.pack_start(Gtk.Label(label="Album Title:", xalign=0), False, False, 0); t2.pack_start(self.cd_album, False, False, 0)
        t2.pack_start(self.cd_join_chk, False, False, 0); t2.pack_start(rip_b, False, False, 0)
        nb.append_page(t2, Gtk.Label(label="2. CD Ripper (Gapless MP3)"))

        # TAB 3: VOICE RECORDER, TRIMMER & VOLUME FIXER
        t3 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        t3.set_margin_top(10); t3.set_margin_start(12); t3.set_margin_end(12)
        bar3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl, cb, pri in (
            ("📂 Open Audio...", self._on_open_audio, False),
            ("🎙 Record Mic", self._on_rec_start, True),
            ("⏹ Stop", self._on_stop_av, False),
            ("▶ Play", self._on_play_audio, False),
            ("🔊 +50% Louder", self._on_boost_audio, False),
            ("💾 Save MP3...", self._on_save_audio, True),
        ):
            b = Gtk.Button(label=lbl)
            if pri: b.get_style_context().add_class("suggested-action")
            b.connect("clicked", cb)
            bar3.pack_start(b, False, False, 0)
        t3.pack_start(bar3, False, False, 0)

        trim_r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.trim_s = Gtk.SpinButton.new_with_range(0, 36000, 0.5)
        self.trim_e = Gtk.SpinButton.new_with_range(0, 36000, 0.5)
        trim_b = Gtk.Button(label="✂ Keep Only Start-to-End Seconds")
        trim_b.connect("clicked", self._on_trim_audio)
        trim_r.pack_start(Gtk.Label(label="Keep From (sec):"), False, False, 0); trim_r.pack_start(self.trim_s, False, False, 0)
        trim_r.pack_start(Gtk.Label(label="To (sec):"), False, False, 0); trim_r.pack_start(self.trim_e, False, False, 0)
        trim_r.pack_start(trim_b, False, False, 0)
        t3.pack_start(trim_r, False, False, 0)

        self.wave_da = Gtk.DrawingArea()
        self.wave_da.set_size_request(820, 260)
        self.wave_da.connect("draw", self._on_draw_wave)
        t3.pack_start(self.wave_da, True, True, 0)
        nb.append_page(t3, Gtk.Label(label="3. Recorder & Trimmer"))

        # TAB 4: BEGINNER GUIDE
        sw4 = Gtk.ScrolledWindow()
        gl = Gtk.Label(xalign=0, yalign=0)
        gl.set_line_wrap(True); gl.set_selectable(True)
        gl.set_margin_top(16); gl.set_margin_start(16); gl.set_margin_end(16)
        gl.set_markup(
            "<b>QuickNSimpleAudio — Plain-English Guide for Everyone</b>\n\n"
            "<b>1. Fix Split CD Albums on PC, Phone &amp; MicroSD Card:</b>\n"
            "• Click <b>📱 Detect Phone / SD Card</b> (or pick your Music folder) and click <b>🔍 Scan for Split Albums</b>.\n"
            "• It automatically catches discs split apart by guest artists, puts guest credits into the song title (<tt>Song (feat. Guest)</tt>), and sets one unified <b>Album Artist</b> so the entire CD stays together.\n\n"
            "<b>2. Make Existing Ripped CDs Gapless for Car Bluetooth:</b>\n"
            "• Select any album folder and click <b>⚡ Make Selected Folder Gapless</b> to strip dead air between songs, or <b>🔗 Join Flowing Songs...</b> to fuse continuous concert/medley tracks into one seamless MP3.\n\n"
            "<b>3. Rip New CDs to CD-Transparent Gapless MP3:</b>\n"
            "• Tab 2 rips CDs using LAME VBR Extreme (<tt>-q:a 1</tt>)—indistinguishable from the physical CD over car Bluetooth at ~35% smaller file size."
        )
        sw4.add(gl); nb.append_page(sw4, Gtk.Label(label="4. Beginner Guide"))

        self.prog_bar = Gtk.ProgressBar()
        self.prog_bar.set_show_text(True)
        self.prog_bar.set_text("Idle")
        outer.pack_start(self.prog_bar, False, False, 0)

        self.status_lbl = Gtk.Label(label="Ready — Click 'Detect Phone / SD Card' or 'Scan for Split Albums' to find & fix broken CD tags.", xalign=0)
        self.status_lbl.get_style_context().add_class("status-bar")
        outer.pack_start(self.status_lbl, False, False, 0)

    def _on_pick_scan_dir(self, _b):
        dlg = Gtk.FileChooserDialog(title="Select Music Folder (PC, Phone, or SD Card)", parent=self, action=Gtk.FileChooserAction.SELECT_FOLDER)
        dlg.set_local_only(False)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename() or (Gio.File.new_for_uri(dlg.get_uri()).get_path() if dlg.get_uri() else None)
            if p: self.scan_dir_ent.set_text(p)
        dlg.destroy()

    def _on_detect_phone(self, _b):
        devs = detect_phone_music_dirs()
        if not devs:
            self._info("No Phone or SD Card Found", "Plug in your Android phone via USB and choose 'File Transfer (MTP)', or insert your microSD card.")
            return
        if len(devs) == 1:
            self.scan_dir_ent.set_text(devs[0][1])
            self.status_lbl.set_text(f"Selected {devs[0][0]}: {devs[0][1]}")
            return
        dlg = Gtk.Dialog(title="Choose Phone or MicroSD Storage", transient_for=self, modal=True)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_margin_top(12); box.set_margin_start(14); box.set_margin_end(14)
        cb = Gtk.ComboBoxText()
        for idx, (lbl, path) in enumerate(devs):
            cb.append(str(idx), f"{lbl} — {path}")
        cb.set_active(0); box.add(cb); dlg.show_all()
        if dlg.run() == Gtk.ResponseType.OK and cb.get_active_id() is not None:
            sel = devs[int(cb.get_active_id())]
            self.scan_dir_ent.set_text(sel[1])
            self.status_lbl.set_text(f"Selected {sel[0]}: {sel[1]}")
        dlg.destroy()

    def _update_prog(self, frac, msg):
        if frac < 0:
            self.prog_bar.pulse()
        else:
            self.prog_bar.set_fraction(max(0.0, min(1.0, frac)))
        self.prog_bar.set_text(msg[:70])
        self.status_lbl.set_text(msg)

    def _on_scan_albums(self, _b):
        root = self.scan_dir_ent.get_text().strip()
        if not root or not os.path.isdir(root):
            self._info("Invalid Folder", "Pick a valid Music, Phone, or SD card folder first.")
            return
        self.album_store.clear()
        self._update_prog(-1.0, "Starting scan...")
        def _work():
            res = scan_broken_albums(root, self._update_prog)
            def _done():
                for folder, art, alb, cnt, reason in res:
                    self.album_store.append([True, folder, art, alb, cnt, reason])
                self.prog_bar.set_fraction(1.0)
                self.prog_bar.set_text(f"Done — {len(res)} album(s) found")
                self.status_lbl.set_text(f"Scan complete: found {len(res)} album folder(s) needing tag repair.")
            GLib.idle_add(_done)
        threading.Thread(target=_work, daemon=True).start()

    def _on_tog_album(self, _c, path):
        self.album_store[path][0] = not self.album_store[path][0]

    def _on_edit_album_cell(self, _r, path, new_txt, col_i):
        self.album_store[path][col_i] = new_txt

    def _on_fix_checked(self, _b):
        rows = [(r[1], r[2], r[3]) for r in self.album_store if r[0]]
        if not rows:
            self._info("Nothing Checked", "Scan for split albums first and keep the ones you want fixed checked.")
            return
        mv_guest = self.guest_chk.get_active()
        self.status_lbl.set_text(f"Fixing tags across {len(rows)} album folder(s)...")
        def _work():
            tot = sum(fix_album_tags_in_folder(f, art, alb, mv_guest) for f, art, alb in rows)
            GLib.idle_add(lambda: self._info("Album Tags Fixed!", f"Repaired {tot} song(s) across {len(rows)} album(s)—guest credits moved to song titles and Album Artist unified!"))
            GLib.idle_add(lambda: self.status_lbl.set_text(f"Done! Fixed {tot} track(s)."))
        threading.Thread(target=_work, daemon=True).start()

    def _on_make_gapless(self, _b):
        model, it = self.album_tree.get_selection().get_selected()
        folder = model[it][1] if it else self.scan_dir_ent.get_text().strip()
        if not folder or not os.path.isdir(folder):
            self._info("Select Folder", "Highlight an album row or enter a folder path at the top first.")
            return
        self.status_lbl.set_text(f"Making {os.path.basename(folder)} gapless MP3...")
        def _work():
            cnt = make_folder_gapless_mp3(folder)
            GLib.idle_add(lambda: self._info("Gapless Upgrade Complete!", f"Converted/trimmed {cnt} track(s) in:\n{folder}\nfor fast CD-like car Bluetooth transitions!"))
        threading.Thread(target=_work, daemon=True).start()

    def _on_join_songs(self, _b):
        dlg = Gtk.FileChooserDialog(title="Select 2+ Flowing Songs to Join into One MP3", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.set_select_multiple(True); dlg.set_local_only(False)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Join Songs", Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK and len(dlg.get_filenames()) >= 2:
            files = sorted(dlg.get_filenames())
            out = os.path.join(os.path.dirname(files[0]), f"{os.path.splitext(os.path.basename(files[0]))[0]} (Joined).mp3")
            ok = join_audio_files_mp3(files, out)
            self._info("Songs Joined!" if ok else "Join Failed", f"Saved seamless track to:\n{out}" if ok else "Could not join selected files.")
        dlg.destroy()

    def _on_rip_cd(self, _b):
        art = self.cd_artist.get_text().strip() or "Unknown Artist"
        alb = self.cd_album.get_text().strip() or f"CD_Rip_{datetime.now().strftime('%Y%m%d_%H%M')}"
        out_dir = os.path.join(SAVE_DIR, art, alb)
        join_all = self.cd_join_chk.get_active()
        self.status_lbl.set_text("Starting CD-Transparent Gapless MP3 rip...")
        def _work():
            cnt = rip_cd_mp3(out_dir, art, alb, join_all, lambda m: self.status_lbl.set_text(m))
            GLib.idle_add(lambda: self._info("CD Rip Finished!" if cnt else "No CD Found", f"Ripped {cnt} track(s) to:\n{out_dir}" if cnt else "Insert an audio CD into /dev/sr0 and try again."))
        threading.Thread(target=_work, daemon=True).start()

    def _load_wav_work(self, src_path):
        fd, wpath = tempfile.mkstemp(prefix="qnsa_work_", suffix=".wav")
        os.close(fd)
        if subprocess.run(["ffmpeg", "-y", "-i", src_path, "-ar", "44100", "-ac", "2", wpath], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            if self.work_wav: self.history.append(self.work_wav)
            self.work_wav = wpath
            self.peaks = extract_peaks(wpath)
            dur = probe_duration(wpath)
            self.trim_s.set_value(0.0); self.trim_e.set_value(round(dur, 1))
            self.wave_da.queue_draw()
            self.status_lbl.set_text(f"Loaded audio ({dur:.1f} sec)")

    def _on_open_audio(self, _b):
        dlg = Gtk.FileChooserDialog(title="Open Audio File", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK:
            self._load_wav_work(dlg.get_filename())
        dlg.destroy()

    def _on_rec_start(self, _b):
        self._on_stop_av(None)
        fd, rpath = tempfile.mkstemp(prefix="qnsa_rec_", suffix=".wav")
        os.close(fd)
        self._rec_target = rpath
        self.rec_proc = subprocess.Popen(["ffmpeg", "-y", "-f", "pulse", "-i", "default", rpath], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.status_lbl.set_text("🎙 Recording from microphone... Click 'Stop' when finished.")

    def _on_stop_av(self, _b):
        if self.play_proc and self.play_proc.poll() is None:
            self.play_proc.terminate(); self.play_proc = None
        if self.rec_proc and self.rec_proc.poll() is None:
            self.rec_proc.terminate(); self.rec_proc.wait(timeout=3); self.rec_proc = None
            if hasattr(self, "_rec_target") and os.path.exists(self._rec_target):
                self._load_wav_work(self._rec_target)

    def _on_play_audio(self, _b):
        if not self.work_wav or not os.path.exists(self.work_wav): return
        self._on_stop_av(None)
        if shutil.which("ffplay"):
            self.play_proc = subprocess.Popen(["ffplay", "-nodisp", "-autoexit", self.work_wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("aplay"):
            self.play_proc = subprocess.Popen(["aplay", self.work_wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _on_boost_audio(self, _b):
        if not self.work_wav: return
        fd, out_w = tempfile.mkstemp(prefix="qnsa_boost_", suffix=".wav"); os.close(fd)
        if subprocess.run(["ffmpeg", "-y", "-i", self.work_wav, "-af", "volume=1.5", out_w], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            self.work_wav = out_w; self.peaks = extract_peaks(out_w); self.wave_da.queue_draw()
            self.status_lbl.set_text("Boosted volume by +50%!")

    def _on_trim_audio(self, _b):
        if not self.work_wav: return
        s, e = self.trim_s.get_value(), self.trim_e.get_value()
        if e <= s: return
        fd, out_w = tempfile.mkstemp(prefix="qnsa_trim_", suffix=".wav"); os.close(fd)
        if subprocess.run(["ffmpeg", "-y", "-ss", str(s), "-to", str(e), "-i", self.work_wav, out_w], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            self.work_wav = out_w; self.peaks = extract_peaks(out_w); self.wave_da.queue_draw()
            self.status_lbl.set_text(f"Trimmed audio to {s:.1f}s – {e:.1f}s!")

    def _on_save_audio(self, _b):
        if not self.work_wav: return
        dlg = Gtk.FileChooserDialog(title="Save Audio as CD-Quality MP3", parent=self, action=Gtk.FileChooserAction.SAVE)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dlg.set_current_folder(SAVE_DIR); dlg.set_current_name(f"Audio_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp3")
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            if not p.lower().endswith(".mp3"): p += ".mp3"
            subprocess.run(["ffmpeg", "-y", "-i", self.work_wav, "-c:a", "libmp3lame", "-q:a", "1", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._info("Audio Saved!", f"Saved CD-quality MP3 to:\n{p}")
        dlg.destroy()

    def _on_draw_wave(self, widget, cr):
        alloc = widget.get_allocation()
        w, h = alloc.width, alloc.height
        cr.set_source_rgb(0.11, 0.14, 0.20); cr.paint()
        cr.set_source_rgb(0.22, 0.62, 0.98)
        bw = max(2.0, w / max(1, len(self.peaks)))
        for i, pk in enumerate(self.peaks):
            bh = max(4.0, pk * (h * 0.82))
            cr.rectangle(i * bw, (h - bh) / 2.0, max(1.5, bw - 1.5), bh)
            cr.fill()

class QuickNSimpleAudioApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.bbosak.QuickNSimpleAudio", flags=Gio.ApplicationFlags.NON_UNIQUE)
    def do_activate(self):
        (self.get_active_window() or QuickNSimpleAudio(self)).present()

if __name__ == "__main__":
    QuickNSimpleAudioApp().run(None)
