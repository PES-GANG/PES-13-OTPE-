"""Faces tab: look at the faces and hair of kitserver (GDB\\faces), of the game's own .img files and of loose .bin."""

import os
import struct

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressDialog, QPushButton, QTabWidget, QVBoxLayout,
                               QWidget)

from . import afs, faces13, facemaker_dialog, gamefiles, gdb13


class Head(QLabel):
    """3D head viewer: drag to orbit (yaw + pitch), scroll to zoom, double-click to reset."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.yaw, self.pitch, self.zoom = 18.0, -4.0, 1.0
        self.last = None
        self.setFixedSize(480, 480)
        self.setAlignment(Qt.AlignCenter)

    def draw(self, fast=False):
        if not self.parts:
            self.setText("Choose a face")
            return
        if fast:
            im = faces13.render(self.parts, self.yaw, 210, pitch=self.pitch, zoom=self.zoom, supersample=1, fast=True)
            q = QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
            pm = QPixmap.fromImage(q.copy()).scaled(480, 480, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        else:
            im = faces13.render(self.parts, self.yaw, 480, pitch=self.pitch, zoom=self.zoom, supersample=2)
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
        self.yaw, self.pitch, self.zoom = 18.0, -4.0, 1.0
        self.draw(fast=False)


class FacesTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.face = self.hair = None                 # raw .bin bytes
        self.hair_source = None                      # "gdb", "game" or "file": never mix two sources
        self.face_source = None
        self.rows = []
        self.face_owners = {}                        # (img, entry) -> (player name, (hair_img, hair_entry) or None, pid)
        self.hair_owners = {}                        # (img, entry) -> (player name, pid)
        self.player_names = {}                       # pid -> player name
        self.selected_pid = ""
        self.selected_name = ""

        self.gdb_list, self.game_list = QListWidget(), QListWidget()
        self.filter = QLineEdit(placeholderText="filter by player name or id")
        b_gdb = QPushButton("Read kitserver faces")
        b_scan = QPushButton("Scan the game's .img files (a few minutes)")
        b_open = QPushButton("Open a face/hair .bin...")
        self.game_filter = QLineEdit(placeholderText="filter by player name, id or entry number")
        self.named_only = QCheckBox("Named faces/hairs only")
        self.kind = QComboBox()
        self.kind.addItem("Faces (each with its hair)", "face")
        self.kind.addItem("Hair only", "hair")
        self.source = QTabWidget()
        for title, widgets in (("Kitserver (GDB)", (b_gdb, self.filter, self.gdb_list)),
                               ("Game files (.img)", (b_scan, self.kind, self.game_filter, self.named_only, self.game_list))):
            page = QWidget()
            v = QVBoxLayout(page)
            for w in widgets:
                v.addWidget(w)
            self.source.addTab(page, title)
        left = QVBoxLayout()
        left.addWidget(self.source, 1)
        left.addWidget(b_open)

        self.head = Head()
        self.info = QLabel()
        self.info.setWordWrap(True)
        b_face, b_hair, b_clear = (QPushButton("Save this face .bin..."), QPushButton("Save this hair .bin..."),
                                   QPushButton("Clear"))
        b_gen = QPushButton("Send this head to Face Maker ->")
        row = QHBoxLayout()
        for b in (b_face, b_hair, b_clear):
            row.addWidget(b)
        right = QVBoxLayout()
        right.addWidget(self.head, 0, Qt.AlignHCenter)
        right.addWidget(QLabel("Drag to orbit (yaw/pitch), scroll to zoom, double-click to reset."), 0, Qt.AlignHCenter)
        right.addLayout(row)
        right.addWidget(b_gen)
        right.addWidget(self.info)
        right.addStretch(1)

        browse_page = QWidget()
        bh = QHBoxLayout(browse_page)
        bh.addLayout(left, 1)
        bh.addLayout(right, 1)

        self.maker = facemaker_dialog.FaceMakerPanel(main, self)
        self.maker.installed.connect(self.fill_gdb)

        self.subtabs = QTabWidget()
        self.subtabs.addTab(browse_page, "Browse faces")
        self.subtabs.addTab(self.maker, "Face Maker")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.subtabs)

        b_gdb.clicked.connect(self.fill_gdb)
        b_scan.clicked.connect(self.scan)
        b_open.clicked.connect(self.open_bin)
        b_face.clicked.connect(lambda: self.save(self.face, "face.bin"))
        b_hair.clicked.connect(lambda: self.save(self.hair, "hair.bin"))
        b_clear.clicked.connect(self.clear)
        b_gen.clicked.connect(self.send_to_maker)
        self.filter.textChanged.connect(self.apply_filter)
        self.game_filter.textChanged.connect(self.apply_filter)
        self.named_only.toggled.connect(lambda _: self.fill_game(self.rows))
        self.kind.currentIndexChanged.connect(lambda _: self.fill_game(self.rows))
        self.gdb_list.currentItemChanged.connect(self.gdb_chosen)
        self.game_list.currentItemChanged.connect(self.game_chosen)
        self.head.draw()

    # ------------------------------------------------------------ sources
    def game(self):
        return gamefiles.game_dir(self.main.gdb_field.text())

    def showEvent(self, e):
        super().showEvent(e)
        folder = self.main.gdb_field.text()
        sig = (folder, id(self.main.eb), len(getattr(self.main, "libs", [])))
        if sig != getattr(self, "seen", None):
            self.seen = sig
            self.face_owners, self.hair_owners, self.player_names = faces13.all_face_owners(self.main.eb, self.game())
            self.fill_gdb()
            self.fill_game(faces13.read_index(self.game()) if self.game() else [])
            self.maker.refresh_sources()

    def player_name(self, pid):
        if pid in self.player_names:
            return self.player_names[pid]
        try:
            return self.main.eb.player_name(pid) or "?"
        except Exception:                            # no EDIT.bin open, or an id it does not have
            return "?"

    def fill_gdb(self):
        self.gdb_list.clear()
        folder = self.main.gdb_field.text()
        for pid, face, hair in gdb13.read_faces(folder) if folder else []:
            name = os.path.basename(os.path.dirname(face or hair))
            pname = self.player_name(pid)
            it = QListWidgetItem("%d  %s  (%s)" % (pid, pname, name))
            it.setData(Qt.UserRole, (face, hair, pid, pname))
            self.gdb_list.addItem(it)
        self.apply_filter()
        self.info.setText("%d players with a face in GDB\\faces\\map.txt." % self.gdb_list.count())

    def apply_filter(self):
        for field, box in ((self.filter, self.gdb_list), (self.game_filter, self.game_list)):
            text = field.text().lower()
            for i in range(box.count()):
                it = box.item(i)
                it.setHidden(text not in it.text().lower())

    def fill_game(self, rows):
        self.rows = rows
        self.game_list.clear()
        want = self.kind.currentData()
        only_named = self.named_only.isChecked()
        named_count = empty_skipped = 0
        for img, n, kind, items, _ in rows:
            if kind != want:
                continue
            # Entries with < 3 items (e.g. 143 blank slots in dt0d.img #2642-2841) have no texture
            if items < 3:
                empty_skipped += 1
                continue
            owner = (self.face_owners if kind == "face" else self.hair_owners).get((img, n))
            if owner:
                named_count += 1
            elif only_named:
                continue
            if owner:
                label = "%s  #%d  -  %s (ID %d)" % (img, n, owner[0], owner[-1])
            elif img == "dt0c.img" and kind == "face" and n == faces13.FACE_FIRST:
                label = "%s  #%d  -  Default build-face base (face id 1)" % (img, n)
            elif img == "dt0c.img" and kind == "face" and faces13.FACE_FIRST < n < faces13.FACE_FIRST + faces13.PAIRS:
                label = "%s  #%d  -  Unassigned / legacy Konami slot (face id %d)" % (img, n, n - faces13.FACE_FIRST + 1)
            elif img == "dt0d.img" and kind == "face" and n == 2546:
                label = "%s  #%d  -  Edit Mode morph base head (no texture)" % (img, n)
            elif img == "dt0d.img" and kind == "face" and faces13.EXTRA_FACE_FIRST <= n < faces13.EXTRA_FACE_FIRST + faces13.EXTRA_PAIRS:
                label = "%s  #%d  -  Extra / NPC face #%d" % (img, n, n - faces13.EXTRA_FACE_FIRST + 1)
            elif img == "dt0d.img" and kind == "hair" and faces13.STD_HAIR_FIRST <= n < faces13.STD_HAIR_FIRST + faces13.STD_HAIRS:
                label = "%s  #%d  -  Edit Mode hair #%d" % (img, n, n - faces13.STD_HAIR_FIRST + 1)
            elif img == "dt0d.img" and kind == "hair" and faces13.EXTRA_HAIR_FIRST <= n < faces13.EXTRA_HAIR_FIRST + faces13.EXTRA_PAIRS:
                label = "%s  #%d  -  Extra / NPC hair #%d" % (img, n, n - faces13.EXTRA_HAIR_FIRST + 1)
            else:
                label = "%s  #%d  %s" % (img, n, kind)
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, (img, n, kind))
            self.game_list.addItem(it)
        self.apply_filter()
        if rows:
            extra = (" (%d empty slots hidden)" % empty_skipped) if empty_skipped else ""
            self.info.setText("%d named %ss (%d shown%s)." % (named_count, want, self.game_list.count(), extra))

    def scan(self):
        game = self.game()
        if game is None:
            QMessageBox.warning(self, "Faces", "Choose the PES 2013 folder at the top first.")
            return
        dlg = QProgressDialog("Looking for faces and hair...", "Stop", 0, 100, self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)

        def progress(done, total):
            dlg.setValue(done * 100 // max(total, 1))
            return not dlg.wasCanceled()
        try:
            rows = faces13.scan(game, progress)
        except OSError as e:
            dlg.close()
            QMessageBox.warning(self, "Faces", str(e))
            return
        dlg.close()
        self.fill_game(rows)
        kinds = [r[2] for r in rows]
        self.info.setText("%d faces, %d hairs, %d other models. List saved in %s."
                          % (kinds.count("face"), kinds.count("hair"), kinds.count("model"),
                             os.path.join(game, faces13.INDEX)))

    # ------------------------------------------------------------ choosing
    def gdb_chosen(self, it, _=None):
        if it is None:
            return
        face, hair, pid, pname = it.data(Qt.UserRole)
        self.selected_pid = str(pid)
        self.selected_name = "" if pname == "?" else pname
        try:
            self.face = self.hair = None
            self.face_source = self.hair_source = "gdb"
            for path, attr in ((face, "face"), (hair, "hair")):
                if path:
                    with open(path, "rb") as f:
                        setattr(self, attr, f.read())
        except OSError as e:
            self.info.setText(str(e))
        self.show_head()

    def game_entry(self, game, img, n):
        """(bytes, afs2fs file that replaces the entry or None)."""
        ks = afs.kitserver_dir(game)
        path = afs.afs2fs_file(afs.afs2fs_roots(ks), img, n) if ks else None
        if path:
            with open(path, "rb") as f:
                return f.read(), path
        return afs.read_img_entry(os.path.join(game, "img", img), n), None

    def put(self, kind, data, source):
        """Sets the face or the hair; the other one stays only if it came from the same source."""
        other = "hair" if kind == "face" else "face"
        if getattr(self, other + "_source") != source:
            setattr(self, other, None)
        setattr(self, kind, data)
        setattr(self, kind + "_source", source)

    def game_chosen(self, it, _=None):
        game = self.game()
        if it is None or game is None:
            return
        img, n, kind = it.data(Qt.UserRole)
        notes = []
        owner = (self.face_owners if kind == "face" else self.hair_owners).get((img, n))
        self.selected_pid = str(owner[-1]) if owner else ""
        self.selected_name = owner[0] if owner else ""
        try:
            data, path = self.game_entry(game, img, n)
            self.put(kind, data, "game")
            if path:
                notes.append("Replaced by %s." % path)
            if kind == "face":
                hair_ref = owner[1] if (owner and owner[1]) else None
                if hair_ref is None:
                    h_entry = faces13.paired_hair(img, n)
                    if h_entry is not None:
                        hair_ref = (img, h_entry)
                if hair_ref is not None:
                    h_img, h_n = hair_ref
                    self.put("hair", self.game_entry(game, h_img, h_n)[0], "game")
                    notes.append("Hair: %s #%d." % (h_img, h_n))
        except (OSError, ValueError, struct.error) as e:
            self.info.setText(str(e))
            return
        self.show_head(" ".join(notes))

    def send_to_maker(self):
        if not self.face:
            QMessageBox.information(
                self, "Face Maker",
                "Select a face first, or switch directly to the Face Maker tab to pick any player from a team."
            )
            return
        self.maker.set_template(
            self.face, self.hair,
            pid=self.selected_pid or None,
            name=self.selected_name or None,
            note="Using template head from Browse faces.",
        )
        self.subtabs.setCurrentWidget(self.maker)

    def open_bin(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Face and/or hair", self.main.gdb_field.text(), "BIN (*.bin)")
        for p in files:
            with open(p, "rb") as f:
                data = f.read()
            got = faces13._peek(data[:4096])
            self.put("hair" if got and got[0] == "hair" else "face", data, "file")
        if files:
            self.show_head()

    def show_head(self, note=""):
        parts = []
        for data in (self.face, self.hair):
            if data:
                try:
                    parts.append(faces13.load(data))
                except faces13.FaceError as e:
                    note = str(e)
        self.head.parts = parts
        self.head.draw()
        self.info.setText(note)

    def clear(self):
        self.face = self.hair = None
        self.show_head()

    def save(self, data, name):
        if not data:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Save", os.path.join(os.path.expanduser("~"), name), "BIN (*.bin)")
        if f:
            with open(f, "wb") as out:
                out.write(data)
