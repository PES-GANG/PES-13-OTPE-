"""Daily Updater tab: keep PES 2013 squads, transfers, shirt numbers, formations, starting XIs and captains
updated daily from FotMob or AI-assisted JSON import (ported from PES-GANG/pes6-daily-updater)."""

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import daily_sources as ds, daily_updater as du, pesleague, steal


class FetchWorker(QThread):
    """Background worker that resolves FotMob / AI squads and builds dry-run ClubUpdatePlans."""
    progress = Signal(int, int, str)
    finished_plans = Signal(list, list)     # ([ClubUpdatePlan], [log_lines])

    def __init__(self, targets, opts, links, ai_imports, use_cache=True):
        super().__init__()
        self.targets = targets              # [(key, src, team)]
        self.opts = opts
        self.links = links
        self.ai_imports = ai_imports
        self.use_cache = use_cache
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        plans, logs = [], []
        reserved = set()
        total = len(self.targets)
        for i, (key, src, team) in enumerate(self.targets):
            if self._cancel:
                logs.append("Cancelled by user.")
                break
            tname = team.name()
            self.progress.emit(i, total, "Fetching %s (%d/%d)..." % (tname, i + 1, total))
            live = None
            try:
                # 1. Explicit FotMob link
                if key in self.links:
                    fid = self.links[key]["id"]
                    live = ds.fetch_fotmob_team(fid, use_cache=self.use_cache)
                # 2. Try FotMob auto-search (skip national teams unless explicitly linked)
                elif not team.national():
                    hit = ds._best_fotmob_match(tname)
                    if hit is not None:
                        live = ds.fetch_fotmob_team(hit[0], use_cache=self.use_cache)
                        ds.save_link(key, hit[0], hit[1])
                # 3. Fallback to AI import
                if live is None and key in self.ai_imports:
                    live = self.ai_imports[key]
                elif live is None:
                    # Also match AI import by normalized club name
                    for ak, asq in self.ai_imports.items():
                        if steal.norm(asq.club_name) == steal.norm(tname):
                            live = asq
                            break
            except Exception as e:
                logs.append("[ERROR] %s: %s" % (tname, e))
                continue

            if live is None or not live.members:
                logs.append("[SKIP] %s: no FotMob match or AI import found." % tname)
                continue

            pl = du.plan_club(
                src, team, live,
                update_bio=self.opts["bio"],
                update_stats=self.opts["stats"],
                update_formation=self.opts["formation"],
                release_missing=self.opts["release"],
                reserved=reserved,
            )
            for s in pl.slots:
                pid = s.match_pid if s.match_pid >= 0 else s.new_pid
                if pid:
                    reserved.add(pid)
            plans.append(pl)
            n_keep = sum(1 for s in pl.slots if s.action in ("Keep", "Retained"))
            n_xf = sum(1 for s in pl.slots if s.action == "Transfer in")
            n_new = sum(1 for s in pl.slots if s.action == "New player")
            logs.append("[OK] %s <- %s (%s): %d kept, %d transfers in, %d new, %d released%s" % (
                tname, live.club_name, live.source, n_keep, n_xf, n_new, len(pl.released),
                (", %s" % live.formation) if live.formation else "",
            ))
        self.progress.emit(total, total, "Done.")
        self.finished_plans.emit(plans, logs)


class AiImportDialog(QDialog):
    """Paste ChatGPT / Gemini / Claude JSON answer and import into ai_imports.json."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Import AI JSON answer")
        self.resize(620, 440)
        self.text = QPlainTextEdit(placeholderText="Paste the JSON answer from ChatGPT / Gemini / Claude here...")
        b_ok = QPushButton("Import")
        b_cancel = QPushButton("Cancel")
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(b_cancel)
        row.addWidget(b_ok)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Paste the AI response (```json fences and surrounding text are accepted):"))
        v.addWidget(self.text, 1)
        v.addLayout(row)
        b_ok.clicked.connect(self.accept)
        b_cancel.clicked.connect(self.reject)


class DailyTab(QWidget):
    """PES 2013 Daily Updater tab (FotMob live squads/lineups + AI import)."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.plans = []
        self.worker = None

        # ---- Left: league selector + checkable PES 2013 clubs ordered by league ----
        self.league_combo = QComboBox()
        self.filter = QLineEdit(placeholderText="Filter clubs...")
        self.club_list = QListWidget()
        b_all = QPushButton("Check visible")
        b_none = QPushButton("Uncheck all")
        b_link = QPushButton("Link FotMob URL/ID...")
        b_prompt = QPushButton("Copy AI Prompt")
        b_import = QPushButton("Import AI JSON...")

        sel_row = QHBoxLayout()
        sel_row.addWidget(b_all)
        sel_row.addWidget(b_none)
        src_row = QHBoxLayout()
        src_row.addWidget(b_link)
        src_row.addWidget(b_prompt)
        src_row.addWidget(b_import)

        left = QVBoxLayout()
        left.addWidget(QLabel("PES 2013 clubs by league (check to update)"))
        left.addWidget(self.league_combo)
        left.addWidget(self.filter)
        left.addLayout(sel_row)
        left.addWidget(self.club_list, 1)
        left.addLayout(src_row)

        # ---- Right: options, preview table, actions, log ----
        self.cb_bio = QCheckBox("Update bio (age, height, nationality, foot)")
        self.cb_bio.setChecked(True)
        self.cb_stats = QCheckBox("Also estimate/update stats for existing players")
        self.cb_form = QCheckBox("Apply real formation, Starting XI & captain")
        self.cb_form.setChecked(True)
        self.cb_release = QCheckBox("Release players missing from live squad (when complete)")
        self.cb_release.setChecked(True)
        self.cb_cache = QCheckBox("Use 12h FotMob cache")
        self.cb_cache.setChecked(True)

        opts1 = QHBoxLayout()
        opts1.addWidget(self.cb_bio)
        opts1.addWidget(self.cb_stats)
        opts1.addWidget(self.cb_cache)
        opts2 = QHBoxLayout()
        opts2.addWidget(self.cb_form)
        opts2.addWidget(self.cb_release)

        self.b_preview = QPushButton("Preview (Dry Run)")
        self.b_preview.setMinimumHeight(38)
        self.b_apply = QPushButton("Apply to EDIT.bin")
        self.b_apply.setMinimumHeight(38)
        self.b_apply.setStyleSheet("QPushButton{background:#1565c0;color:white;font-weight:bold;border-radius:6px;padding:6px 16px}"
                                   "QPushButton:hover{background:#1976d2}")
        self.b_apply.setEnabled(False)
        self.b_stop = QPushButton("Stop")
        self.b_stop.setEnabled(False)
        act_row = QHBoxLayout()
        act_row.addWidget(self.b_preview, 1)
        act_row.addWidget(self.b_stop)
        act_row.addWidget(self.b_apply, 1)

        self.pbar = QProgressBar()
        self.pbar.setVisible(False)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Club", "Slot", "Role", "Player", "No.", "Age", "Action"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)

        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumHeight(150)

        right = QVBoxLayout()
        right.addLayout(opts1)
        right.addLayout(opts2)
        right.addLayout(act_row)
        right.addWidget(self.pbar)
        right.addWidget(self.table, 1)
        right.addWidget(self.log)

        root = QHBoxLayout(self)
        root.addLayout(left, 1)
        root.addLayout(right, 2)

        self.league_combo.currentIndexChanged.connect(lambda _: self.apply_filter())
        self.filter.textChanged.connect(self.apply_filter)
        b_all.clicked.connect(lambda: self.check_visible(True))
        b_none.clicked.connect(lambda: self.check_visible(False))
        b_link.clicked.connect(self.link_fotmob)
        b_prompt.clicked.connect(self.copy_ai_prompt)
        b_import.clicked.connect(self.import_ai_json)
        self.b_preview.clicked.connect(self.run_preview)
        self.b_stop.clicked.connect(self.stop_worker)
        self.b_apply.clicked.connect(self.apply_plans)

    def showEvent(self, e):
        super().showEvent(e)
        sig = (id(self.main.eb), len(getattr(self.main, "libs", [])))
        if sig != getattr(self, "seen", None):
            self.seen = sig
            self.fill_clubs()

    @staticmethod
    def _team_key(k, tid):
        return "%d:%d" % (k, tid)

    def _source_of(self, k):
        return self.main.eb if k < 0 else self.main.libs[k]

    def _grouped_clubs(self):
        """Return [(league_name, [(k, src, team)])] ordered by PES 2013 league (EDIT.bin + Libertadores)."""
        groups = []
        eb = self.main.eb
        if eb is None:
            return groups
        placed = set()
        for lg in pesleague.leagues(eb):
            items = []
            for tid in lg.ids:
                t = eb.teams.get(tid)
                if t is not None and t.s_idx is not None and not t.national():
                    items.append((-1, eb, t))
                    placed.add(tid)
            if items:
                groups.append((lg.name, items))
        other = [(-1, eb, t) for t in eb.squad_teams() if not t.national() and t.id not in placed]
        if other:
            groups.append(("Other clubs", other))
        for k, lib in enumerate(getattr(self.main, "libs", [])):
            items = [(k, lib, t) for t in lib.squad_teams() if not t.national()]
            if items:
                lbl = getattr(lib, "title", None) or getattr(lib, "short", "Copa Libertadores")
                groups.append((lbl, items))
        return groups

    def fill_clubs(self):
        checked = set()
        for i in range(self.club_list.count()):
            it = self.club_list.item(i)
            if it.data(Qt.UserRole) and it.checkState() == Qt.Checked:
                checked.add(it.data(Qt.UserRole))
        prev_lg = self.league_combo.currentText()
        self.club_list.clear()
        self.league_combo.blockSignals(True)
        self.league_combo.clear()
        self.league_combo.addItem("All leagues")
        if self.main.eb is None:
            self.league_combo.blockSignals(False)
            return
        links = ds.load_links()
        ais = ds.load_ai_imports()
        groups = self._grouped_clubs()
        hdr_font = QFont()
        hdr_font.setBold(True)
        for lg_name, items in groups:
            self.league_combo.addItem(lg_name)
            hdr = QListWidgetItem("── %s (%d) ──" % (lg_name, len(items)))
            hdr.setFlags(Qt.NoItemFlags)
            hdr.setFont(hdr_font)
            hdr.setForeground(QBrush(QColor(150, 190, 235)))
            hdr.setData(Qt.UserRole, None)
            hdr.setData(Qt.UserRole + 2, lg_name)
            self.club_list.addItem(hdr)
            for k, src, t in items:
                key = self._team_key(k, t.id)
                if key in links:
                    badge = "  [FotMob #%d]" % links[key]["id"]
                elif key in ais:
                    badge = "  [AI]"
                else:
                    badge = ""
                it = QListWidgetItem("  " + t.name() + badge)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if key in checked else Qt.Unchecked)
                it.setData(Qt.UserRole, key)
                it.setData(Qt.UserRole + 1, (k, t.id))
                it.setData(Qt.UserRole + 2, lg_name)
                self.club_list.addItem(it)
        idx = self.league_combo.findText(prev_lg)
        if idx >= 0:
            self.league_combo.setCurrentIndex(idx)
        self.league_combo.blockSignals(False)
        self.apply_filter()

    def apply_filter(self):
        lg = self.league_combo.currentText()
        q = steal.norm(self.filter.text())
        all_lg = lg in ("", "All leagues")
        # Show headers only when at least one club in that league is visible
        visible_in_lg = set()
        for i in range(self.club_list.count()):
            it = self.club_list.item(i)
            if it.data(Qt.UserRole) is None:
                continue
            it_lg = it.data(Qt.UserRole + 2)
            ok = (all_lg or it_lg == lg) and (not q or q in steal.norm(it.text()))
            it.setHidden(not ok)
            if ok:
                visible_in_lg.add(it_lg)
        for i in range(self.club_list.count()):
            it = self.club_list.item(i)
            if it.data(Qt.UserRole) is None:
                it.setHidden(it.data(Qt.UserRole + 2) not in visible_in_lg)

    def check_visible(self, state):
        st = Qt.Checked if state else Qt.Unchecked
        for i in range(self.club_list.count()):
            it = self.club_list.item(i)
            if it.data(Qt.UserRole) is None:
                continue
            if not state or not it.isHidden():
                it.setCheckState(st)

    def _selected_targets(self):
        out = []
        for i in range(self.club_list.count()):
            it = self.club_list.item(i)
            if it.data(Qt.UserRole) is not None and it.checkState() == Qt.Checked:
                key = it.data(Qt.UserRole)
                k, tid = it.data(Qt.UserRole + 1)
                src = self._source_of(k)
                t = src.teams.get(tid)
                if t is not None:
                    out.append((key, src, t))
        if not out and self.club_list.currentItem() is not None and self.club_list.currentItem().data(Qt.UserRole) is not None:
            it = self.club_list.currentItem()
            key = it.data(Qt.UserRole)
            k, tid = it.data(Qt.UserRole + 1)
            src = self._source_of(k)
            t = src.teams.get(tid)
            if t is not None:
                out.append((key, src, t))
        return out

    def link_fotmob(self):
        it = self.club_list.currentItem()
        if it is None or it.data(Qt.UserRole) is None:
            QMessageBox.information(self, "Daily Updater", "Select a club in the list first.")
            return
        key = it.data(Qt.UserRole)
        k, tid = it.data(Qt.UserRole + 1)
        team = self._source_of(k).teams[tid]
        cur = ds.load_links().get(key, {}).get("id", "")
        text, ok = QInputDialog.getText(
            self, "Link FotMob club",
            "FotMob URL or numeric team ID for %s\n(e.g. https://www.fotmob.com/teams/6455/overview/palestino or 6455;\nleave blank to clear):" % team.name(),
            text=str(cur),
        )
        if not ok:
            return
        if not text.strip():
            ds.save_link(key, None)
            self.fill_clubs()
            return
        fid = ds.parse_fotmob_id(text)
        if fid is None:
            QMessageBox.warning(self, "Daily Updater", "Could not find a FotMob numeric ID in '%s'." % text)
            return
        ds.save_link(key, fid, team.name())
        self.fill_clubs()

    def copy_ai_prompt(self):
        targets = self._selected_targets()
        if not targets:
            QMessageBox.information(self, "Daily Updater", "Check or select at least one club first.")
            return
        clubs = []
        for key, src, team in targets:
            players = [(src.player_name(p), "") for p, _ in src.squad(team) if p]
            clubs.append((key, team.name(), players))
        prompt = ds.build_ai_prompt(clubs)
        QApplication.clipboard().setText(prompt)
        self.log.appendPlainText("Copied AI prompt for %d club(s) to clipboard. Paste it into ChatGPT/Gemini/Claude with web search." % len(clubs))

    def import_ai_json(self):
        dlg = AiImportDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            parsed = ds.parse_ai_response(dlg.text.toPlainText())
        except Exception as e:
            QMessageBox.warning(self, "Import AI JSON", str(e))
            return
        ds.save_ai_imports({k: raw for k, raw, _ in parsed})
        self.fill_clubs()
        self.log.appendPlainText("Imported %d club(s) from AI JSON: %s" % (
            len(parsed), ", ".join("%s (%d players)" % (sq.club_name, len(sq.members)) for _, _, sq in parsed)
        ))

    def run_preview(self):
        if self.main.eb is None:
            QMessageBox.warning(self, "Daily Updater", "Open your PES 2013 EDIT.bin at the top first.")
            return
        targets = self._selected_targets()
        if not targets:
            QMessageBox.information(self, "Daily Updater", "Check or select at least one club on the left.")
            return
        self.plans = []
        self.table.setRowCount(0)
        self.log.clear()
        self.b_preview.setEnabled(False)
        self.b_apply.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.pbar.setRange(0, len(targets))
        self.pbar.setValue(0)
        self.pbar.setVisible(True)

        opts = {
            "bio": self.cb_bio.isChecked(),
            "stats": self.cb_stats.isChecked(),
            "formation": self.cb_form.isChecked(),
            "release": self.cb_release.isChecked(),
        }
        self.worker = FetchWorker(targets, opts, ds.load_links(), ds.load_ai_imports(), use_cache=self.cb_cache.isChecked())
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_plans.connect(self._on_finished)
        self.worker.start()

    def stop_worker(self):
        if self.worker is not None:
            self.worker.cancel()

    def _on_progress(self, done, total, msg):
        self.pbar.setMaximum(max(total, 1))
        self.pbar.setValue(done)
        self.main.status.setText(msg)

    def _on_finished(self, plans, logs):
        self.plans = plans
        self.b_preview.setEnabled(True)
        self.b_stop.setEnabled(False)
        self.b_apply.setEnabled(bool(plans))
        self.pbar.setVisible(False)
        self.log.setPlainText("\n".join(logs))
        self.fill_clubs()

        rows = []
        for pl in plans:
            for s in pl.slots:
                nm = s.member.name if s.member else s.match_name
                age = str(s.member.age) if (s.member and s.member.age) else "-"
                act = s.action
                if s.action == "Transfer in" and s.from_club:
                    act = "Transfer in (from %s)" % s.from_club
                elif s.action == "New player" and s.new_pid:
                    act = "New player (ID %d)" % s.new_pid
                rows.append((pl.team.name(), str(s.slot + 1), s.role, nm, str(s.shirt), age, act))
            for pid, rname in pl.released:
                rows.append((pl.team.name(), "-", "-", rname, "-", "-", "Released (ID %d)" % pid))

        self.table.setRowCount(len(rows))
        for r, vals in enumerate(rows):
            for c, val in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(val))
        self.table.resizeColumnsToContents()
        self.main.status.setText("Daily Updater preview ready: %d club(s) planned. Click Apply to EDIT.bin to commit." % len(plans))

    def apply_plans(self):
        if not self.plans:
            return
        summaries = []
        for pl in self.plans:
            summaries.append(du.apply_club(pl, eb_for_nations=self.main.eb))
        self.main.dirty = True
        self.b_apply.setEnabled(False)
        self.log.appendPlainText("\n--- APPLIED IN MEMORY (click Save at top to write EDIT.bin) ---")
        for ln in summaries:
            self.log.appendPlainText("  " + ln)
        self.main.status.setText("Applied %d club update(s). Click Save at the top to write EDIT.bin (automatic backup)." % len(summaries))
        QMessageBox.information(
            self, "Daily Updater",
            "Applied updates for %d club(s) in memory.\n\nClick Save at the top of the window to save your EDIT.bin." % len(summaries),
        )
