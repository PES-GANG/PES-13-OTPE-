"""The Kits tab: kit maker for kitserver 13 (texture in Blender, numbers, name letters, config.txt, install)."""

import os
import struct
import zlib

from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox,
                               QVBoxLayout, QWidget)

from . import assets, blender_studio, gamefiles, kit13, kit3d, kitmaker as K

APP = "PES 13: OTPE"

COLOURS = {"shirt": "#B02528", "shorts": "#FFFFFF", "socks": "#FFFFFF", "trim": "#1E2A36",
           "name": "#FFFFFF", "name_line": "#101010", "back": "#FFFFFF", "back_line": "#101010",
           "front": "#FFFFFF", "front_line": "#101010", "shorts_num": "#B02528", "shorts_num_line": "#FFFFFF"}


def pixmap(im, scale=1.0, backdrop=None):
    im = im.convert("RGBA")
    if backdrop:
        bg = Image.new("RGBA", im.size, backdrop)
        bg.alpha_composite(im)
        im = bg
    if scale != 1.0:
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
    data = im.tobytes("raw", "RGBA")
    return QPixmap.fromImage(QImage(data, im.width, im.height, im.width * 4, QImage.Format_RGBA8888).copy())


class ColourButton(QPushButton):
    def __init__(self, value, changed):
        super().__init__()
        self.changed = changed
        self.set(value)
        self.clicked.connect(self.pick)

    def set(self, value):
        self.value = QColor(value).name().upper()
        ink = "#000000" if QColor(self.value).lightness() > 128 else "#FFFFFF"
        self.setText(self.value)
        self.setStyleSheet("background:%s; color:%s; padding:3px 8px;" % (self.value, ink))

    def pick(self):
        c = QColorDialog.getColor(QColor(self.value), self, "Colour")
        if c.isValid():
            self.set(c.name())
            self.changed()

    def rgb(self):
        c = QColor(self.value)
        return c.red(), c.green(), c.blue()


class View3D(QLabel):
    """The whole kit in 3D: drag to turn it."""

    def __init__(self):
        super().__init__()
        self.model = self.texture = None
        self.yaw, self.drag = 180.0, None              # starts on the back: name and number
        self.setFixedSize(460, 640)
        self.setCursor(Qt.OpenHandCursor)

    def show_kit(self, texture):
        self.texture = texture
        self.draw()

    def turn(self, yaw):
        self.yaw = float(yaw)
        self.draw()

    def draw(self):
        if self.texture is None:
            return
        if self.model is None:
            self.model = kit3d.Model()
        a = self.model.render(self.texture, self.yaw, self.width(), self.height())
        self.setPixmap(QPixmap.fromImage(QImage(a.tobytes(), self.width(), self.height(), self.width() * 3,
                                                QImage.Format_RGB888).copy()))

    def mousePressEvent(self, ev):
        self.drag = ev.position().x()

    def mouseMoveEvent(self, ev):
        if self.drag is not None:
            x = ev.position().x()
            self.turn(self.yaw + (x - self.drag) * 0.8)
            self.drag = x

    def mouseReleaseEvent(self, ev):
        self.drag = None


class KitsTab(QWidget):
    def __init__(self, main, work_dir, save_settings):
        super().__init__()
        self.main, self.work_dir, self.save_settings = main, work_dir, save_settings
        self.style_saved = main.settings.get("kitstyle", {})
        self.kit = self.numbers = self.font_sheet = None
        self.config = ""
        self.work, self.work_time = None, 0
        self.filling = True
        self.colour = {}

        left = QVBoxLayout()

        # ---- team
        box = QGroupBox("1. Team and kit")
        form = QFormLayout(box)
        self.filter = QLineEdit(placeholderText="filter by name")
        self.team = QComboBox()
        self.team_id = QSpinBox()
        self.team_id.setRange(0, 65535)
        self.slot = QComboBox()
        for code, label in K.SLOTS:
            self.slot.addItem("%s (%s)" % (label, code), code)
        b_refresh, b_load = QPushButton("Refresh list"), QPushButton("Load from kitserver (GDB)")
        b_files = QPushButton("Load from the game files (.img)")
        form.addRow("Find", self.filter)
        form.addRow("Team", self.team)
        form.addRow("Team id", self.team_id)
        form.addRow("Kit", self.slot)
        form.addRow(b_refresh, b_load)
        form.addRow("", b_files)
        left.addWidget(box)

        # ---- texture
        box = QGroupBox("2. Shirt, shorts and socks")
        v = QVBoxLayout(box)
        row = QHBoxLayout()
        for key, label in (("shirt", "Shirt"), ("shorts", "Shorts"), ("socks", "Socks"), ("trim", "Collar")):
            row.addWidget(QLabel(label))
            row.addWidget(self.colour_button(key, lambda: None))
        v.addLayout(row)
        row = QHBoxLayout()
        b_new, b_imp, b_exp = QPushButton("New plain kit"), QPushButton("Import PNG..."), QPushButton("Export PNG...")
        for b in (b_new, b_imp, b_exp):
            row.addWidget(b)
        v.addLayout(row)
        row = QHBoxLayout()
        b_blender, b_where = QPushButton("OPEN IN BLENDER"), QPushButton("Choose blender.exe...")
        b_blender.setStyleSheet("font-weight:bold; padding:6px;")
        row.addWidget(b_blender, 1)
        row.addWidget(b_where)
        v.addLayout(row)
        b = QPushButton("Save UV test kit...")
        b.clicked.connect(main.save_uv_kit)
        v.addWidget(b)
        left.addWidget(box)

        # ---- letters and numbers
        box = QGroupBox("3. Name and numbers")
        form = QFormLayout(box)
        self.make_glyphs = QCheckBox("Make new letters and numbers (unchecked: keep the kit's own)")
        self.make_glyphs.setChecked(True)
        form.addRow(self.make_glyphs)
        self.fonts = K.system_fonts()
        self.name_font, self.num_font = self.font_combo("name_font"), self.font_combo("num_font")
        for label, combo in (("Name font", self.name_font), ("Number font", self.num_font)):
            row = QHBoxLayout()
            row.addWidget(combo, 1)
            b = QPushButton("File...")
            b.clicked.connect(lambda _=False, c=combo: self.font_file(c))
            row.addWidget(b)
            form.addRow(label, row)
        for key, label in (("name", "Name"), ("back", "Back number"), ("front", "Front number"),
                           ("shorts_num", "Shorts number")):
            row = QHBoxLayout()
            row.addWidget(QLabel("fill"))
            row.addWidget(self.colour_button(key, self.glyphs_changed))
            row.addWidget(QLabel("outline"))
            row.addWidget(self.colour_button(key + "_line", self.glyphs_changed))
            form.addRow(label, row)
        self.outline = QSpinBox()
        self.outline.setRange(0, 15)
        self.outline.setValue(int(self.style_saved.get("outline", 4)))
        self.outline.setSuffix(" % of the height (0 = no outline)")
        self.outline.valueChanged.connect(self.glyphs_changed)
        form.addRow("Outline", self.outline)
        left.addWidget(box)

        # ---- config.txt
        box = QGroupBox("4. Position and size (config.txt)")
        form = QFormLayout(box)
        self.fields = {}
        labels = {"name.show": "Show name", "name.shape": "Name curve (type1 = straight)",
                  "name.size": "Name size", "name.y": "Name height", "number.size": "Back number size",
                  "number.y": "Back number height", "front.number.show": "Front number (national teams)",
                  "front.number.size": "Front number size", "front.number.x": "Front number x",
                  "front.number.y": "Front number y", "shorts.number.location": "Shorts number side",
                  "shorts.number.size": "Shorts number size", "shorts.number.x": "Shorts number x",
                  "shorts.number.y": "Shorts number y"}
        for key, label in labels.items():
            if key in K.CHOICES:
                w = QComboBox()
                w.addItems(K.CHOICES[key])
                w.currentIndexChanged.connect(self.show_preview)
            else:
                default, lo, hi = K.NUMERIC[key]
                w = QSpinBox()
                w.setRange(lo, hi)
                w.setValue(default)
                w.valueChanged.connect(self.show_preview)
            self.fields[key] = w
            form.addRow(label, w)
        self.description = QLineEdit(placeholderText="shown on the kit selection screen")
        form.addRow("Description", self.description)
        left.addWidget(box)

        panel = QWidget()
        panel.setLayout(left)
        scroll = QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(520)

        right = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(QLabel("Preview name"))
        self.pv_name = QLineEdit("ABUFOM")
        self.pv_number = QLineEdit("10")
        self.pv_number.setMaxLength(2)
        self.pv_number.setFixedWidth(50)
        row.addWidget(self.pv_name)
        row.addWidget(self.pv_number)
        right.addLayout(row)
        self.view_3d, self.view_kit = View3D(), QLabel()
        self.source = QLabel()
        self.source.setWordWrap(True)
        self.source.setStyleSheet("font-weight:bold;")
        right.addWidget(self.source)
        self.view_numbers, self.view_font = QLabel(), QLabel()
        row = QHBoxLayout()
        for label, yaw in (("Front", 0), ("Back", 180), ("Left side", -90), ("Right side", 90)):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, a=yaw: self.view_3d.turn(a))
            row.addWidget(b)
        right.addLayout(row)
        right.addWidget(self.view_3d, 0, Qt.AlignHCenter)
        right.addWidget(QLabel("Drag to turn. Shape, sizes and positions are approximate; check them in the game."))
        right.addWidget(self.view_kit, 0, Qt.AlignHCenter)
        right.addWidget(self.view_numbers, 0, Qt.AlignHCenter)
        right.addWidget(self.view_font, 0, Qt.AlignHCenter)
        b_install = QPushButton("INSTALL IN KITSERVER")
        b_install.setStyleSheet("font-weight:bold; padding:8px;")
        right.addWidget(b_install)
        b_fix = QPushButton("Fix stolen kits' numbers (Premier League badge)")
        right.addWidget(b_fix)
        right.addStretch(1)
        preview = QWidget()
        preview.setLayout(right)
        pscroll = QScrollArea()
        pscroll.setWidget(preview)
        pscroll.setWidgetResizable(True)

        h = QHBoxLayout(self)
        h.addWidget(scroll)
        h.addWidget(pscroll, 1)

        self.filter.textChanged.connect(self.fill_teams)
        self.team.currentIndexChanged.connect(self.team_chosen)
        self.team_id.valueChanged.connect(self.forget_work)
        self.slot.currentIndexChanged.connect(self.forget_work)
        b_refresh.clicked.connect(self.fill_teams)
        b_load.clicked.connect(self.load)
        b_files.clicked.connect(self.load_game_files)
        b_new.clicked.connect(self.new_kit)
        b_imp.clicked.connect(self.import_png)
        b_exp.clicked.connect(self.export_png)
        b_blender.clicked.connect(self.open_blender)
        b_where.clicked.connect(self.choose_blender)
        b_install.clicked.connect(self.install)
        b_fix.clicked.connect(self.fix_numbers)
        self.make_glyphs.toggled.connect(self.show_preview)
        self.name_font.currentIndexChanged.connect(self.glyphs_changed)
        self.num_font.currentIndexChanged.connect(self.glyphs_changed)
        self.pv_name.textChanged.connect(self.show_preview)
        self.pv_number.textChanged.connect(self.show_preview)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.watch)
        self.timer.start(1000)
        self.own_numbers = self.own_font = None
        self.filling = False
        self.new_kit()

    def fix_numbers(self):
        uni = self.uni()
        if uni is None:
            QMessageBox.warning(self, "Numbers", "Choose a PES 2013 folder with kitserver at the top first.")
            return
        try:
            done = assets.fix_numbers(uni)
        except OSError as e:
            QMessageBox.warning(self, "Numbers", str(e))
            return
        QMessageBox.information(self, "Numbers", "%d stolen kits got plain numbers and letters." % len(done)
                                if done else "No stolen kit has copied numbers.")

    # ------------------------------------------------------------ widgets
    def colour_button(self, key, changed):
        b = ColourButton(self.style_saved.get(key, COLOURS[key]), changed)
        self.colour[key] = b
        return b

    def font_combo(self, key):
        c = QComboBox()
        c.addItem("(built-in font)", "")
        for name, path in self.fonts.items():
            c.addItem(name, path)
        saved = self.style_saved.get(key)
        if saved and os.path.isfile(saved):
            i = c.findData(saved)
            if i < 0:
                c.addItem(os.path.basename(saved), saved)
                i = c.count() - 1
            c.setCurrentIndex(i)
        else:
            i = c.findText("Impact Regular")
            c.setCurrentIndex(max(0, i))
        c.setMaxVisibleItems(25)
        return c

    def font_file(self, combo):
        f, _ = QFileDialog.getOpenFileName(self, "Font", "", "Fonts (*.ttf *.otf)")
        if f:
            combo.addItem(os.path.basename(f), f)
            combo.setCurrentIndex(combo.count() - 1)

    # ------------------------------------------------------------ team
    def showEvent(self, ev):
        super().showEvent(ev)
        if not self.team.count():
            self.fill_teams()

    def fill_teams(self, *_):
        eb = self.main.eb
        self.team.blockSignals(True)
        self.team.clear()
        if eb is not None:
            text, seen = self.filter.text().lower(), set()
            for src in [eb] + list(self.main.libs):
                for t in src.squad_teams():
                    if t.id not in seen and text in t.name().lower():
                        seen.add(t.id)
                        self.team.addItem("%s (%d)" % (t.name(), t.id), (t.id, t.name()))
        self.team.blockSignals(False)
        self.team_chosen()

    def team_chosen(self, *_):
        d = self.team.currentData()
        if d:
            self.team_id.setValue(d[0])

    def team_name(self):
        d = self.team.currentData()
        return d[1] if d and d[0] == self.team_id.value() else "team"

    def uni(self):
        game = self.main.gdb_field.text()
        return assets.uni_dir(game) if game else None

    def need(self):
        """(uni folder, team id) or None, telling the user what is missing."""
        if self.uni() is None:
            QMessageBox.information(self, APP, "Choose the PES 2013 folder at the top (the one with "
                                               "kitserver\\GDB\\uni inside).")
        elif not self.team_id.value():
            QMessageBox.information(self, APP, "Choose a team (open your EDIT.bin) or type its team id.")
        else:
            return self.uni(), self.team_id.value()
        return None

    def forget_work(self, *_):
        self.work = None                  # the kit open in Blender belongs to the previous team/slot

    def set_source(self, text):
        self.source.setText("Kit shown comes from %s" % text)

    def load(self):
        n = self.need()
        if not n:
            return
        got = K.load_kit(n[0], n[1], self.team_name(), self.slot.currentData())
        if got["kit"] is None:
            d = self.team.currentData()
            name = d[1] if d and d[0] == n[1] else "Team %d" % n[1]
            if QMessageBox.question(self, APP, "%s has no kit in kitserver (GDB).\n\nLoad the one inside the game "
                                    "files (dt0c.img / dt0f.img) instead?" % name) == QMessageBox.Yes:
                self.load_game_files()
            return
        self.work = None
        self.kit, self.config = got["kit"], got["config"]
        self.own_numbers, self.own_font = got["numbers"], got["font"]
        values = K.parse_config(self.config)
        self.filling = True
        for key, w in self.fields.items():
            if key not in values:
                continue
            if key in K.CHOICES:
                w.setCurrentIndex(max(0, w.findText(values[key])))
            else:
                try:
                    w.setValue(int(float(values[key])))
                except ValueError:
                    pass
        self.description.setText(values.get("description", "").strip('"'))
        self.filling = False
        self.make_glyphs.setChecked(self.own_numbers is None and self.own_font is None)
        self.render_glyphs()
        self.set_source("kitserver GDB: %s" % got["dir"])
        self.main.status.setText("Loaded %s" % got["dir"])

    def load_game_files(self):
        game = gamefiles.game_dir(self.main.gdb_field.text())
        d = self.team.currentData()
        if game is None or self.main.eb is None or not d or d[0] != self.team_id.value():
            QMessageBox.information(self, APP, "Open your EDIT.bin, choose the PES 2013 folder (the one with img\\) "
                                               "at the top and pick a team from the list.")
            return
        try:
            kit, where = K.game_kit(game, [self.main.eb] + list(self.main.libs), d[0], self.slot.currentData())
        except (OSError, ValueError, IndexError, struct.error, zlib.error) as e:
            QMessageBox.information(self, APP, "Could not read the kit from the game files:\n%s" % e)
            return
        self.work = None
        self.kit = kit if kit.size == (kit13.W, kit13.H) else kit.resize((kit13.W, kit13.H), Image.LANCZOS)
        self.own_numbers = self.own_font = None
        self.make_glyphs.setChecked(False)          # the game keeps using its own numbers and letters
        self.show_preview()
        self.set_source("game files: %s" % where)
        self.main.status.setText("Loaded %s's kit from %s. Tick \"Make new letters and numbers\" to replace "
                                 "the game's." % (d[1], where))

    # ------------------------------------------------------------ texture
    def new_kit(self):
        self.work = None
        self.kit = K.plain_kit(*(self.colour[k].rgb() for k in ("shirt", "shorts", "socks", "trim")))
        self.set_source("a new plain kit")
        self.render_glyphs()

    def import_png(self):
        f, _ = QFileDialog.getOpenFileName(self, "Kit texture (1024×512, PES 2013 layout)", "", "PNG (*.png)")
        if not f:
            return
        with Image.open(f) as im:
            if im.width != im.height * 2:
                QMessageBox.warning(self, APP, "A PES 2013 kit texture is twice as wide as tall (1024×512).")
                return
            self.kit = im.convert("RGBA").resize((kit13.W, kit13.H), Image.LANCZOS)
        self.work = None
        self.set_source("the PNG %s" % f)
        self.show_preview()

    def export_png(self):
        f, _ = QFileDialog.getSaveFileName(self, "Export kit", "kit.png", "PNG (*.png)")
        if f:
            kit13.to_kit_png(self.kit).save(f)

    def choose_blender(self):
        f, _ = QFileDialog.getOpenFileName(self, "blender.exe", os.environ.get("ProgramFiles", ""),
                                           "blender.exe (blender.exe);;All files (*)")
        if f:
            self.main.settings["blender"] = f
            self.save_settings(self.main.settings)

    def open_blender(self):
        exe = blender_studio.find_blender(self.main.settings.get("blender"))
        if not exe:
            QMessageBox.information(self, APP, "Blender was not found. Install it from blender.org (free) or press "
                                               "\"Choose blender.exe...\".")
            return
        try:
            os.makedirs(self.work_dir, exist_ok=True)
            path = os.path.join(self.work_dir, "kit_%d_%s.png" % (self.team_id.value(), self.slot.currentData()))
            self.kit.convert("RGBA").save(path)
            blender_studio.launch(exe, path, self.work_dir)
        except OSError as e:
            QMessageBox.critical(self, APP, "Blender did not start:\n%s" % e)
            return
        self.work, self.work_time = path, os.path.getmtime(path)
        self.main.status.setText("Blender is opening. Paint, then press \"Save to OTPE\" (OTPE tab on the right of "
                                 "the 3D view; N shows it). The kit reloads here by itself.")

    def watch(self):
        if not self.work:
            return
        try:
            t = os.path.getmtime(self.work)
            if t == self.work_time:
                return
            with Image.open(self.work) as im:
                self.kit = im.convert("RGBA")
        except (OSError, SyntaxError):
            return                          # still being written: try again in a second
        self.work_time = t
        self.show_preview()
        self.main.status.setText("Kit received from Blender. Press INSTALL IN KITSERVER to put it in the game.")

    # ------------------------------------------------------------ glyphs and preview
    def glyphs_changed(self, *_):
        if self.filling:
            return
        if not self.make_glyphs.isChecked():
            self.make_glyphs.setChecked(True)
        self.render_glyphs()

    def render_glyphs(self):
        if self.filling:
            return
        width = self.outline.value()

        def style(key):
            return self.colour[key].rgb(), self.colour[key + "_line"].rgb() if width else None

        try:
            self.numbers = K.render_numbers(self.num_font.currentData(), {
                "back": style("back"), "front": style("front"), "shorts": style("shorts_num")}, width)
            fill, line = style("name")
            self.font_sheet = K.render_font(self.name_font.currentData(), fill, line, width)
        except (OSError, ValueError) as e:
            self.main.status.setText("That font could not be used: %s" % e)
        self.show_preview()

    def values(self):
        out = {}
        for key, w in self.fields.items():
            out[key] = w.currentText() if key in K.CHOICES else str(w.value())
        return out

    def glyphs(self):
        """(numbers, font) that the preview shows."""
        if self.make_glyphs.isChecked():
            return self.numbers, self.font_sheet
        return self.own_numbers, self.own_font

    def show_preview(self, *_):
        if self.filling or self.kit is None:
            return
        numbers, font = self.glyphs()
        grey = (110, 110, 110, 255)
        self.view_3d.show_kit(K.dressed(self.kit, numbers, font, self.values(), self.pv_name.text(),
                                        self.pv_number.text()))
        self.view_kit.setPixmap(pixmap(self.kit, 0.55, grey))
        for view, im, scale in ((self.view_numbers, numbers, 0.9), (self.view_font, font, 1.8)):
            if im is None:
                view.setText("(the game's own)")
            else:
                view.setPixmap(pixmap(im, scale, grey))

    # ------------------------------------------------------------ install
    def install(self):
        n = self.need()
        if not n:
            return
        uni, team_id = n
        values = self.values()
        values.update(K.colour_keys(self.kit))
        if self.description.text().strip():
            values["description"] = '"%s"' % self.description.text().strip().replace('"', "'")
        numbers = font = None
        if self.make_glyphs.isChecked():
            numbers, font = self.numbers, self.font_sheet
        try:
            d = K.install(uni, team_id, self.team_name(), self.slot.currentData(), self.kit, values, numbers, font)
        except OSError as e:
            QMessageBox.critical(self, APP, "Could not install the kit (is the game open?):\n%s" % e)
            return
        style = {k: b.value for k, b in self.colour.items()}
        style.update(outline=self.outline.value(), name_font=self.name_font.currentData(),
                     num_font=self.num_font.currentData())
        self.main.settings["kitstyle"] = self.style_saved = style
        self.save_settings(self.main.settings)
        self.main.status.setText("Installed in %s (replaced files kept as .bak). Restart the game to see it." % d)
        QMessageBox.information(self, APP, "Kit installed for team %d.\n%s\n\nRestart the game to see it." %
                                (team_id, d))
