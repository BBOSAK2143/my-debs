#!/usr/bin/env python3
import os, math, json, struct, shutil, subprocess
from datetime import datetime
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio
import cairo

SAVE_DIR = os.path.expanduser("~/Documents/QuickNSimple3D")
os.makedirs(SAVE_DIR, exist_ok=True)

CSS_NORMAL = b"""
box button, grid button, notebook button, scrolledwindow button { padding: 8px 13px; border-radius: 8px; font-weight: 600; }
.big-title { font-size: 18px; font-weight: 700; }
.status-bar { font-size: 15px; font-weight: 600; padding: 6px; }
"""

CSS_HIGH_CONTRAST = b"""
window, box, notebook, scrolledwindow { background-color: #0b0d12; color: #ffffff; font-size: 18px; }
entry, combobox, spinbutton, treeview { background-color: #141821; color: #ffeb3b; font-size: 18px; }
button { background: #1f2636; color: #ffffff; border: 2px solid #ffeb3b; padding: 11px 16px; border-radius: 10px; font-size: 16px; font-weight: 700; }
button.suggested-action { background: #ffeb3b; color: #000000; }
label { color: #ffffff; font-size: 17px; }
.big-title { font-size: 22px; font-weight: 800; color: #ffeb3b; }
"""

COLORS = {
    "Royal Blue": (0.18, 0.48, 0.92),
    "Bright Red": (0.88, 0.22, 0.22),
    "Emerald Green": (0.16, 0.68, 0.34),
    "Sunny Gold": (0.94, 0.72, 0.14),
    "Clean White": (0.92, 0.94, 0.97),
    "Charcoal": (0.28, 0.32, 0.38),
}

def _unit_box():
    v = [(-0.5,-0.5,-0.5),(0.5,-0.5,-0.5),(0.5,0.5,-0.5),(-0.5,0.5,-0.5),
         (-0.5,-0.5,0.5),(0.5,-0.5,0.5),(0.5,0.5,0.5),(-0.5,0.5,0.5)]
    f = [(0,3,2),(0,2,1),(4,5,6),(4,6,7),(0,1,5),(0,5,4),
         (2,3,7),(2,7,6),(1,2,6),(1,6,5),(3,0,4),(3,4,7)]
    return v, f

def _unit_pyramid():
    v = [(-0.5,-0.5,-0.5),(0.5,-0.5,-0.5),(0.5,0.5,-0.5),(-0.5,0.5,-0.5),(0.0,0.0,0.5)]
    f = [(0,3,2),(0,2,1),(0,1,4),(1,2,4),(2,3,4),(3,0,4)]
    return v, f

def _unit_cylinder(seg=24):
    v = [(0.0,0.0,-0.5),(0.0,0.0,0.5)]
    for i in range(seg):
        a = 2.0 * math.pi * i / seg
        v.append((0.5 * math.cos(a), 0.5 * math.sin(a), -0.5))
        v.append((0.5 * math.cos(a), 0.5 * math.sin(a), 0.5))
    f = []
    for i in range(seg):
        b0 = 2 + i * 2; t0 = b0 + 1
        b1 = 2 + ((i + 1) % seg) * 2; t1 = b1 + 1
        f.append((0, b1, b0)); f.append((1, t0, t1))
        f.append((b0, b1, t1)); f.append((b0, t1, t0))
    return v, f

def _unit_cone(seg=24):
    v = [(0.0,0.0,-0.5),(0.0,0.0,0.5)]
    for i in range(seg):
        a = 2.0 * math.pi * i / seg
        v.append((0.5 * math.cos(a), 0.5 * math.sin(a), -0.5))
    f = []
    for i in range(seg):
        b0 = 2 + i; b1 = 2 + ((i + 1) % seg)
        f.append((0, b1, b0)); f.append((b0, b1, 1))
    return v, f

def _unit_ball(rings=12, seg=20):
    v = [(0.0,0.0,-0.5)]
    for r in range(1, rings):
        phi = -math.pi/2 + math.pi * r / rings
        cz, cr = 0.5 * math.sin(phi), 0.5 * math.cos(phi)
        for s in range(seg):
            th = 2.0 * math.pi * s / seg
            v.append((cr * math.cos(th), cr * math.sin(th), cz))
    v.append((0.0,0.0,0.5))
    top = len(v) - 1
    f = []
    for s in range(seg):
        s1 = (s + 1) % seg
        f.append((0, 1 + s1, 1 + s))
        last_ring = 1 + (rings - 2) * seg
        f.append((top, last_ring + s, last_ring + s1))
    for r in range(rings - 2):
        r0 = 1 + r * seg; r1 = r0 + seg
        for s in range(seg):
            s1 = (s + 1) % seg
            f.append((r0 + s, r0 + s1, r1 + s1))
            f.append((r0 + s, r1 + s1, r1 + s))
    return v, f

BASE_MESHES = {
    "Box": _unit_box(),
    "Cylinder": _unit_cylinder(),
    "Ball": _unit_ball(),
    "Cone": _unit_cone(),
    "Pyramid": _unit_pyramid(),
}

FONT_5X7 = {
    "A":["01110","10001","10001","11111","10001","10001","10001"],
    "B":["11110","10001","10001","11110","10001","10001","11110"],
    "C":["01111","10000","10000","10000","10000","10000","01111"],
    "D":["11110","10001","10001","10001","10001","10001","11110"],
    "E":["11111","10000","10000","11110","10000","10000","11111"],
    "F":["11111","10000","10000","11110","10000","10000","10000"],
    "G":["01111","10000","10000","10111","10001","10001","01111"],
    "H":["10001","10001","10001","11111","10001","10001","10001"],
    "I":["11111","00100","00100","00100","00100","00100","11111"],
    "J":["00111","00010","00010","00010","10010","10010","01100"],
    "K":["10001","10010","10100","11000","10100","10010","10001"],
    "L":["10000","10000","10000","10000","10000","10000","11111"],
    "M":["10001","11011","10101","10101","10001","10001","10001"],
    "N":["10001","11001","10101","10011","10001","10001","10001"],
    "O":["01110","10001","10001","10001","10001","10001","01110"],
    "P":["11110","10001","10001","11110","10000","10000","10000"],
    "Q":["01110","10001","10001","10001","10101","10010","01101"],
    "R":["11110","10001","10001","11110","10100","10010","10001"],
    "S":["01111","10000","10000","01110","00001","00001","11110"],
    "T":["11111","00100","00100","00100","00100","00100","00100"],
    "U":["10001","10001","10001","10001","10001","10001","01110"],
    "V":["10001","10001","10001","10001","10001","01010","00100"],
    "W":["10001","10001","10001","10101","10101","11011","10001"],
    "X":["10001","10001","01010","00100","01010","10001","10001"],
    "Y":["10001","10001","01010","00100","00100","00100","00100"],
    "Z":["11111","00001","00010","00100","01000","10000","11111"],
    "0":["01110","10001","10011","10101","11001","10001","01110"],
    "1":["00100","01100","00100","00100","00100","00100","01110"],
    "2":["01110","10001","00001","00110","01000","10000","11111"],
    "3":["11110","00001","00001","01110","00001","00001","11110"],
    "4":["00010","00110","01010","10010","11111","00010","00010"],
    "5":["11111","10000","11110","00001","00001","10001","01110"],
    "6":["01110","10000","11110","10001","10001","10001","01110"],
    "7":["11111","00001","00010","00100","01000","01000","01000"],
    "8":["01110","10001","10001","01110","10001","10001","01110"],
    "9":["01110","10001","10001","01111","00001","00001","01110"],
    "-":["00000","00000","00000","11111","00000","00000","00000"],
    "!":["00100","00100","00100","00100","00100","00000","00100"],
    " ":["00000","00000","00000","00000","00000","00000","00000"],
}

def transform_part(part):
    bv, bf = BASE_MESHES[part["shape"]]
    sx, sy, sz = part["w"], part["d"], part["h"]
    px, py, pz = part["x"], part["y"], part["z"]
    ang = math.radians(part.get("rot", 0.0))
    ca, sa = math.cos(ang), math.sin(ang)
    out_v = []
    for vx, vy, vz in bv:
        x0, y0, z0 = vx * sx, vy * sy, (vz + 0.5) * sz
        xr = x0 * ca - y0 * sa + px
        yr = x0 * sa + y0 * ca + py
        zr = z0 + pz
        out_v.append((xr, yr, zr))
    return out_v, bf

def build_nameplate_parts(text, keychain=True):
    clean = "".join(ch if ch in FONT_5X7 else " " for ch in (text or "BOB").upper())[:14] or "BOB"
    vox = 2.4
    char_w = 6 * vox
    total_w = max(36.0, len(clean) * char_w + 14.0 + (10.0 if keychain else 0.0))
    base_d = 7 * vox + 10.0
    base_h = 3.0
    parts = [{"name": "Sign Baseplate", "shape": "Box", "w": total_w, "d": base_d, "h": base_h,
              "x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0, "color": "Royal Blue"}]
    if keychain:
        parts.append({"name": "Keychain Loop", "shape": "Cylinder", "w": 9.0, "d": 9.0, "h": base_h,
                      "x": -total_w / 2.0 - 2.0, "y": 0.0, "z": 0.0, "rot": 0.0, "color": "Sunny Gold"})
    start_x = -((len(clean) * char_w - vox) / 2.0) + (4.0 if keychain else 0.0)
    for ci, ch in enumerate(clean):
        grid = FONT_5X7[ch]
        for r in range(7):
            for c in range(5):
                if grid[r][c] == "1":
                    lx = start_x + ci * char_w + c * vox
                    ly = (3 - r) * vox
                    parts.append({"name": f"Letter_{ch}", "shape": "Box", "w": vox * 1.02, "d": vox * 1.02, "h": 2.4,
                                  "x": lx, "y": ly, "z": base_h, "rot": 0.0, "color": "Clean White"})
    return parts

def export_stl(path, parts):
    tris = []
    for p in parts:
        verts, faces = transform_part(p)
        for i0, i1, i2 in faces:
            v0, v1, v2 = verts[i0], verts[i1], verts[i2]
            ux, uy, uz = v1[0]-v0[0], v1[1]-v0[1], v1[2]-v0[2]
            vx, vy, vz = v2[0]-v0[0], v2[1]-v0[1], v2[2]-v0[2]
            nx, ny, nz = uy*vz - uz*vy, uz*vx - ux*vz, ux*vy - uy*vx
            ln = math.hypot(nx, ny, nz) or 1.0
            tris.append(((nx/ln, ny/ln, nz/ln), v0, v1, v2))
    with open(path, "wb") as f:
        f.write(b"QuickNSimple3D Binary STL".ljust(80, b"\0"))
        f.write(struct.pack("<I", len(tris)))
        for n, v0, v1, v2 in tris:
            f.write(struct.pack("<12fH", *n, *v0, *v1, *v2, 0))

def export_obj(path, parts):
    lines = ["# QuickNSimple3D OBJ Export"]
    v_off = 1
    for p in parts:
        verts, faces = transform_part(p)
        for vx, vy, vz in verts:
            lines.append(f"v {vx:.4f} {vy:.4f} {vz:.4f}")
        for i0, i1, i2 in faces:
            lines.append(f"f {v_off+i0} {v_off+i1} {v_off+i2}")
        v_off += len(verts)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

class QuickNSimple3D(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="QuickNSimple3D v1.1 — Easy 3D Builder & 3D-Printer STL Maker")
        _hb = Gtk.HeaderBar(show_close_button=True)
        _hb.set_decoration_layout("menu:minimize,maximize,close")
        _hb.set_title("QuickNSimple3D v1.1 — Easy 3D Builder & 3D-Printer STL Maker")
        self.set_titlebar(_hb)
        self.set_default_size(1140, 750)
        self.high_contrast = False
        self.speech_proc = None
        self.yaw = -0.65
        self.pitch = 0.52
        self.zoom = 4.2
        self.drag_pt = None
        self.updating_ui = False

        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(CSS_NORMAL)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.parts = [
            {"name": "Base Block", "shape": "Box", "w": 40.0, "d": 40.0, "h": 12.0, "x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0, "color": "Royal Blue"},
            {"name": "Top Dome", "shape": "Ball", "w": 24.0, "d": 24.0, "h": 24.0, "x": 0.0, "y": 0.0, "z": 12.0, "rot": 0.0, "color": "Sunny Gold"},
        ]
        self.sel_idx = 0
        self._build_ui()
        self._refresh_part_list()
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
        if not self.parts:
            self._speak_text("The 3D build plate is empty. Click Box, Cylinder, Ball, Cone, Pyramid, or 3D Nameplate at the top to add a part.")
            return
        p = self.parts[self.sel_idx]
        self._speak_text(f"Selected part: {p['name']}, {p['shape']}. Width {int(p['w'])} millimeters, Depth {int(p['d'])} millimeters, Height {int(p['h'])} millimeters. Total parts on build plate: {len(self.parts)}.")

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
        brand = Gtk.Label(label="QuickNSimple3D")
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

        builder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        builder.set_margin_top(8); builder.set_margin_bottom(8); builder.set_margin_start(8); builder.set_margin_end(8)

        add_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for shp in ("Box", "Cylinder", "Ball", "Cone", "Pyramid"):
            b = Gtk.Button(label=f"+ {shp}")
            b.connect("clicked", lambda _w, s=shp: self._add_shape(s))
            add_bar.pack_start(b, False, False, 0)

        np_b = Gtk.Button(label="🏷 3D Nameplate / Keychain...")
        np_b.get_style_context().add_class("suggested-action")
        np_b.connect("clicked", self._on_nameplate_dlg)
        add_bar.pack_start(np_b, False, False, 4)

        clr_b = Gtk.Button(label="Clear Plate")
        clr_b.connect("clicked", self._on_clear_plate)
        add_bar.pack_end(clr_b, False, False, 0)

        icon_b = Gtk.Button(label="🖼 Save 3D Icon (PNG)")
        icon_b.connect("clicked", self._on_export_icon)
        add_bar.pack_end(icon_b, False, False, 0)

        obj_b = Gtk.Button(label="Save .OBJ")
        obj_b.connect("clicked", lambda _w: self._on_export("obj"))
        add_bar.pack_end(obj_b, False, False, 0)

        stl_b = Gtk.Button(label="🖨 Export 3D Printer .STL")
        stl_b.get_style_context().add_class("suggested-action")
        stl_b.connect("clicked", lambda _w: self._on_export("stl"))
        add_bar.pack_end(stl_b, False, False, 0)
        builder.pack_start(add_bar, False, False, 0)

        mid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.canvas = Gtk.DrawingArea()
        self.canvas.set_size_request(680, 480)
        self.canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.SCROLL_MASK)
        self.canvas.connect("draw", self._on_draw_3d)
        self.canvas.connect("button-press-event", self._on_3d_press)
        self.canvas.connect("motion-notify-event", self._on_3d_motion)
        self.canvas.connect("scroll-event", self._on_3d_scroll)
        mid.pack_start(self.canvas, True, True, 0)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        panel.set_size_request(340, -1)

        p_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.part_cb = Gtk.ComboBoxText()
        self.part_cb.connect("changed", self._on_select_part)
        p_row.pack_start(self.part_cb, True, True, 0)
        del_b = Gtk.Button(label="Delete Part")
        del_b.connect("clicked", self._on_delete_part)
        p_row.pack_start(del_b, False, False, 0)
        panel.pack_start(p_row, False, False, 0)

        self.sliders = {}
        for key, title, lo, hi, step in (
            ("w", "Width Left-Right (mm)", 2, 180, 1),
            ("d", "Depth Front-Back (mm)", 2, 180, 1),
            ("h", "Height Tall (mm)", 1, 180, 1),
            ("x", "Move Left / Right (mm)", -90, 90, 1),
            ("y", "Move Forward / Back (mm)", -90, 90, 1),
            ("z", "Height Off Bed (mm)", 0, 140, 1),
            ("rot", "Spin Around (degrees)", 0, 360, 5),
        ):
            panel.pack_start(Gtk.Label(label=title, xalign=0), False, False, 0)
            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
            sc.set_value_pos(Gtk.PositionType.RIGHT)
            sc.connect("value-changed", lambda w, k=key: self._on_slider(k, w.get_value()))
            self.sliders[key] = sc
            panel.pack_start(sc, False, False, 0)

        panel.pack_start(Gtk.Label(label="Part Color:", xalign=0), False, False, 0)
        self.color_cb = Gtk.ComboBoxText()
        for cname in COLORS:
            self.color_cb.append(cname, cname)
        self.color_cb.connect("changed", self._on_color_chg)
        panel.pack_start(self.color_cb, False, False, 0)

        mid.pack_start(panel, False, False, 0)
        builder.pack_start(mid, True, True, 0)

        self.status_lbl = Gtk.Label(label="Drag mouse on 3D view to spin camera  •  Scroll wheel to zoom  •  Adjust sizes in mm on the right.", xalign=0)
        self.status_lbl.get_style_context().add_class("status-bar")
        builder.pack_start(self.status_lbl, False, False, 0)
        nb.append_page(builder, Gtk.Label(label="1. Easy 3D Builder"))

        sw = Gtk.ScrolledWindow()
        glbl = Gtk.Label(xalign=0, yalign=0)
        glbl.set_line_wrap(True); glbl.set_selectable(True)
        glbl.set_margin_top(16); glbl.set_margin_start(16); glbl.set_margin_end(16)
        glbl.set_markup(
            "<b>QuickNSimple3D — Plain-English Guide for Everyone</b>\n\n"
            "<b>1. Build Like Wooden Blocks (Zero Blender Hotkeys):</b>\n"
            "• Click <b>+ Box</b>, <b>+ Cylinder</b>, <b>+ Ball</b>, <b>+ Cone</b>, or <b>+ Pyramid</b> at the top to place a solid 3D shape onto the build plate.\n\n"
            "<b>2. Make a Custom 3D Nameplate or Keychain in Seconds:</b>\n"
            "• Click <b>🏷 3D Nameplate / Keychain...</b>, type any name or word, and QuickNSimple3D automatically builds a solid baseplate with raised 3D block letters ready to 3D print.\n\n"
            "<b>3. Exact Millimeter (mm) Sizes:</b>\n"
            "• Pick any part on the right and slide <b>Width</b>, <b>Depth</b>, <b>Height</b>, or <b>Move</b>—every number is in real millimeters so what you see is the exact size that prints.\n\n"
            "<b>4. Spin the Camera &amp; Export for Any 3D Printer:</b>\n"
            "• Drag your mouse across the 3D window to look around from any angle, then click <b>🖨 Export 3D Printer .STL</b> to open in Cura, PrusaSlicer, Bambu Studio, or Blender."
        )
        sw.add(glbl)
        nb.append_page(sw, Gtk.Label(label="2. Beginner Guide"))

    def _refresh_part_list(self):
        self.updating_ui = True
        self.part_cb.remove_all()
        for i, p in enumerate(self.parts):
            self.part_cb.append(str(i), f"{i+1}. {p['name']} ({p['shape']})")
        if self.parts:
            self.sel_idx = max(0, min(self.sel_idx, len(self.parts) - 1))
            self.part_cb.set_active(self.sel_idx)
            p = self.parts[self.sel_idx]
            for k, sc in self.sliders.items():
                sc.set_value(p.get(k, 0.0))
            self.color_cb.set_active_id(p.get("color", "Royal Blue"))
        self.updating_ui = False
        self.canvas.queue_draw()

    def _on_select_part(self, cb):
        if self.updating_ui or cb.get_active_id() is None:
            return
        self.sel_idx = int(cb.get_active_id())
        self._refresh_part_list()

    def _on_slider(self, key, val):
        if self.updating_ui or not self.parts:
            return
        self.parts[self.sel_idx][key] = float(val)
        self.canvas.queue_draw()

    def _on_color_chg(self, cb):
        if self.updating_ui or not self.parts or not cb.get_active_id():
            return
        self.parts[self.sel_idx]["color"] = cb.get_active_id()
        self.canvas.queue_draw()

    def _add_shape(self, shape):
        top_z = max((p["z"] + p["h"] for p in self.parts), default=0.0)
        self.parts.append({"name": f"{shape} {len(self.parts)+1}", "shape": shape, "w": 24.0, "d": 24.0, "h": 20.0, "x": 0.0, "y": 0.0, "z": min(top_z, 80.0), "rot": 0.0, "color": "Emerald Green"})
        self.sel_idx = len(self.parts) - 1
        self._refresh_part_list()

    def _on_delete_part(self, _b):
        if self.parts:
            self.parts.pop(self.sel_idx)
            self.sel_idx = max(0, self.sel_idx - 1)
            self._refresh_part_list()

    def _on_clear_plate(self, _b):
        self.parts = []
        self.sel_idx = 0
        self._refresh_part_list()

    def _on_nameplate_dlg(self, _b):
        dlg = Gtk.Dialog(title="3D Nameplate / Keychain Maker", transient_for=self, modal=True)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Build 3D Sign", Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_spacing(8); box.set_margin_top(12); box.set_margin_bottom(12); box.set_margin_start(14); box.set_margin_end(14)
        ent = Gtk.Entry(); ent.set_text("BOB"); ent.set_max_length(14)
        kc = Gtk.CheckButton(label="Include Keychain Loop on Left Side"); kc.set_active(True)
        box.add(Gtk.Label(label="Name or Word (up to 14 letters/numbers):", xalign=0)); box.add(ent); box.add(kc)
        dlg.show_all()
        if dlg.run() == Gtk.ResponseType.OK:
            self.parts = build_nameplate_parts(ent.get_text(), kc.get_active())
            self.sel_idx = 0
            self.yaw, self.pitch, self.zoom = -0.35, 0.72, 3.8
            self._refresh_part_list()
        dlg.destroy()

    def _on_3d_press(self, _w, ev):
        self.drag_pt = (ev.x, ev.y)

    def _on_3d_motion(self, _w, ev):
        if self.drag_pt and (ev.state & Gdk.ModifierType.BUTTON1_MASK):
            dx, dy = ev.x - self.drag_pt[0], ev.y - self.drag_pt[1]
            self.yaw += dx * 0.01
            self.pitch = max(0.08, min(1.48, self.pitch + dy * 0.01))
            self.drag_pt = (ev.x, ev.y)
            self.canvas.queue_draw()

    def _on_3d_scroll(self, _w, ev):
        if ev.direction == Gdk.ScrollDirection.UP:
            self.zoom = min(10.0, self.zoom * 1.12)
        elif ev.direction == Gdk.ScrollDirection.DOWN:
            self.zoom = max(1.2, self.zoom * 0.88)
        self.canvas.queue_draw()

    def _proj(self, x, y, z, cx, cy):
        cyaw, syaw = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        x1 = x * cyaw - y * syaw
        y1 = x * syaw + y * cyaw
        y2 = y1 * cp - z * sp
        z2 = y1 * sp + z * cp
        persp = 320.0 / max(120.0, 320.0 + y2)
        return cx + x1 * self.zoom * persp, cy - z2 * self.zoom * persp, y2

    def _render_scene(self, cr, w, h, transparent_bg=False, show_grid=True, highlight_sel=True, custom_zoom=None):
        cx, cy = w * 0.5, h * 0.56
        if not transparent_bg:
            cr.set_source_rgb(0.11, 0.14, 0.20)
            cr.paint()
        if show_grid:
            cr.set_line_width(1.0)
            for g in range(-80, 81, 20):
                cr.set_source_rgba(0.45, 0.58, 0.78, 0.35 if g != 0 else 0.75)
                p0 = self._proj(g, -80, 0, cx, cy); p1 = self._proj(g, 80, 0, cx, cy)
                cr.move_to(p0[0], p0[1]); cr.line_to(p1[0], p1[1]); cr.stroke()
                q0 = self._proj(-80, g, 0, cx, cy); q1 = self._proj(80, g, 0, cx, cy)
                cr.move_to(q0[0], q0[1]); cr.line_to(q1[0], q1[1]); cr.stroke()

        old_z = self.zoom
        if custom_zoom is not None:
            self.zoom = custom_zoom
        render_tris = []
        lx, ly, lz = 0.45, -0.55, 0.70
        for pi, p in enumerate(self.parts):
            verts, faces = transform_part(p)
            pverts = [self._proj(vx, vy, vz, cx, cy) for vx, vy, vz in verts]
            base_rgb = COLORS.get(p.get("color", "Royal Blue"), (0.2, 0.5, 0.9))
            sel_boost = 1.15 if (highlight_sel and pi == self.sel_idx) else 1.0
            for i0, i1, i2 in faces:
                v0, v1, v2 = verts[i0], verts[i1], verts[i2]
                ux, uy, uz = v1[0]-v0[0], v1[1]-v0[1], v1[2]-v0[2]
                vx, vy, vz = v2[0]-v0[0], v2[1]-v0[1], v2[2]-v0[2]
                nx, ny, nz = uy*vz - uz*vy, uz*vx - ux*vz, ux*vy - uy*vx
                ln = math.hypot(nx, ny, nz) or 1.0
                shade = max(0.32, min(1.05, 0.52 + 0.50 * ((nx*lx + ny*ly + nz*lz) / ln))) * sel_boost
                depth = (pverts[i0][2] + pverts[i1][2] + pverts[i2][2]) / 3.0
                render_tris.append((depth, pverts[i0], pverts[i1], pverts[i2], (min(1.0, base_rgb[0]*shade), min(1.0, base_rgb[1]*shade), min(1.0, base_rgb[2]*shade))))

        render_tris.sort(key=lambda t: t[0], reverse=True)
        for _d, a, b, c, col in render_tris:
            cr.set_source_rgb(*col)
            cr.move_to(a[0], a[1]); cr.line_to(b[0], b[1]); cr.line_to(c[0], c[1]); cr.close_path()
            cr.fill_preserve()
            cr.set_source_rgba(0.05, 0.08, 0.12, 0.25)
            cr.set_line_width(0.6)
            cr.stroke()
        self.zoom = old_z

    def _on_draw_3d(self, widget, cr):
        alloc = widget.get_allocation()
        self._render_scene(cr, alloc.width, alloc.height)

    def _on_export_icon(self, _b):
        if not self.parts:
            self._info("Build Plate Empty", "Add at least one 3D shape or Nameplate before saving an icon.")
            return
        icon_dir = os.path.expanduser("~/Pictures/QuickNSimple3D_Icons")
        os.makedirs(icon_dir, exist_ok=True)
        dlg = Gtk.FileChooserDialog(title="Save Transparent 3D Desktop Icon (.png)", parent=self, action=Gtk.FileChooserAction.SAVE)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dlg.set_current_folder(icon_dir)
        dlg.set_current_name(f"3D_Icon_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            if not p.lower().endswith(".png"):
                p += ".png"
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 512, 512)
            cr = cairo.Context(surf)
            self._render_scene(cr, 512, 512, transparent_bg=True, show_grid=False, highlight_sel=False, custom_zoom=self.zoom * 0.95)
            surf.write_to_png(p)
            self._info("3D Icon Saved!", f"Saved 512x512 transparent 3D PNG icon to:\n{p}")
        dlg.destroy()

    def _on_export(self, ext):
        if not self.parts:
            self._info("Build Plate Empty", "Add at least one 3D shape or Nameplate before exporting.")
            return
        dlg = Gtk.FileChooserDialog(title=f"Save 3D Model (.{ext})", parent=self, action=Gtk.FileChooserAction.SAVE)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dlg.set_current_folder(SAVE_DIR)
        dlg.set_current_name(f"My_3D_Model_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}")
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            if not p.lower().endswith(f".{ext}"):
                p += f".{ext}"
            if ext == "stl":
                export_stl(p, self.parts)
            else:
                export_obj(p, self.parts)
            self._info("3D Model Exported!", f"Saved ready-to-print .{ext.upper()} file to:\n{p}")
        dlg.destroy()

class QuickNSimple3DApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.bbosak.QuickNSimple3D", flags=Gio.ApplicationFlags.NON_UNIQUE)
    def do_activate(self):
        (self.get_active_window() or QuickNSimple3D(self)).present()

if __name__ == "__main__":
    QuickNSimple3DApp().run(None)
