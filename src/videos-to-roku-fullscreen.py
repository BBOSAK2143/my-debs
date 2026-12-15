#!/usr/bin/env python3
from pathlib import Path
#!/usr/bin/env python3
import os
import re
import shutil
import subprocess
import threading
import time
import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango


def scan_dvd_is_widescreen(dev, title="0"):
    if shutil.which("ffprobe"):
        res_mnt = subprocess.run(["lsblk", "-no", "MOUNTPOINT", dev], capture_output=True, text=True)
        mnt = (res_mnt.stdout or "").strip()
        if mnt and os.path.isdir(os.path.join(mnt, "VIDEO_TS")):
            vts_dir = os.path.join(mnt, "VIDEO_TS")
            vobs = [
                os.path.join(vts_dir, fn)
                for fn in os.listdir(vts_dir)
                if fn.upper().startswith("VTS_") and fn.upper().endswith("_1.VOB")
            ]
            if vobs:
                biggest_vob = max(vobs, key=lambda p: os.path.getsize(p))
                res = subprocess.run(
                    ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
                     "-show_entries", "stream=width,height,display_aspect_ratio",
                     "-of", "csv=p=0", biggest_vob],
                    capture_output=True, text=True, timeout=10
                )
                if res.returncode == 0 and res.stdout.strip():
                    parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
                    if len(parts) >= 3 and ":" in parts[2]:
                        try:
                            num, den = map(float, parts[2].split(":"))
                            if den > 0:
                                return (num / den) >= 1.60
                        except ValueError:
                            pass

    if shutil.which("HandBrakeCLI"):
        cmd = ["HandBrakeCLI", "-i", dev, "--scan"]
        cmd += ["--main-feature"] if title == "0" else ["-t", str(title)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        m = re.search(r"display aspect:\s*([0-9.]+)", out, re.IGNORECASE)
        if m:
            return float(m.group(1)) >= 1.60
        m2 = re.search(r"size:\s*(\d+)x(\d+).*?display aspect:\s*([0-9.]+)", out, re.IGNORECASE)
        if m2:
            return float(m2.group(3)) >= 1.60
    return True


def is_widescreen_video(video_path):
    if shutil.which("ffprobe"):
        res = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,display_aspect_ratio",
             "-of", "csv=p=0", video_path],
            capture_output=True, text=True
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 3 and ":" in parts[2]:
                try:
                    num, den = map(float, parts[2].split(":"))
                    if den > 0:
                        return (num / den) >= 1.60
                except ValueError:
                    pass
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                w, h = int(parts[0]), int(parts[1])
                if h > 0:
                    return (w / h) >= 1.60
    return True


def detect_audio_languages(input_path):
    if not shutil.which("ffprobe"):
        return []
    res = subprocess.run(
        ["ffprobe", "-v", "quiet", "-select_streams", "a",
         "-show_entries", "stream=index:stream_tags=language",
         "-of", "csv=p=0", input_path],
        capture_output=True, text=True
    )
    langs = []
    if res.returncode == 0 and res.stdout.strip():
        for row in res.stdout.strip().splitlines():
            parts = [x.strip().lower() for x in row.split(",")]
            lang = parts[1] if len(parts) > 1 and parts[1] else "untagged"
            langs.append(lang)
    return langs


def detect_hw():
    if os.path.exists("/dev/dri/renderD128"):
        r = subprocess.run(["ffmpeg","-hide_banner","-vaapi_device","/dev/dri/renderD128","-f","lavfi","-i","color=black:s=256x256:d=0.1","-vf","format=nv12,hwupload","-c:v","h264_vaapi","-f","null","-"],capture_output=True)
        if r.returncode == 0: return "vaapi"
    return "cpu"

def build_roku_ffmpeg_args(input_path, english_only=True, aspect_mode="16:9"):
    audio_map = ["-map", "0:v:0", "-map", "0:a:0?"]
    if shutil.which("ffprobe") and english_only:
        ares = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "a",
             "-show_entries", "stream=index:stream_tags=language",
             "-of", "csv=p=0", input_path],
            capture_output=True, text=True
        )
        if ares.returncode == 0 and ares.stdout.strip():
            streams = []
            for row in ares.stdout.strip().splitlines():
                parts = [x.strip().lower() for x in row.split(",")]
                idx = parts[0]
                lang = parts[1] if len(parts) > 1 else ""
                streams.append((idx, lang))
            eng = [idx for idx, lang in streams if lang in ("eng", "en", "english")]
            if eng:
                audio_map = ["-map", "0:v:0", "-map", f"0:{eng[0]}"]
            elif streams:
                audio_map = ["-map", "0:v:0", "-map", f"0:{streams[0][0]}"]
    elif not english_only:
        audio_map = ["-map", "0:v:0", "-map", "0:a?"]

    crop_prefix = ""
    if shutil.which("ffmpeg"):
        try:
            cd = subprocess.run(
                ["ffmpeg", "-hide_banner", "-ss", "5", "-t", "1", "-an", "-sn", "-i", input_path, "-vf", "cropdetect=24:16:0", "-f", "null", "-"],
                capture_output=True, text=True, timeout=4
            )
            crops = re.findall(r"crop=(\d+:\d+:\d+:\d+)", (cd.stderr or ""))
            if crops:
                cw, ch, cx, cy = map(int, crops[-1].split(":"))
                if cw >= 320 and ch >= 240 and cx <= 8 and cy > 4:
                    crop_prefix = f"crop={cw}:{ch}:{cx}:{cy},"
        except Exception:
            pass
    vf_chain = f"{crop_prefix}scale=960:720,setsar=1" if aspect_mode == "4:3" else f"{crop_prefix}scale=854:480,setsar=1"
    target_kbps = 950
    try:
        if os.path.isfile(input_path) and shutil.which("ffprobe"):
            sz_bits = os.path.getsize(input_path) * 8
            dp = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", input_path], capture_output=True, text=True, timeout=4)
            dur_s = float((dp.stdout or "0").strip() or 0)
            if dur_s > 10 and sz_bits > 0:
                src_kbps = sz_bits / dur_s / 1000.0
                target_kbps = int(max(550, min(1300, (src_kbps * 0.50) - 128)))
    except Exception:
        pass
    max_kbps = int(target_kbps * 1.25)
    buf_kbps = int(target_kbps * 2.0)
    hw = detect_hw()
    v_args = (["-c:v", "h264_vaapi", "-qp", "31"] if hw == "vaapi"
              else ["-c:v", "libx264", "-profile:v", "high", "-preset", "veryfast", "-crf", "25", "-maxrate", f"{max_kbps}k", "-bufsize", f"{buf_kbps}k"])
    return [
        *audio_map,
        "-map_metadata", "-1", "-map_metadata:s:v", "-1", "-map_metadata:s:a", "-1", "-map_chapters", "-1", "-metadata", "title=",
        "-vf", (vf_chain + ",format=nv12,hwupload" if hw == "vaapi" else vf_chain),
        *v_args,
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2",
        "-sn", "-bsf:v", "filter_units=remove_types=6", "-movflags", "+faststart"
    ]


def get_dvd_movie_name(dev="/dev/sr0"):
    for cmd in (["lsblk", "-no", "LABEL", dev], ["blkid", "-o", "value", "-s", "LABEL", dev]):
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
            raw = res.stdout.strip()
            if raw and raw.upper() not in ("DVD_VIDEO", "DVDVIDEO", "UDF", "CDROM"):
                cleaned = " ".join(raw.replace("_", " ").replace("-", " ").split()).title()
                cleaned = re.sub(r'[\\/*?:"<>|]', "", cleaned).strip()
                if cleaned:
                    return cleaned
        except Exception:
            pass
    return None


def fmt_eta(seconds):
    if seconds is None or seconds < 0 or seconds == float("inf"):
        return "estimating..."
    total = int(round(seconds))
    mins, secs = divmod(total, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}h {mins}m {secs}s"
    if mins > 0:
        return f"{mins}m {secs}s"
    return f"{secs}s"


def probe_seconds(path, is_dvd=False, dvd_title="1"):
    if not is_dvd and shutil.which("ffprobe"):
        res = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True
        )
        if res.returncode == 0 and res.stdout.strip():
            try:
                val = float(res.stdout.strip())
                if val > 0:
                    return val
            except ValueError:
                pass
    if shutil.which("HandBrakeCLI"):
        cmd = ["HandBrakeCLI", "-i", path, "--scan"]
        if is_dvd:
            cmd += ["-t", str(dvd_title)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        m = re.search(r"duration:\s*(\d+):(\d+):(\d+)", (res.stdout or "") + "\n" + (res.stderr or ""))
        if m:
            h, mi, s = map(int, m.groups())
            return h * 3600 + mi * 60 + s
    return None


def clear_listbox(listbox):
    for child in listbox.get_children():
        listbox.remove(child)


def rebuild_listbox(listbox, labels, on_cancel=None):
    clear_listbox(listbox)
    for idx, text in enumerate(labels):
        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        lbl.set_max_width_chars(55)
        lbl.set_margin_top(4)
        lbl.set_margin_bottom(4)
        lbl.set_margin_start(6)
        lbl.set_margin_end(6)
        row_box.pack_start(lbl, True, True, 0)
        if on_cancel:
            xbtn = Gtk.Button(label="Cancel")
            xbtn.connect("clicked", lambda _b, i=idx: on_cancel(i))
            row_box.pack_end(xbtn, False, False, 4)
        listbox.add(row_box)
    listbox.show_all()



def scan_bluray_handbrake(dev):
    res = subprocess.run(["HandBrakeCLI", "-i", dev, "--scan"], capture_output=True, text=True, timeout=45)
    out = (res.stderr or "") + "\n" + (res.stdout or "")
    titles = []
    cur_t, cur_dur, cur_w, cur_h = None, 0, 1920, 1080
    for ln in out.splitlines():
        m_t = re.search(r"^\+ title (\d+):", ln.strip())
        if m_t:
            if cur_t is not None and cur_dur >= 60:
                titles.append((cur_t, cur_dur, cur_w, cur_h))
            cur_t, cur_dur, cur_w, cur_h = int(m_t.group(1)), 0, 1920, 1080
        m_d = re.search(r"duration:\s*(\d+):(\d+):(\d+)", ln)
        if m_d and cur_t is not None:
            cur_dur = int(m_d.group(1))*3600 + int(m_d.group(2))*60 + int(m_d.group(3))
        m_s = re.search(r"size:\s*(\d+)x(\d+)", ln)
        if m_s and cur_t is not None:
            cur_w, cur_h = int(m_s.group(1)), int(m_s.group(2))
    if cur_t is not None and cur_dur >= 60:
        titles.append((cur_t, cur_dur, cur_w, cur_h))
    return titles

class RokuWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Roku Fullscreen Converter v7.7")
        _hb = Gtk.HeaderBar(show_close_button=True)
        _hb.set_decoration_layout("menu:minimize,maximize,close")
        _hb.set_title("Roku Fullscreen Converter v7.7")
        self.set_titlebar(_hb)
        self.set_default_size(780, 700)
        self.step1_items = []
        self.step2_items = []
        self.final_rows = []
        self.work_queue = []
        self.is_running = False
        self.is_ripping = False
        self.rip_count = 0
        self.cancel_req = False
        self._build_ui()
        self.show_all()
        GLib.idle_add(self._check_system_ready)

    def _scan_missing_tools(self):
        missing_pkgs = []
        missing_labels = []

        tool_map = [
            ("HandBrakeCLI", "handbrake-cli", "HandBrakeCLI (DVD & video ripper)"),
            ("ffmpeg", "ffmpeg", "FFmpeg (Roku 4:3 video encoder)"),
            ("ffprobe", "ffmpeg", "FFprobe (video/audio analyzer)"),
            ("lsdvd", "lsdvd", "lsdvd (DVD aspect ratio & title scanner)"),
        ]
        for bin_name, deb_pkg, friendly in tool_map:
            if not shutil.which(bin_name):
                missing_labels.append(f"• {friendly}")
                if deb_pkg not in missing_pkgs:
                    missing_pkgs.append(deb_pkg)

        has_css = any(
            os.path.exists(p)
            for p in (
                "/usr/lib/x86_64-linux-gnu/libdvdcss.so.2",
                "/usr/lib/aarch64-linux-gnu/libdvdcss.so.2",
                "/usr/lib/libdvdcss.so.2",
                "/usr/local/lib/libdvdcss.so.2",
            )
        )
        if not has_css and shutil.which("ldconfig"):
            res = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True)
            has_css = "libdvdcss.so" in (res.stdout or "")
        if not has_css:
            missing_labels.append("• libdvdcss2 (commercial encrypted DVD support)")
            if "libdvd-pkg" not in missing_pkgs:
                missing_pkgs.append("libdvd-pkg")

        need_cdrom = False
        for dev in ("/dev/sr0", "/dev/dvd"):
            if os.path.exists(dev) and not os.access(dev, os.R_OK):
                need_cdrom = True
                missing_labels.append(f"• DVD drive read permission ({dev})")
                break

        return missing_pkgs, missing_labels, not has_css, need_cdrom

    def _check_system_ready(self):
        missing_pkgs, missing_labels, need_css_build, need_cdrom = self._scan_missing_tools()
        if not missing_labels:
            return False

        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text="First-Time Setup Required",
        )
        dlg.format_secondary_text(
            "Some required video/DVD tools are missing on this computer:\n\n"
            + "\n".join(missing_labels)
            + "\n\nClick 'Fix & Install Automatically' below to set everything up in one click."
        )
        fix_btn = dlg.add_button("Fix & Install Automatically", Gtk.ResponseType.ACCEPT)
        fix_btn.get_style_context().add_class("suggested-action")
        dlg.add_button("Later", Gtk.ResponseType.CANCEL)

        box = dlg.get_content_area()
        prog_lbl = Gtk.Label(label="", xalign=0)
        prog_lbl.set_line_wrap(True)
        spinner = Gtk.Spinner()
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(spinner, False, False, 6)
        row.pack_start(prog_lbl, True, True, 6)
        box.pack_start(row, False, False, 6)
        dlg.show_all()

        def _on_resp(dialog, resp_id):
            if resp_id != Gtk.ResponseType.ACCEPT:
                dialog.destroy()
                return

            fix_btn.set_sensitive(False)
            spinner.start()
            prog_lbl.set_label("Installing required tools... Please enter your password if prompted.")

            user = os.environ.get("USER", "")
            steps = ["apt-get update"]
            if missing_pkgs:
                steps.append(f"DEBIAN_FRONTEND=noninteractive apt-get install -y {' '.join(missing_pkgs)}")
            if need_css_build or "libdvd-pkg" in missing_pkgs:
                steps.append("DEBIAN_FRONTEND=noninteractive dpkg-reconfigure libdvd-pkg")
            if need_cdrom and user:
                steps.append(f"usermod -aG cdrom {user}")
            shell_cmd = " && ".join(steps)

            def _worker():
                runner = ["pkexec", "bash", "-c", shell_cmd] if shutil.which("pkexec") else ["sudo", "bash", "-c", shell_cmd]
                res = subprocess.run(runner, capture_output=True, text=True)

                def _done():
                    spinner.stop()
                    if res.returncode == 0:
                        msg = "All tools installed and configured! Ready to use."
                        if need_cdrom:
                            msg += "\n(Note: Log out and back in once for DVD drive permission to take effect.)"
                        prog_lbl.set_label(msg)
                        self.status.set_label("System setup complete! Ready.")
                        GLib.timeout_add(1800, lambda: (dialog.destroy(), False)[-1])
                    else:
                        fix_btn.set_sensitive(True)
                        err = (res.stderr or res.stdout or "Installation cancelled or failed.").strip().splitlines()[-1]
                        prog_lbl.set_label(f"Setup did not finish: {err}")
                    return False

                GLib.idle_add(_done)

            threading.Thread(target=_worker, daemon=True).start()

        dlg.connect("response", _on_resp)
        return False

    def _build_ui(self):
        for d in ("~/Videos/Roku_Step1", "~/Videos/Roku_Step2", "~/Videos/Roku_Final"):
            os.makedirs(os.path.expanduser(d), exist_ok=True)

        notebook = Gtk.Notebook()
        self.add(notebook)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        notebook.append_page(scroller, Gtk.Label(label="Converter"))

        help_scroll = Gtk.ScrolledWindow()
        help_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        help_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        help_box.set_margin_top(16)
        help_box.set_margin_bottom(16)
        help_box.set_margin_start(18)
        help_box.set_margin_end(18)
        help_lbl = Gtk.Label(xalign=0, yalign=0)
        help_lbl.set_line_wrap(True)
        help_lbl.set_selectable(True)
        help_lbl.set_markup(
            "<b>Videos to Roku Fullscreen — Complete Beginner Guide</b>\n\n"
            "<b>1. Workflow Modes &amp; Row 1 Auto-Cleanup</b>\n"
            "• <b>Full Pipeline (Step 1 + Step 2):</b> Rips personal DVDs or converts widescreen (16:9) videos via HandBrake into Step 1, then formats them into compact, Roku-ready 960×720 fullscreen MP4s in <b>Roku_Final</b>.\n"
            "• <b>Step 2 Only (Roku Fullscreen):</b> Skips Step 1 and converts existing 4:3 or prepared videos straight into <b>Roku_Final</b>.\n"
            "• <b>Auto-Delete Step 1 &amp; Step 2 Checkbox (Row 1):</b> Check this box on Row 1 to automatically delete temporary staging files in <b>Roku_Step1</b> and <b>Roku_Step2</b> <i>only after</i> your finished MP4 is safely verified in <b>Roku_Final</b>—keeping your workspace clean for the next batch.\n\n"
            "<b>2. Important: Always Use the 3 Roku Folders</b>\n"
            "• <b>Step 1 Output Dir (~/Videos/Roku_Step1):</b> Staging folder for 16:9 videos and initial DVD rips.\n"
            "• <b>Step 2 Output Dir (~/Videos/Roku_Step2):</b> Staging folder for 4:3 videos ready for final fullscreen formatting.\n"
            "• <b>Final Output Dir (~/Videos/Roku_Final):</b> Finished, space-saving MP4s ready for your Roku TV USB/SSD drive—or for loading onto a phone/tablet for airplane trips!\n"
            "• <b>Why Stay Inside These 3 Folders?</b> Selecting files from outside folders forces a slow full-file Phase 1 copy/encode first and disables auto-cleanup so your external folders are never touched.\n\n"
            "<b>3. Organizing Your Finished Movies &amp; TV Series</b>\n"
            "• After <b>Roku_Final</b> finishes, open <b>Media Organizer</b> and click <b>3. Collect Roku_Final</b>. It automatically renames episodes via TVMaze and files everything into clean <b>Movies/</b> and <b>Organized_Series/Show Name/Season XX/</b> folders.\n\n"
            "<b>4. Video Resolution &amp; 4K (2160p) Tip</b>\n• <b>Best Speed (480p, 720p, 1080p):</b> Standard and HD videos convert rapidly.\n• <b>2160p (4K) Videos:</b> Because 4K has 4× as many pixels as 1080p, conversion takes noticeably longer. For 2160p files, select <b>Step 2 Only (Roku Fullscreen)</b> so they are not encoded twice.\n\n<b>5. Batch DVD Ripping &amp; Commercial Discs</b>\n"
            "• <b>Rip &amp; Auto-Sort DVD (Up to 10 Discs):</b> Automatically detects 16:9 vs. 4:3 discs, reads disc titles, routes them to Step 1 or Step 2, and ejects each disc when ready.\n"
            "• <b>Commercial Encrypted DVDs:</b> If a personal DVD fails to read, run once in terminal:\n"
            "  <tt>sudo apt install -y libdvd-pkg &amp;&amp; sudo dpkg-reconfigure libdvd-pkg</tt>"
        )
        help_box.pack_start(help_lbl, False, False, 0)
        help_scroll.add(help_box)
        notebook.append_page(help_scroll, Gtk.Label(label="Instructions"))

        about_scroll = Gtk.ScrolledWindow()
        about_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        about_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        about_box.set_margin_top(20)
        about_box.set_margin_bottom(20)
        about_box.set_margin_start(22)
        about_box.set_margin_end(22)
        about_lbl = Gtk.Label(xalign=0, yalign=0)
        about_lbl.set_line_wrap(True)
        about_lbl.set_selectable(True)
        tools_status = ", ".join(
            f"{t}: OK" if shutil.which(t) else f"{t}: MISSING"
            for t in ("HandBrakeCLI", "ffmpeg", "lsdvd")
        )
        about_lbl.set_markup(
            "<span size=\"large\"><b>Videos to Roku Fullscreen</b></span>\n"
            "<b>Version:</b> 6.4\n\n"
            "<b>Purpose:</b>\n"
            "A fast, three-stage Linux DVD and video pipeline built to convert movies into "
            "Roku-ready fullscreen MP4s (960×720, H.264/AAC) for smooth SSD and USB playback on Roku TVs.\n\n"
            "<b>Key Capabilities:</b>\n"
            "• <b>10-Disc Rip &amp; Auto-Sort:</b> Instant aspect detection (16:9 Widescreen → Folder 1, 4:3 Standard → Folder 2) with auto-eject.\n"
            "• <b>Automatic Movie Naming:</b> Reads movie titles directly from DVD disc labels.\n"
            "• <b>Live Queueing &amp; Auto-Cleanup:</b> Add files mid-conversion and automatically clear completed jobs.\n"
            "• <b>Smart Audio Filtering:</b> Keeps English audio tracks and warns before encoding confirmed foreign-language tracks.\n\n"
            f"<b>System Tools Detected:</b> {tools_status}"
        )
        about_box.pack_start(about_lbl, False, False, 0)
        about_scroll.add(about_box)
        notebook.append_page(about_scroll, Gtk.Label(label="About"))

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        scroller.add(root)

        rip_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rip_box.pack_start(Gtk.Label(label="0. Batch DVD Rip & Auto-Sort (Up to 10 Discs: 16:9 -> Folder 1, 4:3 -> Folder 2)", xalign=0), False, False, 0)
        rip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.rip_sort_btn = Gtk.Button(label="Rip & Auto-Sort DVD")
        self.rip_sort_btn.get_style_context().add_class("suggested-action")
        self.rip_sort_btn.connect("clicked", self._on_rip_autosort_dvd)
        self.eject_check = Gtk.CheckButton(label="Eject disc when done")
        self.eject_check.set_active(True)
        self.rip_count_lbl = Gtk.Label(label="Session Rips: 0 / 10", xalign=0)
        self.reset_rip_btn = Gtk.Button(label="Reset Counter")
        self.reset_rip_btn.connect("clicked", self._on_reset_rip_count)
        for w in (self.rip_sort_btn, self.eject_check, self.rip_count_lbl, self.reset_rip_btn):
            rip_row.pack_start(w, False, False, 0)
        rip_box.pack_start(rip_row, False, False, 0)
        root.pack_start(rip_box, False, False, 0)

        root.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)

        mode_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        mode_box.pack_start(Gtk.Label(label="1. Workflow Mode", xalign=0), False, False, 0)
        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.full_radio = Gtk.RadioButton.new_with_label_from_widget(None, "Full Pipeline (Step 1 + Step 2)")
        self.step2_only_radio = Gtk.RadioButton.new_with_label_from_widget(self.full_radio, "Step 2 Only (Roku Fullscreen)")
        self.full_radio.set_active(True)
        self.full_radio.connect("toggled", self._on_mode_changed)
        mode_row.pack_start(self.full_radio, False, False, 0)
        mode_row.pack_start(self.step2_only_radio, False, False, 0)
        self.auto_cleanup_check = Gtk.CheckButton(label="Auto-delete Step 1 & Step 2 files after Roku_Final finishes")
        self.auto_cleanup_check.set_tooltip_text("Safely deletes processed files from Step 1 and Step 2 folders once the final MP4 is verified in Roku_Final.")
        mode_row.pack_start(self.auto_cleanup_check, False, False, 8)
        mode_box.pack_start(mode_row, False, False, 0)
        root.pack_start(mode_box, False, False, 0)

        root.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)

        folders_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        folders_box.pack_start(Gtk.Label(label="2. Output Folders (Step 1, Step 2 & Final)", xalign=0), False, False, 0)
        f_grid = Gtk.Grid(row_spacing=8, column_spacing=8)

        f_grid.attach(Gtk.Label(label="Step 1 Output Dir:", xalign=0), 0, 0, 1, 1)
        self.s1_dir_entry = Gtk.Entry()
        self.s1_dir_entry.set_width_chars(30)
        self.s1_dir_entry.set_text(os.path.expanduser("~/Videos/Roku_Step1"))
        s1_dir_btn = Gtk.Button(label="Folder...")
        s1_dir_btn.connect("clicked", lambda *_: self._pick_folder(self.s1_dir_entry))
        f_grid.attach(self.s1_dir_entry, 1, 0, 1, 1)
        f_grid.attach(s1_dir_btn, 2, 0, 1, 1)

        f_grid.attach(Gtk.Label(label="Step 2 Output Dir:", xalign=0), 0, 1, 1, 1)
        self.s2_dir_entry = Gtk.Entry()
        self.s2_dir_entry.set_width_chars(30)
        self.s2_dir_entry.set_text(os.path.expanduser("~/Videos/Roku_Step2"))
        s2_dir_btn = Gtk.Button(label="Folder...")
        s2_dir_btn.connect("clicked", lambda *_: self._pick_folder(self.s2_dir_entry))
        f_grid.attach(self.s2_dir_entry, 1, 1, 1, 1)
        f_grid.attach(s2_dir_btn, 2, 1, 1, 1)

        f_grid.attach(Gtk.Label(label="Final Output Dir:", xalign=0), 0, 2, 1, 1)
        self.final_dir_entry = Gtk.Entry()
        self.final_dir_entry.set_width_chars(30)
        self.final_dir_entry.set_text(os.path.expanduser("~/Videos/Roku_Final"))
        final_dir_btn = Gtk.Button(label="Folder...")
        final_dir_btn.connect("clicked", lambda *_: self._pick_folder(self.final_dir_entry))
        f_grid.attach(self.final_dir_entry, 1, 2, 1, 1)
        f_grid.attach(final_dir_btn, 2, 2, 1, 1)

        folders_box.pack_start(f_grid, False, False, 0)
        root.pack_start(folders_box, False, False, 0)

        root.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)

        lists_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        s3_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        s3_top.pack_start(Gtk.Label(label="3. Multiple Selections for Step 1 and Step 2", xalign=0), False, False, 0)
        self.std_wide_check = Gtk.RadioButton.new_with_label_from_widget(None, "Standard Widescreen Full-TV (No Stretch)")
        self.stretch_43_check = Gtk.RadioButton.new_with_label_from_widget(self.std_wide_check, "Classic Stretch Fullscreen (4:3)")
        self.std_wide_check.set_active(True)
        s3_top.pack_start(self.std_wide_check, False, False, 0)
        s3_top.pack_start(self.stretch_43_check, False, False, 0)
        lists_box.pack_start(s3_top, False, False, 0)

        s1_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        s1_hdr.pack_start(Gtk.Label(label="Step 1 Inputs:"), False, False, 0)
        self.add_s1_btn = Gtk.Button(label="Add Video Files...")
        self.add_s1_btn.connect("clicked", lambda *_: self._add_files(target="step1"))
        self.dvd_check = Gtk.CheckButton(label="DVD Title:")
        self.dvd_spin = Gtk.SpinButton.new_with_range(0, 99, 1)
        self.dvd_spin.set_value(0)
        self.add_dvd_btn = Gtk.Button(label="Add DVD")
        self.add_dvd_btn.connect("clicked", self._on_add_dvd)
        for w in (self.add_s1_btn, self.dvd_check, self.dvd_spin, self.add_dvd_btn):
            s1_hdr.pack_start(w, False, False, 0)
        lists_box.pack_start(s1_hdr, False, False, 0)

        s1_hdr2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.audio_spin = Gtk.SpinButton.new_with_range(1, 20, 1)
        self.audio_spin.set_value(1)
        self.rem_s1_btn = Gtk.Button(label="Remove Selected")
        self.rem_s1_btn.connect("clicked", lambda *_: self._remove_selected_stage("step1"))
        self.clr_s1_btn = Gtk.Button(label="Clear")
        self.clr_s1_btn.connect("clicked", lambda *_: self._clear_stage("step1"))
        self.can_s1_btn = Gtk.Button(label="Cancel")
        self.can_s1_btn.connect("clicked", lambda *_: (self._on_stop(None), self._clear_stage("step1")))
        for w in (Gtk.Label(label="Audio Track:"), self.audio_spin, self.rem_s1_btn, self.clr_s1_btn, self.can_s1_btn):
            s1_hdr2.pack_start(w, False, False, 0)
        lists_box.pack_start(s1_hdr2, False, False, 0)

        s1_frame = Gtk.Frame()
        self.s1_listbox = Gtk.ListBox()
        self.s1_listbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        sw_s1_listbox = Gtk.ScrolledWindow()
        sw_s1_listbox.set_min_content_height(80)
        sw_s1_listbox.set_max_content_height(110)
        sw_s1_listbox.set_propagate_natural_height(True)
        sw_s1_listbox.add(self.s1_listbox)
        s1_frame.add(sw_s1_listbox)
        lists_box.pack_start(s1_frame, False, False, 0)

        s2_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        s2_hdr.pack_start(Gtk.Label(label="Step 2 Inputs:"), False, False, 0)
        self.add_s2_btn = Gtk.Button(label="Add Video Files...")
        self.add_s2_btn.connect("clicked", lambda *_: self._add_files(target="step2"))
        self.send_to_final_btn = Gtk.Button(label="Queue Selected -> Final Output")
        self.send_to_final_btn.connect("clicked", self._on_queue_final)
        self.rem_s2_btn = Gtk.Button(label="Remove Selected")
        self.rem_s2_btn.connect("clicked", lambda *_: self._remove_selected_stage("step2"))
        self.clr_s2_btn = Gtk.Button(label="Clear")
        self.clr_s2_btn.connect("clicked", lambda *_: self._clear_stage("step2"))
        self.can_s2_btn = Gtk.Button(label="Cancel")
        self.can_s2_btn.connect("clicked", lambda *_: (self._on_stop(None), self._clear_stage("step2")))
        for w in (self.add_s2_btn, self.send_to_final_btn, self.rem_s2_btn, self.clr_s2_btn, self.can_s2_btn):
            s2_hdr.pack_start(w, False, False, 0)
        lists_box.pack_start(s2_hdr, False, False, 0)

        s2_frame = Gtk.Frame()
        self.s2_listbox = Gtk.ListBox()
        self.s2_listbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        sw_s2_listbox = Gtk.ScrolledWindow()
        sw_s2_listbox.set_min_content_height(80)
        sw_s2_listbox.set_max_content_height(110)
        sw_s2_listbox.set_propagate_natural_height(True)
        sw_s2_listbox.add(self.s2_listbox)
        s2_frame.add(sw_s2_listbox)
        lists_box.pack_start(s2_frame, False, False, 0)

        root.pack_start(lists_box, False, False, 0)

        root.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 0)

        final_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        final_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        final_hdr.pack_start(Gtk.Label(label="4. Final Output Selection", xalign=0), False, False, 0)
        self.rem_final_btn = Gtk.Button(label="Remove Selected")
        self.rem_final_btn.connect("clicked", self._on_remove_selected_final)
        self.clr_final_btn = Gtk.Button(label="Clear")
        self.clr_final_btn.connect("clicked", self._on_clear_final)
        eng_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.eng_only_check = Gtk.Switch()
        self.eng_only_check.set_active(True)
        eng_row.pack_start(self.eng_only_check, False, False, 0)
        eng_row.pack_start(Gtk.Label(label="Keep English Audio Only (strip foreign tracks)", xalign=0), False, False, 0)
        self.can_final_btn = Gtk.Button(label="Cancel")
        self.can_final_btn.connect("clicked", lambda *_: (self._on_stop(None), self._on_clear_final(None)))
        final_hdr.pack_start(self.rem_final_btn, False, False, 0)
        final_hdr.pack_start(self.clr_final_btn, False, False, 0)
        final_hdr.pack_start(self.can_final_btn, False, False, 0)
        final_box.pack_start(eng_row, False, False, 0)
        final_box.pack_start(final_hdr, False, False, 0)

        final_frame = Gtk.Frame()
        self.final_listbox = Gtk.ListBox()
        self.final_listbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        sw_final_listbox = Gtk.ScrolledWindow()
        sw_final_listbox.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw_final_listbox.set_min_content_height(80)
        sw_final_listbox.set_max_content_height(110)
        sw_final_listbox.set_propagate_natural_height(True)
        sw_final_listbox.add(self.final_listbox)
        final_frame.add(sw_final_listbox)
        final_box.pack_start(final_frame, False, False, 0)
        root.pack_start(final_box, False, False, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.run_btn = Gtk.Button(label="Start Selected Conversion")
        self.run_btn.get_style_context().add_class("suggested-action")
        self.run_btn.connect("clicked", self._on_start)
        self.stop_btn = Gtk.Button(label="Stop / Cancel")
        self.stop_btn.get_style_context().add_class("destructive-action")
        self.stop_btn.set_sensitive(False)
        self.stop_btn.connect("clicked", self._on_stop)
        btn_row.pack_start(self.run_btn, True, True, 0)
        btn_row.pack_start(self.stop_btn, False, False, 0)
        self.shutdown_switch = Gtk.Switch()
        self.shutdown_switch.set_valign(Gtk.Align.CENTER)
        btn_row.pack_end(self.shutdown_switch, False, False, 0)
        btn_row.pack_end(Gtk.Label(label="Shutdown when done:"), False, False, 0)
        root.pack_start(btn_row, False, False, 0)

        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(True)
        self.progress.set_text("0%")
        root.pack_start(self.progress, False, False, 0)

        self.status = Gtk.Label(label="Ready. Add files/DVD to Step 1 or Step 2 and select final outputs.", xalign=0)
        self.status.set_line_wrap(True)
        root.pack_start(self.status, False, False, 0)

    def _on_mode_changed(self, _btn):
        step2_only = self.step2_only_radio.get_active()
        for w in (
            self.add_s1_btn, self.dvd_check, self.dvd_spin, self.add_dvd_btn,
            self.s1_listbox, self.s1_dir_entry, self.rem_s1_btn, self.clr_s1_btn
        ):
            w.set_sensitive(not step2_only)

    def _pick_folder(self, entry):
        dialog = Gtk.FileChooserDialog(
            title="Select Output Folder",
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN, Gtk.ResponseType.OK,
        )
        if dialog.run() == Gtk.ResponseType.OK:
            path = dialog.get_filename()
            if path:
                entry.set_text(path)
        dialog.destroy()

    def _inspect_video_file(self, path):
        if not os.path.isfile(path):
            return False, False, "File not found"
        if shutil.which("ffprobe"):
            res = subprocess.run(
                ("ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=codec_name,width,height,display_aspect_ratio",
                 "-of", "csv=p=0", path),
                capture_output=True, text=True, timeout=10
            )
            out = (res.stdout or "").strip()
            if res.returncode != 0 or not out:
                return False, False, "Unreadable or missing video stream"
            first_line = out.splitlines()[0]
            parts = tuple(p.strip() for p in first_line.split(","))
            widescreen = False
            if len(parts) >= 4 and ":" in parts[3]:
                try:
                    num, den = map(float, parts[3].split(":"))
                    if den > 0:
                        widescreen = (num / den) >= 1.60
                except ValueError:
                    pass
            elif len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
                w, h = int(parts[1]), int(parts[2])
                if h > 0:
                    widescreen = (w / h) >= 1.60
            return True, widescreen, "OK"
        return True, is_widescreen_video(path), "OK"

    def _enqueue_stage_item(self, stage, path):
        item = {"kind": "file", "path": path, "title": "1", "label": path}
        if stage == "step1":
            self.step1_items.append(item)
            rebuild_listbox(self.s1_listbox, list(it["label"] for it in self.step1_items), lambda i: self._cancel_stage_idx("step1", i))
            self._add_final_candidate(path, source_stage="step1", item=item, checked=True)
        else:
            self.step2_items.append(item)
            rebuild_listbox(self.s2_listbox, list(it["label"] for it in self.step2_items), lambda i: self._cancel_stage_idx("step2", i))
            self._add_final_candidate(path, source_stage="step2", item=item, checked=True)

    def _add_files(self, target):
        dialog = Gtk.FileChooserDialog(
            title="Select Video Files",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN, Gtk.ResponseType.OK,
        )
        dialog.set_select_multiple(True)
        if dialog.run() != Gtk.ResponseType.OK:
            dialog.destroy()
            return
        paths = list(p for p in dialog.get_filenames() if p)
        dialog.destroy()

        bad_files = list()

        for path in paths:
            ok, _is_wide, reason = self._inspect_video_file(path)
            if not ok:
                bad_files.append("• " + os.path.basename(path) + " (" + reason + ")")
                continue
            self._enqueue_stage_item(target, path)

        if bad_files:
            err_dlg = Gtk.MessageDialog(
                transient_for=self,
                flags=Gtk.DialogFlags.MODAL,
                message_type=Gtk.MessageType.ERROR,
                buttons=Gtk.ButtonsType.OK,
                text="Incompatible or Unreadable Video File(s)",
            )
            err_dlg.format_secondary_text(
                "The following file(s) could not be read as valid videos and were skipped:\n\n"
                + "\n".join(bad_files)
            )
            err_dlg.run()
            err_dlg.destroy()


    def _on_reset_rip_count(self, _btn):
        self.rip_count = 0
        self.rip_count_lbl.set_label("Session Rips: 0 / 10")

    def _on_rip_autosort_dvd(self, _btn):
        if getattr(self, "is_ripping", False):
            return
        if self.rip_count >= 10:
            self.status.set_label("Reached 10-disc rip batch limit! Click Start Selected Conversion (or Reset Counter).")
            return
        dev = "/dev/dvd" if os.path.exists("/dev/dvd") else "/dev/sr0"
        if not os.path.exists(dev):
            self.status.set_label(f"No DVD drive detected at {dev}.")
            return
        title = str(int(self.dvd_spin.get_value()))
        audio_track = str(int(self.audio_spin.get_value()))
        movie_name = get_dvd_movie_name(dev)
        base = f"{movie_name}_Title_{title}" if (movie_name and title != "0") else (movie_name if movie_name else f"dvd_title_{title}")
        s1_dir = self.s1_dir_entry.get_text().strip() or os.path.expanduser("~/Videos/Roku_Step1")
        s2_dir = self.s2_dir_entry.get_text().strip() or os.path.expanduser("~/Videos/Roku_Step2")
        os.makedirs(s1_dir, exist_ok=True)
        os.makedirs(s2_dir, exist_ok=True)
        self.is_ripping = True
        self.rip_sort_btn.set_sensitive(False)
        self.stop_btn.set_sensitive(True)
        self.cancel_req = False
        self.status.set_label(f"Checking aspect ratio for {base}...")
        threading.Thread(target=self._run_rip_autosort, args=(dev, title, audio_track, base, s1_dir, s2_dir), daemon=True).start()

    def _run_rip_autosort(self, dev, title, audio_track, base, s1_dir, s2_dir):
        tmp_rip = None
        try:
            self._update_ui(0.0, f"Reading DVD aspect ratio (16:9 vs 4:3) for {base}...")
            widescreen = True
            aspect_str = "16:9 Widescreen"
            resolved_title = str(title) if title != "0" else "1"
            if shutil.which("lsdvd"):
                if title == "0":
                    ls_base = subprocess.run(["lsdvd", dev], capture_output=True, text=True, timeout=15)
                if ls_base.returncode != 0 or "Disc Title:" not in (ls_base.stdout or ""):
                    bd_titles = scan_bluray_handbrake(dev)
                    if bd_titles:
                        longest = max(bd_titles, key=lambda x: x[1])
                        self.log(f"Blu-ray (BDMV) detected: {len(bd_titles)} title(s) found — auto-selected Title {longest[0]} ({longest[1]//60}m {longest[1]%60}s, {longest[2]}x{longest[3]}).")
                    m_longest = re.search(r"Longest track:\s*(\d+)", (ls_base.stdout or "") + "\n" + (ls_base.stderr or ""), re.IGNORECASE)
                    if m_longest:
                        resolved_title = str(int(m_longest.group(1)))
                ls_res = subprocess.run(["lsdvd", "-x", "-t", str(resolved_title), dev], capture_output=True, text=True, timeout=15)
                ls_out = (ls_res.stdout or "") + "\n" + (ls_res.stderr or "")
                m_tline = re.search(r"Aspect ratio:\s*(\d+)/(\d+)", ls_out, re.IGNORECASE)
                if m_tline:
                    num, den = float(m_tline.group(1)), float(m_tline.group(2))
                    if den > 0:
                        widescreen = (num / den) >= 1.60
                        aspect_str = f"16:9 Widescreen ({int(num)}:{int(den)})" if widescreen else f"4:3 Standard ({int(num)}:{int(den)})"

            if self.cancel_req:
                self._update_ui(0.0, "Rip cancelled.")
                return

            dest_dir = s1_dir if widescreen else s2_dir
            tag = f"{aspect_str} -> Folder 1" if widescreen else f"{aspect_str} -> Folder 2"
            tmp_rip = os.path.join(dest_dir, f".ripping_{base}_{int(time.time())}.mp4")

            hb_cmd = [
                "nice", "-n", "10", "HandBrakeCLI",
                "-i", dev, "-e", "mpeg4", "-q", "3",
                "--maxWidth", "1920", "--maxHeight", "1080",
                "--audio", audio_track, "-E", "av_aac", "-B", "160",
                "--mixdown", "stereo", "--subtitle", "none", "-o", tmp_rip
            ]
            hb_cmd += ["-t", resolved_title, "--native-language", "eng", "--native-dub"] if title == "0" else ["-t", str(title)]

            start_ts = time.monotonic()
            state = {"pct": 0.0, "eta": "estimating...", "done": False}
            self._update_ui(0.01, f"Disc {self.rip_count + 1}/10 [{tag}]: Ripping {base} (0% | 0.0 MB) | ETA: estimating...")
            self.active_proc = hb_proc = subprocess.Popen(
                hb_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0
            )

            def _ticker():
                pulse = 0.01
                while not state["done"] and not self.cancel_req:
                    mb = (os.path.getsize(tmp_rip) / (1024 * 1024)) if (tmp_rip and os.path.exists(tmp_rip)) else 0.0
                    pct = state["pct"]
                    if pct > 0:
                        frac = min(max(pct / 100.0, 0.01), 0.99)
                    else:
                        pulse = 0.02 if pulse >= 0.15 else pulse + 0.02
                        frac = pulse
                    self._last_ui_ts = 0.0
                    self._update_ui(
                        frac,
                        f"Disc {self.rip_count + 1}/10 [{tag}]: {base} ({int(pct)}% | {mb:.1f} MB) | ETA: {state['eta']}"
                    )
                    time.sleep(1.0)

            threading.Thread(target=_ticker, daemon=True).start()

            buf = bytearray()
            while True:
                ch = hb_proc.stdout.read(1)
                if not ch:
                    break
                if ch in (b"\r", b"\n"):
                    line_str = buf.decode("utf-8", errors="ignore")
                    m = re.search(r"([0-9]+\.[0-9]+)\s*%", line_str)
                    if m and "Encoding:" in line_str:
                        pct = float(m.group(1))
                        state["pct"] = pct
                        frac = min(max(pct / 100.0, 0.0), 1.0)
                        elapsed = time.monotonic() - start_ts
                        eta = (elapsed / frac) - elapsed if frac > 0.01 else None
                        state["eta"] = fmt_eta(eta)
                    buf.clear()
                else:
                    buf.extend(ch)
            state["done"] = True

            rc = hb_proc.wait()
            if self.cancel_req:
                if tmp_rip and os.path.exists(tmp_rip):
                    os.remove(tmp_rip)
                self._update_ui(0.0, "Rip cancelled.")
                return
            if rc != 0:
                raise subprocess.CalledProcessError(rc, hb_cmd)

            dest_path = os.path.join(dest_dir, f"{base}.mp4")
            shutil.move(tmp_rip, dest_path)

            if self.eject_check.get_active() and shutil.which("eject"):
                subprocess.Popen(["eject", dev], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            def _finish_rip_ui():
                self.rip_count += 1
                self.rip_count_lbl.set_label(f"Session Rips: {self.rip_count} / 10")
                item = {"kind": "file", "path": dest_path, "title": "1", "label": dest_path}
                if widescreen:
                    self.step1_items.append(item)
                    rebuild_listbox(self.s1_listbox, [it["label"] for it in self.step1_items], lambda i: self._cancel_stage_idx("step1", i))
                    self._add_final_candidate(dest_path, source_stage="step1", item=item, checked=True)
                else:
                    self.step2_items.append(item)
                    rebuild_listbox(self.s2_listbox, [it["label"] for it in self.step2_items], lambda i: self._cancel_stage_idx("step2", i))
                    self._add_final_candidate(dest_path, source_stage="step2", item=item, checked=True)
                self.status.set_label(f"Done: {base} [{tag}]. Insert next disc or click Start!")
                return False

            GLib.idle_add(_finish_rip_ui)
            self._update_ui(1.0, f"Disc {self.rip_count + 1}/10 complete: {base} [{tag}]")
        except Exception as exc:
            if tmp_rip and os.path.exists(tmp_rip):
                try:
                    os.remove(tmp_rip)
                except OSError:
                    pass
            if self.cancel_req:
                self._update_ui(0.0, "Rip cancelled.")
            else:
                self._update_ui(0.0, f"Rip error: {exc}")
        finally:
            self.is_ripping = False
            GLib.idle_add(lambda: (
                self.rip_sort_btn.set_sensitive(True),
                self.stop_btn.set_sensitive(getattr(self, "is_running", False)),
            ))

    def _on_add_dvd(self, _btn):
        title = str(int(self.dvd_spin.get_value()))
        dev = "/dev/dvd" if os.path.exists("/dev/dvd") else "/dev/sr0"
        movie_name = get_dvd_movie_name(dev)
        label = f"{movie_name} (Title {title})" if movie_name else f"DVD {dev} (Title {title})"
        item = {"kind": "dvd", "path": dev, "title": title, "label": label, "movie_name": movie_name}
        self.step1_items.append(item)
        rebuild_listbox(self.s1_listbox, [it["label"] for it in self.step1_items], lambda i: self._cancel_stage_idx("step1", i))
        self._add_final_candidate(label, source_stage="step1", item=item, checked=True)

    def _drop_items_from_final_and_queue(self, removed_items):
        removed_ids = {id(it) for it in removed_items}
        self._rebuild_final_listbox([r for r in self.final_rows if id(r["item"]) not in removed_ids])
        if getattr(self, "is_running", False) and getattr(self, "work_queue", None):
            cur = getattr(self, "active_idx", -1)
            self.work_queue = [
                e for i, e in enumerate(self.work_queue)
                if i <= cur or id(e["item"]) not in removed_ids
            ]

    def _remove_selected_stage(self, target):
        items = self.step1_items if target == "step1" else self.step2_items
        listbox = self.s1_listbox if target == "step1" else self.s2_listbox
        selected_indices = {row.get_index() for row in listbox.get_selected_rows()}
        if not selected_indices:
            return
        removed_items = [it for idx, it in enumerate(items) if idx in selected_indices]
        kept = [it for idx, it in enumerate(items) if idx not in selected_indices]
        if target == "step1":
            self.step1_items = kept
        else:
            self.step2_items = kept
        rebuild_listbox(listbox, [it["label"] for it in kept], lambda i, t=target: self._cancel_stage_idx(t, i))
        self._drop_items_from_final_and_queue(removed_items)

    def _cancel_stage_idx(self, target, idx):
        items = self.step1_items if target == "step1" else self.step2_items
        listbox = self.s1_listbox if target == "step1" else self.s2_listbox
        if 0 <= idx < len(items):
            removed = items.pop(idx)
            rebuild_listbox(listbox, [it["label"] for it in items], lambda i, t=target: self._cancel_stage_idx(t, i))
            self._drop_items_from_final_and_queue([removed])

    def _clear_stage(self, target):
        if target == "step1":
            removed = list(self.step1_items)
            self.step1_items = []
            clear_listbox(self.s1_listbox)
        else:
            removed = list(self.step2_items)
            self.step2_items = []
            clear_listbox(self.s2_listbox)
        self._drop_items_from_final_and_queue(removed)

    def _add_final_candidate(self, display_name, source_stage, item, checked=True, enqueue=True):
        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        chk = Gtk.CheckButton(label=f"[{source_stage.upper()}] {display_name}")
        chk.get_child().set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        chk.get_child().set_max_width_chars(50)
        chk.set_active(checked)
        row_box.pack_start(chk, True, True, 4)
        entry = {"check": chk, "source_stage": source_stage, "item": item}
        xbtn = Gtk.Button(label="Cancel")
        xbtn.connect("clicked", lambda _b, e=entry: self._remove_single_final_entry(e))
        row_box.pack_end(xbtn, False, False, 4)
        self.final_listbox.add(row_box)
        self.final_listbox.show_all()
        self.final_rows.append(entry)
        if enqueue and checked and getattr(self, "is_running", False):
            self.work_queue.append(entry)
            self.status.set_label(f"Added to active queue: {display_name} (Queue: {len(self.work_queue)})")

    def _remove_single_final_entry(self, target_entry):
        self._rebuild_final_listbox([r for r in self.final_rows if r is not target_entry])
        if getattr(self, "is_running", False) and getattr(self, "work_queue", None):
            cur = getattr(self, "active_idx", -1)
            self.work_queue = [
                e for i, e in enumerate(self.work_queue)
                if i <= cur or e is not target_entry
            ]

    def _rebuild_final_listbox(self, rows):
        clear_listbox(self.final_listbox)
        self.final_rows = []
        for entry in rows:
            chk = entry["check"]
            self._add_final_candidate(
                entry["item"]["label"],
                source_stage=entry["source_stage"],
                item=entry["item"],
                checked=chk.get_active(),
                enqueue=False,
            )

    def _on_remove_selected_final(self, _btn):
        selected_indices = {row.get_index() for row in self.final_listbox.get_selected_rows()}
        if not selected_indices:
            return
        remaining = [r for idx, r in enumerate(self.final_rows) if idx not in selected_indices]
        self._rebuild_final_listbox(remaining)

    def _on_clear_final(self, _btn):
        self.final_rows = []
        clear_listbox(self.final_listbox)

    def _on_queue_final(self, _btn):
        for row in self.s2_listbox.get_selected_rows():
            idx = row.get_index()
            if 0 <= idx < len(self.step2_items):
                item = self.step2_items[idx]
                self._add_final_candidate(item["label"], source_stage="step2", item=item, checked=True)

    def _on_start(self, _btn):
        chosen_final = [r for r in self.final_rows if r["check"].get_active()]
        if not chosen_final:
            self.status.set_label("Select at least one item in Final Output Selection first.")
            return
        chosen_final.sort(key=lambda r: 0 if r.get("source_stage") == "step1" else 1)
        seen_bases = set()
        deduped = []
        for r in chosen_final:
            it = r["item"]
            b = (it.get("movie_name") or os.path.splitext(os.path.basename(it["path"]))[0])
            if b not in seen_bases:
                seen_bases.add(b)
                deduped.append(r)
        self.cancel_req = False
        self.is_running = True
        self.batch_cfg = {
            "s1_dir": self.s1_dir_entry.get_text().strip() or os.path.expanduser("~/Videos/Roku_Step1"),
            "s2_dir": self.s2_dir_entry.get_text().strip() or os.path.expanduser("~/Videos/Roku_Step2"),
            "final_dir": self.final_dir_entry.get_text().strip() or os.path.expanduser("~/Videos/Roku_Final"),
            "step2_only": bool(self.step2_only_radio.get_active()),
            "audio_track": str(int(self.audio_spin.get_value())),
            "eng_only": bool(self.eng_only_check.get_active()),
            "mode_43": bool(self.stretch_43_check.get_active()),
            "auto_cleanup": bool(self.auto_cleanup_check.get_active()),
        }
        self.work_queue = deduped
        self.run_btn.set_sensitive(False)
        self.stop_btn.set_sensitive(True)
        threading.Thread(target=self._run_batch, daemon=True).start()

    def _on_stop(self, _btn):
        self.cancel_req = True
        self.stop_btn.set_sensitive(False)
        self.status.set_label("Stopping conversion...")
        proc = getattr(self, "active_proc", None)
        if proc and proc.poll() is None:
            proc.terminate()

    def _run_batch(self):
        try:
            cfg = getattr(self, "batch_cfg", {})
            s1_dir = cfg.get("s1_dir", os.path.expanduser("~/Videos/Roku_Step1"))
            s2_dir = cfg.get("s2_dir", os.path.expanduser("~/Videos/Roku_Step2"))
            final_dir = cfg.get("final_dir", os.path.expanduser("~/Videos/Roku_Final"))
            os.makedirs(s1_dir, exist_ok=True); os.makedirs(s2_dir, exist_ok=True); os.makedirs(final_dir, exist_ok=True)
            step2_only = cfg.get("step2_only", False)
            audio_track = cfg.get("audio_track", "1")
            exts = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".ts", ".m2ts", ".wmv", ".flv", ".webm"}
            s1_q = list() if step2_only else list(e for e in self.work_queue if e.get("source_stage") == "step1")
            s2_q = list(e for e in self.work_queue if e.get("source_stage") != "step1") if not step2_only else list(self.work_queue)
            seen = set()
            for i, entry in enumerate(s1_q):
                if self.cancel_req: break
                item = entry.get("item"); is_dvd = item.get("kind") == "dvd"; src = item.get("path"); title = item.get("title")
                mname = item.get("movie_name") or (get_dvd_movie_name(src) if is_dvd else "")
                base = (f"{mname}_Title_{title}" if (mname and title != "0") else (mname or f"dvd_title_{title}")) if is_dvd else Path(src).stem
                s2_dest = os.path.join(s2_dir, f"{base}.mp4")
                if not is_dvd:
                    self._update_ui(0.05, f"Phase 1 ({i+1}/{len(s1_q)}): Queuing {base} directly for Phase 2...")
                    s2_dest = src
                else:
                    s1_out = os.path.join(s1_dir, f"{base}.mp4")
                    hb = list(("nice", "-n", "10", "stdbuf", "-o0", "-e0", "HandBrakeCLI", "-i", src, "-e", "mpeg4", "-q", "6", "--maxWidth", "960", "--maxHeight", "720", "--audio", audio_track, "-E", "av_aac", "-B", "160", "--mixdown", "stereo", "--subtitle", "none", "-o", s1_out))
                    if is_dvd: hb.extend(("--main-feature", "--native-language", "eng", "--native-dub") if title == "0" else ("-t", title))
                    self._update_ui(0.01, f"Phase 1 ({i+1}/{len(s1_q)}) Step 1: {base} (starting HandBrake)...")
                    self.active_proc = p = subprocess.Popen(hb, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
                    p1_buf = bytearray()
                    while True:
                        ch1 = p.stdout.read(1)
                        if not ch1:
                            break
                        if ch1 in (b"\r", b"\n"):
                            ln1 = p1_buf.decode("utf-8", errors="ignore")
                            m1 = re.search(r"([0-9]+\.[0-9]+)\s*%", ln1)
                            if m1 and "Encoding:" in ln1:
                                pct1 = float(m1.group(1))
                                mb1 = (os.path.getsize(s1_out) / (1024 * 1024)) if os.path.exists(s1_out) else 0.0
                                self._update_ui(min(max(pct1 / 100.0, 0.01), 0.99), f"Phase 1 ({i+1}/{len(s1_q)}) Step 1: {base} ({pct1:.1f}% | {mb1:.1f} MB)")
                            p1_buf.clear()
                        else:
                            p1_buf.extend(ch1)
                    p.wait()
                    if self.cancel_req: break
                    if p.returncode != 0: raise subprocess.CalledProcessError(p.returncode, hb)
                    if os.path.abspath(s1_out) != os.path.abspath(s2_dest): shutil.copy2(s1_out, s2_dest)
                    entry.setdefault("_cleanup_paths", set()).update([os.path.abspath(s1_out), os.path.abspath(s2_dest)])
                if not is_dvd and src:
                    entry.setdefault("_cleanup_paths", set()).add(os.path.abspath(src))
                ni = dict(kind="file", path=s2_dest, title="1", label=s2_dest)
                entry.update(item=ni, source_stage="step2")
                if os.path.abspath(s2_dest) not in seen:
                    seen.add(os.path.abspath(s2_dest)); s2_q.append(entry)
                def _mv(oi=item, n=ni):
                    if oi in self.step1_items:
                        self.step1_items = list(x for x in self.step1_items if x is not oi)
                        rebuild_listbox(self.s1_listbox, list(x.get("label") for x in self.step1_items), lambda idx: self._cancel_stage_idx("step1", idx))
                    if n not in self.step2_items:
                        self.step2_items.append(n)
                        rebuild_listbox(self.s2_listbox, list(x.get("label") for x in self.step2_items), lambda idx: self._cancel_stage_idx("step2", idx))
                    return False
                GLib.idle_add(_mv)
            for e in s2_q:
                if e.get("item").get("path"): seen.add(os.path.abspath(e.get("item").get("path")))
            for fn_name in sorted(os.listdir(s2_dir)):
                f2 = os.path.abspath(os.path.join(s2_dir, fn_name))
                if False and os.path.isfile(f2) and not fn_name.startswith(".") and os.path.splitext(fn_name)[1].lower() in exts and f2 not in seen:
                    seen.add(f2); s2_q.append(dict(item=dict(kind="file", path=f2, title="1", label=fn_name), source_stage="step2_folder"))
            self.work_queue = s2_q
            idx = 0; done = 0
            while idx < len(self.work_queue) and not self.cancel_req:
                self.active_idx = idx; tot = len(self.work_queue); entry = self.work_queue[idx]; item = entry.get("item")
                is_dvd = item.get("kind") == "dvd"; src = item.get("path"); title = item.get("title")
                if is_dvd:
                    mname = item.get("movie_name") or get_dvd_movie_name(src)
                    base = f"{mname}_Title_{title}" if (mname and title != "0") else (mname or f"dvd_title_{title}")
                    s2_in = os.path.join(s2_dir, f"{base}.mp4")
                    hb = list(("nice", "-n", "10", "stdbuf", "-o0", "-e0", "HandBrakeCLI", "-i", src, "-e", "mpeg4", "-q", "6", "--maxWidth", "960", "--maxHeight", "720", "--audio", audio_track, "-E", "av_aac", "-B", "160", "--mixdown", "stereo", "--subtitle", "none", "-o", s2_in))
                    hb.extend(("--main-feature", "--native-language", "eng", "--native-dub") if title == "0" else ("-t", title))
                    self._update_ui(idx / max(tot, 1), f"Phase 2 ({idx+1}/{tot}) DVD Rip: {base}...")
                    self.active_proc = p = subprocess.Popen(hb, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
                    p.communicate()
                    if self.cancel_req: break
                    if p.returncode != 0: raise subprocess.CalledProcessError(p.returncode, hb)
                else:
                    base = Path(src).stem; s2_in = src
                fin_out = os.path.join(final_dir, f"{base}.mp4")
                c_i = 1
                while os.path.exists(fin_out):
                    fin_out = os.path.join(final_dir, f"{base} ({c_i}).mp4")
                    c_i += 1
                ff_tmp = os.path.join(final_dir, f".encoding_{base}_{int(time.time())}.mp4")
                dur = probe_seconds(s2_in, is_dvd=False, dvd_title=title)
                ff = list(("nice", "-n", "10", *(["ffmpeg","-y","-vaapi_device","/dev/dri/renderD128","-i"] if detect_hw()=="vaapi" else ["ffmpeg","-y","-i"]), s2_in, *build_roku_ffmpeg_args(s2_in, english_only=cfg.get("eng_only", True), aspect_mode=("4:3" if cfg.get("mode_43", False) else "16:9")), ff_tmp))
                self.active_proc = proc = subprocess.Popen(ff, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, bufsize=0)
                buf = bytearray()
                while True:
                    ch = proc.stderr.read(1)
                    if not ch: break
                    if ch in (b"\r", b"\n"):
                        line = buf.decode("utf-8", errors="ignore").strip()
                        if line.startswith("frame="):
                            m = re.search(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", line)
                            sec = (int(m.group(1))*3600 + int(m.group(2))*60 + float(m.group(3))) if (m and dur) else 0
                            ov = (idx + min(max(sec / dur, 0.0), 1.0)) / max(tot, 1) if (m and dur) else (idx + 0.5) / max(tot, 1)
                            self._update_ui(ov, f"Phase 2 ({idx+1}/{tot}) -> Final ({base}): {line}")
                        buf.clear()
                    else: buf.extend(ch)
                if proc.wait() != 0:
                    if os.path.exists(ff_tmp): os.remove(ff_tmp)
                    if self.cancel_req: break
                    raise subprocess.CalledProcessError(proc.returncode, ff)
                shutil.move(ff_tmp, fin_out); done += 1
                if cfg.get("auto_cleanup", False) and os.path.exists(fin_out) and os.path.getsize(fin_out) > 0:
                    c_paths = set(entry.get("_cleanup_paths", set()))
                    if s2_in and os.path.exists(s2_in):
                        c_paths.add(os.path.abspath(s2_in))
                    s1_abs, s2_abs, fin_abs = os.path.abspath(s1_dir), os.path.abspath(s2_dir), os.path.abspath(fin_out)
                    for cp in c_paths:
                        if cp != fin_abs and os.path.isfile(cp) and (cp.startswith(s1_abs + os.sep) or cp.startswith(s2_abs + os.sep)):
                            try:
                                os.remove(cp)
                            except OSError:
                                pass
                def _rm(de=entry, di=item):
                    self._rebuild_final_listbox(list(r for r in self.final_rows if r is not de and r.get("item") is not di))
                    if di in self.step1_items:
                        self.step1_items = list(x for x in self.step1_items if x is not di)
                        rebuild_listbox(self.s1_listbox, list(x.get("label") for x in self.step1_items), lambda i: self._cancel_stage_idx("step1", i))
                    if di in self.step2_items:
                        self.step2_items = list(x for x in self.step2_items if x is not di)
                        rebuild_listbox(self.s2_listbox, list(x.get("label") for x in self.step2_items), lambda i: self._cancel_stage_idx("step2", i))
                    return False
                GLib.idle_add(_rm)
                self._update_ui((idx + 1) / max(tot, 1), f"Completed {done}/{tot} final output(s) -> {final_dir}")
                idx += 1
        except Exception as exc:
            self._update_ui(0.0, f"Error: {exc}")
        finally:
            self.is_running = False
            if self.cancel_req: self._update_ui(0.0, "Conversion cancelled.")
            GLib.idle_add(lambda: (self.run_btn.set_sensitive(True), self.stop_btn.set_sensitive(False)))
            if not self.cancel_req and locals().get("done", 0) > 0 and self.shutdown_switch.get_active():
                GLib.idle_add(self._prompt_shutdown)

    def _prompt_shutdown(self):
        dlg = Gtk.MessageDialog(
            transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.CANCEL, text="Batch Conversion Complete — Shutting Down"
        )
        sec = [30]
        dlg.format_secondary_text(f"Shutting down computer in {sec[0]} seconds. Click Cancel to abort.")
        def _tick():
            sec[0] -= 1
            if sec[0] <= 0:
                dlg.destroy()
                subprocess.Popen(["systemctl", "poweroff"])
                return False
            dlg.format_secondary_text(f"Shutting down computer in {sec[0]} seconds. Click Cancel to abort.")
            return True
        tid = GLib.timeout_add_seconds(1, _tick)
        dlg.run()
        GLib.source_remove(tid)
        dlg.destroy()

    def _update_ui(self, frac, msg):
        now = time.monotonic()
        if frac < 1.0 and now - getattr(self, "_last_ui_ts", 0.0) < 0.5:
            return
        self._last_ui_ts = now
        def _apply():
            c = min(max(frac, 0.0), 1.0)
            self.progress.set_fraction(c)
            self.progress.set_text(f"{int(c * 100)}%")
            self.status.set_label(msg)
        GLib.idle_add(_apply)


class RokuApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.example.RokuFullscreen", flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_activate(self):
        win = RokuWindow(self)
        win.connect("delete-event", lambda *_: (getattr(win, "active_proc", None) and win.active_proc.poll() is None and win.active_proc.terminate(), False)[-1])
        win.present()


if __name__ == "__main__":
    RokuApp().run(None)
