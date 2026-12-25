#!/usr/bin/env python3
import os, sys, shutil, subprocess
from datetime import datetime
from PIL import Image, ImageOps, ImageEnhance, ImageDraw, ImageFont
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio, GdkPixbuf

SAVE_DIR = os.path.expanduser("~/Pictures/QuickNSimplePhoto")
os.makedirs(SAVE_DIR, exist_ok=True)

CSS_NORMAL = b"""
.big-title { font-size: 18px; font-weight: 700; }
.status-bar { font-size: 15px; font-weight: 600; padding: 6px; }
"""

CSS_HIGH_CONTRAST = b"""
window, box, notebook, scrolledwindow { background-color: #0b0d12; color: #ffffff; font-size: 18px; }
entry, combobox, spinbutton { background-color: #141821; color: #ffeb3b; font-size: 18px; }
button.suggested-action { background: #ffeb3b; color: #000000; }
label { color: #ffffff; font-size: 17px; }
.big-title { font-size: 22px; font-weight: 800; color: #ffeb3b; }
"""

def pil_to_pixbuf(pil_img):
    rgb = pil_img.convert("RGB")
    w, h = rgb.size
    data = GLib.Bytes.new(rgb.tobytes())
    return GdkPixbuf.Pixbuf.new_from_bytes(data, GdkPixbuf.Colorspace.RGB, False, 8, w, h, w * 3)

def load_nice_font(size):
    for fp in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ):
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()

class QuickNSimplePhoto(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="QuickNSimplePhoto v1.0 — Easy Photo Editor for Everyone")
        _hb = Gtk.HeaderBar(show_close_button=True)
        _hb.set_decoration_layout("menu:minimize,maximize,close")
        _hb.set_title("QuickNSimplePhoto v1.0 — Easy Photo Editor for Everyone")
        self.set_titlebar(_hb)
        self.set_default_size(1100, 740)
        self.high_contrast = False
        self.speech_proc = None

        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(CSS_NORMAL)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.img = None
        self.history = []
        self.crop_mode = False
        self.crop_start = None
        self.crop_end = None
        self.disp_scale = 1.0
        self.disp_off = (0.0, 0.0)

        self._make_welcome_canvas()
        self.connect('delete-event', lambda *_: (app.quit(), False)[-1])
        self._build_ui()
        self.show_all()

    def _make_welcome_canvas(self):
        im = Image.new("RGB", (820, 480), (235, 242, 252))
        d = ImageDraw.Draw(im)
        d.rectangle([24, 24, 796, 456], outline=(59, 130, 246), width=4)
        f_big = load_nice_font(30)
        f_sub = load_nice_font(20)
        d.text((130, 175), "Click 'Open Photo...' to Start Editing", fill=(30, 58, 138), font=f_big)
        d.text((145, 235), "Auto-Fix Lighting  •  Drag-Crop  •  Resize  •  Add Text", fill=(51, 65, 85), font=f_sub)
        self.img = im

    def _push_undo(self):
        if self.img is not None:
            self.history.append(self.img.copy())
            if len(self.history) > 15:
                self.history.pop(0)

    def _on_undo(self, _b):
        if not self.history:
            self._set_status("Nothing to undo yet.")
            return
        self.img = self.history.pop()
        self.crop_mode = False
        self._refresh_canvas("Undid last change.")

    def _set_status(self, msg):
        if hasattr(self, "status_lbl"):
            sz = f"  |  Size: {self.img.width} x {self.img.height} px" if self.img else ""
            self.status_lbl.set_text(msg + sz)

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
        self._speak_text(self.status_lbl.get_text() + ". Use the big buttons at the top to Open a photo, Auto-Fix lighting, Crop, Resize, Add Big Text, Rotate, Flip, Undo, or Save.")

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
        brand = Gtk.Label(label="QuickNSimplePhoto")
        brand.get_style_context().add_class("big-title")
        top.pack_start(brand, False, False, 4)

        stop_b = Gtk.Button(label="⏹ Stop Voice")
        stop_b.connect("clicked", self._stop_speech)
        top.pack_end(stop_b, False, False, 0)

        read_b = Gtk.Button(label="🔊 Read Aloud")
        read_b.get_style_context().add_class("suggested-action")
        read_b.connect("clicked", self._on_read_aloud)
        top.pack_end(read_b, False, False, 0)

        hc_b = Gtk.ToggleButton(label="🔍 Big Text & High Contrast")
        hc_b.connect("toggled", self._on_toggle_contrast)
        top.pack_end(hc_b, False, False, 0)
        outer.pack_start(top, False, False, 0)

        nb = Gtk.Notebook()
        outer.pack_start(nb, True, True, 0)

        # Tab 1: Photo Editor
        ed = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ed.set_margin_top(8); ed.set_margin_bottom(8); ed.set_margin_start(8); ed.set_margin_end(8)

        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl, cb, pri in (
            ("📂 Open Photo...", self._on_open, True),
            ("✨ Auto-Brighten & Color Fix", self._on_auto_fix, False),
            ("☀ Brighter", lambda _w: self._on_bright(1.15), False),
            ("🌙 Darker", lambda _w: self._on_bright(0.87), False),
            ("↻ Rotate 90°", self._on_rotate, False),
            ("⇄ Flip", self._on_flip, False),
            ("↩ Undo", self._on_undo, False),
            ("💾 Save Photo...", self._on_save, True),
        ):
            b = Gtk.Button(label=lbl)
            if pri: b.get_style_context().add_class("suggested-action")
            b.connect("clicked", cb)
            row1.pack_start(b, False, False, 0)
        ed.pack_start(row1, False, False, 0)

        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.crop_btn = Gtk.ToggleButton(label="✂ Drag-Crop Box")
        self.crop_btn.connect("toggled", self._on_toggle_crop)
        row2.pack_start(self.crop_btn, False, False, 0)

        apply_crop_b = Gtk.Button(label="✔ Apply Crop")
        apply_crop_b.connect("clicked", self._on_apply_crop)
        row2.pack_start(apply_crop_b, False, False, 0)

        for lbl, max_px in (("📧 Email Size (800px)", 800), ("🌐 Web Size (1280px)", 1280), ("🖼 4x6 Print (1800px)", 1800)):
            rb = Gtk.Button(label=lbl)
            rb.connect("clicked", lambda _w, m=max_px: self._on_resize_preset(m))
            row2.pack_start(rb, False, False, 0)

        cap_b = Gtk.Button(label="🅰 Add Big Text Caption...")
        cap_b.connect("clicked", self._on_add_caption)
        row2.pack_end(cap_b, False, False, 0)
        ed.pack_start(row2, False, False, 0)

        self.canvas = Gtk.DrawingArea()
        self.canvas.set_size_request(860, 460)
        self.canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.canvas.connect("draw", self._on_draw)
        self.canvas.connect("button-press-event", self._on_press)
        self.canvas.connect("motion-notify-event", self._on_motion)
        self.canvas.connect("button-release-event", self._on_release)
        ed.pack_start(self.canvas, True, True, 0)

        self.status_lbl = Gtk.Label(label="Ready — Click 'Open Photo...' to load any JPG, PNG, or WebP picture.", xalign=0)
        self.status_lbl.get_style_context().add_class("status-bar")
        ed.pack_start(self.status_lbl, False, False, 0)
        nb.append_page(ed, Gtk.Label(label="1. Easy Photo Editor"))

        # Tab 2: Beginner Guide
        sw = Gtk.ScrolledWindow()
        glbl = Gtk.Label(xalign=0, yalign=0)
        glbl.set_line_wrap(True); glbl.set_selectable(True)
        glbl.set_margin_top(16); glbl.set_margin_start(16); glbl.set_margin_end(16)
        glbl.set_markup(
            "<b>QuickNSimplePhoto — Plain-English Guide for Everyone</b>\n\n"
            "<b>1. Open Any Picture:</b> Click <b>📂 Open Photo...</b> and pick any photo from your Pictures, Downloads, or Phone.\n\n"
            "<b>2. Fix Dark or Dull Photos in 1 Click:</b> Click <b>✨ Auto-Brighten &amp; Color Fix</b>—it automatically balances lighting and colors without confusing sliders.\n\n"
            "<b>3. Crop Out Unwanted Edges:</b> Click <b>✂ Drag-Crop Box</b>, drag a box across the part you want to keep, and click <b>✔ Apply Crop</b>.\n\n"
            "<b>4. Shrink Huge Photos for Email or Printing:</b> Click <b>📧 Email Size</b>, <b>🌐 Web Size</b>, or <b>🖼 4x6 Print</b>—your photo resizes cleanly without stretching.\n\n"
            "<b>5. Stamp a Big Label or Caption:</b> Click <b>🅰 Add Big Text Caption...</b> to add a clean title at the top or bottom of your photo.\n\n"
            "<b>6. Made a Mistake?</b> Click <b>↩ Undo</b> anytime—your original file on disk is never overwritten unless you choose to."
        )
        sw.add(glbl)
        nb.append_page(sw, Gtk.Label(label="2. Beginner Guide"))

    def _refresh_canvas(self, msg=None):
        self.canvas.queue_draw()
        if msg:
            self._set_status(msg)

    def _on_draw(self, widget, cr):
        if not self.img:
            return
        alloc = widget.get_allocation()
        aw, ah = max(1, alloc.width), max(1, alloc.height)
        iw, ih = self.img.size
        scale = min((aw - 20) / iw, (ah - 20) / ih, 1.5)
        nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
        ox, oy = (aw - nw) / 2.0, (ah - nh) / 2.0
        self.disp_scale = scale
        self.disp_off = (ox, oy)

        pb = pil_to_pixbuf(self.img.resize((nw, nh), Image.LANCZOS))
        Gdk.cairo_set_source_pixbuf(cr, pb, ox, oy)
        cr.paint()

        if self.crop_mode and self.crop_start and self.crop_end:
            x0, y0 = self.crop_start
            x1, y1 = self.crop_end
            cr.set_source_rgba(1.0, 0.92, 0.23, 0.95)
            cr.set_line_width(3.0)
            cr.rectangle(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
            cr.stroke()

    def _on_toggle_crop(self, btn):
        self.crop_mode = btn.get_active()
        self.crop_start = None
        self.crop_end = None
        self._refresh_canvas("Drag a box over the photo, then click 'Apply Crop'." if self.crop_mode else "Crop mode off.")

    def _on_press(self, _w, ev):
        if self.crop_mode:
            self.crop_start = (ev.x, ev.y)
            self.crop_end = (ev.x, ev.y)

    def _on_motion(self, _w, ev):
        if self.crop_mode and self.crop_start:
            self.crop_end = (ev.x, ev.y)
            self.canvas.queue_draw()

    def _on_release(self, _w, ev):
        if self.crop_mode and self.crop_start:
            self.crop_end = (ev.x, ev.y)
            self.canvas.queue_draw()

    def _on_apply_crop(self, _b):
        if not (self.crop_mode and self.crop_start and self.crop_end):
            self._set_status("Click 'Drag-Crop Box' and drag a rectangle on the photo first.")
            return
        ox, oy = self.disp_off
        sc = self.disp_scale
        x0 = int(max(0, min(self.img.width, (min(self.crop_start[0], self.crop_end[0]) - ox) / sc)))
        y0 = int(max(0, min(self.img.height, (min(self.crop_start[1], self.crop_end[1]) - oy) / sc)))
        x1 = int(max(0, min(self.img.width, (max(self.crop_start[0], self.crop_end[0]) - ox) / sc)))
        y1 = int(max(0, min(self.img.height, (max(self.crop_start[1], self.crop_end[1]) - oy) / sc)))
        if (x1 - x0) >= 20 and (y1 - y0) >= 20:
            self._push_undo()
            self.img = self.img.crop((x0, y0, x1, y1))
            self.crop_btn.set_active(False)
            self._refresh_canvas("Photo cropped cleanly!")

    def _on_open(self, _b):
        dlg = Gtk.FileChooserDialog(title="Open Photo", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        dlg.set_current_folder(os.path.expanduser("~/Pictures"))
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            try:
                im = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
                self._push_undo()
                self.img = im
                self._refresh_canvas(f"Opened {os.path.basename(p)}")
            except Exception as e:
                self._info("Could Not Open Photo", str(e))
        dlg.destroy()

    def _on_auto_fix(self, _b):
        self._push_undo()
        im = ImageOps.autocontrast(self.img, cutoff=1)
        im = ImageEnhance.Color(im).enhance(1.12)
        im = ImageEnhance.Sharpness(im).enhance(1.15)
        self.img = im
        self._refresh_canvas("Applied 1-Click Auto-Brighten & Color Fix!")

    def _on_bright(self, factor):
        self._push_undo()
        self.img = ImageEnhance.Brightness(self.img).enhance(factor)
        self._refresh_canvas("Adjusted brightness.")

    def _on_rotate(self, _b):
        self._push_undo()
        self.img = self.img.rotate(-90, expand=True)
        self._refresh_canvas("Rotated 90 degrees clockwise.")

    def _on_flip(self, _b):
        self._push_undo()
        self.img = ImageOps.mirror(self.img)
        self._refresh_canvas("Flipped left-to-right.")

    def _on_resize_preset(self, max_side):
        w, h = self.img.size
        if max(w, h) <= max_side:
            self._set_status(f"Photo is already smaller than {max_side}px.")
            return
        self._push_undo()
        ratio = max_side / float(max(w, h))
        self.img = self.img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
        self._refresh_canvas(f"Resized cleanly to {self.img.width} x {self.img.height} px!")

    def _on_add_caption(self, _b):
        dlg = Gtk.Dialog(title="Add Big Text Caption", transient_for=self, modal=True)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Stamp Text", Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_spacing(8); box.set_margin_top(12); box.set_margin_bottom(12); box.set_margin_start(14); box.set_margin_end(14)
        ent = Gtk.Entry(); ent.set_placeholder_text("Type your caption here..."); ent.set_width_chars(34)
        pos_cb = Gtk.ComboBoxText()
        pos_cb.append("bottom", "Bottom Banner")
        pos_cb.append("top", "Top Banner")
        pos_cb.set_active(0)
        box.add(Gtk.Label(label="Caption Text:", xalign=0)); box.add(ent)
        box.add(Gtk.Label(label="Position:", xalign=0)); box.add(pos_cb)
        dlg.show_all()
        if dlg.run() == Gtk.ResponseType.OK and ent.get_text().strip():
            txt = ent.get_text().strip()
            self._push_undo()
            im = self.img.copy()
            draw = ImageDraw.Draw(im)
            fsize = max(24, int(im.height * 0.055))
            font = load_nice_font(fsize)
            bar_h = int(fsize * 1.65)
            y0 = 0 if pos_cb.get_active_id() == "top" else (im.height - bar_h)
            draw.rectangle([0, y0, im.width, y0 + bar_h], fill=(15, 23, 42))
            draw.text((24, y0 + int(fsize * 0.25)), txt, fill=(255, 255, 255), font=font)
            self.img = im
            self._refresh_canvas("Stamped big text caption onto photo!")
        dlg.destroy()

    def _on_save(self, _b):
        dlg = Gtk.FileChooserDialog(title="Save Edited Photo (.jpg, .png, or .pdf)", parent=self, action=Gtk.FileChooserAction.SAVE)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dlg.set_current_folder(SAVE_DIR)
        dlg.set_current_name(f"Edited_Photo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg")
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            if not os.path.splitext(p)[1]:
                p += ".jpg"
            self.img.save(p, quality=92)
            self._info("Photo Saved!", f"Saved cleanly to:\n{p}")
        dlg.destroy()

class QuickNSimplePhotoApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.bbosak.QuickNSimplePhoto", flags=Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_OPEN)
    def _open_path(self, win, path):
        if path and os.path.isfile(path):
            try:
                im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
                win._push_undo(); win.img = im; win._refresh_canvas(f"Opened {os.path.basename(path)}")
            except Exception as e:
                win._info("Could Not Open Photo", str(e))
    def do_activate(self):
        win = self.get_active_window() or QuickNSimplePhoto(self)
        if len(sys.argv) > 1:
            self._open_path(win, sys.argv[1])
        win.present()
    def do_open(self, files, _n, _hint):
        win = self.get_active_window() or QuickNSimplePhoto(self)
        if files:
            self._open_path(win, files[0].get_path())
        win.present()

if __name__ == "__main__":
    QuickNSimplePhotoApp().run(sys.argv)
