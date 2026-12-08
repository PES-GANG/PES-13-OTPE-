"""Face Maker panel (tab inside Faces): pick a player from the active PES 2013 teams (EDIT.bin / Libertadores),
zoom/pan portrait photos to place the 7 landmarks accurately, tune skin colour & 3D head sculpt live at 10+ FPS,
and save or install directly in Kitserver GDB."""

import os
import re
import struct

import numpy as np
from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSlider, QTabWidget, QVBoxLayout, QWidget)

from . import afs, faces13, facemaker13, gamefiles, gdb13, steal


# 19-point mask dot colours: eyes (0..3), brows (4..7), nose (8..10), mouth (11..14), contour (15..18)
DOT_COLOURS = (
    QColor(60, 210, 255), QColor(60, 210, 255), QColor(60, 210, 255), QColor(60, 210, 255),
    QColor(150, 235, 190), QColor(150, 235, 190), QColor(150, 235, 190), QColor(150, 235, 190),
    QColor(255, 220, 60), QColor(255, 220, 60), QColor(255, 220, 60),
    QColor(255, 110, 120), QColor(255, 110, 120), QColor(255, 110, 120), QColor(255, 110, 120),
    QColor(120, 245, 120), QColor(120, 245, 120), QColor(120, 245, 120), QColor(120, 245, 120),
)


class LandmarkCanvas(QLabel):
    """Displays the portrait photo with smooth zoom/pan and a 19-point draggable wireframe face mask."""
    changed = Signal()

    def __init__(self):
        super().__init__("Load a frontal portrait photo\n(JPG / PNG / WebP)")
        self.setFixedSize(330, 390)
        self.setAlignment(Qt.AlignCenter)
        self.setMouseTracking(True)
        self.setStyleSheet("background: #282c34; color: #bbb; border: 1px solid #444;")
        self.pil = None
        self.full_pixmap = None
        self.base_scale = 1.0
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.points = None          # (19, 2) in photo pixel coordinates
        self.drag_idx = None
        self.hover_idx = None
        self.panning = None
        self.move_mask_mode = False
        self.mask_drag = None       # (start_photo_x, start_photo_y, points_copy)

    def set_photo(self, pil_img, points):
        self.pil = pil_img.convert("RGB")
        self.points = np.array(points, np.float32)
        im = self.pil
        q = QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
        self.full_pixmap = QPixmap.fromImage(q.copy())
        self.base_scale = min(self.width() / im.width, self.height() / im.height)
        self.zoom_to_face()

    @property
    def scale(self):
        return self.base_scale * self.zoom

    def scale_mask(self, factor):
        """Scale all 19 mask points together around their centroid."""
        if self.pil is None or self.points is None:
            return
        c = self.points.mean(axis=0, keepdims=True)
        self.points = c + (self.points - c) * float(factor)
        self.points[:, 0] = np.clip(self.points[:, 0], 1, self.pil.width - 2)
        self.points[:, 1] = np.clip(self.points[:, 1], 1, self.pil.height - 2)
        self.update()
        self.changed.emit()

    def reset_zoom(self):
        if self.pil is None:
            return
        self.zoom = 1.0
        nw = self.pil.width * self.scale
        nh = self.pil.height * self.scale
        self.pan_x = (self.width() - nw) * 0.5
        self.pan_y = (self.height() - nh) * 0.5
        self.update()

    def zoom_to_face(self):
        """Zoom and centre onto the 19-point face mask so wide/waist-up portraits are easy to align."""
        if self.pil is None or self.points is None:
            return
        pmin = self.points.min(axis=0)
        pmax = self.points.max(axis=0)
        fw = max(float(pmax[0] - pmin[0]), 20.0)
        fh = max(float(pmax[1] - pmin[1]), 24.0)
        target_scale = min((self.width() * 0.58) / fw, (self.height() * 0.60) / fh)
        self.zoom = float(np.clip(target_scale / max(self.base_scale, 1e-6), 1.0, 10.0))
        cx, cy = 0.5 * (pmin[0] + pmax[0]), 0.5 * (pmin[1] + pmax[1])
        self.pan_x = self.width() * 0.5 - cx * self.scale
        self.pan_y = self.height() * 0.5 - cy * self.scale
        self.update()

    def _to_widget(self, pt):
        return self.pan_x + pt[0] * self.scale, self.pan_y + pt[1] * self.scale

    def _to_photo(self, wx, wy):
        if self.pil is None:
            return 0.0, 0.0
        px = np.clip((wx - self.pan_x) / max(self.scale, 1e-6), 0, self.pil.width - 1)
        py = np.clip((wy - self.pan_y) / max(self.scale, 1e-6), 0, self.pil.height - 1)
        return float(px), float(py)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.full_pixmap is None or self.points is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        dest = QRectF(self.pan_x, self.pan_y, self.pil.width * self.scale, self.pil.height * self.scale)
        p.drawPixmap(dest, self.full_pixmap, QRectF(0, 0, self.pil.width, self.pil.height))

        wpts = [QPointF(*self._to_widget(pt)) for pt in self.points]
        # Translucent contour polygon fill
        if len(wpts) >= 19:
            poly = QPolygonF([wpts[i] for i in facemaker13.CONTOUR_INDICES])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(80, 220, 255, 28))
            p.drawPolygon(poly)
            # Wireframe guide lines
            p.setPen(QPen(QColor(255, 255, 255, 150), 1.25))
            for a, b in facemaker13.MASK_EDGES:
                p.drawLine(wpts[a], wpts[b])

        # Control dots
        for i, wp in enumerate(wpts):
            c = DOT_COLOURS[i % len(DOT_COLOURS)]
            r = 5.5 if (i == self.hover_idx or i == self.drag_idx) else 3.8
            p.setPen(QPen(Qt.black, 1.5))
            p.setBrush(c)
            p.drawEllipse(wp, r, r)

        # Clean hover/drag label badge at top-left (no clutter on top of the face)
        active = self.drag_idx if self.drag_idx is not None else self.hover_idx
        if active is not None and active < len(facemaker13.LANDMARK_NAMES):
            label = facemaker13.LANDMARK_NAMES[active]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 175))
            p.drawRoundedRect(6, 6, 128, 22, 4, 4)
            p.setPen(DOT_COLOURS[active % len(DOT_COLOURS)])
            p.drawText(12, 21, label)
        p.end()

    def wheelEvent(self, e):
        if self.pil is None:
            return
        if e.modifiers() & Qt.ShiftModifier:
            step = 1.06 if e.angleDelta().y() > 0 else 1.0 / 1.06
            self.scale_mask(step)
            return
        mx, my = e.position().x(), e.position().y()
        px, py = (mx - self.pan_x) / max(self.scale, 1e-6), (my - self.pan_y) / max(self.scale, 1e-6)
        step = 1.22 if e.angleDelta().y() > 0 else 1.0 / 1.22
        self.zoom = float(np.clip(self.zoom * step, 0.8, 10.0))
        self.pan_x = mx - px * self.scale
        self.pan_y = my - py * self.scale
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.zoom > 1.2:
            self.reset_zoom()
        else:
            self.zoom_to_face()

    def mousePressEvent(self, e):
        if self.points is None:
            return
        mx, my = e.position().x(), e.position().y()
        if e.button() == Qt.LeftButton:
            if self.move_mask_mode or (e.modifiers() & Qt.ShiftModifier):
                px, py = self._to_photo(mx, my)
                self.mask_drag = (px, py, self.points.copy())
                return
            best, dist = None, 13.0
            for i, pt in enumerate(self.points):
                wx, wy = self._to_widget(pt)
                d = ((mx - wx) ** 2 + (my - wy) ** 2) ** 0.5
                if d < dist:
                    best, dist = i, d
            if best is not None:
                self.drag_idx = best
                self.update()
                return
        self.panning = (mx, my, self.pan_x, self.pan_y)

    def mouseMoveEvent(self, e):
        mx, my = e.position().x(), e.position().y()
        if self.mask_drag is not None and self.points is not None:
            sx, sy, p0 = self.mask_drag
            px, py = self._to_photo(mx, my)
            self.points = p0 + np.array([px - sx, py - sy], np.float32)
            self.points[:, 0] = np.clip(self.points[:, 0], 1, self.pil.width - 2)
            self.points[:, 1] = np.clip(self.points[:, 1], 1, self.pil.height - 2)
            self.update()
            return
        if self.drag_idx is not None and self.points is not None:
            self.points[self.drag_idx] = self._to_photo(mx, my)
            self.update()
            return
        if self.panning is not None:
            sx, sy, px0, py0 = self.panning
            self.pan_x = px0 + (mx - sx)
            self.pan_y = py0 + (my - sy)
            self.update()
            return
        if self.points is not None:
            best, dist = None, 13.0
            for i, pt in enumerate(self.points):
                wx, wy = self._to_widget(pt)
                d = ((mx - wx) ** 2 + (my - wy) ** 2) ** 0.5
                if d < dist:
                    best, dist = i, d
            if best != self.hover_idx:
                self.hover_idx = best
                self.update()

    def mouseReleaseEvent(self, e):
        if self.mask_drag is not None:
            self.mask_drag = None
            self.changed.emit()
        if self.drag_idx is not None:
            self.drag_idx = None
            self.changed.emit()
        self.panning = None


class PreviewHead(QLabel):
    """Fast 3D head viewer (10+ FPS while dragging/sculpting, 2x AA on release).
    Supports orbit mode (yaw/pitch + zoom) and direct 3D drag-sculpt mode."""
    sculpt_drag = Signal(object, object, bool)       # (center_3d, delta_3d, finished)

    def __init__(self):
        super().__init__("Select a player or template face")
        self.setFixedSize(340, 340)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("background: #343a44; color: #ccc; border: 1px solid #444;")
        self.parts = []
        self.yaw, self.pitch, self.zoom = 14.0, -4.0, 1.0
        self.last = None
        self.sculpt_mode = False
        self.sculpt_anchor = None                    # (center_3d, start_x, start_y)

    def _rot_matrix(self):
        ay, ap = np.radians(self.yaw), np.radians(self.pitch)
        cy, sy, cp, sp = np.cos(ay), np.sin(ay), np.cos(ap), np.sin(ap)
        ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], np.float32)
        rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], np.float32)
        return rx @ ry

    def _pick_vertex(self, mx, my):
        """Find the nearest front-facing 3D skin vertex under widget pixel (mx, my)."""
        if not self.parts:
            return None
        meshes = self.parts[0][0]
        skin = max((m for m in meshes if m[1][:, 0].max() >= 0), key=lambda m: len(m[0]), default=None)
        if skin is None:
            return None
        pos = skin[0]
        rot = self._rot_matrix()
        p = pos @ rot.T
        size = self.width()
        cam_z = 0.72
        scale = (size / 0.29) * float(self.zoom)
        persp = cam_z / np.maximum(cam_z - p[:, 2], 0.15)
        sx = size * 0.5 + p[:, 0] * scale * persp
        sy = size * 0.5 - (p[:, 1] - 0.036) * scale * persp
        d2 = (sx - mx) ** 2 + (sy - my) ** 2
        front = p[:, 2] > -0.02
        if not front.any():
            return None
        idx = np.nonzero(front)[0][int(np.argmin(d2[front]))]
        if d2[idx] > 28.0 ** 2:
            return None
        return pos[idx].copy()

    def draw(self, fast=False):
        if not self.parts:
            self.setPixmap(QPixmap())
            self.setText("Select a player or template face")
            return
        if fast:
            im = faces13.render(self.parts, self.yaw, 190, pitch=self.pitch, zoom=self.zoom, supersample=1, fast=True)
            q = QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
            pm = QPixmap.fromImage(q.copy()).scaled(340, 340, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        else:
            im = faces13.render(self.parts, self.yaw, 340, pitch=self.pitch, zoom=self.zoom, supersample=2, fast=False)
            q = QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
            pm = QPixmap.fromImage(q.copy())
        self.setPixmap(pm)

    def mousePressEvent(self, e):
        mx, my = e.position().x(), e.position().y()
        if self.sculpt_mode and e.button() == Qt.LeftButton:
            v = self._pick_vertex(mx, my)
            if v is not None:
                self.sculpt_anchor = (v, mx, my)
                return
        self.last = (mx, my)

    def mouseMoveEvent(self, e):
        mx, my = e.position().x(), e.position().y()
        if self.sculpt_anchor is not None:
            center, sx, sy = self.sculpt_anchor
            scale = (self.width() / 0.29) * float(self.zoom)
            dx_cam = np.array([(mx - sx) / scale, -(my - sy) / scale, 0.0], np.float32)
            disp_model = np.clip(dx_cam @ self._rot_matrix(), -0.016, 0.016)
            self.sculpt_drag.emit(center, disp_model, False)
            return
        if self.last is not None:
            dx = mx - self.last[0]
            dy = my - self.last[1]
            self.yaw += dx * 0.65
            self.pitch = max(-35.0, min(35.0, self.pitch + dy * 0.45))
            self.last = (mx, my)
            self.draw(fast=True)

    def mouseReleaseEvent(self, e):
        if self.sculpt_anchor is not None:
            center, sx, sy = self.sculpt_anchor
            mx, my = e.position().x(), e.position().y()
            scale = (self.width() / 0.29) * float(self.zoom)
            dx_cam = np.array([(mx - sx) / scale, -(my - sy) / scale, 0.0], np.float32)
            disp_model = np.clip(dx_cam @ self._rot_matrix(), -0.016, 0.016)
            self.sculpt_anchor = None
            self.sculpt_drag.emit(center, disp_model, True)
            return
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
    load a portrait photo with zoom/pan, adjust colour & 3D head sculpt live, and save or install in GDB."""
    installed = Signal()

    def __init__(self, main, faces_tab):
        super().__init__()
        self.main = main
        self.faces_tab = faces_tab
        self.template_bin = None
        self.hair_bin = None
        self.template_part = None
        self.template_lm = None
        self.hair_part = None
        self.baked = None
        self.gdb_map = {}           # pid -> (face_path, hair_path)
        self.sculpt_strokes = []    # committed [(center_3d, disp_3d, radius)]
        self.live_stroke = None     # active drag stroke preview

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

        # ---- Column 2: Portrait photo (with zoom/pan) & 19-point draggable wireframe mask ----
        self.canvas = LandmarkCanvas()
        b_photo = QPushButton("2. Load portrait photo...")
        b_bake = QPushButton("Bake photo")
        self.cb_move_mask = QCheckBox("Move whole mask")
        b_m_down = QPushButton("Mask -")
        b_m_up = QPushButton("Mask +")
        b_zface = QPushButton("Zoom to face")
        b_zreset = QPushButton("Reset zoom")
        self.photo_note = QLabel("Drag dots to fine-tune the 19-pt mask (hover for name). Shift+drag or checkbox moves whole mask; Shift+wheel scales mask.")
        self.photo_note.setWordWrap(True)
        col2 = QVBoxLayout()
        top2 = QHBoxLayout()
        top2.addWidget(b_photo)
        top2.addWidget(b_bake)
        mask2 = QHBoxLayout()
        mask2.addWidget(self.cb_move_mask, 1)
        mask2.addWidget(b_m_down)
        mask2.addWidget(b_m_up)
        zoom2 = QHBoxLayout()
        zoom2.addWidget(b_zface)
        zoom2.addWidget(b_zreset)
        col2.addLayout(top2)
        col2.addWidget(self.canvas, 0, Qt.AlignHCenter)
        col2.addLayout(mask2)
        col2.addLayout(zoom2)
        col2.addWidget(self.photo_note)
        col2.addStretch(1)

        # ---- Column 3: Live 3D studio preview, Colour & 3D Sculpt tabs, Save/Install ----
        self.preview = PreviewHead()
        self.show_orig = QCheckBox("Show original template (compare)")

        # Mini-tab A: Colour & Blend
        self.s_shape = self._slider(0, 100, 35)
        self.s_match = self._slider(0, 100, 65)
        self.s_soft = self._slider(0, 100, 50)
        self.s_bright = self._slider(-40, 40, 0)
        self.s_warm = self._slider(-30, 30, 0)
        self.l_shape, self.l_match, self.l_soft, self.l_bright, self.l_warm = (
            QLabel("35%"), QLabel("65"), QLabel("50"), QLabel("0"), QLabel("0"),
        )
        tab_col = QWidget()
        f_col = QFormLayout(tab_col)
        for title, sl, lbl in (
            ("Photo 3D shape fit", self.s_shape, self.l_shape),
            ("Match skin tone", self.s_match, self.l_match),
            ("Edge softness", self.s_soft, self.l_soft),
            ("Brightness", self.s_bright, self.l_bright),
            ("Warmth", self.s_warm, self.l_warm),
        ):
            r = QHBoxLayout()
            r.addWidget(sl, 1)
            r.addWidget(lbl)
            f_col.addRow(title, r)

        # Mini-tab B: 3D Sculpt (sliders + direct 3D drag pull/stretch)
        self.cb_sculpt = QCheckBox("Drag 3D head to sculpt (pull/stretch)")
        b_undo_sc = QPushButton("Undo")
        b_reset_sc = QPushButton("Reset sculpt")
        self.s_w = self._slider(-30, 30, 0)
        self.s_h = self._slider(-30, 30, 0)
        self.s_jaw = self._slider(-30, 30, 0)
        self.s_nose = self._slider(-30, 30, 0)
        self.s_cheek = self._slider(-30, 30, 0)
        self.l_w, self.l_h, self.l_jaw, self.l_nose, self.l_cheek = (QLabel("0") for _ in range(5))
        tab_sc = QWidget()
        v_sc = QVBoxLayout(tab_sc)
        sc_top = QHBoxLayout()
        sc_top.addWidget(self.cb_sculpt, 1)
        sc_top.addWidget(b_undo_sc)
        sc_top.addWidget(b_reset_sc)
        v_sc.addLayout(sc_top)
        f_sc = QFormLayout()
        for title, sl, lbl in (
            ("Face width", self.s_w, self.l_w),
            ("Face height / stretch", self.s_h, self.l_h),
            ("Jaw width", self.s_jaw, self.l_jaw),
            ("Nose size", self.s_nose, self.l_nose),
            ("Cheeks", self.s_cheek, self.l_cheek),
        ):
            r = QHBoxLayout()
            r.addWidget(sl, 1)
            r.addWidget(lbl)
            f_sc.addRow(title, r)
        v_sc.addLayout(f_sc)

        self.ctrl_tabs = QTabWidget()
        self.ctrl_tabs.addTab(tab_col, "Colour & Blend")
        self.ctrl_tabs.addTab(tab_sc, "3D Sculpt")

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
        col3.addWidget(QLabel("Left-drag: orbit (or sculpt in 3D Sculpt tab). Right-drag: orbit. Wheel: zoom."), 0, Qt.AlignHCenter)
        col3.addWidget(self.show_orig)
        col3.addWidget(self.ctrl_tabs)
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
        self.cb_move_mask.toggled.connect(lambda on: setattr(self.canvas, "move_mask_mode", bool(on)))
        b_m_down.clicked.connect(lambda: self.canvas.scale_mask(1.0 / 1.08))
        b_m_up.clicked.connect(lambda: self.canvas.scale_mask(1.08))
        b_zface.clicked.connect(self.canvas.zoom_to_face)
        b_zreset.clicked.connect(self.canvas.reset_zoom)
        self.canvas.changed.connect(self.bake)
        self.show_orig.toggled.connect(lambda _: self.refresh_preview(fast=False))
        self.s_shape.valueChanged.connect(lambda v: (self.l_shape.setText("%d%%" % v), self.refresh_preview(fast=True)))
        self.s_shape.sliderReleased.connect(lambda: self.refresh_preview(fast=False))
        for sl, lbl in ((self.s_match, self.l_match), (self.s_soft, self.l_soft),
                        (self.s_bright, self.l_bright), (self.s_warm, self.l_warm),
                        (self.s_w, self.l_w), (self.s_h, self.l_h), (self.s_jaw, self.l_jaw),
                        (self.s_nose, self.l_nose), (self.s_cheek, self.l_cheek)):
            sl.valueChanged.connect(lambda v, l=lbl: (l.setText(str(v)), self.refresh_preview(fast=True)))
            sl.sliderReleased.connect(lambda: self.refresh_preview(fast=False))
        self.cb_sculpt.toggled.connect(self._toggle_sculpt)
        self.preview.sculpt_drag.connect(self._on_sculpt_drag)
        b_undo_sc.clicked.connect(self.undo_sculpt)
        b_reset_sc.clicked.connect(self.reset_sculpt)
        b_save.clicked.connect(self.save_bin)
        b_gdb.clicked.connect(self.install_gdb)

    @staticmethod
    def _slider(lo, hi, val):
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        return s

    def _toggle_sculpt(self, on):
        self.preview.sculpt_mode = bool(on)
        self.preview.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)

    def _on_sculpt_drag(self, center, disp, finished):
        stroke = (center, disp, 0.028)
        if finished:
            if float(np.linalg.norm(disp)) > 0.0005:
                self.sculpt_strokes.append(stroke)
            self.live_stroke = None
            self.refresh_preview(fast=False)
        else:
            self.live_stroke = stroke
            self.refresh_preview(fast=True)

    def undo_sculpt(self):
        if self.sculpt_strokes:
            self.sculpt_strokes.pop()
            self.refresh_preview(fast=False)

    def reset_sculpt(self):
        self.sculpt_strokes.clear()
        self.live_stroke = None
        for sl in (self.s_w, self.s_h, self.s_jaw, self.s_nose, self.s_cheek):
            sl.blockSignals(True)
            sl.setValue(0)
            sl.blockSignals(False)
        for lbl in (self.l_w, self.l_h, self.l_jaw, self.l_nose, self.l_cheek):
            lbl.setText("0")
        self.refresh_preview(fast=False)

    def sculpt_params(self):
        strokes = list(self.sculpt_strokes)
        if self.live_stroke is not None:
            strokes.append(self.live_stroke)
        return facemaker13.SculptParams(
            width=self.s_w.value(),
            height=self.s_h.value(),
            jaw=self.s_jaw.value(),
            nose=self.s_nose.value(),
            cheeks=self.s_cheek.value(),
            strokes=strokes,
        )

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
            self.set_template(face_bin, hair_bin, pid=str(pid), name=name, note=note,
                              hair_rgb=self._player_hair_rgb(src, pid))
        else:
            self.status.setText("Selected %s (ID %d). %s" % (name, pid, note))

    @staticmethod
    def _player_hair_rgb(src, pid):
        """Read Edit Mode hair RGB (0..255) from player record bytes 174/178/180 (doc 02), or None for preset hair."""
        try:
            a = src.padr(pid)
            if (src.data[a + 167] >> 6) & 1:
                return None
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
            self.template_lm = facemaker13.template_landmarks(self.template_part[0])
        except faces13.FaceError as e:
            self.status.setText("Invalid template face: %s" % e)
            return
        self.template_bin = face_bin
        self.hair_bin = hair_bin
        self.sculpt_strokes.clear()
        self.live_stroke = None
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
                self.status.setText(note + " Now load a portrait photo or use 3D Sculpt.")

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
            if max(im.size) > 1400:
                im.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
            pts, auto = facemaker13.detect_photo_landmarks(im)
            self.canvas.set_photo(im, pts)
            self.photo_note.setText(
                "MediaPipe landmarks detected (auto-zoomed). Wheel=zoom, drag dots to fine-tune."
                if auto else
                "Auto-zoomed to face. Wheel=zoom, drag empty=pan, drag the 7 dots onto eyes/nose/mouth/forehead/chin."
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
            self.status.setText("Baked onto PES 2013 3D head. Tune Colour & Blend or 3D Sculpt.")
        except Exception as e:
            self.status.setText("Bake failed: %s" % e)

    def refresh_preview(self, fast=False):
        if self.template_part is None:
            self.preview.parts = []
            self.preview.draw(fast=fast)
            return
        sc = self.sculpt_params()
        if self.show_orig.isChecked():
            parts = [self.template_part]
        elif self.baked is not None:
            tex = self.baked.composite_image(self.colour_settings())
            meshes = self.baked.preview_meshes(self.s_shape.value() / 100.0, sculpt=sc)
            parts = [(meshes, tex)]
        else:
            # Allow 3D sculpting directly on the player's existing head even without a photo
            has_s = bool(sc.width or sc.height or sc.jaw or sc.nose or sc.cheeks or sc.strokes)
            if has_s and self.template_lm is not None:
                wf = facemaker13.make_sculpt_warp(self.template_lm, sc)
                meshes = [(wf(m[0], 1.0), m[1], m[2], faces13._compute_normals(wf(m[0], 1.0), m[2]))
                          for m in self.template_part[0]]
                parts = [(meshes, self.template_part[1])]
            else:
                parts = [self.template_part]
        if self.hair_part is not None:
            parts.append(self.hair_part)
        self.preview.parts = parts
        self.preview.draw(fast=fast)

    def _build(self):
        if self.template_bin is None:
            QMessageBox.warning(self, "Face Maker", "Select a player or load a template .bin first.")
            return None
        sc = self.sculpt_params()
        try:
            if self.baked is not None:
                return self.baked.build_bin(self.colour_settings(), shape_fit=self.s_shape.value() / 100.0, sculpt=sc)
            wf = facemaker13.make_sculpt_warp(self.template_lm, sc)
            return facemaker13.repack_face_bin(self.template_bin, self.template_part[1], warp_fn=wf, shape_fit=1.0)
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
