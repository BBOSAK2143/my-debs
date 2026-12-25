#!/usr/bin/env python3
import sys
import os, sys, json, shutil, subprocess, zipfile, xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from datetime import datetime
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio, Pango, GdkPixbuf
import cairo

APP_DIR = os.path.expanduser("~/Documents/QuickNSimpleOffice")
os.makedirs(APP_DIR, exist_ok=True)

CSS_NORMAL = b"""
.big-title { font-size: 18px; font-weight: 700; }
.total-bar { font-size: 16px; font-weight: 700; padding: 8px; }
textview, entry, treeview { font-size: 15px; }
"""

CSS_HIGH_CONTRAST = b"""
window, box, notebook, scrolledwindow { background-color: #0b0d12; color: #ffffff; font-size: 18px; }
textview, textview text, entry, treeview { background-color: #141821; color: #ffeb3b; font-size: 19px; }
button.suggested-action { background: #ffeb3b; color: #000000; }
label { color: #ffffff; font-size: 17px; }
.big-title { font-size: 22px; font-weight: 800; color: #ffeb3b; }
.total-bar { font-size: 20px; font-weight: 800; padding: 10px; background: #1f2636; color: #ffeb3b; border: 2px solid #ffeb3b; }
"""

def read_any_text_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        with zipfile.ZipFile(path, "r") as z:
            root = ET.fromstring(z.read("word/document.xml"))
            return "\n".join("".join(t.text for t in p.iter("{http://openxmlformats.org}t") if t.text) for p in root.iter("{http://openxmlformats.org}p"))
    if ext == ".odt":
        with zipfile.ZipFile(path, "r") as z:
            root = ET.fromstring(z.read("content.xml"))
            return "\n".join("".join(p.itertext()) for p in root.iter("{urn:oasis:names:tc:opendocument:xmlns:text:1.0}p"))
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()

def export_docx(path, text):
    paras = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(ln)}</w:t></w:r></w:p>' for ln in text.splitlines()) or "<w:p/>"
    doc_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://openxmlformats.org"><w:body>{paras}</w:body></w:document>'
    ct_xml = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://openxmlformats.org"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
    rels_xml = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://openxmlformats.org"><Relationship Id="rId1" Type="http://openxmlformats.org" Target="word/document.xml"/></Relationships>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct_xml)
        z.writestr("_rels/.rels", rels_xml)
        z.writestr("word/document.xml", doc_xml)

def export_odt(path, text):
    paras = "".join(f"<text:p>{escape(ln)}</text:p>" for ln in text.splitlines()) or "<text:p/>"
    content_xml = f'<?xml version="1.0" encoding="UTF-8"?><office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"><office:body><office:text>{paras}</office:text></office:body></office:document-content>'
    manifest_xml = '<?xml version="1.0" encoding="UTF-8"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", content_xml)
        z.writestr("META-INF/manifest.xml", manifest_xml)

def export_xlsx(path, rows):
    all_rows = [("Item / Description", "Amount", "Notes")] + list(rows)
    xml_rows = []
    for r_idx, r in enumerate(all_rows, 1):
        cells = []
        for c_idx, val in enumerate(r):
            ref = f"{chr(65 + c_idx)}{r_idx}"
            clean_num = str(val).replace("$", "").replace(",", "").strip()
            try:
                if r_idx > 1 and c_idx == 1 and clean_num != "":
                    cells.append(f'<c r="{ref}"><v>{float(clean_num)}</v></c>')
                    continue
            except ValueError:
                pass
            cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>')
        xml_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    tot_r = len(all_rows) + 1
    xml_rows.append(f'<row r="{tot_r}"><c r="A{tot_r}" t="inlineStr"><is><t>Total</t></is></c><c r="B{tot_r}"><f>SUM(B2:B{tot_r-1})</f></c></row>')
    sheet_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://openxmlformats.org"><sheetData>{"".join(xml_rows)}</sheetData></worksheet>'
    wb_xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://openxmlformats.org" xmlns:r="http://openxmlformats.org"><sheets><sheet name="List_Budget" sheetId="1" r:id="rId1"/></sheets></workbook>'
    wb_rels = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://openxmlformats.org"><Relationship Id="rId1" Type="http://openxmlformats.org" Target="worksheets/sheet1.xml"/></Relationships>'
    rels = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://openxmlformats.org"><Relationship Id="rId1" Type="http://openxmlformats.org" Target="xl/workbook.xml"/></Relationships>'
    ct = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://openxmlformats.org"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", wb_xml)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)

def export_ods(path, rows):
    all_rows = [("Item / Description", "Amount", "Notes")] + list(rows)
    t_rows = []
    for r_idx, r in enumerate(all_rows):
        cells = []
        for c_idx, val in enumerate(r):
            clean_num = str(val).replace("$", "").replace(",", "").strip()
            try:
                if r_idx > 0 and c_idx == 1 and clean_num != "":
                    fval = float(clean_num)
                    cells.append(f'<table:table-cell office:value-type="float" office:value="{fval}"><text:p>{fval}</text:p></table:table-cell>')
                    continue
            except ValueError:
                pass
            cells.append(f'<table:table-cell office:value-type="string"><text:p>{escape(str(val))}</text:p></table:table-cell>')
        t_rows.append(f'<table:table-row>{"".join(cells)}</table:table-row>')
    content_xml = f'<?xml version="1.0" encoding="UTF-8"?><office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"><office:body><office:spreadsheet><table:table table:name="List_Budget">{"".join(t_rows)}</table:table></office:spreadsheet></office:body></office:document-content>'
    manifest_xml = '<?xml version="1.0" encoding="UTF-8"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", content_xml)
        z.writestr("META-INF/manifest.xml", manifest_xml)

def export_pptx(path, slides):
    slides = slides or [{"title": "Slide 1", "body": ""}]
    ct_ov = ['<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>']
    prs_rels, sld_ids = [], []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for i, sl in enumerate(slides, 1):
            ct_ov.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
            prs_rels.append(f'<Relationship Id="rId{i}" Type="http://openxmlformats.org" Target="slides/slide{i}.xml"/>')
            sld_ids.append(f'<p:sldId id="{255+i}" r:id="rId{i}"/>')
            bps = "".join(f'<a:p><a:r><a:rPr lang="en-US" sz="2200"/><a:t>• {escape(ln)}</a:t></a:r></a:p>' for ln in sl.get("body", "").splitlines() if ln.strip()) or '<a:p/>'
            sld_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld xmlns:a="http://openxmlformats.org" xmlns:r="http://openxmlformats.org" xmlns:p="http://openxmlformats.org"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/><p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="600000" y="400000"/><a:ext cx="7900000" cy="900000"/></a:xfrm></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="3600" b="1"/><a:t>{escape(sl.get("title",""))}</a:t></a:r></a:p></p:txBody></p:sp><p:sp><p:nvSpPr><p:cNvPr id="3" name="Body"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="600000" y="1500000"/><a:ext cx="7900000" cy="4600000"/></a:xfrm></p:spPr><p:txBody><a:bodyPr/>{bps}</p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
            z.writestr(f"ppt/slides/slide{i}.xml", sld_xml)
        z.writestr("ppt/presentation.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:presentation xmlns:a="http://openxmlformats.org" xmlns:r="http://openxmlformats.org" xmlns:p="http://openxmlformats.org"><p:sldIdLst>{"".join(sld_ids)}</p:sldIdLst><p:sldSz cx="9144000" cy="6858000" type="screen4x3"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
        z.writestr("ppt/_rels/presentation.xml.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://openxmlformats.org">{"".join(prs_rels)}</Relationships>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://openxmlformats.org"><Relationship Id="rId1" Type="http://openxmlformats.org" Target="ppt/presentation.xml"/></Relationships>')
        z.writestr("[Content_Types].xml", f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://openxmlformats.org"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{"".join(ct_ov)}</Types>')

def export_odp(path, slides):
    slides = slides or [{"title": "Slide 1", "body": ""}]
    pages = []
    for i, sl in enumerate(slides, 1):
        ps = "".join(f"<text:p>• {escape(ln)}</text:p>" for ln in sl.get("body", "").splitlines() if ln.strip()) or "<text:p/>"
        pages.append(f'<draw:page draw:name="Slide{i}"><draw:frame svg:x="2cm" svg:y="1.5cm" svg:width="24cm" svg:height="3cm"><draw:text-box><text:p>{escape(sl.get("title",""))}</text:p></draw:text-box></draw:frame><draw:frame svg:x="2cm" svg:y="5cm" svg:width="24cm" svg:height="13cm"><draw:text-box>{ps}</draw:text-box></draw:frame></draw:page>')
    content_xml = f'<?xml version="1.0" encoding="UTF-8"?><office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" office:version="1.2"><office:body><office:presentation>{"".join(pages)}</office:presentation></office:body></office:document-content>'
    manifest_xml = '<?xml version="1.0" encoding="UTF-8"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.presentation"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.presentation", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", content_xml)
        z.writestr("META-INF/manifest.xml", manifest_xml)

class SlideShowWindow(Gtk.Window):
    def __init__(self, slides):
        super().__init__(title="QuickNSimpleOffice — Presentation")
        self.slides = slides or [{"title": "Empty Presentation", "body": "", "image": ""}]
        self.idx = 0
        self.fullscreen()
        self.connect("key-press-event", self._on_key)
        self.da = Gtk.DrawingArea()
        self.da.connect("draw", self._on_draw)
        self.add(self.da)
        self.show_all()

    def _on_key(self, _w, ev):
        if ev.keyval in (Gdk.KEY_Escape, Gdk.KEY_q):
            self.destroy()
        elif ev.keyval in (Gdk.KEY_Right, Gdk.KEY_space, Gdk.KEY_Return, Gdk.KEY_Page_Down):
            if self.idx < len(self.slides) - 1:
                self.idx += 1
                self.da.queue_draw()
            else:
                self.destroy()
        elif ev.keyval in (Gdk.KEY_Left, Gdk.KEY_Page_Up):
            if self.idx > 0:
                self.idx -= 1
                self.da.queue_draw()

    def _on_draw(self, widget, cr):
        alloc = widget.get_allocation()
        w, h = alloc.width, alloc.height
        cr.set_source_rgb(0.09, 0.13, 0.21)
        cr.paint()
        sl = self.slides[self.idx]
        cr.set_source_rgb(0.18, 0.52, 0.96)
        cr.rectangle(0, 0, w, 14)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(max(32, int(h * 0.06)))
        cr.move_to(w * 0.07, h * 0.16)
        cr.show_text(sl.get("title", "")[:70])

        img_path = sl.get("image", "")
        if img_path and os.path.isfile(img_path):
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(img_path, int(w * 0.38), int(h * 0.58), True)
                Gdk.cairo_set_source_pixbuf(cr, pb, w * 0.56, h * 0.24)
                cr.paint()
            except Exception:
                pass

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        fs = max(22, int(h * 0.036))
        cr.set_font_size(fs)
        y = h * 0.28
        for raw_line in sl.get("body", "").splitlines():
            line = ("• " + raw_line.strip()) if raw_line.strip() else ""
            cr.move_to(w * 0.07, y)
            cr.show_text(line[:85])
            y += fs * 1.55
            if y > h * 0.88:
                break

        cr.set_source_rgb(0.7, 0.78, 0.9)
        cr.set_font_size(16)
        cr.move_to(w * 0.07, h * 0.95)
        cr.show_text(f"Slide {self.idx + 1} of {len(self.slides)}   |   Space / Right = Next   |   Left = Back   |   Esc = Exit")

class QuickNSimpleOffice(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="QuickNSimpleOffice v1.1 — Easy Office + MS & LibreOffice Export")
        _hb = Gtk.HeaderBar(show_close_button=True)
        _hb.set_decoration_layout("menu:minimize,maximize,close")
        _hb.set_title("QuickNSimpleOffice v1.1 — Easy Office + MS & LibreOffice Export")
        self.set_titlebar(_hb)
        self.set_default_size(1100, 730)
        self.high_contrast = False
        self.speech_proc = None

        self.css_provider = Gtk.CssProvider()
        self.css_provider.load_from_data(CSS_NORMAL)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.draw_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 980, 520)
        self._clear_canvas(redraw=False)
        self.draw_tool = "pen"
        self.draw_color = (0.10, 0.35, 0.85, 1.0)
        self.last_pt = None
        self.drag_start = None
        self.drag_cur = None

        self.slides = [
            {"title": "Welcome to My Presentation", "body": "Type your points below\nAdd a picture if you like\nSave for PowerPoint, LibreOffice, PDF, or Present Fullscreen!", "image": ""}
        ]
        self.cur_slide = 0

        self._build_ui()
        self._load_autosave()
        GLib.timeout_add_seconds(10, self._autosave_tick)
        self.show_all()

    def _speak_text(self, text):
        self._stop_speech()
        clean = " ".join((text or "").split()) or "There is no text on this screen yet."
        if shutil.which("spd-say"):
            self.speech_proc = subprocess.Popen(["spd-say", "-r", "-10", clean[:4000]])
        elif shutil.which("espeak-ng"):
            self.speech_proc = subprocess.Popen(["espeak-ng", "-s", "150", clean[:4000]])
        elif shutil.which("espeak"):
            self.speech_proc = subprocess.Popen(["espeak", "-s", "150", clean[:4000]])
        else:
            self._info("Read Aloud Ready", "Run: sudo apt install speech-dispatcher espeak-ng")

    def _stop_speech(self, _btn=None):
        if shutil.which("spd-say"):
            subprocess.run(["spd-say", "-C"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if self.speech_proc and self.speech_proc.poll() is None:
            self.speech_proc.terminate()
        self.speech_proc = None

    def _on_read_aloud(self, _btn):
        page = self.nb.get_current_page()
        if page == 0:
            buf = self.write_view.get_buffer()
            self._speak_text(buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True))
        elif page == 1:
            items = [f"{r[0]}: {r[1]}" for r in self.sheet_store if (r[0] or r[1])]
            self._speak_text(". ".join(items) + ". " + self.total_lbl.get_text())
        elif page == 2:
            self._sync_slide_from_ui()
            sl = self.slides[self.cur_slide]
            self._speak_text(f"Slide {self.cur_slide + 1}. {sl['title']}. {sl['body']}")
        elif page == 3:
            self._speak_text("Drawing Canvas. Pick Pen, Highlighter, Box, Circle, or Eraser at the top and draw with your mouse.")
        else:
            self._speak_text("PDF Helper and Beginner Guide. Combine PDFs, turn photos into a PDF, or read simple step-by-step help.")

    def _on_toggle_contrast(self, btn):
        self.high_contrast = btn.get_active()
        self.css_provider.load_from_data(CSS_HIGH_CONTRAST if self.high_contrast else CSS_NORMAL)

    def _info(self, title, msg):
        d = Gtk.MessageDialog(transient_for=self, modal=True,
                              message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK, text=title)
        d.format_secondary_text(msg)
        d.run()
        d.destroy()

    def _build_ui(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_margin_top(10); outer.set_margin_bottom(10)
        outer.set_margin_start(12); outer.set_margin_end(12)
        self.add(outer)

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        brand = Gtk.Label(label="QuickNSimpleOffice")
        brand.get_style_context().add_class("big-title")
        top_bar.pack_start(brand, False, False, 4)

        self.autosave_lbl = Gtk.Label(label="Auto-Save: Ready")
        top_bar.pack_start(self.autosave_lbl, False, False, 12)

        stop_btn = Gtk.Button(label="⏹ Stop Voice")
        stop_btn.connect("clicked", self._stop_speech)
        top_bar.pack_end(stop_btn, False, False, 0)

        read_btn = Gtk.Button(label="🔊 Read Aloud")
        read_btn.get_style_context().add_class("suggested-action")
        read_btn.connect("clicked", self._on_read_aloud)
        top_bar.pack_end(read_btn, False, False, 0)

        hc_btn = Gtk.ToggleButton(label="🔍 Big Text & High Contrast")
        hc_btn.connect("toggled", self._on_toggle_contrast)
        top_bar.pack_end(hc_btn, False, False, 0)

        outer.pack_start(top_bar, False, False, 0)

        self.nb = Gtk.Notebook()
        outer.pack_start(self.nb, True, True, 0)
        self.nb.append_page(self._build_write_tab(), Gtk.Label(label="1. Write"))
        self.nb.append_page(self._build_sheet_tab(), Gtk.Label(label="2. Lists & Budgets"))
        self.nb.append_page(self._build_slides_tab(), Gtk.Label(label="3. Slides"))
        self.nb.append_page(self._build_draw_tab(), Gtk.Label(label="4. Draw"))
        self.nb.append_page(self._build_pdf_help_tab(), Gtk.Label(label="5. PDF & Help"))

    def _build_write_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(10); box.set_margin_end(10)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl, cb, primary in (
            ("New", self._write_new, False),
            ("Open (.txt/.docx/.odt)", self._write_open, False),
            ("• Bullet", self._write_bullet, False),
            ("Date", self._write_date, False),
            ("Save Word (.docx)", lambda _w: self._write_save_fmt("docx"), False),
            ("Save LibreOffice (.odt)", lambda _w: self._write_save_fmt("odt"), False),
            ("Export PDF", self._write_export_pdf, True),
        ):
            b = Gtk.Button(label=lbl)
            if primary:
                b.get_style_context().add_class("suggested-action")
            b.connect("clicked", cb)
            bar.pack_start(b, False, False, 0)
        box.pack_start(bar, False, False, 0)

        self.write_view = Gtk.TextView()
        self.write_view.set_wrap_mode(Gtk.WrapMode.WORD)
        self.write_view.set_left_margin(16); self.write_view.set_right_margin(16)
        self.write_view.set_top_margin(14); self.write_view.set_bottom_margin(14)
        sw = Gtk.ScrolledWindow()
        sw.add(self.write_view)
        box.pack_start(sw, True, True, 0)
        return box

    def _write_new(self, _b):
        self.write_view.get_buffer().set_text("")

    def _write_bullet(self, _b):
        self.write_view.get_buffer().insert_at_cursor("\n• ")

    def _write_date(self, _b):
        self.write_view.get_buffer().insert_at_cursor(datetime.now().strftime("%B %d, %Y"))

    def _write_open(self, _b):
        dlg = Gtk.FileChooserDialog(title="Open Document (.txt, .docx, .odt)", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        dlg.set_current_folder(APP_DIR)
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            try:
                self.write_view.get_buffer().set_text(read_any_text_file(p))
            except Exception as e:
                self._info("Could Not Open File", str(e))
        dlg.destroy()

    def _write_save_fmt(self, ext):
        buf = self.write_view.get_buffer()
        txt = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
        dlg = Gtk.FileChooserDialog(title=f"Save as .{ext}", parent=self, action=Gtk.FileChooserAction.SAVE)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dlg.set_current_folder(APP_DIR)
        dlg.set_current_name(f"Document.{ext}")
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            if not p.lower().endswith(f".{ext}"):
                p += f".{ext}"
            if ext == "docx":
                export_docx(p, txt)
            else:
                export_odt(p, txt)
            self._info("Document Saved!", f"Saved compatible .{ext.upper()} file to:\n{p}")
        dlg.destroy()

    def _render_lines_to_pdf(self, pdf_path, title, lines):
        surf = cairo.PDFSurface(pdf_path, 612, 792)
        cr = cairo.Context(surf)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(18)
        cr.move_to(54, 64)
        cr.show_text(title[:65])
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(12)
        y = 98
        for raw in lines:
            chunks = [raw[i:i+82] for i in range(0, len(raw), 82)] or [""]
            for ch in chunks:
                if y > 740:
                    surf.show_page()
                    y = 60
                cr.move_to(54, y)
                cr.show_text(ch)
                y += 18
        surf.finish()

    def _write_export_pdf(self, _b):
        out = os.path.join(APP_DIR, f"Document_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")
        buf = self.write_view.get_buffer()
        txt = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
        self._render_lines_to_pdf(out, "QuickNSimpleOffice Document", txt.splitlines())
        self._info("PDF Created!", f"Saved clean PDF to:\n{out}")

    def _build_sheet_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(10); box.set_margin_end(10)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl, cb, primary in (
            ("+ Row", self._sheet_add_row, False),
            ("Remove Row", self._sheet_del_row, False),
            ("Budget Template", self._sheet_tpl_budget, False),
            ("Save Excel (.xlsx)", lambda _w: self._sheet_save_fmt("xlsx"), False),
            ("Save LibreOffice (.ods)", lambda _w: self._sheet_save_fmt("ods"), False),
            ("Export PDF", self._sheet_export_pdf, True),
        ):
            b = Gtk.Button(label=lbl)
            if primary:
                b.get_style_context().add_class("suggested-action")
            b.connect("clicked", cb)
            bar.pack_start(b, False, False, 0)
        box.pack_start(bar, False, False, 0)

        self.sheet_store = Gtk.ListStore(str, str, str)
        self.sheet_tree = Gtk.TreeView(model=self.sheet_store)
        for col_i, title in enumerate(("Item / Description (Click to Type)", "Amount / Price ($)", "Notes / Status")):
            r = Gtk.CellRendererText()
            r.set_property("editable", True)
            r.connect("edited", self._on_cell_edited, col_i)
            col = Gtk.TreeViewColumn(title, r, text=col_i)
            col.set_resizable(True)
            col.set_min_width(240 if col_i == 0 else 180)
            self.sheet_tree.append_column(col)

        sw = Gtk.ScrolledWindow()
        sw.add(self.sheet_tree)
        box.pack_start(sw, True, True, 0)

        self.total_lbl = Gtk.Label(label="Automatic Total: $0.00   (0 items)")
        self.total_lbl.get_style_context().add_class("total-bar")
        box.pack_start(self.total_lbl, False, False, 0)
        self._sheet_tpl_budget(None)
        return box

    def _on_cell_edited(self, _r, path, new_text, col_i):
        self.sheet_store[path][col_i] = new_text
        self._recalc_total()

    def _recalc_total(self):
        total = 0.0
        count = 0
        for row in self.sheet_store:
            if row[0].strip() or row[1].strip():
                count += 1
            num_s = row[1].replace("$", "").replace(",", "").strip()
            try:
                total += float(num_s)
            except ValueError:
                pass
        self.total_lbl.set_text(f"Automatic Total: ${total:,.2f}   ({count} items)")

    def _sheet_add_row(self, _b):
        self.sheet_store.append(["New Item", "0.00", ""])
        self._recalc_total()

    def _sheet_del_row(self, _b):
        model, it = self.sheet_tree.get_selection().get_selected()
        if it:
            model.remove(it)
            self._recalc_total()

    def _sheet_tpl_budget(self, _b):
        self.sheet_store.clear()
        for r in (
            ("Rent / Housing", "1200.00", "Monthly"),
            ("Groceries", "350.00", "Food & household"),
            ("Electric & Water", "145.00", "Utilities"),
            ("Phone & Internet", "95.00", "Monthly"),
        ):
            self.sheet_store.append(list(r))
        self._recalc_total()

    def _sheet_save_fmt(self, ext):
        rows = [(r[0], r[1], r[2]) for r in self.sheet_store]
        dlg = Gtk.FileChooserDialog(title=f"Save Spreadsheet as .{ext}", parent=self, action=Gtk.FileChooserAction.SAVE)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dlg.set_current_folder(APP_DIR)
        dlg.set_current_name(f"Budget_List.{ext}")
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            if not p.lower().endswith(f".{ext}"):
                p += f".{ext}"
            if ext == "xlsx":
                export_xlsx(p, rows)
            else:
                export_ods(p, rows)
            self._info("Spreadsheet Saved!", f"Saved compatible .{ext.upper()} spreadsheet to:\n{p}")
        dlg.destroy()

    def _sheet_export_pdf(self, _b):
        out = os.path.join(APP_DIR, f"List_Budget_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")
        lines = [f"{r[0]:<34} | {r[1]:<12} | {r[2]}" for r in self.sheet_store]
        lines.append("-" * 68)
        lines.append(self.total_lbl.get_text())
        self._render_lines_to_pdf(out, "QuickNSimpleOffice — List & Budget", lines)
        self._info("Table PDF Saved!", f"Saved to:\n{out}")

    def _build_slides_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(10); box.set_margin_end(10)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.slide_pos_lbl = Gtk.Label(label="Slide 1 of 1")
        bar.pack_start(self.slide_pos_lbl, False, False, 4)

        for lbl, cb, primary in (
            ("◀ Prev", self._slide_prev, False),
            ("Next ▶", self._slide_next, False),
            ("+ Slide", self._slide_add, False),
            ("Picture...", self._slide_pic, False),
            ("Save PowerPoint (.pptx)", lambda _w: self._slide_save_fmt("pptx"), False),
            ("Save LibreOffice (.odp)", lambda _w: self._slide_save_fmt("odp"), False),
            ("Export PDF", self._slide_pdf, False),
            ("▶ Fullscreen Show", self._slide_present, True),
        ):
            b = Gtk.Button(label=lbl)
            if primary:
                b.get_style_context().add_class("suggested-action")
            b.connect("clicked", cb)
            bar.pack_start(b, False, False, 0)
        box.pack_start(bar, False, False, 0)

        self.slide_title_entry = Gtk.Entry()
        self.slide_title_entry.set_placeholder_text("Type Big Slide Title Here...")
        box.pack_start(self.slide_title_entry, False, False, 0)

        self.slide_body_view = Gtk.TextView()
        self.slide_body_view.set_wrap_mode(Gtk.WrapMode.WORD)
        self.slide_body_view.set_left_margin(14); self.slide_body_view.set_top_margin(12)
        sw = Gtk.ScrolledWindow()
        sw.add(self.slide_body_view)
        box.pack_start(sw, True, True, 0)

        self.slide_img_lbl = Gtk.Label(label="Picture attached: None", xalign=0)
        box.pack_start(self.slide_img_lbl, False, False, 0)
        self._load_slide_to_ui()
        return box

    def _sync_slide_from_ui(self):
        buf = self.slide_body_view.get_buffer()
        self.slides[self.cur_slide]["title"] = self.slide_title_entry.get_text()
        self.slides[self.cur_slide]["body"] = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

    def _load_slide_to_ui(self):
        sl = self.slides[self.cur_slide]
        self.slide_title_entry.set_text(sl.get("title", ""))
        self.slide_body_view.get_buffer().set_text(sl.get("body", ""))
        img = sl.get("image", "")
        self.slide_img_lbl.set_text(f"Picture attached: {os.path.basename(img) if img else 'None'}")
        self.slide_pos_lbl.set_text(f"Slide {self.cur_slide + 1} of {len(self.slides)}")

    def _slide_prev(self, _b):
        self._sync_slide_from_ui()
        if self.cur_slide > 0:
            self.cur_slide -= 1
            self._load_slide_to_ui()

    def _slide_next(self, _b):
        self._sync_slide_from_ui()
        if self.cur_slide < len(self.slides) - 1:
            self.cur_slide += 1
            self._load_slide_to_ui()

    def _slide_add(self, _b):
        self._sync_slide_from_ui()
        self.slides.append({"title": f"Slide {len(self.slides) + 1} Title", "body": "First bullet point\nSecond bullet point", "image": ""})
        self.cur_slide = len(self.slides) - 1
        self._load_slide_to_ui()

    def _slide_pic(self, _b):
        dlg = Gtk.FileChooserDialog(title="Choose Slide Picture", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK:
            self.slides[self.cur_slide]["image"] = dlg.get_filename()
            self._load_slide_to_ui()
        dlg.destroy()

    def _slide_save_fmt(self, ext):
        self._sync_slide_from_ui()
        dlg = Gtk.FileChooserDialog(title=f"Save Presentation as .{ext}", parent=self, action=Gtk.FileChooserAction.SAVE)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dlg.set_current_folder(APP_DIR)
        dlg.set_current_name(f"Presentation.{ext}")
        if dlg.run() == Gtk.ResponseType.OK:
            p = dlg.get_filename()
            if not p.lower().endswith(f".{ext}"):
                p += f".{ext}"
            if ext == "pptx":
                export_pptx(p, self.slides)
            else:
                export_odp(p, self.slides)
            self._info("Presentation Saved!", f"Saved compatible .{ext.upper()} presentation to:\n{p}")
        dlg.destroy()

    def _slide_present(self, _b):
        self._sync_slide_from_ui()
        SlideShowWindow(self.slides)

    def _slide_pdf(self, _b):
        self._sync_slide_from_ui()
        out = os.path.join(APP_DIR, f"Slides_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")
        lines = []
        for i, sl in enumerate(self.slides, 1):
            lines.append(f"=== Slide {i}: {sl['title']} ===")
            for ln in sl["body"].splitlines():
                lines.append("  • " + ln)
            lines.append("")
        self._render_lines_to_pdf(out, "QuickNSimpleOffice — Presentation Handout", lines)
        self._info("Slides PDF Created!", f"Saved to:\n{out}")

    def _build_draw_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(10); box.set_margin_end(10)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for tool_id, lbl in (("pen", "✏ Pen"), ("hi", "🖍 Highlighter"), ("rect", "▭ Box"), ("circle", "◯ Circle"), ("eraser", "🧽 Eraser")):
            b = Gtk.Button(label=lbl)
            b.connect("clicked", lambda _w, t=tool_id: setattr(self, "draw_tool", t))
            bar.pack_start(b, False, False, 0)

        for cname, rgba in (("Blue", (0.10, 0.35, 0.85, 1.0)), ("Red", (0.85, 0.15, 0.15, 1.0)), ("Green", (0.12, 0.62, 0.24, 1.0)), ("Black", (0.10, 0.10, 0.10, 1.0))):
            cb = Gtk.Button(label=cname)
            cb.connect("clicked", lambda _w, c=rgba: setattr(self, "draw_color", c))
            bar.pack_start(cb, False, False, 0)

        clr_b = Gtk.Button(label="Clear")
        clr_b.connect("clicked", lambda _w: self._clear_canvas(True))
        bar.pack_end(clr_b, False, False, 0)

        save_b = Gtk.Button(label="Save Picture (PNG)")
        save_b.get_style_context().add_class("suggested-action")
        save_b.connect("clicked", self._save_drawing)
        bar.pack_end(save_b, False, False, 0)
        box.pack_start(bar, False, False, 0)

        self.canvas = Gtk.DrawingArea()
        self.canvas.set_size_request(900, 480)
        self.canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.canvas.connect("draw", self._on_canvas_draw)
        self.canvas.connect("button-press-event", self._on_canvas_press)
        self.canvas.connect("motion-notify-event", self._on_canvas_motion)
        self.canvas.connect("button-release-event", self._on_canvas_release)

        sw = Gtk.ScrolledWindow()
        sw.add(self.canvas)
        box.pack_start(sw, True, True, 0)
        return box

    def _clear_canvas(self, redraw=True):
        cr = cairo.Context(self.draw_surface)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        if redraw and hasattr(self, "canvas"):
            self.canvas.queue_draw()

    def _on_canvas_draw(self, _w, cr):
        cr.set_source_surface(self.draw_surface, 0, 0)
        cr.paint()
        if self.drag_start and self.drag_cur and self.draw_tool in ("rect", "circle"):
            self._stroke_shape(cr, self.drag_start, self.drag_cur)

    def _stroke_shape(self, cr, p1, p2):
        r, g, b, _a = self.draw_color
        cr.set_source_rgba(r, g, b, 1.0)
        cr.set_line_width(4.0)
        x0, y0 = p1; x1, y1 = p2
        if self.draw_tool == "rect":
            cr.rectangle(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
        elif self.draw_tool == "circle":
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            rad = max(4.0, ((x1 - x0)**2 + (y1 - y0)**2)**0.5 / 2.0)
            cr.arc(cx, cy, rad, 0, 6.283185)
        cr.stroke()

    def _on_canvas_press(self, _w, ev):
        self.last_pt = (ev.x, ev.y)
        self.drag_start = (ev.x, ev.y)
        self.drag_cur = (ev.x, ev.y)

    def _on_canvas_motion(self, _w, ev):
        if not self.last_pt:
            return
        if self.draw_tool in ("rect", "circle"):
            self.drag_cur = (ev.x, ev.y)
            self.canvas.queue_draw()
            return
        cr = cairo.Context(self.draw_surface)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        if self.draw_tool == "eraser":
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(24.0)
        elif self.draw_tool == "hi":
            r, g, b, _ = self.draw_color
            cr.set_source_rgba(r, g, b, 0.25)
            cr.set_line_width(18.0)
        else:
            r, g, b, _ = self.draw_color
            cr.set_source_rgba(r, g, b, 1.0)
            cr.set_line_width(4.5)
        cr.move_to(*self.last_pt)
        cr.line_to(ev.x, ev.y)
        cr.stroke()
        self.last_pt = (ev.x, ev.y)
        self.canvas.queue_draw()

    def _on_canvas_release(self, _w, ev):
        if self.drag_start and self.draw_tool in ("rect", "circle"):
            cr = cairo.Context(self.draw_surface)
            self._stroke_shape(cr, self.drag_start, (ev.x, ev.y))
        self.last_pt = None
        self.drag_start = None
        self.drag_cur = None
        self.canvas.queue_draw()

    def _save_drawing(self, _b):
        out = os.path.join(APP_DIR, f"Drawing_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
        self.draw_surface.write_to_png(out)
        self._info("Drawing Saved!", f"Saved picture to:\n{out}")

    def _build_pdf_help_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(12); box.set_margin_bottom(12); box.set_margin_start(14); box.set_margin_end(14)
        pdf_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        for lbl, cb, pri in (
            ("📄 Combine Multiple PDFs", self._pdf_combine, True),
            ("🖼 Turn Photos into a PDF", self._images_to_pdf, False),
            ("📂 Open Saved Files Folder", lambda _w: subprocess.Popen(["xdg-open", APP_DIR]), False),
        ):
            b = Gtk.Button(label=lbl)
            if pri: b.get_style_context().add_class("suggested-action")
            b.connect("clicked", cb)
            pdf_row.pack_start(b, False, False, 0)
        box.pack_start(pdf_row, False, False, 0)

        pdf_nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_open_pdf = Gtk.Button(label="📖 Open PDF...")
        b_open_pdf.get_style_context().add_class("suggested-action")
        b_open_pdf.connect("clicked", self._pdf_open_dialog)
        b_prev = Gtk.Button(label="◀ Prev"); b_prev.connect("clicked", lambda *_: self._pdf_step(-1))
        b_next = Gtk.Button(label="Next ▶"); b_next.connect("clicked", lambda *_: self._pdf_step(1))
        b_zout = Gtk.Button(label="Zoom −"); b_zout.connect("clicked", lambda *_: self._pdf_zoom(-25))
        b_zin = Gtk.Button(label="Zoom +"); b_zin.connect("clicked", lambda *_: self._pdf_zoom(25))
        self.pdf_page_lbl = Gtk.Label(label="No PDF loaded — click Open PDF or double-click any .pdf file")
        for w in (b_open_pdf, b_prev, b_next, b_zout, b_zin, self.pdf_page_lbl):
            pdf_nav.pack_start(w, False, False, 0)
        box.pack_start(pdf_nav, False, False, 0)

        self.pdf_path = None; self.pdf_page = 1; self.pdf_total = 0; self.pdf_dpi = 135; self.pdf_text = ""
        self.pdf_img = Gtk.Image()
        self.pdf_sw = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        self.pdf_sw.add(self.pdf_img)
        box.pack_start(self.pdf_sw, True, True, 0)

        exp_help = Gtk.Expander(label="Plain-English User Guide")
        sw = Gtk.ScrolledWindow(); sw.set_min_content_height(95)
        lbl = Gtk.Label(xalign=0, yalign=0)
        lbl.set_line_wrap(True); lbl.set_selectable(True)
        lbl.set_markup(
            "<b>QuickNSimpleOffice — Plain-English Guide for Everyone</b>\n\n"
            "<b>1. Works With Microsoft Office &amp; LibreOffice Files:</b>\n"
            "• Save directly as <b>Word (.docx)</b>, <b>Excel (.xlsx)</b>, <b>PowerPoint (.pptx)</b>, <b>LibreOffice (.odt/.ods/.odp)</b>, or <b>PDF</b>.\n\n"
            "<b>2. Accessibility for Blind, Low-Vision &amp; Beginner Users:</b>\n"
            "• Click <b>🔊 Read Aloud</b> at the top right anytime to hear your document, budget total, or slide read out loud.\n"
            "• Click <b>🔍 Big Text &amp; High Contrast</b> at the top to enlarge buttons and text across the whole app.\n\n"
            "<b>3. Five Simple Tabs — Zero Hidden Menus:</b>\n"
            "• <b>1. Write:</b> Type letters or school papers, open .txt/.docx/.odt files, or save as Word, LibreOffice, or PDF.\n"
            "• <b>2. Lists &amp; Budgets:</b> Type items and amounts—the <b>Automatic Total</b> updates itself at the bottom.\n"
            "• <b>3. Slides:</b> Build slides, add a picture, present fullscreen (Space/Arrows advance, Esc exits), or save for PowerPoint/LibreOffice.\n"
            "• <b>4. Draw:</b> Sketch with Pen, Highlighter, Box, Circle, or Eraser and save as PNG.\n"
            "• <b>5. PDF &amp; Help:</b> Combine PDFs or turn photos into a PDF in two clicks."
        )
        sw.add(lbl); exp_help.add(sw); box.pack_start(exp_help, False, False, 0)
        return box

    def _pdf_open_dialog(self, _b):
        dlg = Gtk.FileChooserDialog(title="Open PDF Document", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        ff = Gtk.FileFilter(); ff.set_name("PDF Documents (*.pdf)"); ff.add_pattern("*.pdf"); ff.add_pattern("*.PDF")
        dlg.add_filter(ff)
        if dlg.run() == Gtk.ResponseType.OK:
            self.open_pdf_file(dlg.get_filename())
        dlg.destroy()

    def open_pdf_file(self, path):
        if not path or not os.path.isfile(path): return
        self.pdf_path = path; self.pdf_page = 1; self.pdf_total = 1
        try:
            out = subprocess.check_output(["pdfinfo", path], text=True, stderr=subprocess.DEVNULL)
            for ln in out.splitlines():
                if ln.startswith("Pages:"): self.pdf_total = max(1, int(ln.split(":", 1)[1].strip()))
        except Exception: pass
        if hasattr(self, "nb"): self.nb.set_current_page(4)
        self.set_title(f"QuickNSimpleOffice — {os.path.basename(path)}")
        self._pdf_render()

    def _pdf_step(self, delta):
        if not self.pdf_path: return
        self.pdf_page = max(1, min(self.pdf_total, self.pdf_page + delta))
        self._pdf_render()

    def _pdf_zoom(self, delta):
        self.pdf_dpi = max(75, min(260, self.pdf_dpi + delta))
        if self.pdf_path: self._pdf_render()

    def _pdf_render(self):
        if not self.pdf_path: return
        prefix = f"/tmp/qns_pdf_{os.getpid()}"
        for fn in os.listdir("/tmp"):
            if fn.startswith(f"qns_pdf_{os.getpid()}"):
                try: os.remove(os.path.join("/tmp", fn))
                except Exception: pass
        subprocess.run(["pdftoppm", "-png", "-r", str(self.pdf_dpi), "-f", str(self.pdf_page), "-l", str(self.pdf_page), self.pdf_path, prefix], check=False)
        pngs = sorted(fn for fn in os.listdir("/tmp") if fn.startswith(f"qns_pdf_{os.getpid()}") and fn.endswith(".png"))
        if pngs:
            self.pdf_img.set_from_file(os.path.join("/tmp", pngs[0]))
        try:
            self.pdf_text = subprocess.check_output(["pdftotext", "-f", str(self.pdf_page), "-l", str(self.pdf_page), self.pdf_path, "-"], text=True, stderr=subprocess.DEVNULL)
        except Exception:
            self.pdf_text = ""
        self.pdf_page_lbl.set_text(f"Page {self.pdf_page} of {self.pdf_total} ({self.pdf_dpi} DPI)")

    def _pdf_combine(self, _b):
        if not shutil.which("pdfunite"):
            self._info("Install PDF Combiner", "Run once: sudo apt install poppler-utils"); return
        dlg = Gtk.FileChooserDialog(title="Select 2+ PDFs to Combine", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.set_select_multiple(True); dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK and len(dlg.get_filenames()) >= 2:
            out = os.path.join(APP_DIR, f"Combined_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")
            subprocess.run(["pdfunite", *dlg.get_filenames(), out], check=False)
            self._info("PDFs Combined!", f"Saved to:\n{out}")
        dlg.destroy()

    def _images_to_pdf(self, _b):
        from PIL import Image
        dlg = Gtk.FileChooserDialog(title="Select Photos for PDF", parent=self, action=Gtk.FileChooserAction.OPEN)
        dlg.set_select_multiple(True); dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if dlg.run() == Gtk.ResponseType.OK:
            imgs = []
            for p in dlg.get_filenames():
                try: imgs.append(Image.open(p).convert("RGB"))
                except Exception: pass
            if imgs:
                out = os.path.join(APP_DIR, f"Photos_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")
                imgs[0].save(out, save_all=True, append_images=imgs[1:])
                self._info("Photos Converted!", f"Saved PDF to:\n{out}")
        dlg.destroy()

    def _autosave_tick(self):
        try:
            buf = self.write_view.get_buffer()
            open(os.path.join(APP_DIR, ".autosave_write.txt"), "w").write(buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True))
            self._sync_slide_from_ui()
            json.dump(self.slides, open(os.path.join(APP_DIR, ".autosave_slides.json"), "w"))
            self.autosave_lbl.set_text(f"Auto-Saved at {datetime.now().strftime('%I:%M:%S %p')}")
        except Exception: pass
        return True

    def _load_autosave(self):
        wp = os.path.join(APP_DIR, ".autosave_write.txt")
        if os.path.isfile(wp): self.write_view.get_buffer().set_text(open(wp, errors="ignore").read())
        sp = os.path.join(APP_DIR, ".autosave_slides.json")
        if os.path.isfile(sp):
            try:
                data = json.load(open(sp))
                if data: self.slides = data; self._load_slide_to_ui()
            except Exception: pass

class QuickNSimpleApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.bbosak.QuickNSimpleOffice", flags=Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_OPEN)
    def _load_doc(self, win, path):
        if path and os.path.isfile(path):
            if path.lower().endswith(".pdf"):
                win.open_pdf_file(path); return
            win.write_view.get_buffer().set_text(read_any_text_file(path))
            win.set_title(f"QuickNSimpleOffice — {os.path.basename(path)}")
    def do_activate(self):
        w = self.get_active_window() or QuickNSimpleOffice(self)
        w.connect("delete-event", lambda *_: (self.quit(), False)[-1])
        w.show_all()
        if len(sys.argv) > 1: self._load_doc(w, sys.argv[1])
        w.present()
    def do_open(self, files, _n, _h):
        w = self.get_active_window() or QuickNSimpleOffice(self)
        w.connect("delete-event", lambda *_: (self.quit(), False)[-1])
        w.show_all()
        if files: self._load_doc(w, files[0].get_path())
        w.present()

if __name__ == "__main__":
    QuickNSimpleApp().run(sys.argv)
