"""The "Steal whole league" window."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import league

SKIP = "(skip)"


class LeagueDialog(QDialog):
    def __init__(self, main, targets, current=""):
        """targets: [((source index, team id), label, name)] of the PES 2013 clubs."""
        super().__init__(main)
        self.main, self.targets = main, targets
        self.keys = [k for k, _, _ in targets]
        self.setWindowTitle("Steal whole league")
        self.resize(760, 720)
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Football Life league"))
        self.league = QComboBox()
        self.league.addItems([n for n in main.db.leagues if n != "National teams"])
        row.addWidget(self.league, 1)
        v.addLayout(row)
        v.addWidget(QLabel("Choose which PES 2013 team each one replaces (type to search). Only sure name matches "
                           "are filled in; rows left on (skip) are not touched."))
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
        self.league.currentTextChanged.connect(self.fill)
        if self.league.findText(current) >= 0:
            self.league.setCurrentText(current)
        self.fill()

    def fill(self, *_):
        teams = [t for t in self.main.db.teams_of(self.league.currentText()) if t.squad]
        auto = league.match_teams(teams, [(k, name) for k, _, name in self.targets])
        saved = self.main.settings.get("leaguemap", {}).get(self.league.currentText(), {})
        self.teams = teams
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
            key = tuple(saved[str(t.id)]) if str(t.id) in saved else auto.get(t.id)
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
        self.accept()
