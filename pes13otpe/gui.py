"""PES 13: OTPE main window. Tabs: Squads (the Stealer, Football Life -> EDIT.bin), Kits, Faces."""

import json
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressDialog, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from . import __version__, afs, assets, gamefiles, editbin as E, fl, flkits, kit13, league, libertadores, pesleague, steal, teamio
from .commentary_tab import CommentaryTab
from .daily_tab import DailyTab
from .faces_tab import FacesTab
from .kits_tab import KitsTab
from .league_dialog import LeagueDialog, load_logo

APP = "PES 13: OTPE"


def settings_file():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "PES13OTPE", "settings.json")


def load_settings():
    try:
        with open(settings_file(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(s):
    try:
        os.makedirs(os.path.dirname(settings_file()), exist_ok=True)
        with open(settings_file(), "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1)
    except OSError:
        pass


class Refused(ValueError):
    """A team that cannot be stolen; nothing of it was changed."""


def default_edit():
    p = os.path.join(os.path.expanduser("~"), "Documents", "KONAMI", "Pro Evolution Soccer 2013", "save", "EDIT.bin")
    return p if os.path.isfile(p) else ""


class Busy:
    def __init__(self, win, text):
        self.win, self.text = win, text

    def __enter__(self):
        self.win.status.setText(self.text)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()

    def __exit__(self, *a):
        QApplication.restoreOverrideCursor()


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("%s %s" % (APP, __version__))
        icon = os.path.join(os.path.dirname(__file__), "icon.png")
        if os.path.isfile(icon):
            self.setWindowIcon(QIcon(icon))
        self.settings = load_settings()
        self.eb = self.db = self.nations = self.plan = self.files = None
        self.dirty = False
        self.libs = []

        top = QGridLayout()
        self.edit_field = QLineEdit(readOnly=True)
        self.gdb_field = QLineEdit(readOnly=True, placeholderText="the PES 2013 game folder (with img\\ and, if you use it, "
                                                                  "kitserver\\)")
        b_open, b_save = QPushButton("Open..."), QPushButton("Save")
        b_gdb = QPushButton("Browse...")
        b_open.clicked.connect(self.open_edit)
        b_save.clicked.connect(self.save_edit)
        b_gdb.clicked.connect(self.choose_gdb)
        top.addWidget(QLabel("PES 2013 EDIT.bin"), 0, 0)
        top.addWidget(self.edit_field, 0, 1)
        top.addWidget(b_open, 0, 2)
        top.addWidget(b_save, 0, 3)
        top.addWidget(QLabel("PES 2013 folder"), 1, 0)
        top.addWidget(self.gdb_field, 1, 1)
        top.addWidget(b_gdb, 1, 2)

        self.status = QLabel("Open your EDIT.bin; in the Stealer tab choose SP Football Life 2027.")
        self.status.setWordWrap(True)

        tabs = QTabWidget()
        tabs.addTab(self.squads_tab(), "Stealer")
        tabs.addTab(self.kits_tab(), "Kits")
        tabs.addTab(FacesTab(self), "Faces")
        tabs.addTab(DailyTab(self), "Daily Updater")
        tabs.addTab(CommentaryTab(self), "Commentary")

        w = QWidget()
        v = QVBoxLayout(w)
        v.addLayout(top)
        v.addWidget(tabs, 1)
        v.addWidget(self.status)
        self.setCentralWidget(w)
        self.resize(1280, 760)

        path = self.settings.get("edit") or default_edit()
        if path and os.path.isfile(path):
            self.load_edit(path)
        if self.settings.get("gdb"):
            self.gdb_field.setText(self.settings["gdb"])
            self.load_libs()
        src = self.settings.get("fl")
        if src and os.path.isdir(src):
            self.load_fl(src, self.settings.get("fl_tables", False))

    def kits_tab(self):
        work = os.path.join(os.path.dirname(settings_file()), "kit-work")
        self.kit_maker = KitsTab(self, work, save_settings)
        return self.kit_maker

    def save_uv_kit(self):
        f, _ = QFileDialog.getSaveFileName(self, "UV test kit", os.path.join(os.path.expanduser("~"),
                                           "OTPE13_UV_test_kit.png"), "PNG (*.png)")
        if f:
            kit13.uv_test_kit().save(f)
            self.status.setText("Saved %s (1024×512, 8-bit like the game's kits)." % f)

    def squads_tab(self):
        self.source = QComboBox()
        self.source.addItems(["SP Football Life 2027", "Other folder (game)...", "FL Mod Studio tables..."])
        self.source.activated.connect(self.source_chosen)
        self.fl_field = QLineEdit(readOnly=True, placeholderText="choose the source on the left")
        src_row = QHBoxLayout()
        src_row.addWidget(QLabel("Steal from"))
        src_row.addWidget(self.source)
        src_row.addWidget(self.fl_field, 1)
        b_load = QPushButton("Load")
        b_load.clicked.connect(lambda: self.source_chosen(self.source.currentIndex()))
        src_row.addWidget(b_load)
        self.league = QComboBox()
        self.league.currentIndexChanged.connect(self.fill_fl)
        self.fl_filter = QLineEdit(placeholderText="Filter")
        self.fl_filter.textChanged.connect(self.fill_fl)
        self.fl_list = QListWidget()
        self.fl_list.currentItemChanged.connect(self.fl_chosen)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("Football Life team"))
        lv.addWidget(self.league)
        lv.addWidget(self.fl_filter)
        lv.addWidget(self.fl_list)
        b_league = QPushButton("STEAL WHOLE LEAGUE...")
        b_league.setStyleSheet("font-weight:bold; padding:8px;")
        b_league.clicked.connect(self.steal_league)
        lv.addWidget(b_league)

        self.pes_filter = QLineEdit(placeholderText="Filter")
        self.pes_filter.textChanged.connect(self.fill_pes)
        self.pes_list = QListWidget()
        self.pes_list.currentItemChanged.connect(self.make_plan)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(QLabel("PES 2013 team (EDIT.bin / Libertadores)"))
        rv.addWidget(self.pes_filter)
        rv.addWidget(self.pes_list)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Slot", "Role", "Football Life player", "No.", "Age", "Ovr",
                                              "In the EDIT.bin"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.keep = QCheckBox("Keep players already in the EDIT.bin (face, hair, boots)")
        self.keep.setChecked(True)
        self.stats = QCheckBox("Also convert their abilities")
        self.rename = QCheckBox("Rename the PES 2013 team")
        for c in (self.keep, self.stats, self.rename):
            c.toggled.connect(self.make_plan)
        self.do_emblem = QCheckBox("Steal the emblem")
        self.emblem_where = QComboBox()
        self.emblem_where.addItems(["in the game's emblem pack", "as an edited emblem of the EDIT.bin (experimental: may show the X)"])
        self.do_kits = QCheckBox("Steal the kits")
        self.do_emblem.setChecked(True)
        self.do_kits.setChecked(True)
        b_steal = QPushButton("STEAL SQUAD")
        b_steal.setMinimumHeight(64)
        b_steal.setMinimumWidth(260)
        f = QFont()
        f.setPointSize(16)
        f.setBold(True)
        b_steal.setFont(f)
        b_steal.setStyleSheet("QPushButton{background:#c62828;color:white;border-radius:8px;padding:8px 24px}"
                              "QPushButton:hover{background:#e53935}")
        b_steal.clicked.connect(self.do_steal)
        b_extract = QPushButton("Extract team (.pes13team)...")
        b_extract.setToolTip("Exports the selected Football Life team in PES 2013 Editor AIo format (.pes13team)")
        b_extract.clicked.connect(self.do_extract)
        b_restore = QPushButton("Restore game files...")
        b_restore.setToolTip("Puts back every emblem/kit entry of img\\*.img changed without kitserver (OTPE-backups)")
        b_restore.clicked.connect(self.restore_game)
        self.report = QPlainTextEdit(readOnly=True)
        self.report.setMaximumHeight(140)
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.addWidget(self.table, 1)
        opts = QHBoxLayout()
        col1, col2 = QVBoxLayout(), QVBoxLayout()
        for c in (self.keep, self.stats, self.rename):
            col1.addWidget(c)
        col2.addWidget(self.do_emblem)
        col2.addWidget(self.emblem_where)
        col2.addWidget(self.do_kits)
        opts.addLayout(col1)
        opts.addLayout(col2)
        opts.addStretch(1)
        btns = QVBoxLayout()
        btns.addWidget(b_extract)
        btns.addWidget(b_restore)
        opts.addLayout(btns)
        opts.addWidget(b_steal)
        mv.addLayout(opts)
        mv.addWidget(self.report)

        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(mid)
        sp.addWidget(right)
        sp.setSizes([260, 760, 260])
        w = QWidget()
        v = QVBoxLayout(w)
        v.addLayout(src_row)
        v.addWidget(sp, 1)
        return w

    def source_chosen(self, i):
        if i == 0:
            g = flkits.default_game("fl2027")
            if g is None:
                self.status.setText("SP Football Life 2027 was not found: choose its folder (Other folder...).")
                self.choose_fl(tables=False)
            else:
                self.load_fl(g, False)
        else:
            self.choose_fl(tables=(i == 2))

    # ------------------------------------------------------------ EDIT.bin
    def open_edit(self):
        start = self.edit_field.text() or default_edit() or os.path.expanduser("~")
        f, _ = QFileDialog.getOpenFileName(self, "PES 2013 EDIT.bin", start, "EDIT.bin (*.bin);;All files (*)")
        if f:
            self.load_edit(f)

    def load_edit(self, path):
        try:
            with Busy(self, "Reading the EDIT.bin..."):
                self.eb = E.EditBin(path)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, APP, "Could not read the EDIT.bin:\n%s" % e)
            return
        self.settings["edit"] = path
        save_settings(self.settings)
        self.edit_field.setText(path)
        self.dirty = False
        self.nations = None
        self.load_libs()
        self.status.setText("EDIT.bin: %d players, %d teams with a squad."
                            % (len(self.eb.pidx), len(self.eb.squad_teams())))

    def manager_open(self):
        """Warns and returns True while Master League+ would undo anything written to the EDIT.bin."""
        if self.eb is None or not self.eb.held_by_manager():
            return False
        QMessageBox.warning(self, APP, "Master League+ has a temporary session on this EDIT.bin. When it (or PES) "
                            "closes, it puts its old copy back and your changes are lost.\n\nClose PES and Master "
                            "League+, then open the EDIT.bin again here.")
        return True

    def stale(self):
        """Before stealing: an EDIT.bin changed by another program is read again. True: stop (it could not be)."""
        if not self.eb.changed_on_disk():
            return False
        if self.dirty:
            return False                          # unsaved work here: Save asks what to do
        self.load_edit(self.eb.path)
        QMessageBox.information(self, APP, "Another program had changed the EDIT.bin: it was read again. "
                                "Choose the teams once more.")
        return True

    def load_libs(self):
        """The Copa Libertadores teams live in the game's .img files, not in the EDIT.bin."""
        self.libs = []
        game = gamefiles.game_dir(self.gdb_field.text())
        if self.eb is not None and game is not None:
            try:
                self.libs = libertadores.load_all(game, self.eb)
            except (OSError, ValueError) as e:
                self.report.setPlainText("Copa Libertadores teams not loaded: %s" % e)
        self.fill_pes()

    def save_edit(self):
        """Writes the Libertadores changes and the EDIT.bin. Returns True when everything was saved."""
        if self.eb is None or self.manager_open():
            return False
        if self.eb.changed_on_disk() and QMessageBox.question(
                self, APP, "Another program changed the EDIT.bin after it was opened here. Saving now erases its "
                "changes.\n\nSave anyway? (No: press Open... to read the new file; what was done here must be "
                "done again.)", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        written = []
        try:
            with Busy(self, "Saving..."):
                for lib in self.libs:
                    written += lib.save()
                self.eb.save()
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, APP, "Could not save (close the game and press Save):\n%s" % e)
            return False
        self.dirty = False
        self.status.setText("Saved %s (the first save keeps a copy EDIT.bin.bak-<date>).%s"
                            % (self.eb.path, " Libertadores: %s." % ", ".join(written) if written else ""))
        return True

    def fill_pes(self):
        self.pes_list.clear()
        if self.eb is None:
            return
        f = steal.norm(self.pes_filter.text())
        for k, src in [(-1, self.eb)] + list(enumerate(self.libs)):
            for t in src.squad_teams():
                if f and f not in steal.norm(t.name()):
                    continue
                tag = "  [%s]" % src.short if k >= 0 else "  (national)" if t.national() else ""
                it = QListWidgetItem(t.name() + tag)
                it.setData(Qt.UserRole, t.id)
                it.setData(Qt.UserRole + 1, k)
                self.pes_list.addItem(it)

    def source_of(self, item):
        """The database a PES team item belongs to: the EDIT.bin or a Libertadores one."""
        k = item.data(Qt.UserRole + 1)
        return self.eb if k < 0 else self.libs[k]

    # ------------------------------------------------------------ Football Life
    def choose_fl(self, tables):
        title = ("FL Mod Studio's unpacked tables (common/etc/pesdb)" if tables
                 else "Football Life's game folder (SP Football Life 2027)")
        d = QFileDialog.getExistingDirectory(self, title, self.fl_field.text() or os.path.expanduser("~"))
        if d:
            self.load_fl(d, tables)

    def load_fl(self, folder, tables):
        try:
            with Busy(self, "Reading Football Life's squads (the first time it indexes the .cpk files)..."):
                if tables:
                    src = fl.pesdb_in(folder)
                    if src is None:
                        raise OSError("no Player.bin, Team.bin and PlayerAssignment.bin in %s" % folder)
                else:
                    cache = os.path.join(os.path.dirname(settings_file()), "cpk-index")
                    src = flkits.FLFiles(folder, cache)
                    self.files = src
                self.db = fl.FLDatabase(src)
        except (OSError, ValueError) as e:
            self.status.setText("Could not read Football Life: %s" % e)
            return
        self.settings["fl"], self.settings["fl_tables"] = folder, tables
        if not tables:
            self.settings["fl_game"] = folder
            self.source.setCurrentIndex(0 if folder == flkits.default_game("fl2027") else 1)
        else:
            self.source.setCurrentIndex(2)
        save_settings(self.settings)
        self.fl_field.setText(folder)
        self.nations = None
        self.league.blockSignals(True)
        self.league.clear()
        self.league.addItem("All teams")
        self.league.addItems(self.db.leagues)
        self.league.blockSignals(False)
        self.fill_fl()
        self.status.setText("Football Life: %d players, %d teams (%s)."
                            % (len(self.db.players), len(self.db.teams), self.db.describe()))

    def fill_fl(self):
        self.fl_list.clear()
        if self.db is None:
            return
        lg = self.league.currentText()
        f = steal.norm(self.fl_filter.text())
        for t in self.db.teams_of(None if lg in ("", "All teams") else lg):
            if not t.squad or (f and f not in steal.norm(t.name)):
                continue
            it = QListWidgetItem(t.name)
            it.setData(Qt.UserRole, t.id)
            self.fl_list.addItem(it)

    def fl_chosen(self, *_):
        it = self.fl_list.currentItem()
        if it is None or self.eb is None:
            return
        k = steal.norm(it.text())
        for i in range(self.pes_list.count()):
            pi = self.pes_list.item(i)
            if steal.norm(self.source_of(pi).teams[pi.data(Qt.UserRole)].name()) == k:
                self.pes_list.setCurrentItem(pi)
                return
        self.make_plan()

    def fl_game_files(self):
        """FL's game files (for emblems and kits), also when the squads came from FL Mod Studio's tables."""
        if self.files is None:
            g = self.settings.get("fl_game") or flkits.default_game("fl2027")
            if g and os.path.isdir(g):
                try:
                    self.files = flkits.FLFiles(g, os.path.join(os.path.dirname(settings_file()), "cpk-index"))
                except (OSError, ValueError):
                    return None
        return self.files

    def choose_gdb(self):
        d = QFileDialog.getExistingDirectory(self, "PES 2013 game folder",
                                             self.gdb_field.text() or os.path.expanduser("~"))
        if d:
            self.settings["gdb"] = d
            save_settings(self.settings)
            self.gdb_field.setText(d)
            self.load_libs()

    # ------------------------------------------------------------ plan / steal
    def chosen(self):
        a, b = self.fl_list.currentItem(), self.pes_list.currentItem()
        if a is None or b is None or self.eb is None or self.db is None:
            return None, None
        self.target = self.source_of(b)
        return self.db.teams.get(a.data(Qt.UserRole)), self.target.teams.get(b.data(Qt.UserRole))

    def make_plan(self, *_):
        flt, team = self.chosen()
        self.plan = None
        self.table.setRowCount(0)
        if flt is None or team is None:
            return
        if self.nations is None:
            with Busy(self, "Learning the EDIT.bin's nationalities..."):
                self.nations = steal.Nations(self.eb, self.db)
        self.plan = pl = steal.plan(self.target, team, self.db, flt, keep=self.keep.isChecked(), nations=self.nations)
        pl.stats, pl.rename = self.stats.isChecked(), self.rename.isChecked()
        roles = self.target.roles(team)
        self.table.setRowCount(len(pl.entries))
        for r, e in enumerate(pl.entries):
            role = fl.POS[steal.fl_pos_of_place(roles[e.slot])] if e.slot < 11 else "Sub"
            have = ("yes: %s%s" % (e.match_name, " (renamed)" if e.rename else "") if e.match_id >= 0
                    else "new (record of %s)" % self.target.player_name(e.new_id) if e.new_id > 0 else "no free record")
            for c, v in enumerate((str(e.slot + 1), role, "%s (%s)" % (e.p.name(), e.p.pos()), str(e.number),
                                   str(e.p.age), str(e.p.overall()), have)):
                self.table.setItem(r, c, QTableWidgetItem(v))
        self.table.resizeColumnsToContents()
        left = (" Did not fit: %d." % len(pl.left)) if pl.left else ""
        self.status.setText("%s -> %s: %d players, %d already in the EDIT.bin.%s"
                            % (flt.name, team.name(), len(pl.entries),
                               sum(1 for e in pl.entries if e.match_id >= 0), left))

    def ask_kitserver(self, game):
        """Before changing anything: does this PES 2013 use kitserver? Returns True, False or None (cancel)."""
        folder = gamefiles.game_dir(game)
        has = afs.kitserver_dir(game or "") is not None and (folder is None or afs.attached(folder))
        m = QMessageBox(self)
        m.setWindowTitle(APP)
        m.setIcon(QMessageBox.Question)
        m.setText("Does this PES 2013 use kitserver 13?")
        m.setInformativeText(
            "Yes: emblem, kits and Libertadores teams go to kitserver (afs2fs files and GDB\\uni); the game's files "
            "are not touched.\n"
            "No: they are written straight into the game's .img files (and the Data Pack's dt0f.img), with a "
            "backup of every changed entry in OTPE-backups.\n\n"
            + ("Kitserver is installed in this game." if has else "Kitserver is not attached to this game."))
        yes = m.addButton("Yes, kitserver", QMessageBox.YesRole)
        no = m.addButton("No, change the game files", QMessageBox.NoRole)
        m.addButton(QMessageBox.Cancel)
        m.setDefaultButton(yes if has else no)
        m.exec()
        if m.clickedButton() is yes:
            return True
        if m.clickedButton() is no:
            return False
        return None

    def restore_game(self):
        game = gamefiles.game_dir(self.gdb_field.text())
        if game is None:
            QMessageBox.warning(self, APP, "Choose the PES 2013 game folder at the top.")
            return
        if QMessageBox.question(self, APP, "Put back the original entries of the game's .img files (emblems, kits and "
                                "Libertadores teams changed without kitserver)? The EDIT.bin is not touched.") != QMessageBox.Yes:
            return
        try:
            n = gamefiles.restore_all(game)
        except OSError as e:
            QMessageBox.critical(self, APP, "Could not restore:\n%s" % e)
            return
        self.load_libs()
        self.status.setText("%d entries of the game's files restored." % n)

    def do_extract(self):
        it = self.fl_list.currentItem()
        if it is None or self.db is None:
            QMessageBox.information(self, APP, "Choose a Football Life team first.")
            return
        flt = self.db.teams.get(it.data(Qt.UserRole))
        if flt is None:
            return
        default_dir = self.settings.get("extract_dir") or os.path.expanduser("~")
        default_path = os.path.join(default_dir, flkits.safe(flt.name) + ".pes13team")
        dest, _ = QFileDialog.getSaveFileName(self, "Extract team (PES 2013 Editor format)", default_path,
                                              "PES 2013 Team (*.pes13team);;All files (*)")
        if not dest:
            return
        if not dest.lower().endswith(".pes13team"):
            dest += ".pes13team"
        self.settings["extract_dir"] = os.path.dirname(dest)
        save_settings(self.settings)
        _, team = self.chosen()
        if team is not None and self.target is not self.eb:
            team = None                 # a Libertadores team has no EDIT.bin records to take tactics from
        if self.eb is not None and self.nations is None:
            with Busy(self, "Learning the EDIT.bin's nationalities..."):
                self.nations = steal.Nations(self.eb, self.db)
        place = self.gdb_field.text() or None
        ks = afs.kitserver_dir(place or "") if place else None
        gdb = os.path.join(ks, "GDB") if ks else None
        files = self.fl_game_files() if (self.do_emblem.isChecked() or self.do_kits.isChecked()) else None
        try:
            with Busy(self, "Extracting %s..." % flt.name):
                rep = teamio.extract_team(
                    flt, self.db, dest, eb=self.eb, team=team, nations=self.nations, files=files, gdb=gdb,
                    keep=self.keep.isChecked(), stats=self.stats.isChecked(),
                    include_emblem=self.do_emblem.isChecked(), include_kits=self.do_kits.isChecked(),
                )
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, APP, "Could not extract team:\n%s" % e)
            return
        self.report.setPlainText(rep)
        self.status.setText("Extracted %s." % dest)

    def do_steal(self):
        if self.plan is None:
            QMessageBox.information(self, APP, "Choose a Football Life team and a PES 2013 team first.")
            return
        if self.manager_open() or self.stale():
            return
        place = self.gdb_field.text() or None
        use_ks = None
        target, lib = self.target, self.target is not self.eb
        if lib or self.do_emblem.isChecked() or self.do_kits.isChecked():
            use_ks = self.ask_kitserver(place)
            if use_ks is None:
                return
            if use_ks and afs.kitserver_dir(place or "") is None:
                QMessageBox.warning(self, APP, "No kitserver folder in the PES 2013 folder chosen at the top.")
                return
            if not use_ks and gamefiles.game_dir(place) is None:
                QMessageBox.warning(self, APP, "Choose the PES 2013 game folder at the top (the one with img\\).")
                return
        with Busy(self, "Stealing..."):
            try:
                rep = self.steal_one(target, self.plan, use_ks, place, self.do_emblem.isChecked(),
                                     self.do_kits.isChecked())
            except Refused as e:
                QApplication.restoreOverrideCursor()
                QMessageBox.warning(self, APP, "Nothing was changed:\n%s" % e)
                QApplication.setOverrideCursor(Qt.WaitCursor)
                return
        self.dirty = True
        tid, src = self.plan.team.id, self.libs.index(target) if lib else -1
        self.fill_pes()
        for i in range(self.pes_list.count()):
            if (self.pes_list.item(i).data(Qt.UserRole), self.pes_list.item(i).data(Qt.UserRole + 1)) == (tid, src):
                self.pes_list.setCurrentRow(i)     # re-plans: now everyone shows as already in the EDIT.bin
        self.report.setPlainText(rep)
        if not self.save_edit():
            self.status.setText("Stolen, but not saved: close the game and press Save.")

    def steal_one(self, target, pl, use_ks, place, emblem, kits):
        """Writes one planned team (squad in memory; emblem and kits to disk). Returns the report."""
        ks = afs.kitserver_dir(place or "") if use_ks is not False else None
        gdb = os.path.join(ks, "GDB") if ks else None
        game = gamefiles.game_dir(place)
        extra = []
        lib = target is not self.eb
        if lib:
            state = target.snapshot()
            target.use_kitserver = bool(use_ks)
            if use_ks:
                target.ks = ks
        rep = steal.apply(target, self.nations, pl, gdb)
        if lib:
            try:
                target.prepare()            # fails now, not at Save, when something does not fit
            except (OSError, ValueError) as e:
                target.rollback(state)
                raise Refused(e)
            rep = rep.replace("records of free agents, weakest first", "records of the players who leave")
        files = self.fl_game_files() if (emblem or kits) else None
        if (emblem or kits) and files is None:
            extra.append("  Emblem/kits: they need Football Life's game folder (Steal from: SP Football Life 2027).")
        if files is not None and emblem:
            try:
                img = assets.emblem_image(files, pl.fl_team.id)
                if img is None:
                    extra.append("  Emblem: FL has none for this team.")
                elif (lib or self.emblem_where.currentIndex() == 0) and use_ks is False:
                    where = gamefiles.write_emblem(game, pl.team.id, img)
                    if not lib:
                        assets.use_game_emblem(self.eb, pl.team)
                    extra.append("  Emblem: game files, %s (backup in OTPE-backups)." % where)
                elif (lib or self.emblem_where.currentIndex() == 0) and gdb:
                    where = afs.write_emblem(gdb, pl.team.id, img)
                    if not lib:
                        assets.use_game_emblem(self.eb, pl.team)
                    extra.append("  Emblem: game emblem pack, %s (the team uses its own emblem id %d)."
                                 % ("; ".join(where), pl.team.id))
                else:
                    if self.emblem_where.currentIndex() == 0:
                        extra.append("  Emblem: kitserver not found (choose the GDB folder): written in the EDIT.bin.")
                    n = assets.set_emblem(self.eb, pl.team, img)
                    extra.append("  Emblem: edited emblem %d of the EDIT.bin." % n)
            except (OSError, ValueError) as e:
                extra.append("  Emblem: %s" % e)
        if files is not None and kits:
            try:
                if use_ks is False:
                    extra += gamefiles.steal_kits(game, files, pl.fl_team, target, pl.team)
                else:
                    extra += assets.steal_kits(files, pl.fl_team, pl.team, gdb)
            except (OSError, ValueError) as e:
                extra.append("  Kits: %s" % e)
        if extra:
            rep = rep.replace("\n\nAbilities", "\n" + "\n".join(extra) + "\n\nAbilities", 1)
        return rep

    # ------------------------------------------------------------ whole league
    def league_targets(self):
        out = []
        for k, src in [(-1, self.eb)] + list(enumerate(self.libs)):
            for t in src.squad_teams():
                if not t.national():
                    tag = "  [%s]" % src.short if k >= 0 else ""
                    out.append(((k, t.id), "%s (%d)%s" % (t.name(), t.id, tag), t.name()))
        return out

    def steal_league(self):
        if self.eb is None or self.db is None:
            QMessageBox.information(self, APP, "Open your EDIT.bin and load Football Life first.")
            return
        if self.manager_open() or self.stale():
            return
        dlg = LeagueDialog(self, self.league_targets(), self.league.currentText(), pesleague.leagues(self.eb))
        if not dlg.exec():
            return
        save_settings(self.settings)
        opt = {k: c.isChecked() for k, c in dlg.options.items()}
        place, use_ks = self.gdb_field.text(), None
        lg, logo = dlg.pes_league(), dlg.logo_source
        needs_place = (opt["emblem"] or opt["kits"] or logo is not None
                       or any(k >= 0 for _, (k, _) in dlg.chosen()))
        if needs_place:
            use_ks = self.ask_kitserver(place)
            if use_ks is None:
                return
            if use_ks and afs.kitserver_dir(place or "") is None:
                QMessageBox.warning(self, APP, "No kitserver folder in the PES 2013 folder chosen at the top.")
                return
            if not use_ks and gamefiles.game_dir(place) is None:
                QMessageBox.warning(self, APP, "Choose the PES 2013 game folder at the top (the one with img\\).")
                return
        if self.nations is None:
            with Busy(self, "Learning the EDIT.bin's nationalities..."):
                self.nations = steal.Nations(self.eb, self.db)
        pairs = []
        for flt, (k, tid) in dlg.chosen():
            src = self.eb if k < 0 else self.libs[k]
            pairs.append((src, src.teams[tid], flt))
        report, done = self.run_league(pairs, use_ks, place, opt)
        if done:
            self.dirty = True
            try:
                extra = self.league_look(lg, dlg.new_name(), logo, use_ks, place)
            except Exception as e:                   # the league's look must never stop the squads being saved
                extra = ["League name/logo failed: %s" % e]
            report = "\n".join(extra + ["", report]) if extra else report
        self.fill_pes()
        self.report.setPlainText(report)
        if done:
            self.dirty = True
            if not self.save_edit():
                self.status.setText("Stolen, but not saved: close the game and press Save.")
        QMessageBox.information(self, APP, "League: %d of %d teams stolen. Details in the report box."
                                % (done, len(pairs)))

    def league_look(self, lg, name, logo, use_ks, place):
        """The name and the logo of the PES 2013 league that was replaced. Returns report lines."""
        out = []
        if lg is None:
            return out
        if name:
            pesleague.rename(self.eb, lg, name)
            out.append("League \"%s\" renamed to \"%s\"." % (lg.name, name))
        if logo:
            img = load_logo(self.fl_game_files(), logo)
            try:
                if img is None:
                    raise ValueError("the picture cannot be read")
                if use_ks is False:
                    raise ValueError("it needs kitserver (the original dt04.img is not changed)")
                out.append("League logo written: %s" % pesleague.write_logo(place, lg.logo, img))
            except (OSError, ValueError) as e:
                out.append("League logo NOT written: %s" % e)
        return out

    def run_league(self, pairs, use_ks, place, opt):
        """pairs: [(database, PES team, FL team)]. A team that fails is left as it was and the rest go on."""
        bar = QProgressDialog("Matching players...", "Stop after this team", 0, len(pairs), self)
        bar.setWindowModality(Qt.WindowModal)
        bar.setMinimumDuration(0)
        QApplication.processEvents()
        claimed = league.claims(self.db, pairs, self.nations, opt["keep"])
        report, done = [], 0
        for i, (target, team, flt) in enumerate(pairs):
            bar.setLabelText("%d/%d  %s -> %s" % (i + 1, len(pairs), flt.name, team.name()))
            bar.setValue(i)
            QApplication.processEvents()
            if bar.wasCanceled():
                report.append("Stopped: %d teams not stolen." % (len(pairs) - i))
                break
            before = bytes(self.eb.data)
            state = target.snapshot() if target is not self.eb else None
            try:
                pl = steal.plan(target, team, self.db, flt, keep=opt["keep"], nations=self.nations,
                                reserved=league.reserved_for(pairs, claimed, i))
                pl.stats, pl.rename = opt["stats"], opt["rename"]
                rep = self.steal_one(target, pl, use_ks, place, opt["emblem"], opt["kits"])
                report.append(rep.split("\n\nAbilities")[0])
                done += 1
            except Exception as e:                   # one bad team must not stop the league
                if state is not None:
                    target.rollback(state)
                else:
                    self.eb.data[:] = before
                    self.eb.index()
                report.append("%s <- %s: NOT stolen: %s" % (team.name(), flt.name, e))
        bar.setValue(len(pairs))
        return "\n\n".join(report), done

    def closeEvent(self, ev):
        if self.dirty and QMessageBox.question(self, APP, "Close without saving the EDIT.bin?") != QMessageBox.Yes:
            ev.ignore()
            return
        ev.accept()


def main():
    app = QApplication(sys.argv)
    w = Main()
    w.show()
    return app.exec()
