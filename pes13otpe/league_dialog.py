"""The "Steal whole league" window."""

import io

from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import flkits, league, pesleague

SKIP = "(skip)"
ANY = "(any team, choose one by one)"


def _pixmap(img):
    im = img.convert("RGBA")
    return QPixmap.fromImage(QImage(im.tobytes(), im.width, im.height, im.width * 4, QImage.Format_RGBA8888).copy())


def load_logo(files, source):
    """source: a PNG file on disk or the inner path of a Football Life logo. None when it cannot be read."""
    try:
        if source.startswith("common/"):
            b = files.read(source) if files is not None else None
            return Image.open(io.BytesIO(b)).convert("RGBA") if b else None
        return Image.open(source).convert("RGBA")
    except (OSError, ValueError, NotImplementedError):
        return None


class LogoPicker(QDialog):
    """The competition logos of Football Life, or a picture of the user's."""

    def __init__(self, parent, files):
        super().__init__(parent)
        self.files, self.source = files, None
        self.setWindowTitle("League logo")
        self.resize(780, 560)
        v = QVBoxLayout(self)
        logos = flkits.competition_logos(files) if files is not None else []
        v.addWidget(QLabel("Double-click the league's logo." if logos else
                           "No competition logos found in Football Life: use a picture of yours."))
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setIconSize(QSize(96, 96))
        self.list.setStyleSheet("QListWidget{background:#6b6b6b;color:white}")
        for n, path in logos:
            img = load_logo(files, path)
            if img is None:
                continue
            img.thumbnail((96, 96))
            item = QListWidgetItem(QIcon(_pixmap(img)), str(n))
            item.setData(Qt.UserRole, path)
            self.list.addItem(item)
        self.list.itemDoubleClicked.connect(self.picked)
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        png, use = QPushButton("From a PNG file..."), QPushButton("Use the selected one")
        png.clicked.connect(self.from_file)
        use.clicked.connect(lambda: self.list.currentItem() and self.picked(self.list.currentItem()))
        row.addWidget(png)
        row.addStretch(1)
        row.addWidget(use)
        v.addLayout(row)

    def picked(self, item):
        self.source = item.data(Qt.UserRole)
        self.accept()

    def from_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "League logo", "", "Pictures (*.png *.dds *.jpg *.bmp)")
        if f:
            self.source = f
            self.accept()


class LeagueDialog(QDialog):
    def __init__(self, main, targets, current="", pes=()):
        """targets: [((source index, team id), label, name)] of the PES 2013 clubs. pes: pesleague.leagues()."""
        super().__init__(main)
        self.main, self.targets, self.pes_leagues = main, targets, list(pes)
        self.keys = [k for k, _, _ in targets]
        self.logo_source = None
        self.setWindowTitle("Steal whole league")
        self.resize(760, 720)
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Football Life league"))
        self.league = QComboBox()
        self.league.addItems([n for n in main.db.leagues if n != "National teams"])
        row.addWidget(self.league, 1)
        v.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("replaces the PES 2013 league"))
        self.pes = QComboBox()
        self.pes.addItems([ANY] + [lg.label() for lg in self.pes_leagues])
        row.addWidget(self.pes, 1)
        v.addLayout(row)
        row = QHBoxLayout()
        self.rename_league = QCheckBox("Rename that league to")
        self.league_name = QLineEdit()
        self.logo_button = QPushButton("League logo...")
        self.logo_view = QLabel()
        self.logo_view.setFixedSize(48, 48)
        self.logo_button.clicked.connect(self.choose_logo)
        row.addWidget(self.rename_league)
        row.addWidget(self.league_name, 1)
        row.addWidget(self.logo_button)
        row.addWidget(self.logo_view)
        v.addLayout(row)
        note = QLabel("With a PES 2013 league chosen, every team gets one of its places (change any). Otherwise only "
                      "sure name matches are filled in. Rows left on (skip) are not touched.")
        note.setWordWrap(True)
        v.addWidget(note)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Football Life team", "goes to PES 2013 team"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        v.addWidget(self.table, 1)
        self.count = QLabel()
        v.addWidget(self.count)
        row = QHBoxLayout()
        self.options = {}
        for key, label, on in (("keep", "Keep existing players", True), ("stats", "Convert their abilities", False),
                               ("rename", "Rename the teams", True), ("emblem", "Emblems", True),
                               ("kits", "Kits", True)):
            c = QCheckBox(label)
            c.setChecked(on)
            self.options[key] = c
            row.addWidget(c)
        v.addLayout(row)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel, go = QPushButton("Cancel"), QPushButton("STEAL LEAGUE")
        go.setStyleSheet("QPushButton{background:#c62828;color:white;font-weight:bold;padding:10px 24px}")
        cancel.clicked.connect(self.reject)
        go.clicked.connect(self.confirm)
        row.addWidget(cancel)
        row.addWidget(go)
        v.addLayout(row)
        if self.league.findText(current) >= 0:
            self.league.setCurrentText(current)
        last = main.settings.get("pesleague", {}).get(self.league.currentText())
        for i, lg in enumerate(self.pes_leagues):
            if lg.name in (last, self.league.currentText()):
                self.pes.setCurrentIndex(i + 1)
                break
        self.league.currentTextChanged.connect(self.fill)
        self.pes.currentIndexChanged.connect(self.fill)
        self.fill()

    def pes_league(self):
        i = self.pes.currentIndex()
        return self.pes_leagues[i - 1] if i > 0 else None

    def new_name(self):
        """The name the PES league gets, or None."""
        lg = self.pes_league()
        text = self.league_name.text().strip()
        return text if lg and lg.record >= 0 and self.rename_league.isChecked() and text else None

    def choose_logo(self):
        dlg = LogoPicker(self, self.main.fl_game_files())
        if dlg.exec():
            self.main.settings.setdefault("leaguelogo", {})[self.league.currentText()] = dlg.source
            self.show_logo(dlg.source)

    def show_logo(self, source):
        img = load_logo(self.main.fl_game_files(), source) if source else None
        self.logo_source = source if img is not None else None
        self.logo_view.clear()
        if img is not None:
            img.thumbnail((48, 48))
            self.logo_view.setPixmap(_pixmap(img))

    def fill(self, *_):
        teams = [t for t in self.main.db.teams_of(self.league.currentText()) if t.squad]
        auto = league.match_teams(teams, [(k, name) for k, _, name in self.targets])
        saved = self.main.settings.get("leaguemap", {}).get(self.league.currentText(), {})
        saved = {int(i): tuple(k) for i, k in saved.items()}
        lg = self.pes_league()
        if lg is not None:
            names = {k[1]: name for k, _, name in self.targets if k[0] < 0}
            sure = league.match_teams(teams, [(i, names[i]) for i in lg.ids if i in names])
            mine = {i: k[1] for i, k in saved.items() if k[0] < 0 and k[1] in lg.ids}
            sure = {i: v for i, v in sure.items() if v not in mine.values()}
            auto = {i: (-1, v) for i, v in pesleague.assign(teams, lg, names, {**sure, **mine}).items()}
            saved = {}
        named = lg is not None and lg.record >= 0
        self.rename_league.setEnabled(named)
        self.rename_league.setChecked(named)
        self.league_name.setEnabled(named)
        self.league_name.setText(self.league.currentText())
        self.logo_button.setEnabled(lg is not None and lg.logo >= 0)
        stored = self.main.settings.get("leaguelogo", {}).get(self.league.currentText())
        self.show_logo(stored if self.logo_button.isEnabled() else None)
        self.teams = teams
        self.table.setRowCount(0)
        self.table.setRowCount(len(teams))
        labels = [SKIP] + [label for _, label, _ in self.targets]
        for r, t in enumerate(teams):
            self.table.setItem(r, 0, QTableWidgetItem(t.name))
            c = QComboBox()
            c.addItems(labels)
            c.setEditable(True)
            c.setInsertPolicy(QComboBox.NoInsert)
            c.completer().setFilterMode(Qt.MatchContains)
            c.completer().setCompletionMode(QCompleter.PopupCompletion)
            key = saved.get(t.id, auto.get(t.id))
            c.setCurrentIndex(self.keys.index(key) + 1 if key in self.keys else 0)
            c.currentIndexChanged.connect(self.counted)
            self.table.setCellWidget(r, 1, c)
        self.counted()

    def chosen(self):
        """[(FL team, (source index, team id))] of the rows that are not skipped."""
        out = []
        for r, t in enumerate(self.teams):
            c = self.table.cellWidget(r, 1)
            i = c.findText(c.currentText())
            if i > 0:
                out.append((t, self.keys[i - 1]))
        return out

    def counted(self, *_):
        self.count.setText("%d of %d teams will be stolen." % (len(self.chosen()), len(self.teams)))

    def confirm(self):
        pairs = self.chosen()
        if not pairs:
            QMessageBox.information(self, self.windowTitle(), "Give at least one team a PES 2013 team.")
            return
        keys = [k for _, k in pairs]
        twice = sorted({self.targets[self.keys.index(k)][1] for k in keys if keys.count(k) > 1})
        if twice:
            QMessageBox.warning(self, self.windowTitle(), "Chosen more than once: %s." % ", ".join(twice))
            return
        text = ("%d PES 2013 teams will get new squads%s, and the EDIT.bin is saved at the end.\n"
                "Close the game first. Continue?" % (len(pairs), " and new names"
                                                     if self.options["rename"].isChecked() else ""))
        if QMessageBox.question(self, self.windowTitle(), text) != QMessageBox.Yes:
            return
        saved = self.main.settings.setdefault("leaguemap", {})
        saved[self.league.currentText()] = {str(t.id): list(k) for t, k in pairs}
        if self.pes_league() is not None:
            self.main.settings.setdefault("pesleague", {})[self.league.currentText()] = self.pes_league().name
        self.accept()
