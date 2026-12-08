"""Face Maker dialog: project a portrait photo onto a PES 2013 template head, adjust skin tone & edge softness
(adapted from AKralani/pes-2021-ai-face-generator), preview in 3D, and export or install in Kitserver GDB."""

import os
import re

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QSlider, QVBoxLayout)

from . import faces13, facemaker13, gdb13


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
        super().__init__("Load a frontal portrait photo (JPG / PNG / WebP)")
        self.setFixedSize(360, 420)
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
        super().__init__("Load a photo to bake onto this head")
        self.setFixedSize(360, 360)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("background: #343a44; color: #ccc; border: 1px solid #444;")
        self.parts = []
        self.yaw, self.pitch, self.zoom = 14.0, -4.0, 1.0
        self.last = None

    def draw(self, fast=False):
        if not self.parts:
            return
        if fast:
            im = faces13.render(self.parts, self.yaw, 200, pitch=self.pitch, zoom=self.zoom, supersample=1)
            q = QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
            pm = QPixmap.fromImage(q.copy()).scaled(360, 360, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        else:
            im = faces13.render(self.parts, self.yaw, 360, pitch=self.pitch, zoom=self.zoom, supersample=2)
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


class FaceMakerDialog(QDialog):
    """Generate a PES 2013 face .bin from a portrait photo and a template head."""

    def __init__(self, parent, template_bin, hair_bin=None, gdb_folder="", default_pid="", default_name=""):
        super().__init__(parent)
        self.setWindowTitle("PES 2013 Face Generator (from photo)")
        self.template_bin = template_bin
        self.hair_bin = hair_bin
        self.gdb_folder = gdb_folder
        self.baked = None
        self.result_bin = None
        self.template_part = faces13.load(template_bin)
        self.hair_part = faces13.load(hair_bin) if hair_bin else None

        # Left column: photo + landmarks
        self.canvas = LandmarkCanvas()
        b_photo = QPushButton("Load portrait photo...")
        b_bake = QPushButton("Bake photo onto 3D head")
        self.photo_note = QLabel("Drag the 7 dots onto the eyes, nose tip, mouth corners, forehead and chin.")
        self.photo_note.setWordWrap(True)
        left = QVBoxLayout()
        top_l = QHBoxLayout()
        top_l.addWidget(b_photo)
        top_l.addWidget(b_bake)
        left.addLayout(top_l)
        left.addWidget(self.canvas, 0, Qt.AlignHCenter)
        left.addWidget(self.photo_note)

        # Right column: 3D preview + colour sliders + export/install
        self.preview = PreviewHead()
        self.preview.parts = [self.template_part] + ([self.hair_part] if self.hair_part else [])
        self.preview.draw()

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

        self.pid_edit = QLineEdit(str(default_pid or ""))
        self.pid_edit.setPlaceholderText("Player ID (for GDB install)")
        self.name_edit = QLineEdit(str(default_name or ""))
        self.name_edit.setPlaceholderText("Player name (folder label)")
        id_row = QHBoxLayout()
        id_row.addWidget(QLabel("Player ID:"))
        id_row.addWidget(self.pid_edit, 1)
        id_row.addWidget(QLabel("Name:"))
        id_row.addWidget(self.name_edit, 2)

        b_save = QPushButton("Save face .bin...")
        b_gdb = QPushButton("Install in Kitserver (GDB)")
        b_use = QPushButton("Use in Faces tab")
        act_row = QHBoxLayout()
        for b in (b_save, b_gdb, b_use):
            act_row.addWidget(b)

        self.status = QLabel("Drag 3D head to rotate.")
        self.status.setWordWrap(True)

        right = QVBoxLayout()
        right.addWidget(self.preview, 0, Qt.AlignHCenter)
        right.addWidget(self.show_orig)
        right.addLayout(form)
        right.addLayout(id_row)
        right.addLayout(act_row)
        right.addWidget(self.status)

        main = QHBoxLayout(self)
        main.addLayout(left)
        main.addLayout(right)

        b_photo.clicked.connect(self.load_photo)
        b_bake.clicked.connect(self.bake)
        self.canvas.changed.connect(self.bake)
        self.show_orig.toggled.connect(self.refresh_preview)
        self.s_shape.valueChanged.connect(lambda v: (self.l_shape.setText("%d%%" % v), self.refresh_preview(fast=True)))
        self.s_shape.sliderReleased.connect(lambda: self.refresh_preview(fast=False))
        for sl, lbl in ((self.s_match, self.l_match), (self.s_soft, self.l_soft),
                        (self.s_bright, self.l_bright), (self.s_warm, self.l_warm)):
            sl.valueChanged.connect(lambda v, l=lbl: (l.setText(str(v)), self.refresh_preview(fast=True)))
            sl.sliderReleased.connect(lambda: self.refresh_preview(fast=False))
        b_save.clicked.connect(self.save_bin)
        b_gdb.clicked.connect(self.install_gdb)
        b_use.clicked.connect(self.use_in_tab)

    @staticmethod
    def _slider(lo, hi, val):
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        return s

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
            # Resize huge photos so baking stays snappy
            if max(im.size) > 1200:
                im.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
            pts, auto = facemaker13.detect_photo_landmarks(im)
            self.canvas.set_photo(im, pts)
            self.photo_note.setText(
                "Landmarks detected automatically with MediaPipe. Drag any dot to fine-tune."
                if auto else
                "Estimated landmarks placed. Drag the 7 dots onto the eyes, nose, mouth, forehead & chin."
            )
            self.bake()
        except Exception as e:
            QMessageBox.warning(self, "Face Generator", str(e))

    def bake(self):
        if self.canvas.pil is None or self.canvas.points is None:
            return
        try:
            self.baked = facemaker13.bake_face(self.template_bin, self.canvas.pil, self.canvas.points)
            self.show_orig.setChecked(False)
            self.refresh_preview()
            self.status.setText("Baked onto PES 2013 3D head. Adjust skin tone / edge softness or drag to rotate.")
        except Exception as e:
            self.status.setText("Bake failed: %s" % e)

    def refresh_preview(self, fast=False):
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
            QMessageBox.warning(self, "Face Generator", "Load a portrait photo first.")
            return None
        try:
            return self.baked.build_bin(self.colour_settings(), shape_fit=self.s_shape.value() / 100.0)
        except Exception as e:
            QMessageBox.warning(self, "Face Generator", "Could not build face .bin: %s" % e)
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
            self.result_bin = data
            self.status.setText("Saved %s (%d bytes)." % (path, len(data)))

    def install_gdb(self):
        data = self._build()
        if not data:
            return
        if not self.gdb_folder:
            QMessageBox.warning(self, "Face Generator", "Choose the PES 2013 / kitserver folder at the top first.")
            return
        pid_s = self.pid_edit.text().strip()
        if not pid_s.isdigit() or int(pid_s) <= 0:
            QMessageBox.warning(self, "Face Generator", "Enter a valid numeric Player ID for GDB\\faces\\map.txt.")
            return
        pid = int(pid_s)
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", self.name_edit.text().strip()) or ("player_%d" % pid)
        map_path = gdb13.faces_map(self.gdb_folder)
        if map_path:
            faces_root = os.path.dirname(map_path)
        elif os.path.isdir(os.path.join(self.gdb_folder, "kitserver", "GDB")):
            faces_root = os.path.join(self.gdb_folder, "kitserver", "GDB", "faces")
        elif os.path.isdir(os.path.join(self.gdb_folder, "GDB")):
            faces_root = os.path.join(self.gdb_folder, "GDB", "faces")
        else:
            faces_root = os.path.join(self.gdb_folder, "faces")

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
        written_map = gdb13.set_face(self.gdb_folder, pid, face_rel, hair_rel)
        self.result_bin = data
        self.status.setText("Installed for Player %d in %s (map.txt backed up & updated)." % (pid, abs_dir))
        QMessageBox.information(
            self, "Installed in Kitserver",
            "Installed face for Player %d:\n%s\n\nUpdated: %s" % (pid, abs_dir, written_map),
        )

    def use_in_tab(self):
        data = self._build()
        if not data:
            return
        self.result_bin = data
        self.accept()
