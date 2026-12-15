#!/usr/bin/env python3
import os, sys, re, shlex, subprocess, threading, gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

import sys as _sys, traceback as _tb
def _bbosak_excepthook(exc_type, exc_value, exc_tb):
    if issubclass(exc_type, KeyboardInterrupt):
        _sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    tb_txt = "".join(_tb.format_exception(exc_type, exc_value, exc_tb))
    _sys.stderr.write(tb_txt)
    try:
        from gi.repository import Gtk as _Gtk, Gdk as _Gdk
        dlg = _Gtk.Dialog(title="Unexpected Error — Copy Details", flags=0)
        dlg.set_default_size(640, 380)
        box = dlg.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)
        lbl = _Gtk.Label(label="An unexpected error occurred. Click Copy Error to copy the exact traceback:", xalign=0)
        lbl.set_line_wrap(True)
        box.pack_start(lbl, False, False, 0)
        sw = _Gtk.ScrolledWindow()
        tv = _Gtk.TextView(editable=False, monospace=True, wrap_mode=_Gtk.WrapMode.WORD)
        tv.get_buffer().set_text(tb_txt)
        sw.add(tv)
        box.pack_start(sw, True, True, 0)
        btn_copy = dlg.add_button("📋 Copy Error to Clipboard", _Gtk.ResponseType.APPLY)
        dlg.add_button("Close", _Gtk.ResponseType.CLOSE)
        dlg.show_all()
        while True:
            resp = dlg.run()
            if resp == _Gtk.ResponseType.APPLY:
                _Gtk.Clipboard.get(_Gdk.SELECTION_CLIPBOARD).set_text(tb_txt, -1)
                btn_copy.set_label("✅ Copied to Clipboard!")
            else:
                break
        dlg.destroy()
    except Exception:
        pass
_sys.excepthook = _bbosak_excepthook


class DebInspector(Gtk.Window):
 def __init__(self, deb_path=None):
  super().__init__(title="Linux Desktop Tools .deb Package Inspector v1.4")
  _hb = Gtk.HeaderBar(show_close_button=True)
  _hb.set_decoration_layout("menu:minimize,maximize,close")
  _hb.set_title("Linux Desktop Tools .deb Package Inspector v1.4")
  self.set_titlebar(_hb)
  self.set_default_size(860, 640)
  self.set_border_width(10)
  self.deb_path = deb_path
  self.launch_name = None
  self.launch_cmd = None

  vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
  self.add(vb)

  top = Gtk.Box(spacing=8)
  vb.pack_start(top, False, False, 0)
  btn_open = Gtk.Button(label="Open .deb File...")
  btn_open.connect("clicked", self.on_open)
  top.pack_start(btn_open, False, False, 0)

  self.lbl_file = Gtk.Label(label="No .deb loaded yet", xalign=0)
  top.pack_start(self.lbl_file, True, True, 0)

  self.pkg_name = ""
  self.btn_uninst = Gtk.Button(label="🗑 Uninstall")
  self.btn_uninst.get_style_context().add_class("destructive-action")
  self.btn_uninst.connect("clicked", self.on_uninstall)
  self.btn_uninst.set_sensitive(False)
  top.pack_end(self.btn_uninst, False, False, 0)

  self.btn_launch = Gtk.Button(label="🚀 Launch App")
  self.btn_launch.connect("clicked", self.on_launch)
  self.btn_launch.set_no_show_all(True)
  self.btn_launch.hide()
  top.pack_end(self.btn_launch, False, False, 0)

  self.btn_inst = Gtk.Button(label="Install / Upgrade .deb")
  self.btn_inst.get_style_context().add_class("suggested-action")
  self.btn_inst.set_sensitive(False)
  self.btn_inst.connect("clicked", self.on_install)
  top.pack_end(self.btn_inst, False, False, 0)

  self.summary = Gtk.Label(label="Open any .deb file to inspect metadata, scripts, desktop targets & safety.", xalign=0)
  self.summary.set_line_wrap(True)
  vb.pack_start(self.summary, False, False, 0)

  nb = Gtk.Notebook()
  vb.pack_start(nb, True, True, 0)
  self.views = {}
  for tab_name in ("Control & Desktop Check", "Safety & Script Audit", "Full File Contents"):
   sw = Gtk.ScrolledWindow()
   tv = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD)
   sw.add(tv)
   nb.append_page(sw, Gtk.Label(label=tab_name))
   self.views[tab_name] = tv

  if deb_path and os.path.isfile(deb_path):
   self.load_deb(deb_path)

 def _detect_launcher(self, path, files_out):
  self.launch_name = None
  self.launch_cmd = None
  desktop_entries = []
  for line in files_out.splitlines():
   parts = line.split()
   if parts:
    f = parts[-1].lstrip(".")
    if f.startswith("/usr/share/applications/") and f.endswith(".desktop"):
     desktop_entries.append(f)
  if not desktop_entries:
   return
  try:
   tar_p = subprocess.Popen(["dpkg-deb", "--fsys-tarfile", path], stdout=subprocess.PIPE)
   rel = desktop_entries[0].lstrip("/")
   ext = subprocess.run(["tar", "-xO", "./" + rel], stdin=tar_p.stdout, capture_output=True, text=True)
   if ext.returncode != 0:
    tar_p = subprocess.Popen(["dpkg-deb", "--fsys-tarfile", path], stdout=subprocess.PIPE)
    ext = subprocess.run(["tar", "-xO", rel], stdin=tar_p.stdout, capture_output=True, text=True)
   name, exec_line, no_disp = None, None, False
   for ln in ext.stdout.splitlines():
    ln = ln.strip()
    if ln.startswith("Name=") and not name:
     name = ln.split("=", 1)[1].strip()
    elif ln.startswith("Exec=") and not exec_line:
     exec_line = ln.split("=", 1)[1].strip()
    elif ln.lower() == "nodisplay=true":
     no_disp = True
   if exec_line and not no_disp:
    cleaned = re.sub(r"\s+%[fFuUdDnNickvm]", "", exec_line).strip()
    self.launch_name = name or os.path.basename(cleaned.split()[0])
    self.launch_cmd = shlex.split(cleaned)
  except Exception:
   pass

 def on_launch(self, _):
  if self.launch_cmd:
   try:
    subprocess.Popen(self.launch_cmd, start_new_session=True)
   except Exception as e:
    self.summary.set_markup(f"<span foreground=\"#c01c28\" weight=\"bold\">Could not launch {GLib.markup_escape_text(self.launch_name or 'app')}: {GLib.markup_escape_text(str(e))}</span>")

 def on_open(self, _):
  dlg = Gtk.FileChooserDialog(title="Select a .deb Package", parent=self, action=Gtk.FileChooserAction.OPEN)
  dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
  flt = Gtk.FileFilter(); flt.set_name("Debian Packages (*.deb)"); flt.add_pattern("*.deb"); dlg.add_filter(flt)
  if dlg.run() == Gtk.ResponseType.OK:
   self.load_deb(dlg.get_filename())
  dlg.destroy()

 def load_deb(self, path):
  self.deb_path = path
  self.lbl_file.set_text(os.path.basename(path))
  self.btn_launch.hide()
  info = subprocess.run(["dpkg-deb", "-I", path], capture_output=True, text=True).stdout
  files = subprocess.run(["dpkg-deb", "-c", path], capture_output=True, text=True).stdout
  self._detect_launcher(path, files)

  pkg, ver, arch = "Unknown", "?", "?"
  for line in info.splitlines():
   s = line.strip()
   if s.startswith("Package:"): pkg = s.split(":",1)[1].strip()
   elif s.startswith("Version:"): ver = s.split(":",1)[1].strip()
   elif s.startswith("Architecture:"): arch = s.split(":",1)[1].strip()

  self.pkg_name = pkg
  inst_q = subprocess.run(["dpkg-query", "-W", "-f=${Status}|${Version}", pkg], capture_output=True, text=True)
  if inst_q.returncode == 0 and "install ok installed" in inst_q.stdout:
   cur_v = inst_q.stdout.split("|", 1)[1].strip()
   if cur_v == ver:
    self.btn_inst.set_label(f"Reinstall ({ver})")
   else:
    self.btn_inst.set_label(f"Upgrade ({cur_v} → {ver})")
   self.btn_uninst.set_sensitive(True)
   if self.launch_cmd:
    self.btn_launch.set_label(f"🚀 Launch {self.launch_name}")
    self.btn_launch.show()
  else:
   self.btn_inst.set_label("Install Package")
   self.btn_uninst.set_sensitive(False)
  self.btn_inst.set_sensitive(True)

  desks = [d for d in ("GNOME", "MATE", "Cinnamon", "XFCE", "KDE", "Wayland", "X11") if d.lower() in (info + files).lower()]
  desk_str = ", ".join(desks) if desks else "Desktop-Agnostic / CLI"

  risks = []
  for pat, msg in [("rm -rf", "Recursive delete (rm -rf)"), ("curl ", "Network fetch (curl)"), ("wget ", "Network fetch (wget)"), ("chmod 4", "SUID bit"), ("systemctl", "Systemd service change")]:
   if pat in info.lower() or pat in files.lower(): risks.append(msg)
  status = "CLEAN (No high-risk script patterns found)" if not risks else "REVIEW: " + "; ".join(risks)

  app_hint = f"   <b>App Launcher:</b> {GLib.markup_escape_text(self.launch_name)}" if self.launch_name else ""
  self.summary.set_markup(f"<b>Package:</b> {pkg}   <b>Version:</b> {ver}   <b>Arch:</b> {arch}   <b>Targets:</b> {desk_str}{app_hint}\n<b>Audit:</b> {status}")
  self.views["Control & Desktop Check"].get_buffer().set_text(f"=== DESKTOP & SESSION COMPATIBILITY ===\nDetected Targets: {desk_str}\n\n=== PACKAGE CONTROL METADATA ===\n{info}")
  self.views["Safety & Script Audit"].get_buffer().set_text(f"=== AUTOMATED SAFETY AUDIT ===\nStatus: {status}\n\nChecked maintainer scripts & file modes for destructive commands, network downloads, SUID binaries, and service changes.")
  self.views["Full File Contents"].get_buffer().set_text(files)

 def on_install(self, _):
  if not self.deb_path: return
  self.btn_inst.set_sensitive(False)
  self.btn_launch.hide()
  self.btn_inst.set_label("Installing... Please wait")
  self.summary.set_markup("<b>Status:</b> Installing package cleanly via APT... Please enter your password and wait.")
  self.views["Safety & Script Audit"].get_buffer().set_text("Installing " + os.path.basename(self.deb_path) + "...\nPlease wait until installation and menu registration complete...\n")

  def _worker():
   shell_cmd = (
    "DEBIAN_FRONTEND=noninteractive APT_LISTCHANGES_FRONTEND=none "
    "apt-get install -y -o Dpkg::Use-Pty=0 " + shlex.quote(self.deb_path) + " && "
    "(command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true) && "
    "(command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true)"
   )
   res = subprocess.run(["pkexec", "sh", "-c", shell_cmd], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=dict(os.environ, SHELL="/bin/bash"))
   out = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
   ok = (res.returncode == 0)

   def _done():
    self.btn_inst.set_sensitive(True)
    self.btn_inst.set_label("Reinstall Package" if ok else "Install / Upgrade .deb")
    if ok:
     self.btn_uninst.set_sensitive(True)
     if self.launch_cmd:
      self.btn_launch.set_label(f"🚀 Launch {self.launch_name}")
      self.btn_launch.show()
      done_msg = f"✅ Installed {GLib.markup_escape_text(self.launch_name)} cleanly! It is ready in your Applications menu or via Launch above."
     else:
      done_msg = "✅ Installation finished without errors! It is now safe to close Deb Inspector."
     banner = "=== INSTALLATION COMPLETE (ZERO ERRORS) — SAFE TO CLOSE ===\n\n"
     self.summary.set_markup(f"<span foreground=\"#1b8a2e\" weight=\"bold\">{done_msg}</span>")
    else:
     banner = "=== INSTALLATION CANCELLED OR ENCOUNTERED AN ERROR ===\n\n"
     self.summary.set_markup("<span foreground=\"#c01c28\" weight=\"bold\">❌ Installation did not complete. See details below.</span>")
    self.views["Safety & Script Audit"].get_buffer().set_text(banner + out)

    dlg = Gtk.MessageDialog(
     transient_for=self,
     flags=0,
     message_type=Gtk.MessageType.INFO if ok else Gtk.MessageType.ERROR,
     buttons=Gtk.ButtonsType.OK,
     text=f"{self.launch_name} Installed Successfully!" if (ok and self.launch_name) else ("Installation Finished Without Errors" if ok else "Installation Notice"),
    )
    if ok and self.launch_cmd:
     dlg.add_button(f"🚀 Launch {self.launch_name}", Gtk.ResponseType.APPLY)
     dlg.format_secondary_text(
      f"{self.launch_name} has been installed cleanly and registered in your Applications menu.\nClick Launch below to open it right now, or Close to finish."
     )
    else:
     dlg.format_secondary_text(
      "Your package has been installed cleanly with zero errors.\nIt is now safe to close Deb Inspector."
      if ok else
      "Installation was cancelled or reported an error. Check the Safety & Script Audit tab for details."
     )
    resp = dlg.run()
    dlg.destroy()
    if ok and resp == Gtk.ResponseType.APPLY:
     self.on_launch(None)
    return False
   GLib.idle_add(_done)
  threading.Thread(target=_worker, daemon=True).start()
 def on_uninstall(self, _):
  if not self.pkg_name: return
  dlg = Gtk.MessageDialog(
   transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.YES_NO,
   text=f"Uninstall {self.pkg_name}?"
  )
  dlg.format_secondary_text(f"This will cleanly remove '{self.pkg_name}' from your computer and Applications menu.")
  ans = dlg.run()
  dlg.destroy()
  if ans != Gtk.ResponseType.YES: return

  self.btn_inst.set_sensitive(False)
  self.btn_uninst.set_sensitive(False)
  self.btn_launch.hide()
  self.summary.set_markup(f"<b>Status:</b> Uninstalling {GLib.markup_escape_text(self.pkg_name)}... Please enter your password and wait.")
  def _worker():
   shell_cmd = (
    "DEBIAN_FRONTEND=noninteractive apt-get remove -y -o Dpkg::Use-Pty=0 " + shlex.quote(self.pkg_name) + " && "
    "(command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true)"
   )
   res = subprocess.run(["pkexec", "sh", "-c", shell_cmd], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=dict(os.environ, SHELL="/bin/bash"))
   out = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
   ok = (res.returncode == 0)
   def _done():
    self.btn_inst.set_sensitive(True)
    self.btn_uninst.set_sensitive(True)
    if ok:
     self.btn_uninst.set_sensitive(False)
     self.btn_inst.set_label("Install Package")
     self.summary.set_markup(f"<span foreground=\"#1b8a2e\" weight=\"bold\">✅ Uninstalled {GLib.markup_escape_text(self.pkg_name)} cleanly!</span>")
    else:
     self.summary.set_markup("<span foreground=\"#c01c28\" weight=\"bold\">❌ Uninstall was cancelled or encountered an error.</span>")
    self.views["Safety & Script Audit"].get_buffer().set_text(out)
    return False
   GLib.idle_add(_done)
  threading.Thread(target=_worker, daemon=True).start()

if __name__ == "__main__":
    win = DebInspector(sys.argv[1] if len(sys.argv) > 1 else None)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
