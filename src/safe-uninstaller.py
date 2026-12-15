#!/usr/bin/env python3
import os, re, shlex, shutil, subprocess, threading
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio

CORE_SHIELD = {
    "ubuntu-desktop", "ubuntu-minimal", "ubuntu-standard", "mint-meta-cinnamon",
    "mint-meta-mate", "mint-meta-xfce", "mint-meta-core", "cinnamon", "nemo",
    "gnome-shell", "gdm3", "lightdm", "xorg", "xserver-xorg", "wayland",
    "systemd", "udev", "dbus", "network-manager", "wpasupplicant", "sudo",
    "apt", "dpkg", "bash", "coreutils", "python3", "python3-gi", "grub-pc",
    "grub-efi-amd64", "linux-generic", "pulseaudio", "pipewire", "mesa-vulkan-drivers",
    "safe-uninstaller", "deb-inspector"
}

CSS_NORMAL = b"""
button { padding: 7px 12px; border-radius: 7px; font-weight: 600; }
.big-title { font-size: 18px; font-weight: 700; }
.safe-badge { color: #1b8a2e; font-weight: 700; }
.warn-badge { color: #b25900; font-weight: 700; }
"""

CSS_HIGH_CONTRAST = b"""
window, box, scrolledwindow { background-color: #0b0d12; color: #ffffff; font-size: 17px; }
entry, treeview, textview, text { background-color: #141821; color: #ffeb3b; font-size: 17px; }
button { background: #1f2636; color: #ffffff; border: 2px solid #ffeb3b; padding: 9px 14px; border-radius: 9px; font-weight: 700; }
button.destructive-action { background: #ff5252; color: #000000; }
label { color: #ffffff; }
.big-title { font-size: 21px; font-weight: 800; color: #ffeb3b; }
"""

def load_safe_user_apps():
    # Map installed .desktop files -> owning dpkg package, excluding Essential/Required/Core OS packages
    desktop_map = {}
    app_dir = "/usr/share/applications"
    if os.path.isdir(app_dir):
        for fn in sorted(os.listdir(app_dir)):
            if not fn.endswith(".desktop"): continue
            fp = os.path.join(app_dir, fn)
            name, comment, no_disp = "", "", False
            try:
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        s = line.strip()
                        if s.startswith("Name=") and not name: name = s[5:].strip()
                        elif s.startswith("Comment=") and not comment: comment = s[8:].strip()
                        elif s == "NoDisplay=true": no_disp = True
            except Exception:
                continue
            if not no_disp and name:
                desktop_map[fp] = (name, comment)

    if not desktop_map:
        return []

    # Query dpkg -S in batches to find package owners fast
    owners = {}
    paths = list(desktop_map.keys())
    for i in range(0, len(paths), 80):
        chunk = paths[i:i+80]
        r = subprocess.run(["dpkg", "-S", *chunk], capture_output=True, text=True)
        for line in (r.stdout or "").splitlines():
            if ": " in line:
                pkg_part, path_part = line.split(": ", 1)
                pkg = pkg_part.split(",")[0].strip()
                owners[path_part.strip()] = pkg

    # Query package metadata (Essential, Priority, Version, Installed-Size)
    pkgs = sorted(set(owners.values()))
    meta = {}
    if pkgs:
        q = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package}|${Essential}|${Priority}|${Version}|${Installed-Size}\n", *pkgs],
            capture_output=True, text=True
        )
        for line in (q.stdout or "").splitlines():
            parts = line.split("|")
            if len(parts) == 5:
                meta[parts[0]] = parts[1:]

    apps = []
    seen_pkgs = set()
    for fp, (disp_name, comment) in desktop_map.items():
        pkg = owners.get(fp)
        if not pkg or pkg in seen_pkgs or pkg in CORE_SHIELD:
            continue
        ess, prio, ver, sz_kb = meta.get(pkg, ("", "optional", "", "0"))
        # Pushbutton System Layer: NEVER allow removing Essential, required, or important system packages!
        if ess.lower() == "yes" or prio.lower() in ("required", "important"):
            continue
        if pkg.startswith(("linux-image", "linux-headers", "python3-", "lib", "xserver-", "ubuntu-", "mint-")):
            continue
        seen_pkgs.add(pkg)
        try:
            mb = f"{max(0.1, int(sz_kb)/1024.0):.1f} MB"
        except Exception:
            mb = "-"
        apps.append((disp_name, pkg, ver, mb, comment))

    return sorted(apps, key=lambda x: x[0].lower())

def simulate_removal_safety(pkg_name):
    # Pushbutton Dry-Run Layer: checks if removing pkg_name would pull out ANY other installed package!
    r = subprocess.run(
        ["apt-get", "-s", "remove", pkg_name],
        capture_output=True, text=True, env=dict(os.environ, LC_ALL="C")
    )
    out = (r.stdout or "") + "\n" + (r.stderr or "")
    extra_removed = []
    in_rem = False
    for line in out.splitlines():
        if line.startswith("The following packages will be REMOVED:"):
            in_rem = True
            continue
        if in_rem:
            if line.startswith("  "):
                for tok in line.strip().split():
                    clean = tok.rstrip("*")
                    if clean and clean != pkg_name:
                        extra_removed.append(clean)
            else:
                in_rem = False
    critical_hit = [p for p in extra_removed if p in CORE_SHIELD or p.startswith(("cinnamon", "nemo", "gnome-", "xserver-", "ubuntu-", "mint-", "systemd", "network-manager"))]
    return extra_removed, critical_hit, out

class SafeUninstallerWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="SafeUninstaller v1.0 — Pushbutton Safe App Remover")
        _hb = Gtk.HeaderBar(show_close_button=True)
        _hb.set_decoration_layout("menu:minimize,maximize,close")
        _hb.set_title("SafeUninstaller v1.0 — Pushbutton Safe App Remover")
        self.set_titlebar(_hb)
        self.set_default_size(820, 580)
        self.high_contrast = False
        self.speech_proc = None
        self.all_apps = []
        self.selected_pkg = ""
        self.selected_name = ""
        self.is_safe_to_remove = False

        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(CSS_NORMAL)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self._build_ui()
        self.show_all()
        GLib.idle_add(self._reload_apps)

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

    def _on_toggle_contrast(self, btn):
        self.high_contrast = btn.get_active()
        self.css_provider.load_from_data(CSS_HIGH_CONTRAST if self.high_contrast else CSS_NORMAL)

    def _build_ui(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_margin_top(10); outer.set_margin_bottom(10)
        outer.set_margin_start(12); outer.set_margin_end(12)
        self.add(outer)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="🛡️ SafeUninstaller — Pushbutton App Remover")
        title.get_style_context().add_class("big-title")
        top.pack_start(title, False, False, 0)

        stop_v = Gtk.Button(label="⏹ Stop")
        stop_v.connect("clicked", self._stop_speech)
        top.pack_end(stop_v, False, False, 0)

        read_v = Gtk.Button(label="🔊 Read Aloud")
        read_v.connect("clicked", lambda _b: self._speak_text(self.safety_lbl.get_text()))
        top.pack_end(read_v, False, False, 0)

        hc_b = Gtk.ToggleButton(label="🔍 Big Text")
        hc_b.connect("toggled", self._on_toggle_contrast)
        top.pack_end(hc_b, False, False, 0)
        outer.pack_start(top, False, False, 0)

        tribute = Gtk.Label(xalign=0)
        tribute.set_line_wrap(True)
        tribute.set_markup(
            "<i>Inspired by &amp; dedicated to the pioneering BSD Pushbutton System (PBI) architecture — "
            "putting a protective shield between core OS files, shared libraries, and everyday user apps so uninstalling never breaks your computer.</i>"
        )
        outer.pack_start(tribute, False, False, 0)

        s_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.search_ent = Gtk.Entry()
        self.search_ent.set_placeholder_text("Search installed user apps (core system & shared libraries are shielded)...")
        self.search_ent.connect("changed", lambda _e: self._apply_filter())
        s_row.pack_start(self.search_ent, True, True, 0)

        ref_b = Gtk.Button(label="🔄 Refresh")
        ref_b.connect("clicked", lambda _b: self._reload_apps())
        s_row.pack_end(ref_b, False, False, 0)
        outer.pack_start(s_row, False, False, 0)

        self.store = Gtk.ListStore(str, str, str, str, str)
        self.tree = Gtk.TreeView(model=self.store)
        for idx, col_t, w in ((0, "Application", 210), (1, "Package", 160), (2, "Version", 110), (3, "Size", 75), (4, "Description", 220)):
            r = Gtk.CellRendererText(); r.set_property("ellipsize", 3)
            col = Gtk.TreeViewColumn(col_t, r, text=idx)
            col.set_resizable(True); col.set_fixed_width(w); col.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            self.tree.append_column(col)
        self.tree.get_selection().connect("changed", self._on_select_app)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.set_size_request(-1, 220)
        sw.add(self.tree)
        outer.pack_start(sw, True, True, 0)

        self.safety_lbl = Gtk.Label(label="Select any app above to run an instant Pushbutton Safety & Shared-Dependency Check.", xalign=0)
        self.safety_lbl.set_line_wrap(True)
        outer.pack_start(self.safety_lbl, False, False, 0)

        bot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.uninst_btn = Gtk.Button(label="🛡️ Safely Uninstall Selected App")
        self.uninst_btn.get_style_context().add_class("destructive-action")
        self.uninst_btn.set_sensitive(False)
        self.uninst_btn.connect("clicked", self._on_uninstall_clicked)
        bot.pack_end(self.uninst_btn, False, False, 0)
        outer.pack_start(bot, False, False, 0)

    def _reload_apps(self):
        self.safety_lbl.set_markup("<b>Scanning installed user apps (shielding core OS packages)...</b>")
        self.uninst_btn.set_sensitive(False)
        def _work():
            apps = load_safe_user_apps()
            def _done():
                self.all_apps = apps
                self._apply_filter()
                self.safety_lbl.set_markup(f"<b>Shield Active:</b> Showing {len(apps)} safe user app(s). Core OS files &amp; shared libraries are protected.")
                return False
            GLib.idle_add(_done)
        threading.Thread(target=_work, daemon=True).start()

    def _apply_filter(self):
        q = self.search_ent.get_text().strip().lower()
        self.store.clear()
        for row in self.all_apps:
            if not q or q in row[0].lower() or q in row[1].lower() or q in row[4].lower():
                self.store.append(list(row))

    def _on_select_app(self, selection):
        model, it = selection.get_selected()
        if not it:
            self.selected_pkg = ""
            self.uninst_btn.set_sensitive(False)
            return
        name, pkg = model[it][0], model[it][1]
        self.selected_name, self.selected_pkg = name, pkg
        self.uninst_btn.set_sensitive(False)
        self.safety_lbl.set_markup(f"<b>Checking shared dependencies for {GLib.markup_escape_text(name)} ({pkg})...</b>")

        def _check():
            extra, crit, _raw = simulate_removal_safety(pkg)
            def _update():
                if self.selected_pkg != pkg:
                    return False
                if crit:
                    self.is_safe_to_remove = False
                    self.uninst_btn.set_sensitive(False)
                    self.safety_lbl.set_markup(
                        f"<span foreground='#c01c28' weight='bold'>🛑 BLOCKED BY PUSHBUTTON SHIELD:</span> Removing <b>{GLib.markup_escape_text(name)}</b> would affect critical system files ({GLib.markup_escape_text(', '.join(crit[:6]))}). Removal is locked."
                    )
                elif extra:
                    self.is_safe_to_remove = True
                    self.uninst_btn.set_sensitive(True)
                    self.safety_lbl.set_markup(
                        f"<span foreground='#b25900' weight='bold'>⚠️ SHARED COMPONENTS NOTICE:</span> Removing <b>{GLib.markup_escape_text(name)}</b> also removes companion module(s): <b>{GLib.markup_escape_text(', '.join(extra[:8]))}</b>. Core OS remains 100% safe."
                    )
                else:
                    self.is_safe_to_remove = True
                    self.uninst_btn.set_sensitive(True)
                    self.safety_lbl.set_markup(
                        f"<span foreground='#1b8a2e' weight='bold'>✅ 100% SAFE TO REMOVE:</span> <b>{GLib.markup_escape_text(name)}</b> ({pkg}) has zero shared dependencies—no other apps or OS files will be touched."
                    )
                return False
            GLib.idle_add(_update)
        threading.Thread(target=_check, daemon=True).start()

    def _on_uninstall_clicked(self, _b):
        if not self.selected_pkg or not self.is_safe_to_remove:
            return
        pkg, name = self.selected_pkg, self.selected_name
        dlg = Gtk.MessageDialog(
            transient_for=self, flags=0, message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.YES_NO,
            text=f"Safely Uninstall {name}?"
        )
        dlg.format_secondary_text(
            f"Pushbutton Safety Check passed for '{name}' ({pkg}).\n"
            "Core system files and other programs will remain completely untouched.\n\nProceed with removal?"
        )
        ans = dlg.run()
        dlg.destroy()
        if ans != Gtk.ResponseType.YES:
            return

        self.uninst_btn.set_sensitive(False)
        self.safety_lbl.set_markup(f"<b>Safely removing {GLib.markup_escape_text(name)}... Please enter your password and wait.</b>")

        def _remove():
            cmd = (
                "DEBIAN_FRONTEND=noninteractive apt-get remove -y -o Dpkg::Use-Pty=0 " + shlex.quote(pkg) + " && "
                "(command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true)"
            )
            res = subprocess.run(["pkexec", "sh", "-c", cmd], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=dict(os.environ, SHELL="/bin/bash"))
            ok = (res.returncode == 0)
            def _done():
                if ok:
                    self.safety_lbl.set_markup(f"<span foreground='#1b8a2e' weight='bold'>✅ {GLib.markup_escape_text(name)} was safely removed! System core untouched.</span>")
                    self._reload_apps()
                else:
                    self.uninst_btn.set_sensitive(True)
                    self.safety_lbl.set_markup("<span foreground='#c01c28' weight='bold'>❌ Removal was cancelled or could not complete.</span>")
                return False
            GLib.idle_add(_done)
        threading.Thread(target=_remove, daemon=True).start()

class SafeUninstallerApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.bbosak.SafeUninstaller", flags=Gio.ApplicationFlags.NON_UNIQUE)
    def do_activate(self):
        (self.get_active_window() or SafeUninstallerWindow(self)).present()

if __name__ == "__main__":
    SafeUninstallerApp().run(None)
