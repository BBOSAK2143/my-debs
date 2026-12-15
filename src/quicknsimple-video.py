#!/usr/bin/env python3
import os, json, shutil, subprocess, tempfile, threading
from datetime import datetime
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio

SAVE_DIR = os.path.expanduser("~/Videos/QuickNSimpleVideo")
os.makedirs(SAVE_DIR, exist_ok=True)

CSS_NORMAL = b"""
box button, grid button, notebook button, scrolledwindow button { padding: 8px 13px; border-radius: 8px; font-weight: 600; }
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

def fmt_hms(sec):
    s = max(0, int(round(sec)))
    h, rem = divmod(s, 3600)
    m, ss = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{ss:02d}"

def probe_video_info(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,width,height", "-of", "json", path],
        capture_output=True, text=True
    )
    try:
        data = json.loads(r.stdout or "{}")
        dur = float(data.get("format", {}).get("duration", 0) or 0)
        v_str = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
        res = f"{v_str.get('width', '?')}x{v_str.get('height', '?')} ({v_str.get('codec_name', '?')})"
        return dur, res
    except Exception:
        return 0.0, "Unknown"

def join_videos_smart(file_list, out_path, progress_cb=None):
    tmp_d = tempfile.mkdtemp(prefix="qnsv_join_")
    try:
        list_txt = os.path.join(tmp_d, "parts.txt")
        with open(list_txt, "w", encoding="utf-8") as lf:
            for fp in file_list:
                esc = fp.replace("'", "'\\''")
                lf.write(f"file '{esc}'\n")
        if progress_cb:
            GLib.idle_add(progress_cb, "Joining movie parts (trying instant lossless merge first)...")
        cmd_copy = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_txt, "-c", "copy", "-movflags", "+faststart", out_path]
        if subprocess.run(cmd_copy, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 4096:
            return True, "Instant Lossless Merge (Zero Quality Loss)"

        if progress_cb:
            GLib.idle_add(progress_cb, "Parts use mixed formats — seamlessly blending into 1 MP4...")
        inputs = []
        f_parts = []
        for idx, fp in enumerate(file_list):
            inputs.extend(["-i", fp])
            f_parts.append(f"[{idx}:v:0]scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30[v{idx}];[{idx}:a:0]aresample=44100[a{idx}];")
        concat_in = "".join(f"[v{i}][a{i}]" for i in range(len(file_list)))
        fc = "".join(f_parts) + f"{concat_in}concat=n={len(file_list)}:v=1:a=1[outv][outa]"
        cmd_enc = ["ffmpeg", "-y", *inputs, "-filter_complex", fc, "-map", "[outv]", "-map", "[outa]",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", out_path]
        ok = subprocess.run(cmd_enc, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        return ok, "Smart Blended MP4 Merge"
    finally:
        shutil.rmtree(tmp_d, ignore_errors=True)

class QuickNSimpleVideo(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="QuickNSimpleVideo v1.0 — Easy 2-Part Movie Joiner, Trimmer & Audio Extractor")
        _hb = Gtk.HeaderBar(show_close_button=True)
        _hb.set_decoration_layout("menu:minimize,maximize,close")
        _hb.set_title("QuickNSimpleVideo v1.0 — Easy 2-Part Movie Joiner, Trimmer & Audio Extractor")
        self.set_titlebar(_hb)
        self.set_default_size(1080, 700)
        self.high_contrast = False
        self.speech_proc = None
        self.trim_src = None

        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(CSS_NORMAL)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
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
        self._speak_text(self.status_lbl.get_text() + ". Tab 1 joins 2-part movies into one file in seconds. Tab 2 trims start and end times, rotates sideways clips, or saves MP3 sound.")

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
        brand = Gtk.Label(label="QuickNSimpleVideo")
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

        # TAB 1: JOIN 2-PART MOVIES
        t1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        t1.set_margin_top(10); t1.set_margin_start(10); t1.set_margin_end(10)
        b1_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl, cb, pri in (
            ("+ Add Movie Parts...", self._on_add_parts, True),
            ("⬆ Move Up", lambda _w: self._on_move_part(-1), False),
            ("⬇ Move Down", lambda _w: self._on_move_part(1), False),
            ("Remove Selected", self._on_del_part, False),
            ("Clear List", lambda _w: self.part_store.clear(), False),
        ):
            b = Gtk.Button(label=lbl)
            if pri: b.get_style_context().add_class("suggested-action")
            b.connect("clicked", cb)
            b1_row.pack_start(b, False, False, 0)
        t1.pack_start(b1_row, False, False, 0)

        self.part_store = Gtk.ListStore(int, str, str, str, str)
        self.part_tree = Gtk.TreeView(model=self.part_store)
        for idx, title, w in ((0, "Part #", 65), (1, "Movie Filename", 320), (2, "Length", 110), (3, "Resolution", 170), (4, "Folder", 260)):
            r = Gtk.CellRendererText()
            col = Gtk.TreeViewColumn(title, r, text=idx)
            col.set_resizable(True); col.set_min_width(w)
            self.part_tree.append_column(col)
        sw1 = Gtk.ScrolledWindow(); sw1.add(self.part_tree)
        t1.pack_start(sw1, True, True, 0)

        j_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.join_name_ent = Gtk.Entry()
        self.join_name_ent.set_placeholder_text("Joined Movie Name (e.g., My_Full_Movie.mp4)")
        j_row.pack_start(self.join_name_ent, True, True, 0)
        join_btn = Gtk.Button(label="🔗 Join Parts into One Movie")
        join_btn.get_style_context().add_class("suggested-action")
        join_btn.connect("clicked", self._on_join_click)
        j_row.pack_end(join_btn, False, False, 0)
        t1.pack_start(j_row, False, False, 0)
        nb.append_page(t1, Gtk.Label(label="1. Join 2-Part Movies"))

        # TAB 2: TRIM, ROTATE & EXTRACT MP3
        t2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        t2.set_margin_top(12); t2.set_margin_start(14); t2.set_margin_end(14)
        pick_r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.trim_lbl = Gtk.Label(label="No video picked yet — click 'Pick Video...' to trim, rotate, or extract MP3 sound.", xalign=0)
        pick_v = Gtk.Button(label="📂 Pick Video...")
        pick_v.get_style_context().add_class("suggested-action")
        pick_v.connect("clicked", self._on_pick_trim_video)
        pick_r.pack_start(pick_v, False, False, 0)
        pick_r.pack_start(self.trim_lbl, True, True, 4)
        t2.pack_start(pick_r, False, False, 0)

        tr_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.start_ent = Gtk.Entry(); self.start_ent.set_text("00:00:00"); self.start_ent.set_width_chars(10)
        self.end_ent = Gtk.Entry(); self.end_ent.set_text("00:10:00"); self.end_ent.set_width_chars(10)
        do_trim = Gtk.Button(label="✂ Trim Video (Instant Lossless Cut)")
        do_trim.get_style_context().add_class("suggested-action")
        do_trim.connect("clicked", self._on_do_trim)
        tr_box.pack_start(Gtk.Label(label="Keep From (HH:MM:SS):"), False, False, 0); tr_box.pack_start(self.start_ent, False, False, 0)
        tr_box.pack_start(Gtk.Label(label="To (HH:MM:SS):"), False, False, 0); tr_box.pack_start(self.end_ent, False, False, 0)
        tr_box.pack_start(do_trim, False, False, 6)
        t2.pack_start(tr_box, False, False, 0)

        fx_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for lbl, cb in (
            ("↻ Rotate 90° Clockwise", lambda _w: self._on_rotate_video(1)),
            ("↺ Rotate 90° Counter-Clockwise", lambda _w: self._on_rotate_video(2)),
            ("🎵 Extract Audio as CD-Quality MP3", self._on_extract_mp3),
        ):
            b = Gtk.Button(label=lbl)
            b.connect("clicked", cb)
            fx_box.pack_start(b, False, False, 0)
        t2.pack_start(fx_box, False, False, 0)
        nb.append_page(t2, Gtk.Label(label="2. Trim, Rotate & Extract MP3"))

        # TAB 3: BEGINNER GUIDE
        sw3 = Gtk.ScrolledWindow()
        gl = Gtk.Label(xalign=0, yalign=0)
        gl.set_line_wrap(True); gl.set_selectable(True)
        gl.set_margin_top(16); gl.set_margin_start(16); gl.set_margin_end(16)
        gl.set_markup(
            "<b>QuickNSimpleVideo — Plain-English Guide for Everyone</b>\n\n"
            "<b>1. Join 2-Part Movies in Seconds (Zero Quality Loss):</b>\n"
            "• Click <b>+ Add Movie Parts...</b> and select Part 1 and Part 2 of your movie.\n"
            "• Make sure Part 1 is on top (use <b>⬆ Move Up</b> / <b>⬇ Move Down</b> if needed), then click <b>🔗 Join Parts into One Movie</b>.\n"
            "• Matching parts fuse together in just a few seconds with zero quality loss!\n\n"
            "<b>2. Trim Out Commercials or Dead Air:</b>\n"
            "• Open Tab 2, click <b>📂 Pick Video...</b>, type the <b>Keep From</b> and <b>To</b> times (<tt>HH:MM:SS</tt>), and click <b>✂ Trim Video</b>.\n\n"
            "<b>3. Fix Sideways Phone Clips or Save Movie Audio as MP3:</b>\n"
            "• One click rotates sideways phone videos upright or saves the soundtrack as a clean CD-quality MP3."
        )
        sw3.add(gl); nb.append_page(sw3, Gtk.Label(label="3. Beginner Guide"))

        self.status_lbl = Gtk.Label(label="Ready — Click '+ Add Movie Parts...' to join a 2-part movie into one seamless file.", xalign=0)
        self.status_lbl.get_style_context().add_class("status-bar")
        outer.pack_start(self.status_lbl, False, False, 0)

    def _re_number_parts(self):
        for i, row in enumerate(self.part_store, 1):
            row[0] = i

    def _on_add_parts(self, _b):
        dlg = Gtk.FileChooserDialog(title="Select Movie Parts (Part 1, Part 2...)", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.set_select_multiple(True)
        dlg.set_current_folder(os.path.expanduser("~/Videos"))
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK:
            files = sorted(dlg.get_filenames())
            for fp in files:
                dur, res = probe_video_info(fp)
                self.part_store.append([len(self.part_store) + 1, os.path.basename(fp), fmt_hms(dur), res, os.path.dirname(fp)])
            if files and not self.join_name_ent.get_text().strip():
                base = os.path.splitext(os.path.basename(files[0]))[0]
                clean = base.replace("Part 1", "").replace("part 1", "").replace("CD1", "").replace("cd1", "").strip(" ._-")
                self.join_name_ent.set_text(f"{clean or base}_Joined.mp4")
            self.status_lbl.set_text(f"Ready to join {len(self.part_store)} movie part(s).")
        dlg.destroy()

    def _on_move_part(self, delta):
        model, it = self.part_tree.get_selection().get_selected()
        if not it: return
        idx = model.get_path(it).get_indices()[0]
        new_idx = idx + delta
        if 0 <= new_idx < len(model):
            it2 = model.get_iter((new_idx,))
            model.swap(it, it2)
            self._re_number_parts()

    def _on_del_part(self, _b):
        model, it = self.part_tree.get_selection().get_selected()
        if it:
            model.remove(it)
            self._re_number_parts()

    def _on_join_click(self, _b):
        files = [os.path.join(r[4], r[1]) for r in self.part_store]
        if len(files) < 2:
            self._info("Need 2 or More Parts", "Click '+ Add Movie Parts...' and select at least 2 movie files to join.")
            return
        name = self.join_name_ent.get_text().strip() or f"Joined_Movie_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
        if not os.path.splitext(name)[1]:
            name += ".mp4"
        out_fp = os.path.join(SAVE_DIR, name)
        self.status_lbl.set_text("Joining movie parts—please wait...")
        def _work():
            ok, mode = join_videos_smart(files, out_fp, lambda m: self.status_lbl.set_text(m))
            GLib.idle_add(lambda: self._info("Movie Joined!" if ok else "Join Failed", f"{mode} complete!\nSaved to:\n{out_fp}" if ok else "Could not merge selected video files."))
            GLib.idle_add(lambda: self.status_lbl.set_text("Join complete!" if ok else "Join failed."))
        threading.Thread(target=_work, daemon=True).start()

    def _on_pick_trim_video(self, _b):
        dlg = Gtk.FileChooserDialog(title="Select Video to Trim or Rotate", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.set_current_folder(os.path.expanduser("~/Videos"))
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK:
            self.trim_src = dlg.get_filename()
            dur, res = probe_video_info(self.trim_src)
            self.start_ent.set_text("00:00:00")
            self.end_ent.set_text(fmt_hms(dur))
            self.trim_lbl.set_text(f"{os.path.basename(self.trim_src)}  ({fmt_hms(dur)}, {res})")
        dlg.destroy()

    def _on_do_trim(self, _b):
        if not self.trim_src:
            self._info("Pick a Video First", "Click 'Pick Video...' at the top of this tab first.")
            return
        st, en = self.start_ent.get_text().strip(), self.end_ent.get_text().strip()
        base, ext = os.path.splitext(os.path.basename(self.trim_src))
        out_fp = os.path.join(SAVE_DIR, f"{base}_Trimmed{ext or '.mp4'}")
        cmd = ["ffmpeg", "-y", "-ss", st, "-to", en, "-i", self.trim_src, "-c", "copy", "-movflags", "+faststart", out_fp]
        ok = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        self._info("Video Trimmed!" if ok else "Trim Failed", f"Saved trimmed clip to:\n{out_fp}" if ok else "Check start/end times (HH:MM:SS) and try again.")

    def _on_rotate_video(self, transpose_val):
        if not self.trim_src:
            self._info("Pick a Video First", "Click 'Pick Video...' first.")
            return
        base = os.path.splitext(os.path.basename(self.trim_src))[0]
        out_fp = os.path.join(SAVE_DIR, f"{base}_Rotated.mp4")
        self.status_lbl.set_text("Rotating video upright...")
        def _work():
            cmd = ["ffmpeg", "-y", "-i", self.trim_src, "-vf", f"transpose={transpose_val}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", out_fp]
            ok = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
            GLib.idle_add(lambda: self._info("Video Rotated!" if ok else "Rotate Failed", f"Saved rotated video to:\n{out_fp}" if ok else "Could not rotate video."))
        threading.Thread(target=_work, daemon=True).start()

    def _on_extract_mp3(self, _b):
        if not self.trim_src:
            self._info("Pick a Video First", "Click 'Pick Video...' first.")
            return
        base = os.path.splitext(os.path.basename(self.trim_src))[0]
        out_fp = os.path.join(SAVE_DIR, f"{base}.mp3")
        cmd = ["ffmpeg", "-y", "-i", self.trim_src, "-vn", "-c:a", "libmp3lame", "-q:a", "1", out_fp]
        ok = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        self._info("MP3 Audio Extracted!" if ok else "Extract Failed", f"Saved CD-quality MP3 soundtrack to:\n{out_fp}" if ok else "No audio track found in video.")

class QuickNSimpleVideoApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.bbosak.QuickNSimpleVideo", flags=Gio.ApplicationFlags.NON_UNIQUE)
    def do_activate(self):
        (self.get_active_window() or QuickNSimpleVideo(self)).present()

if __name__ == "__main__":
    QuickNSimpleVideoApp().run(None)
