"""Face Maker panel (tab inside Faces): pick a player from the active PES 2013 teams (EDIT.bin / Libertadores),
project a portrait photo onto their 3D KTMDL head, tune 3D shape & skin colour live, and save or install in GDB."""

import os
import re
import struct

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget)

from . import afs, faces13, facemaker13, gamefiles, gdb13, steal


SHORT_LABELS = ("R Eye", "L Eye", "Nose", "M.R", "M.L", "Forehead", "Chin")
DOT_COLOURS = (
    QColor(60, 210, 255), QColor(60, 210, 255),
    QColor(255, 220, 60),
    QColor(255, 110, 120), QColor(255, 110, 120),
    QColor(130, 240, 130), QColor(130, 240, 130),
)


class LandmarkCanvas(QLabel):
    """Displays the portrait photo with 7 draggable facial landmarks."""
    changed = Signal()

    def __init__(self):
        super().__init__("Load a frontal portrait photo\n(JPG / PNG / WebP)")
        self.setFixedSize(320, 380)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("background: #282c34; color: #bbb; border: 1px solid #444;")
        self.pil = None
        self.pixmap_scaled = None
        self.offset = (0, 0)
        self.scale = 1.0
        self.points = None          # (7, 2) in photo pixel coordinates
        self.drag_idx = None

    def set_photo(self, pil_img, points):
        self.pil = pil_img.convert("RGB")
        self.points = np.array(points, np.float32)
        im = self.pil
        s = min(self.width() / im.width, self.height() / im.height)
        nw, nh = max(1, int(im.width * s)), max(1, int(im.height * s))
        self.scale = s
        self.offset = ((self.width() - nw) // 2, (self.height() - nh) // 2)
        resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
        q = QImage(resized.tobytes(), nw, nh, nw * 3, QImage.Format_RGB888)
        self.pixmap_scaled = QPixmap.fromImage(q.copy())
        self.update()

    def _to_widget(self, pt):
        return self.offset[0] + pt[0] * self.scale, self.offset[1] + pt[1] * self.scale

    def _to_photo(self, wx, wy):
        if self.pil is None:
            return 0.0, 0.0
        px = np.clip((wx - self.offset[0]) / max(self.scale, 1e-6), 0, self.pil.width - 1)
        py = np.clip((wy - self.offset[1]) / max(self.scale, 1e-6), 0, self.pil.height - 1)
        return float(px), float(py)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.pixmap_scaled is None or self.points is None:
            return
        p = QPainter(self)
        p.drawPixmap(self.offset[0], self.offset[1], self.pixmap_scaled)
        for i, pt in enumerate(self.points):
            wx, wy = self._to_widget(pt)
            c = DOT_COLOURS[i]
            p.setPen(QPen(Qt.black, 2))
            p.setBrush(c)
            p.drawEllipse(int(wx) - 5, int(wy) - 5, 10, 10)
            p.setPen(QPen(Qt.black, 1))
            p.drawText(int(wx) + 8, int(wy) + 4, SHORT_LABELS[i])
            p.setPen(QPen(c, 1))
            p.drawText(int(wx) + 7, int(wy) + 3, SHORT_LABELS[i])
        p.end()

    def mousePressEvent(self, e):
        if self.points is None:
            return
        mx, my = e.position().x(), e.position().y()
        best, dist = None, 18.0
        for i, pt in enumerate(self.points):
            wx, wy = self._to_widget(pt)
            d = ((mx - wx) ** 2 + (my - wy) ** 2) ** 0.5
            if d < dist:
                best, dist = i, d
        self.drag_idx = best

    def mouseMoveEvent(self, e):
        if self.drag_idx is not None and self.points is not None:
            self.points[self.drag_idx] = self._to_photo(e.position().x(), e.position().y())
            self.update()

    def mouseReleaseEvent(self, e):
        if self.drag_idx is not None:
            self.drag_idx = None
            self.changed.emit()


class PreviewHead(QLabel):
    """3D rotating preview of the baked PES 2013 head (drag to orbit, scroll to zoom, double-click to reset)."""

    def __init__(self):
        super().__init__("Select a player or template face")
        self.setFixedSize(340, 340)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("background: #343a44; color: #ccc; border: 1px solid #444;")
        self.parts = []
        self.yaw, self.pitch, self.zoom = 14.0, -4.0, 1.0
        self.last = None

    def draw(self, fast=False):
        if not self.parts:
            self.setPixmap(QPixmap())
            self.setText("Select a player or template face")
            return
        if fast:
            im = faces13.render(self.parts, self.yaw, 200, pitch=self.pitch, zoom=self.zoom, supersample=1)
            q = QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
            pm = QPixmap.fromImage(q.copy()).scaled(340, 340, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        else:
            im = faces13.render(self.parts, self.yaw, 340, pitch=self.pitch, zoom=self.zoom, supersample=2)
            q = QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
            pm = QPixmap.fromImage(q.copy())
        self.setPixmap(pm)

    def mousePressEvent(self, e):
        self.last = (e.position().x(), e.position().y())

    def mouseMoveEvent(self, e):
        if self.last is not None:
            dx = e.position().x() - self.last[0]
            dy = e.position().y() - self.last[1]
            self.yaw += dx * 0.65
            self.pitch = max(-35.0, min(35.0, self.pitch + dy * 0.45))
            self.last = (e.position().x(), e.position().y())
            self.draw(fast=True)

    def mouseReleaseEvent(self, e):
        if self.last is not None:
            self.last = None
            self.draw(fast=False)

    def wheelEvent(self, e):
        step = 1.10 if e.angleDelta().y() > 0 else 1 / 1.10
        self.zoom = max(0.65, min(2.0, self.zoom * step))
        self.draw(fast=False)

    def mouseDoubleClickEvent(self, e):
        self.yaw, self.pitch, self.zoom = 14.0, -4.0, 1.0
        self.draw(fast=False)


class FaceMakerPanel(QWidget):
    """Embedded Face Maker tab inside FacesTab: choose a player from the active PES 2013 teams,
    load a portrait photo, adjust 3D shape & skin tone, and save or install in Kitserver GDB."""
    installed = Signal()

    def __init__(self, main, faces_tab):
        super().__init__()
        self.main = main
        self.faces_tab = faces_tab
        self.template_bin = None
        self.hair_bin = None
        self.template_part = None
        self.hair_part = None
        self.baked = None
        self.gdb_map = {}           # pid -> (face_path, hair_path)

        # ---- Column 1: Teams & Squad Players (matching the Squads tab) ----
        self.team_filter = QLineEdit(placeholderText="Filter team...")
        self.team_list = QListWidget()
        self.player_filter = QLineEdit(placeholderText="Filter player...")
        self.player_list = QListWidget()
        b_tpl = QPushButton("Load custom template .bin...")
        col1 = QVBoxLayout()
        col1.addWidget(QLabel("1. Choose PES 2013 team (EDIT.bin / Libertadores)"))
        col1.addWidget(self.team_filter)
        col1.addWidget(self.team_list, 1)
        col1.addWidget(QLabel("Player in squad"))
        col1.addWidget(self.player_filter)
        col1.addWidget(self.player_list, 1)
        col1.addWidget(b_tpl)

        # ---- Column 2: Portrait photo & 7 landmarks ----
        self.canvas = LandmarkCanvas()
        b_photo = QPushButton("2. Load portrait photo...")
        b_bake = QPushButton("Bake photo onto 3D head")
        self.photo_note = QLabel("Drag the 7 dots onto the eyes, nose tip, mouth corners, forehead and chin.")
        self.photo_note.setWordWrap(True)
        col2 = QVBoxLayout()
        top2 = QHBoxLayout()
        top2.addWidget(b_photo)
        top2.addWidget(b_bake)
        col2.addLayout(top2)
        col2.addWidget(self.canvas, 0, Qt.AlignHCenter)
        col2.addWidget(self.photo_note)
        col2.addStretch(1)

        # ---- Column 3: Live 3D studio preview, sliders & Save/Install ----
        self.preview = PreviewHead()
        self.show_orig = QCheckBox("Show original template (compare)")
        self.s_shape = self._slider(0, 100, 45)
        self.s_match = self._slider(0, 100, 35)
        self.s_soft = self._slider(0, 100, 35)
        self.s_bright = self._slider(-40, 40, 0)
        self.s_warm = self._slider(-30, 30, 0)
        self.l_shape, self.l_match, self.l_soft, self.l_bright, self.l_warm = (
            QLabel("45%"), QLabel("35"), QLabel("35"), QLabel("0"), QLabel("0"),
        )
        form = QFormLayout()
        for title, sl, lbl in (
            ("3D head shape fit", self.s_shape, self.l_shape),
            ("Match skin tone", self.s_match, self.l_match),
            ("Edge softness", self.s_soft, self.l_soft),
            ("Brightness", self.s_bright, self.l_bright),
            ("Warmth", self.s_warm, self.l_warm),
        ):
            r = QHBoxLayout()
            r.addWidget(sl, 1)
            r.addWidget(lbl)
            form.addRow(title, r)

        self.pid_edit = QLineEdit(placeholderText="Player ID")
        self.name_edit = QLineEdit(placeholderText="Player name")
        id_row = QHBoxLayout()
        id_row.addWidget(QLabel("Player ID:"))
        id_row.addWidget(self.pid_edit, 1)
        id_row.addWidget(QLabel("Name:"))
        id_row.addWidget(self.name_edit, 2)

        b_save = QPushButton("Save face .bin...")
        b_gdb = QPushButton("3. Install in Kitserver (GDB)")
        b_gdb.setStyleSheet("font-weight: bold;")
        act_row = QHBoxLayout()
        act_row.addWidget(b_save)
        act_row.addWidget(b_gdb)

        self.status = QLabel("Pick a team and player on the left, then load a portrait photo.")
        self.status.setWordWrap(True)

        col3 = QVBoxLayout()
        col3.addWidget(self.preview, 0, Qt.AlignHCenter)
        col3.addWidget(QLabel("Drag to orbit, scroll to zoom, double-click to reset."), 0, Qt.AlignHCenter)
        col3.addWidget(self.show_orig)
        col3.addLayout(form)
        col3.addLayout(id_row)
        col3.addLayout(act_row)
        col3.addWidget(self.status)
        col3.addStretch(1)

        root = QHBoxLayout(self)
        root.addLayout(col1, 1)
        root.addLayout(col2, 1)
        root.addLayout(col3, 1)

        self.team_filter.textChanged.connect(self.fill_teams)
        self.team_list.currentItemChanged.connect(self.team_chosen)
        self.player_filter.textChanged.connect(self.apply_player_filter)
        self.player_list.currentItemChanged.connect(self.player_chosen)
        b_tpl.clicked.connect(self.load_custom_template)
        b_photo.clicked.connect(self.load_photo)
        b_bake.clicked.connect(self.bake)
        self.canvas.changed.connect(self.bake)
        self.show_orig.toggled.connect(lambda _: self.refresh_preview(fast=False))
        self.s_shape.valueChanged.connect(lambda v: (self.l_shape.setText("%d%%" % v), self.refresh_preview(fast=True)))
        self.s_shape.sliderReleased.connect(lambda: self.refresh_preview(fast=False))
        for sl, lbl in ((self.s_match, self.l_match), (self.s_soft, self.l_soft),
                        (self.s_bright, self.l_bright), (self.s_warm, self.l_warm)):
            sl.valueChanged.connect(lambda v, l=lbl: (l.setText(str(v)), self.refresh_preview(fast=True)))
            sl.sliderReleased.connect(lambda: self.refresh_preview(fast=False))
        b_save.clicked.connect(self.save_bin)
        b_gdb.clicked.connect(self.install_gdb)

    @staticmethod
    def _slider(lo, hi, val):
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        return s

    def game(self):
        return gamefiles.game_dir(self.main.gdb_field.text())

    def refresh_sources(self):
        """Reload GDB map and team list from the currently open EDIT.bin + Libertadores databases."""
        folder = self.main.gdb_field.text()
        self.gdb_map = {pid: (f, h) for pid, f, h in (gdb13.read_faces(folder) if folder else [])}
        self.fill_teams()

    def fill_teams(self):
        cur_id = self.team_list.currentItem().data(Qt.UserRole) if self.team_list.currentItem() else None
        cur_k = self.team_list.currentItem().data(Qt.UserRole + 1) if self.team_list.currentItem() else None
        self.team_list.clear()
        if self.main.eb is None:
            return
        f = steal.norm(self.team_filter.text())
        restore = None
        for k, src in [(-1, self.main.eb)] + list(enumerate(getattr(self.main, "libs", []))):
            for t in src.squad_teams():
                if f and f not in steal.norm(t.name()):
                    continue
                tag = "  [%s]" % src.short if k >= 0 else "  (national)" if t.national() else ""
                it = QListWidgetItem(t.name() + tag)
                it.setData(Qt.UserRole, t.id)
                it.setData(Qt.UserRole + 1, k)
                self.team_list.addItem(it)
                if t.id == cur_id and k == cur_k:
                    restore = it
        if restore is not None:
            self.team_list.setCurrentItem(restore)

    def _source_of(self, k):
        return self.main.eb if k < 0 else self.main.libs[k]

    def team_chosen(self, it, _=None):
        self.player_list.clear()
        if it is None or self.main.eb is None:
            return
        tid = it.data(Qt.UserRole)
        k = it.data(Qt.UserRole + 1)
        src = self._source_of(k)
        team = src.teams.get(tid)
        if team is None:
            return
        for pid, num in src.squad(team):
            if not pid:
                continue
            name = src.player_name(pid) or ("Player %d" % pid)
            badge = self._player_face_badge(src, pid)
            num_s = ("%2d" % num) if num and num != 0xFF else " -"
            row = QListWidgetItem("#%s  %s  (ID %d)  %s" % (num_s, name, pid, badge))
            row.setData(Qt.UserRole, (k, pid, name))
            self.player_list.addItem(row)
        self.apply_player_filter()

    def _player_face_badge(self, src, pid):
        if pid in self.gdb_map:
            return "[GDB]"
        try:
            a = src.padr(pid)
            _, face_raw = struct.unpack_from("<HH", src.data, a + 168)
            if (face_raw & 0x7FF) > 1:
                return "[Preset]"
        except Exception:
            pass
        return "[Base]"

    def apply_player_filter(self):
        q = steal.norm(self.player_filter.text())
        for i in range(self.player_list.count()):
            it = self.player_list.item(i)
            it.setHidden(bool(q) and q not in steal.norm(it.text()))

    def player_chosen(self, it, _=None):
        if it is None:
            return
        k, pid, name = it.data(Qt.UserRole)
        self.pid_edit.setText(str(pid))
        self.name_edit.setText(name)
        src = self._source_of(k)
        face_bin, hair_bin, note = self._load_player_template(src, pid)
        if face_bin:
            self.set_template(face_bin, hair_bin, pid=str(pid), name=name, note=note, hair_rgb=self._player_hair_rgb(src, pid))
        else:
            self.status.setText("Selected %s (ID %d). %s" % (name, pid, note))

    @staticmethod
    def _player_hair_rgb(src, pid):
        """Read Edit Mode hair RGB (0..255) from player record bytes 174/178/180 (doc 02), or None for preset hair."""
        try:
            a = src.padr(pid)
            if (src.data[a + 167] >> 6) & 1:
                return None                          # preset hair already carries its own colour texture
            r = ((struct.unpack_from("<H", src.data, a + 174)[0] >> 7) & 63) * 255 // 63
            g = ((struct.unpack_from("<H", src.data, a + 178)[0] >> 3) & 63) * 255 // 63
            b = ((struct.unpack_from("<H", src.data, a + 180)[0] >> 4) & 63) * 255 // 63
            if r == g == b == 0:
                return (38, 30, 24)
            return (r, g, b)
        except Exception:
            return None

    def _load_player_template(self, src, pid):
        """Load the best available 3D template face + hair for `pid` (GDB -> preset dt0c/dt0f -> dt0c #131 base)."""
        face_bin = hair_bin = None
        notes = []
        # 1. Kitserver GDB face if mapped
        if pid in self.gdb_map:
            fp, hp = self.gdb_map[pid]
            if fp and os.path.isfile(fp):
                try:
                    face_bin = open(fp, "rb").read()
                    notes.append("Template: GDB face.")
                except OSError:
                    pass
            if hp and os.path.isfile(hp):
                try:
                    hair_bin = open(hp, "rb").read()
                except OSError:
                    pass

        game = self.game()
        # 2. Game .img files (preset face/hair or default base head dt0c #131 + Edit Mode hair)
        if game:
            try:
                a = src.padr(pid)
                hair_raw, face_raw = struct.unpack_from("<HH", src.data, a + 168)
                hid, fid = hair_raw & 0x7FF, face_raw & 0x7FF
                preset_hair = bool((src.data[a + 167] >> 6) & 1)
            except Exception:
                hid, fid, preset_hair = 0, 1, False

            if face_bin is None:
                fref = faces13.face_entry_for_id(fid) or ("dt0c.img", faces13.FACE_FIRST)
                try:
                    face_bin = self.faces_tab.game_entry(game, fref[0], fref[1])[0]
                    notes.append("Template: %s #%d%s." % (
                        fref[0], fref[1], " (default base head)" if fid <= 1 else " (preset)"
                    ))
                except Exception as e:
                    notes.append("Could not read %s #%d (%s)." % (fref[0], fref[1], e))

            if hair_bin is None:
                href = faces13.hair_entry_for_id(hid, preset_hair)
                if href is None and fid > 1:
                    fref = faces13.face_entry_for_id(fid)
                    if fref:
                        ph = faces13.paired_hair(fref[0], fref[1])
                        if ph is not None:
                            href = (fref[0], ph)
                if href is not None:
                    try:
                        hair_bin = self.faces_tab.game_entry(game, href[0], href[1])[0]
                    except Exception:
                        pass
        elif face_bin is None:
            notes.append("Choose the PES 2013 game folder at the top to load the 3D base head automatically.")

        return face_bin, hair_bin, " ".join(notes)

    def set_template(self, face_bin, hair_bin=None, pid=None, name=None, note="", hair_rgb=None):
        """Set the 3D template head (and optional hair) and re-bake if a photo is already loaded."""
        try:
            self.template_part = faces13.load(face_bin)
        except faces13.FaceError as e:
            self.status.setText("Invalid template face: %s" % e)
            return
        self.template_bin = face_bin
        self.hair_bin = hair_bin
        try:
            if hair_bin:
                hm, ht = faces13.load(hair_bin)
                if hair_rgb is not None:
                    arr = np.asarray(ht, np.float32).copy()
                    tint = np.array(hair_rgb, np.float32) / 220.0
                    arr[:, :, :3] = np.clip(arr[:, :, :3] * tint[None, None, :], 0, 255)
                    ht = Image.fromarray(arr.astype(np.uint8), "RGBA")
                self.hair_part = (hm, ht)
            else:
                self.hair_part = None
        except faces13.FaceError:
            self.hair_part = None
        if pid is not None:
            self.pid_edit.setText(str(pid))
        if name is not None:
            self.name_edit.setText(str(name))
        self.baked = None
        if self.canvas.pil is not None and self.canvas.points is not None:
            self.bake()
        else:
            self.refresh_preview(fast=False)
            if note:
                self.status.setText(note + " Now load a portrait photo.")

    def load_custom_template(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Select template face (and optional hair) .bin", self.main.gdb_field.text(), "BIN (*.bin)"
        )
        if not files:
            return
        face_bin, hair_bin = self.template_bin, self.hair_bin
        for p in files:
            data = open(p, "rb").read()
            got = faces13._peek(data[:4096])
            if got and got[0] == "hair":
                hair_bin = data
            else:
                face_bin = data
        if face_bin:
            self.set_template(face_bin, hair_bin, note="Loaded custom template .bin.")

    def colour_settings(self):
        return facemaker13.FaceColour(
            match=self.s_match.value(),
            softness=self.s_soft.value(),
            brightness=self.s_bright.value(),
            warmth=self.s_warm.value(),
        )

    def load_photo(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select portrait photo", "", "Images (*.jpg *.jpeg *.png *.webp *.bmp)"
        )
        if not path:
            return
        try:
            im = Image.open(path).convert("RGB")
            if max(im.size) > 1200:
                im.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
            pts, auto = facemaker13.detect_photo_landmarks(im)
            self.canvas.set_photo(im, pts)
            self.photo_note.setText(
                "Landmarks detected automatically with MediaPipe. Drag any dot to fine-tune."
                if auto else
                "Estimated landmarks placed. Drag the 7 dots onto the eyes, nose, mouth, forehead & chin."
            )
            if self.template_bin:
                self.bake()
            else:
                self.status.setText("Photo loaded. Now select a player on the left (or load a template .bin).")
        except Exception as e:
            QMessageBox.warning(self, "Face Maker", str(e))

    def bake(self):
        if self.template_bin is None:
            self.status.setText("Select a player on the left (or load a template .bin) first.")
            return
        if self.canvas.pil is None or self.canvas.points is None:
            return
        try:
            self.baked = facemaker13.bake_face(self.template_bin, self.canvas.pil, self.canvas.points)
            self.show_orig.setChecked(False)
            self.refresh_preview(fast=False)
            self.status.setText("Baked onto PES 2013 3D head. Adjust 3D shape, skin tone or edge softness.")
        except Exception as e:
            self.status.setText("Bake failed: %s" % e)

    def refresh_preview(self, fast=False):
        if self.template_part is None:
            self.preview.parts = []
            self.preview.draw(fast=fast)
            return
        if self.baked is None or self.show_orig.isChecked():
            parts = [self.template_part]
        else:
            tex = self.baked.composite_image(self.colour_settings())
            meshes = self.baked.preview_meshes(self.s_shape.value() / 100.0)
            parts = [(meshes, tex)]
        if self.hair_part is not None:
            parts.append(self.hair_part)
        self.preview.parts = parts
        self.preview.draw(fast=fast)

    def _build(self):
        if self.baked is None:
            QMessageBox.warning(self, "Face Maker", "Select a player and load a portrait photo first.")
            return None
        try:
            return self.baked.build_bin(self.colour_settings(), shape_fit=self.s_shape.value() / 100.0)
        except Exception as e:
            QMessageBox.warning(self, "Face Maker", "Could not build face .bin: %s" % e)
            return None

    def save_bin(self):
        data = self._build()
        if not data:
            return
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", self.name_edit.text().strip()) or "face"
        path, _ = QFileDialog.getSaveFileName(self, "Save PES 2013 face .bin", safe + "_face.bin", "BIN (*.bin)")
        if path:
            with open(path, "wb") as f:
                f.write(data)
            self.status.setText("Saved %s (%d bytes)." % (path, len(data)))

    def install_gdb(self):
        data = self._build()
        if not data:
            return
        gdb_folder = self.main.gdb_field.text()
        if not gdb_folder:
            QMessageBox.warning(self, "Face Maker", "Choose the PES 2013 / kitserver folder at the top first.")
            return
        pid_s = self.pid_edit.text().strip()
        if not pid_s.isdigit() or int(pid_s) <= 0:
            QMessageBox.warning(self, "Face Maker", "Enter a valid numeric Player ID for GDB\\faces\\map.txt.")
            return
        pid = int(pid_s)
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", self.name_edit.text().strip()) or ("player_%d" % pid)
        map_path = gdb13.faces_map(gdb_folder)
        if map_path:
            faces_root = os.path.dirname(map_path)
        elif os.path.isdir(os.path.join(gdb_folder, "kitserver", "GDB")):
            faces_root = os.path.join(gdb_folder, "kitserver", "GDB", "faces")
        elif os.path.isdir(os.path.join(gdb_folder, "GDB")):
            faces_root = os.path.join(gdb_folder, "GDB", "faces")
        else:
            faces_root = os.path.join(gdb_folder, "faces")

        rel_dir = os.path.join("OTPE", "%d_%s" % (pid, safe))
        abs_dir = os.path.join(faces_root, rel_dir)
        os.makedirs(abs_dir, exist_ok=True)
        face_rel = os.path.join(rel_dir, "face.bin")
        with open(os.path.join(abs_dir, "face.bin"), "wb") as f:
            f.write(data)
        hair_rel = ""
        if self.hair_bin:
            hair_rel = os.path.join(rel_dir, "hair.bin")
            with open(os.path.join(abs_dir, "hair.bin"), "wb") as f:
                f.write(self.hair_bin)
        written_map = gdb13.set_face(gdb_folder, pid, face_rel, hair_rel)
        self.gdb_map[pid] = (os.path.join(abs_dir, "face.bin"), os.path.join(abs_dir, "hair.bin") if hair_rel else "")
        self.installed.emit()
        self.status.setText("Installed for Player %d in %s (map.txt backed up & updated)." % (pid, abs_dir))
        QMessageBox.information(
            self, "Installed in Kitserver",
            "Installed face for Player %d:\n%s\n\nUpdated: %s" % (pid, abs_dir, written_map),
        )
