#!/usr/bin/env python3
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk, Pango

VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".ts", ".m2ts", ".wmv", ".flv", ".webm"}
JUNK_RE = re.compile(
    r"\b(1080p|720p|480p|2160p|4k|web[-_. ]?dl|webrip|bluray|brrip|dvdrip|hdtv|x264|x265|hevc|aac|ac3|dts|proper|repack|extended)\b.*",
    re.IGNORECASE,
)


def clean_show_guess(raw):
    s = re.sub(r"[._]+", " ", raw)
    s = JUNK_RE.sub("", s)
    s = re.sub(r"[\[\(\{].*?[\]\)\}]", " ", s)
    s = re.sub(r"\s+[\(\[\{]?(?:19|20)\d{2}[\)\]\}]?.*$", "", s)
    s = re.sub(r"[-–—]+$", "", s).strip()
    # Split smashed words like "Thewhisperinpines" -> "The whisper in pines" lightly if single long word
    if " " not in s and len(s) > 12:
        s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return " ".join(s.split()).title()


def parse_movie_filename(fp):
    st=os.path.splitext(os.path.basename(fp))[0]; s2=re.sub(r"[._]+"," ",st); s2=re.sub(r"[\(\[\{]?\b(?:19|20)\d{2}\b[\)\]\}]?.*","",s2).strip(" ._-([{")
    return sanitize_filename(clean_show_guess(s2) or st)

def fix_acronyms(t):
    return t.upper() if (" " not in t and 2 <= len(t) <= 3) else t

def sanitize_filename(name):
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return " ".join(cleaned.split())


def parse_episode_filename(filepath, fallback_show=""):
    stem = os.path.splitext(os.path.basename(filepath))[0]
    ext = os.path.splitext(filepath)[1].lower()

    # Pattern 1: S01E02 or season3e01 or s1 e2
    m = re.search(r"(?:^|[\s._-])(?:season\s*|s)(\d{1,2})[\s._-]*(?:episode\s*|ep\s*|e)(\d{1,3})(?:[\s._-]*(.*))?$", stem, re.IGNORECASE)
    if m:
        raw_show = stem[:m.start()].strip(" ._-")
        season = int(m.group(1))
        ep = int(m.group(2))
        tail = (m.group(3) or "").strip(" ._-")
        show = clean_show_guess(raw_show) if raw_show else fallback_show
        return show, season, ep, clean_show_guess(tail)

    # Pattern 2: 1x02 or 03x12
    m = re.search(r"(?:^|[\s._-])(\d{1,2})x(\d{1,3})(?:[\s._-]*(.*))?$", stem, re.IGNORECASE)
    if m:
        raw_show = stem[:m.start()].strip(" ._-")
        season = int(m.group(1))
        ep = int(m.group(2))
        tail = (m.group(3) or "").strip(" ._-")
        show = clean_show_guess(raw_show) if raw_show else fallback_show
        return show, season, ep, clean_show_guess(tail)

    # Pattern 2b: "Show Name episode 06 Exile" or "Show Name ep 06" without season number
    m = re.search(r"^(.*?)[\s._-]+(?:episode|ep)[\s._-]*(\d{1,3})(?:[\s._-]+(.*))?$", stem, re.IGNORECASE)
    if m and m.group(1).strip():
        show = clean_show_guess(m.group(1).strip(" ._-")) or fallback_show
        ep = int(m.group(2))
        tail = (m.group(3) or "").strip(" ._-")
        return show, 1, ep, clean_show_guess(tail)

    # Pattern 3: Leading episode number like "01 The Sky Went Black" (check parent folder for Season X)
    m = re.match(r"^(\d{1,2})[\s._-]+(.+)$", stem) if not re.match(r"^(?:19|20)\d{2}\b", stem) else None
    if m:
        ep = int(m.group(1))
        tail = JUNK_RE.sub("", m.group(2)).strip(" ._-")
        parent = os.path.basename(os.path.dirname(filepath))
        sm = re.search(r"season[\s._-]*(\d{1,2})", parent, re.IGNORECASE)
        season = int(sm.group(1)) if sm else 1
        show = fallback_show
        if not show:
            if sm:
                grandparent = os.path.basename(os.path.dirname(os.path.dirname(filepath)))
                show = clean_show_guess(grandparent)
            else:
                show = clean_show_guess(parent)
        return show, season, ep, " ".join(tail.replace("_", " ").split()).title()

    return fallback_show, 1, None, clean_show_guess(stem)


def probe_roku_step(path):
    if not shutil.which("ffprobe"):
        return "Unknown (install ffmpeg)"
    res = subprocess.run(
        ("ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,display_aspect_ratio",
         "-of", "csv=p=0", path),
        capture_output=True, text=True, timeout=8
    )
    out = (res.stdout or "").strip()
    if res.returncode != 0 or not out:
        return "Unreadable Video!"
    parts = tuple(p.strip() for p in out.splitlines()[0].split(","))
    widescreen = False
    if len(parts) >= 3 and ":" in parts[2]:
        try:
            num, den = map(float, parts[2].split(":"))
            if den > 0:
                widescreen = (num / den) >= 1.60
        except ValueError:
            pass
    elif len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        w, h = int(parts[0]), int(parts[1])
        if h > 0:
            widescreen = (w / h) >= 1.60
    if widescreen and "/gvfs/" not in path and shutil.which("ffmpeg"):
        try:
            d_res = subprocess.run(("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path), capture_output=True, text=True, timeout=5)
            dur = float((d_res.stdout or "0").strip() or 0)
            t_pos = str(int(dur * 0.35)) if dur > 30 else "2"
            cd = subprocess.run(("ffmpeg", "-ss", t_pos, "-i", path, "-vframes", "12", "-vf", "cropdetect=24:16:0", "-f", "null", "-"), capture_output=True, text=True, timeout=10)
            crops = re.findall(r"crop=(\d+):(\d+):", cd.stderr or "")
            if crops:
                cw, ch = map(int, crops[-1])
                if ch > 0 and (cw / ch) < 1.50:
                    return "4:3 Fullscreen (Pillarboxed) -> Roku Step 2"
        except Exception:
            pass
    return "16:9 -> Roku Step 1" if widescreen else "4:3 -> Roku Step 2"


def lookup_tvmaze_episodes(show_query):
    if not show_query:
        return None, {}
    try:
        q = urllib.parse.quote(re.sub(r"[\s._-]*\(?((?:19|20)\d{2})\)?$", "", show_query).strip() or show_query)
        url = f"https://api.tvmaze.com/singlesearch/shows?q={q}&embed=episodes"
        req = urllib.request.Request(url, headers={"User-Agent": "SeriesOrganizer/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        official_name = sanitize_filename(data.get("name") or show_query)
        ep_map = {}
        for ep in data.get("_embedded", {}).get("episodes", []):
            s_num = ep.get("season")
            e_num = ep.get("number")
            title = sanitize_filename(ep.get("name") or "")
            if s_num is not None and e_num is not None and title:
                ep_map[(int(s_num), int(e_num))] = title
        return official_name, ep_map
    except Exception:
        return None, {}


class MediaOrganizerWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Media Organizer & Roku Router v2.1")
        _hb = Gtk.HeaderBar(show_close_button=True)
        _hb.set_decoration_layout("menu:minimize,maximize,close")
        _hb.set_title("Media Organizer & Roku Router v2.1")
        self.set_titlebar(_hb)
        self.set_default_size(940, 660)
        self.plan_rows = []
        self.last_moves = []
        self._build_ui()
        self.show_all()
        GLib.idle_add(self._check_ffprobe)
        GLib.idle_add(self._auto_detect_phone)

    def _check_ffprobe(self):
        if shutil.which("ffprobe"):
            return False
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.NONE,
            text="Optional Video Analyzer (FFmpeg) Missing",
        )
        dlg.format_secondary_text(
            "FFmpeg/FFprobe is needed to detect whether episodes belong in Roku Step 1 (16:9) or Step 2 (4:3).\n\n"
            "Would you like to install it automatically now?"
        )
        btn = dlg.add_button("Install Automatically", Gtk.ResponseType.ACCEPT)
        btn.get_style_context().add_class("suggested-action")
        dlg.add_button("Later", Gtk.ResponseType.CANCEL)
        resp = dlg.run()
        dlg.destroy()
        if resp == Gtk.ResponseType.ACCEPT:
            cmd = "apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y ffmpeg"
            runner = ("pkexec", "bash", "-c", cmd) if shutil.which("pkexec") else ("sudo", "bash", "-c", cmd)
            threading.Thread(target=lambda: subprocess.run(runner), daemon=True).start()
        return False

    def _build_ui(self):
        nb = Gtk.Notebook()
        self.add(nb)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(14)
        root.set_margin_end(14)
        nb.append_page(root, Gtk.Label(label="Organizer"))

        ins_scroll = Gtk.ScrolledWindow()
        ins_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        ins_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        ins_box.set_margin_top(16)
        ins_box.set_margin_bottom(16)
        ins_box.set_margin_start(18)
        ins_box.set_margin_end(18)
        ins_lbl = Gtk.Label(xalign=0, yalign=0)
        ins_lbl.set_line_wrap(True)
        ins_lbl.set_selectable(True)
        ins_lbl.set_markup(
            "<b>Media Organizer — Complete Beginner Guide</b>\n\n"
            "<b>1. Works With Both Local Computer Folders &amp; Connected Phones</b>\n"
            "• <b>Local Folders (Personal DVD Rips, Series &amp; Movies):</b> Click <b>Folder...</b> to organize messy TV series or movie folders already on your computer. Local files are moved cleanly (with a 1-click <b>Undo Last Move</b> safety net).\n"
            "• <b>Phones &amp; Tablets (Safe Copy Only):</b> Click <b>Phone...</b> to pull videos off a USB-connected phone. Originals on your phone are <b>never deleted automatically</b> so you never risk losing files over a loose cable.\n\n"
            "<b>2. Automatic TV Series &amp; Episode Naming (No Typing!)</b>\n"
            "• Select <b>TV Series (Season Folders)</b> and keep <b>Look up official episode titles online (TVMaze)</b> checked.\n"
            "• Even if you ripped an entire multi-season box set of your own DVDs, Media Organizer automatically looks up every episode title and builds <b>Organized_Series/Show Name/Season XX/01 Episode Title.mp4</b> in seconds.\n"
            "• <b>Tip for Raw DVD Rip Tracks:</b> If your DVD rips only have disc track names (like <tt>Title_1.mp4</tt>), rename them with season/episode numbers (<tt>S01E01.mp4</tt>, <tt>S01E02.mp4</tt>) and type the show name once in <b>Optional Title Fix</b>—TVMaze fills in every episode name automatically.\n\n"
            "<b>3. Two-Way Sync With Videos to Roku Fullscreen</b>\n"
            "• <b>Before Conversion:</b> Keep <b>Auto-prepare for Roku Converter</b> checked to route all organized videos directly into <b>Roku_Step2</b> (fast single-pass Roku conversion).\n"
            "• <b>After Conversion:</b> Once <b>Videos to Roku Fullscreen</b> finishes building your compact 960×720 MP4s in <b>Roku_Final</b>, click <b>3. Collect Roku_Final</b> here to automatically file them into your clean <b>Movies/</b> or <b>Organized_Series/</b> library (and optionally copy those lightweight files onto your phone for airplane travel!)."
        )
        ins_box.pack_start(ins_lbl, False, False, 0)
        ins_scroll.add(ins_box)
        nb.append_page(ins_scroll, Gtk.Label(label="Instructions"))

        mb=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,spacing=8); mb.pack_start(Gtk.Label(label="1. Media Type:"),False,False,0); self.mode_cb=Gtk.ComboBoxText(); self.mode_cb.append("none","-- Select Media Type First --"); self.mode_cb.append("series","TV Series (Season Folders)"); self.mode_cb.append("single","Single Episodes (Flat: FBI S9E01 The Trap)"); self.mode_cb.append("movie","Movies (Clean Name & Route to Roku)"); self.mode_cb.set_active_id("none"); self.mode_cb.connect("changed",self._on_mode_chg); mb.pack_start(self.mode_cb,True,True,0); root.pack_start(mb,False,False,0)
        grid = Gtk.Grid(row_spacing=8, column_spacing=8)

        grid.attach(Gtk.Label(label="2. Source (Phone/Folder):", xalign=0), 0, 0, 1, 1)
        self.src_entry = Gtk.Entry()
        self.src_entry.set_hexpand(True)
        self.src_entry.set_placeholder_text("Pick the folder containing mixed episodes...")
        src_btn = Gtk.Button(label="Folder...")
        src_btn.connect("clicked", lambda *_: self._pick_folder(self.src_entry, auto_scan=True))
        grid.attach(self.src_entry, 1, 0, 1, 1)
        ph_btn=Gtk.Button(label="Phone..."); ph_btn.connect("clicked",self._pick_phone); b0=Gtk.Box(spacing=4); b0.pack_start(src_btn,True,True,0); b0.pack_start(ph_btn,False,False,0); grid.attach(b0,2,0,1,1)

        grid.attach(Gtk.Label(label="3. Final Destination:", xalign=0), 0, 1, 1, 1)
        self.dst_entry = Gtk.Entry()
        self.dst_entry.set_hexpand(True)
        self.dst_entry.set_text(os.path.expanduser("~/Videos/Organized_Series"))
        self.auto_roku_check = Gtk.CheckButton(label="Auto-prepare for Roku Converter (16:9 widescreen & 4:3 fullscreen)")
        self.auto_roku_check.set_active(True)
        grid.attach(self.auto_roku_check, 1, 3, 2, 1)
        dst_btn = Gtk.Button(label="Browse...")
        dst_btn.connect("clicked", lambda *_: self._pick_folder(self.dst_entry, auto_scan=False))
        grid.attach(self.dst_entry, 1, 1, 1, 1)
        grid.attach(dst_btn, 2, 1, 1, 1)

        grid.attach(Gtk.Label(label="Optional Title Fix:", xalign=0), 0, 2, 1, 1)
        self.show_entry = Gtk.Entry()
        self.show_entry.set_placeholder_text("Auto-detected (or type exact show name, e.g. Wayward Pines)")
        self.lookup_check = Gtk.CheckButton(label="Look up official episode titles online (TVMaze)")
        self.lookup_check.set_active(True)
        grid.attach(self.show_entry, 1, 2, 1, 1)
        grid.attach(self.lookup_check, 2, 2, 1, 1)

        root.pack_start(grid, False, False, 0)

        # Action bar 1: Scan & Preview
        scan_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.scan_btn = Gtk.Button(label="Preview Files")
        self.scan_btn.get_style_context().add_class("suggested-action")
        self.scan_btn.connect("clicked", self._on_scan)
        self.include_sub_check = Gtk.CheckButton(label="Include subfolders")
        self.include_sub_check.set_active(True)
        self.select_all_check = Gtk.CheckButton(label="Select / Unselect All")
        self.select_all_check.set_active(True)
        self.select_all_check.connect("toggled", self._on_toggle_all)
        scan_row.pack_start(self.scan_btn, False, False, 0)
        scan_row.pack_start(self.include_sub_check, False, False, 0)
        scan_row.pack_start(self.select_all_check, False, False, 0)
        root.pack_start(scan_row, False, False, 0)

        # Preview TreeView (TreeStore: Season parents + Episode children)
        # Columns: Checked, Current File / Season Group, New Organized Path, Roku Step Compatibility, plan_rows index
        self.store = Gtk.TreeStore(bool, str, str, str, int)
        self.tree = Gtk.TreeView(model=self.store)
        self.tree.set_enable_tree_lines(True)

        toggle_renderer = Gtk.CellRendererToggle()
        toggle_renderer.connect("toggled", self._on_toggle_row)
        col_chk = Gtk.TreeViewColumn("Move", toggle_renderer, active=0)
        self.tree.append_column(col_chk)

        for idx, title, width in (
            (1, "Current Filename", 190),
            (2, "New Folder & Clean Name (Season XX/01 - Title)", 390),
            (3, "Roku Pipeline Detection", 180),
        ):
            r = Gtk.CellRendererText()
            r.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
            col = Gtk.TreeViewColumn(title, r, text=idx)
            col.set_resizable(True)
            col.set_min_width(width)
            self.tree.append_column(col)

        sw = Gtk.ScrolledWindow()
        sw.set_vexpand(True)
        sw.add(self.tree)
        root.pack_start(sw, True, True, 0)

        # Bottom Action Bar
        bot_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.apply_btn = Gtk.Button(label="Organize & Transfer")
        self.apply_btn.get_style_context().add_class("suggested-action")
        self.apply_btn.set_sensitive(False)
        self.apply_btn.connect("clicked", self._on_apply)

        self.undo_btn = Gtk.Button(label="Undo Last Move")
        self.undo_btn.set_sensitive(False)
        self.undo_btn.connect("clicked", self._on_undo)

        self.roku_btn = Gtk.Button(label="Open Roku")
        self.roku_btn.connect("clicked", self._on_open_roku)

        self.collect_btn = Gtk.Button(label="3. Collect Roku_Final")
        self.collect_btn.get_style_context().add_class("suggested-action")
        self.collect_btn.connect("clicked", self._on_collect_final)

        bot_row.pack_start(self.apply_btn, True, True, 0)
        bot_row.pack_start(self.undo_btn, False, False, 0)
        bot_row.pack_start(self.roku_btn, False, False, 0)
        bot_row.pack_start(self.collect_btn, False, False, 0)
        root.pack_start(bot_row, False, False, 0)

        self.pbar = Gtk.ProgressBar(); self.pbar.set_show_text(True); self.pbar.set_text("Ready"); root.pack_start(self.pbar, False, False, 0)
        self.status = Gtk.Label(label="Select any local folder (personal DVD rips, series, movies) or connected phone, then click 'Preview Files'.", xalign=0)
        self.status.set_line_wrap(True)
        root.pack_start(self.status, False, False, 0)

    def _on_mode_chg(self,cb):
        m=cb.get_active_id()
        if m=="none": return
        self.dst_entry.set_text(os.path.expanduser("~/Videos/Organized_Series" if m=="series" else ("~/Videos/Single_Episodes" if m=="single" else "~/Videos/Movies")))
        self.lookup_check.set_sensitive(m!="movie")
        if m=="movie": self.auto_roku_check.set_active(True)
        if self.src_entry.get_text().strip() or getattr(self,"picked_files",None): self._on_scan(None)
        else: self._auto_detect_phone()

    def _auto_detect_phone(self):
        gv=f"/run/user/{os.getuid()}/gvfs"
        devs=[os.path.join(gv,d) for d in os.listdir(gv) if "mtp:" in d or "gphoto2:" in d] if os.path.isdir(gv) else []
        if devs and not self.src_entry.get_text().strip(): self._pick_phone(None)
        return False

    def _pick_phone(self, _btn):
        gv=f"/run/user/{os.getuid()}/gvfs"
        devs=[os.path.join(gv,d) for d in os.listdir(gv) if "mtp:" in d or "gphoto2:" in d] if os.path.isdir(gv) else []
        if not devs:
            self.status.set_label("No phone detected. Plug in via USB and choose File Transfer (MTP).")
            return
        base=devs[0]
        for sub in sorted(os.listdir(base)):
            cand=os.path.join(base,sub)
            if sub.lower()!="android" and os.path.isdir(cand): base=cand; break
        dl=os.path.join(base,"Download")
        self.src_entry.set_text(dl if os.path.isdir(dl) else base)
        self._on_scan(None)

    def _pick_folder(self, entry, auto_scan=False):
        dlg = Gtk.FileChooserDialog(title="Select Folder", parent=self, action=Gtk.FileChooserAction.SELECT_FOLDER); dlg.set_local_only(False)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename() or (Gio.File.new_for_uri(dlg.get_uri()).get_path() if dlg.get_uri() else None)
            if p:
                entry.set_text(p)
                if auto_scan:
                    self._on_scan(None)
        dlg.destroy()

    def _on_toggle_row(self, _cell, path_str):
        it = self.store.get_iter(path_str)
        new_val = not self.store[it][0]
        self.store[it][0] = new_val
        child = self.store.iter_children(it)
        while child:
            self.store[child][0] = new_val
            child = self.store.iter_next(child)
        parent = self.store.iter_parent(it)
        if parent:
            any_checked = False
            c = self.store.iter_children(parent)
            while c:
                if self.store[c][0]:
                    any_checked = True
                    break
                c = self.store.iter_next(c)
            self.store[parent][0] = any_checked

    def _on_toggle_all(self, btn):
        state = btn.get_active()
        def _set_recursive(it):
            while it:
                self.store[it][0] = state
                child = self.store.iter_children(it)
                if child:
                    _set_recursive(child)
                it = self.store.iter_next(it)
        _set_recursive(self.store.get_iter_first())

    def _on_scan(self, _btn):
        src_dir = self.src_entry.get_text().strip()
        if self.mode_cb.get_active_id()=="none":
            self.status.set_label("Please choose a Media Mode at the top first (TV Series, Single Episodes, or Movies).")
            return
        if not src_dir or not os.path.isdir(src_dir):
            self.status.set_label("Please pick a valid source folder first.")
            return
        self.scan_btn.set_sensitive(False)
        self.apply_btn.set_sensitive(False)
        self.store.clear()
        self.plan_rows = []
        self.status.set_label("Scanning files, checking aspect ratios, and looking up episode names...")

        mode = self.mode_cb.get_active_id()
        override_show = self.show_entry.get_text().strip()
        do_lookup = self.lookup_check.get_active()
        recurse = self.include_sub_check.get_active()
        auto_roku = self.auto_roku_check.get_active()
        dst_root_now = os.path.expanduser("~/Videos") if auto_roku else (self.dst_entry.get_text().strip() or os.path.expanduser("~/Videos/Organized_Series"))

        def _worker():
          try:
            files = [src_dir] if os.path.isfile(src_dir) else []
            if files:
                pass
            elif recurse:
                for r_dir, _dirs, fnames in os.walk(src_dir):
                    for fn in sorted(fnames):
                        if not fn.startswith(".") and os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                            files.append(os.path.join(r_dir, fn))
            else:
                for fn in sorted(os.listdir(src_dir)):
                    full = os.path.join(src_dir, fn)
                    if os.path.isfile(full) and not fn.startswith(".") and os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                        files.append(full)

            series_dirs = set()
            dir_ep_counts = {}
            for fp in files:
                d = os.path.dirname(fp)
                if re.search(r"(?:^|[\W_])(season|series|saison|staffel)[\s._-]*\d+", os.path.basename(d), re.I):
                    series_dirs.add(d)
                    if os.path.abspath(os.path.dirname(d)) != os.path.abspath(src_dir):
                        series_dirs.add(os.path.dirname(d))
                if parse_episode_filename(fp)[2] is not None:
                    dir_ep_counts[d] = dir_ep_counts.get(d, 0) + 1
            for d, cnt in dir_ep_counts.items():
                if cnt >= 2 and os.path.abspath(d) != os.path.abspath(src_dir):
                    series_dirs.add(d)

            def _in_series_dir(filepath):
                cur = os.path.dirname(filepath)
                while cur and len(cur) >= len(src_dir):
                    if cur in series_dirs:
                        return True
                    nxt = os.path.dirname(cur)
                    if nxt == cur:
                        break
                    cur = nxt
                return False

            rows = []
            if mode == "movie":
                for fp in files:
                    if _in_series_dir(fp) or parse_episode_filename(fp)[2] is not None: continue
                    ext = os.path.splitext(fp)[1].lower()
                    roku_tag = ("\u26a0 Burned-In Subs (Cannot Remove) -> " if re.search(r"(?:^|[\W_])(vostfr|fastsub|hardsub|korsub|subfrench|hc)(?:$|[\W_])", os.path.basename(fp), re.I) else "") + probe_roku_step(fp)
                    sub = "Roku_Step2"
                    mv = sanitize_filename(override_show) if override_show else parse_movie_filename(fp)
                    new_name = f"{mv}{ext}"
                    rel_target = os.path.join(sub, new_name) if auto_roku else new_name
                    rows.append((fp, os.path.basename(fp), rel_target, roku_tag, "__MOVIE__", os.path.expanduser("~/Videos/Movies")))
            elif mode == "single":
                ep_items = []
                show_counts = {}
                for fp in files:
                    if _in_series_dir(fp): continue
                    sh_guess, s_num, e_num, raw_title = parse_episode_filename(fp, fallback_show=override_show)
                    if e_num is None: continue
                    base_k = re.sub(r"\b(?:19|20)\d{2}\b", "", (override_show or sh_guess or "")).strip().lower()
                    key = re.sub(r"[^a-z0-9]+", "", base_k)
                    show_counts[key] = show_counts.get(key, 0) + 1
                    ep_items.append((fp, sh_guess, s_num, e_num, raw_title, key))
                tvm_c = {}
                seen_single_eps = set()
                for fp, sh_guess, s_num, e_num, raw_title, key in ep_items:
                    if not override_show and show_counts.get(key, 0) >= 3:
                        continue
                    ep_uid = (key, int(s_num), int(e_num))
                    if ep_uid in seen_single_eps:
                        continue
                    seen_single_eps.add(ep_uid)
                    ext = os.path.splitext(fp)[1].lower()
                    roku_tag = ("⚠ Burned-In Subs (Cannot Remove) -> " if re.search(r"(?:^|[\W_])(vostfr|fastsub|hardsub|korsub|subfrench|hc)(?:$|[\W_])", os.path.basename(fp), re.I) else "") + probe_roku_step(fp)
                    sub = "Roku_Step2"
                    q_sh = re.sub(r"\b(?:19|20)\d{2}\b", "", (override_show or sh_guess or "")).strip()
                    if do_lookup and q_sh and q_sh.lower() not in tvm_c: tvm_c[q_sh.lower()] = lookup_tvmaze_episodes(q_sh)
                    o_sh, e_mp = tvm_c.get(q_sh.lower(), (None, {}))
                    use_o = o_sh if (o_sh and q_sh and (q_sh.lower() in o_sh.lower() or o_sh.lower() in q_sh.lower())) else q_sh
                    f_sh = fix_acronyms(sanitize_filename(override_show or use_o))
                    ep_t = sanitize_filename(e_mp.get((s_num, e_num)) or raw_title or "")
                    new_name = f"{f_sh} S{s_num}E{e_num:02d} {ep_t}{ext}".strip().replace("  ", " ")
                    rows.append((fp, os.path.basename(fp), os.path.join(sub, new_name) if auto_roku else new_name, roku_tag, "__SINGLE__", os.path.expanduser("~/Videos/Single_Episodes")))
            else:
                raw_parsed = []
                guessed_shows = {}
                for fp in files:
                    sh_guess, s_num, e_num, raw_title = parse_episode_filename(fp, fallback_show=override_show)
                    if e_num is None: continue
                    sh_guess = re.sub(r"\b(?:19|20)\d{2}\b","",sh_guess).strip()
                    if sh_guess: guessed_shows[sh_guess] = guessed_shows.get(sh_guess, 0) + 1
                    raw_parsed.append((fp, sh_guess, s_num, e_num, raw_title))
                parsed = [item for item in raw_parsed if override_show or not item[1] or guessed_shows.get(item[1], 0) >= 3]
                if not parsed:
                    parsed = raw_parsed
                guessed_shows = {k: v for k, v in guessed_shows.items() if override_show or v >= 3} or guessed_shows
                primary_show = override_show or (max(guessed_shows.items(), key=lambda kv: kv[1])[0] if guessed_shows else "") or clean_show_guess(os.path.basename(src_dir)) or "Unknown Series"
                official_show, ep_map = (lookup_tvmaze_episodes(re.sub(r"\b(?:19|20)\d{2}\b","",primary_show).strip()) if do_lookup else (None, {}))
                final_show = fix_acronyms(sanitize_filename(override_show or official_show or primary_show))
                for fp, _sh, s_num, e_num, raw_title in parsed:
                    ext = os.path.splitext(fp)[1].lower()
                    roku_tag = ("⚠ Burned-In Subs (Cannot Remove) -> " if re.search(r"(?:^|[\W_])(vostfr|fastsub|hardsub|korsub|subfrench|hc)(?:$|[\W_])", os.path.basename(fp), re.I) else "") + probe_roku_step(fp)
                    sub = "Roku_Step2"
                    if e_num is None:
                        mv = parse_movie_filename(fp)
                        new_name = f"{mv}{ext}"
                        rel_target = os.path.join(sub, new_name) if auto_roku else new_name
                        rows.append((fp, os.path.basename(fp), rel_target, f"[Movie] {roku_tag}", "__MOVIE__", os.path.expanduser("~/Videos/Movies")))
                        continue
                    ep_title = ep_map.get((s_num, e_num)) or raw_title or f"Episode {e_num:02d}"
                    new_name = f"{e_num:02d} {sanitize_filename(ep_title)}{ext}"
                    rel_target = os.path.join(sub, new_name) if auto_roku else (os.path.join(f"Season {s_num:02d}", new_name) if os.path.basename(os.path.normpath(dst_root_now)).lower() == final_show.lower() else os.path.join(final_show, f"Season {s_num:02d}", new_name))
                    rows.append((fp, os.path.basename(fp), rel_target, roku_tag, final_show, f"Season {s_num:02d}"))

            def _finish():
                self.select_all_check.handler_block_by_func(self._on_toggle_all)
                self.select_all_check.set_active(True)
                self.select_all_check.handler_unblock_by_func(self._on_toggle_all)
                self.plan_rows = rows
                if mode == "series" and rows:
                    season_groups = {}
                    for idx, r in enumerate(rows):
                        se_key = r[5] if r[5].startswith("Season ") else "Other / Movies"
                        season_groups.setdefault(se_key, []).append((idx, r))
                    for se_key in sorted(season_groups.keys()):
                        items = season_groups[se_key]
                        sh_title = items[0][1][4] if items[0][1][4] not in ("__MOVIE__", "__SINGLE__") else ""
                        label = f"{sh_title} — {se_key} ({len(items)} episodes)" if sh_title else f"{se_key} ({len(items)} episodes)"
                        any_ok = any("Burned-In Subs" not in r[3] for _, r in items)
                        p_it = self.store.append(None, [any_ok, label, f"Click arrow to expand {se_key}", "", -1])
                        for idx, (_fp, old_b, rel_t, r_tag, _sh, _se) in items:
                            self.store.append(p_it, ["Burned-In Subs" not in r_tag, old_b, rel_t, r_tag, idx])
                else:
                    for idx, (_fp, old_b, rel_t, r_tag, _sh, _se) in enumerate(rows):
                        self.store.append(None, ["Burned-In Subs" not in r_tag, old_b, rel_t, r_tag, idx])
                self.scan_btn.set_sensitive(True)
                self.apply_btn.set_sensitive(len(rows) > 0)
                s1_cnt = sum(1 for r in rows if "Step 1" in r[3])
                s2_cnt = sum(1 for r in rows if "Step 2" in r[3])
                hs_cnt = sum(1 for r in rows if "Burned-In Subs" in r[3])
                warn_t = f"  ⚠ WARNING: {hs_cnt} file(s) have burned-in subtitles (VOSTFR/Fastsub) that cannot be removed!" if hs_cnt else ""
                self.status.set_label(f"Found {len(rows)} file(s) — {s1_cnt} -> Roku Step 1 (16:9), {s2_cnt} -> Roku Step 2 (4:3).{warn_t}")
                return False

            GLib.idle_add(_finish)
          except Exception as e:
            GLib.idle_add(lambda: (self.scan_btn.set_sensitive(True), self.status.set_label(f"Scan error: {e}")))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_apply(self, _btn):
        dst_root = os.path.expanduser("~/Videos") if self.auto_roku_check.get_active() else (self.dst_entry.get_text().strip() or os.path.expanduser("~/Videos/Organized_Series"))
        tasks = []
        def _collect_checked(it):
            while it:
                p_idx = self.store[it][4]
                if p_idx >= 0 and self.store[it][0]:
                    tasks.append((self.plan_rows[p_idx][0], self.store[it][2], self.plan_rows[p_idx][4], self.plan_rows[p_idx][5]))
                child = self.store.iter_children(it)
                if child:
                    _collect_checked(child)
                it = self.store.iter_next(it)
        _collect_checked(self.store.get_iter_first())
        if not tasks: return
        hs_files = [os.path.basename(t[0]) for t in tasks if any(r[0]==t[0] and "Burned-In Subs" in r[3] for r in self.plan_rows)]
        if hs_files:
            md = Gtk.MessageDialog(transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.YES_NO, text="Burned-In Subtitles Detected (Cannot Be Removed)")
            md.format_secondary_text("These file(s) appear to have foreign/hardcoded subtitles painted into the video (VOSTFR/Fastsub):\n\n• " + "\n• ".join(hs_files) + "\n\nRoku Converter cannot erase burned-in text. Transfer anyway?")
            ans = md.run()
            md.destroy()
            if ans != Gtk.ResponseType.YES: return
        self.apply_btn.set_sensitive(False)
        self.scan_btn.set_sensitive(False)
        self.pbar.set_fraction(0.0)
        self.status.set_label(f"Transferring {len(tasks)} file(s)... please wait.")

        def _copy_worker():
            moves = []
            cfg_dir = os.path.expanduser("~/.config/media-organizer")
            os.makedirs(cfg_dir, exist_ok=True)
            hist_path = os.path.join(cfg_dir, "history.json")
            try: hist = json.load(open(hist_path, "r", encoding="utf-8")) if os.path.exists(hist_path) else {}
            except Exception: hist = {}
            for i, (src_fp, rel_target, sh_tag, se_tag) in enumerate(tasks, 1):
                GLib.idle_add(self.status.set_label, f"Transferring {i}/{len(tasks)}: {os.path.basename(src_fp)}...")
                dst_fp = os.path.join(dst_root, rel_target)
                os.makedirs(os.path.dirname(dst_fp), exist_ok=True)
                base_no_ext, ext = os.path.splitext(dst_fp)
                c = 1
                while os.path.exists(dst_fp) and os.path.abspath(dst_fp) != os.path.abspath(src_fp):
                    dst_fp = f"{base_no_ext} ({c}){ext}"
                    c += 1
                if os.path.abspath(src_fp) != os.path.abspath(dst_fp):
                    if "/gvfs/" in src_fp:
                        tot = os.path.getsize(src_fp) or 1
                        copied = 0
                        with open(src_fp, "rb") as fsrc, open(dst_fp, "wb") as fdst:
                            while True:
                                buf = fsrc.read(1048576)
                                if not buf: break
                                fdst.write(buf)
                                copied += len(buf)
                                frac = min(1.0, copied / tot)
                                GLib.idle_add(self.pbar.set_fraction, frac)
                                GLib.idle_add(self.pbar.set_text, f"File {i}/{len(tasks)}: {int(frac*100)}% ({copied//1048576} / {tot//1048576} MB)")
                        shutil.copystat(src_fp, dst_fp)
                    else:
                        shutil.move(src_fp, dst_fp)
                        GLib.idle_add(self.pbar.set_fraction, i / len(tasks))
                        GLib.idle_add(self.pbar.set_text, f"Moved {i}/{len(tasks)} ({int((i/len(tasks))*100)}%)")
                    moves.append((dst_fp, src_fp))
                    hist[os.path.splitext(os.path.basename(dst_fp))[0]] = {"show": sh_tag, "season": se_tag}
            with open(hist_path, "w", encoding="utf-8") as hf: json.dump(hist, hf, indent=2)
            def _done():
                if moves:
                    self.last_moves = moves
                    self.undo_btn.set_sensitive(True)
                self.scan_btn.set_sensitive(True)
                self.pbar.set_fraction(1.0)
                self.pbar.set_text("Transfer Complete (100%)")
                self.status.set_label(f"Done! {len(moves)} file(s) ready in {dst_root}.")
                return False
            GLib.idle_add(_done)

        threading.Thread(target=_copy_worker, daemon=True).start()

    def _on_undo(self, _btn):
        if not self.last_moves:
            return
        restored = 0
        for cur_fp, orig_fp in reversed(self.last_moves):
            if os.path.exists(cur_fp):
                os.makedirs(os.path.dirname(orig_fp), exist_ok=True)
                shutil.move(cur_fp, orig_fp)
                restored += 1
        self.last_moves = []
        self.undo_btn.set_sensitive(False)
        self.status.set_label(f"Undo complete: restored {restored} file(s) back to their original names and locations.")

    def _on_open_roku(self, _btn):
        cmd = shutil.which("videos-to-roku-fullscreen") or shutil.which("roku-fullscreen")
        if cmd:
            subprocess.Popen([cmd])
        else:
            self.status.set_label("roku-fullscreen is not installed on this computer yet.")

    def _on_collect_final(self, _btn):
        final_dir = os.path.expanduser("~/Videos/Roku_Final")
        if not os.path.isdir(final_dir):
            self.status.set_label("Folder ~/Videos/Roku_Final does not exist yet.")
            return

        out_root = self.dst_entry.get_text().strip() or os.path.expanduser("~/Videos/Organized_Series")
        override_show = sanitize_filename(self.show_entry.get_text().strip())

        hist_path = os.path.expanduser("~/.config/media-organizer/history.json")
        try:
            hist = json.load(open(hist_path, "r", encoding="utf-8")) if os.path.exists(hist_path) else {}
        except Exception:
            hist = {}

        # Also index any existing subfolders in Roku_Step1 / Roku_Step2 as fallback
        for step_dir in (os.path.expanduser("~/Videos/Roku_Step1"), os.path.expanduser("~/Videos/Roku_Step2")):
            if os.path.isdir(step_dir):
                for r_dir, _dirs, fnames in os.walk(step_dir):
                    season_dir = os.path.basename(r_dir)
                    show_dir = os.path.basename(os.path.dirname(r_dir))
                    if season_dir.lower().startswith("season ") and show_dir not in ("Roku_Step1", "Roku_Step2"):
                        for fn in fnames:
                            st = os.path.splitext(fn)[0]
                            hist.setdefault(st, {"show": show_dir, "season": season_dir})

        moves = []
        for fn in sorted(os.listdir(final_dir)):
            src_fp = os.path.join(final_dir, fn)
            if not os.path.isfile(src_fp) or fn.startswith("."):
                continue
            stem, ext = os.path.splitext(fn)
            if ext.lower() not in VIDEO_EXTS:
                continue

            clean_stem = re.sub(r" \(\d+\)$", "", stem)
            meta = hist.get(clean_stem)
            if meta and meta.get("show") in ("__MOVIE__", "__SINGLE__"):
                d_dir = meta.get("season")
                os.makedirs(d_dir, exist_ok=True)
                d_fp = os.path.join(d_dir, fn)
                shutil.move(src_fp, d_fp)
                moves.append((d_fp, src_fp))
                continue
            info = hist.get(stem) or hist.get(clean_stem)

            if info:
                show_name = override_show or info["show"]
                season_name = info["season"]
            elif override_show:
                show_name = override_show
                season_name = "Season 01"
            else:
                sh_g, s_num, e_num, raw_t = parse_episode_filename(src_fp)
                if e_num is not None and (sh_g or override_show):
                    q_sh = re.sub(r"\b(?:19|20)\d{2}\b", "", (override_show or sh_g)).strip()
                    o_sh, ep_mp = lookup_tvmaze_episodes(q_sh) if (self.lookup_check.get_active() and q_sh) else (None, {})
                    show_name = fix_acronyms(sanitize_filename(override_show or o_sh or sh_g))
                    season_name = f"Season {s_num:02d}"
                    ep_t = ep_mp.get((s_num, e_num)) or raw_t or f"Episode {e_num:02d}"
                    fn = f"{e_num:02d} {sanitize_filename(ep_t)}{ext}"
                else:
                    mv_dir = os.path.expanduser("~/Videos/Movies")
                    os.makedirs(mv_dir, exist_ok=True)
                    mv_name = sanitize_filename(override_show) if override_show else parse_movie_filename(src_fp)
                    d_fp = os.path.join(mv_dir, f"{mv_name}{ext}")
                    b_no, f_ex = os.path.splitext(d_fp)
                    c_m = 1
                    while os.path.exists(d_fp) and os.path.abspath(d_fp) != os.path.abspath(src_fp):
                        d_fp = f"{b_no} ({c_m}){f_ex}"
                        c_m += 1
                    shutil.move(src_fp, d_fp)
                    moves.append((d_fp, src_fp))
                    continue

            if os.path.basename(os.path.normpath(out_root)).lower() == show_name.lower():
                target_dir = os.path.join(out_root, season_name)
            else:
                target_dir = os.path.join(out_root, show_name, season_name)

            os.makedirs(target_dir, exist_ok=True)
            dst_fp = os.path.join(target_dir, fn)
            base_no_ext, f_ext = os.path.splitext(dst_fp)
            c = 1
            while os.path.exists(dst_fp) and os.path.abspath(dst_fp) != os.path.abspath(src_fp):
                dst_fp = f"{base_no_ext} ({c}){f_ext}"
                c += 1

            shutil.move(src_fp, dst_fp)
            moves.append((dst_fp, src_fp))

        if moves:
            self.last_moves = moves
            self.undo_btn.set_sensitive(True)
            self.status.set_label(f"Collected {len(moves)} finished episode(s) from Roku_Final into {out_root}!")
        else:
            self.status.set_label("No matching finished series episodes found in ~/Videos/Roku_Final (or type Show Name above).")


class MediaOrganizerApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.example.SeriesOrganizer", flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_activate(self):
        win = self.get_active_window()
        if win is None:
            win = MediaOrganizerWindow(self)
        win.present()


if __name__ == "__main__":
    if "--auto-collect" in sys.argv:
        w=MediaOrganizerWindow.__new__(MediaOrganizerWindow); w.dst_entry=type("E",(),{"get_text":lambda s:""} )(); w.show_entry=type("E",(),{"get_text":lambda s:""} )(); w.undo_btn=type("B",(),{"set_sensitive":lambda s,v:None})(); w.status=type("L",(),{"set_label":lambda s,v:None})(); w._on_collect_final(None); sys.exit(0)
    MediaOrganizerApp().run(None)
