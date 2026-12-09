"""Commentary & Callnames tab for PES 13: OTPE.

Explore, search, play, export and replace PES 2013 commentator phrases & callnames
(dt0f.img #3003..#3032 + dt00_<lang>.img CRI ADX via afs2fs), and assign player callname IDs in EDIT.bin.
"""

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import commentary13 as c13, steal


SECTIONS = (
    ("match", "Match Commentary Events (92)"),
    ("player_special", "Player Specials (14 groups)"),
    ("team_special", "Team Specials (11 groups)"),
    ("players", "Player Callnames"),
    ("teams", "Team Callnames"),
    ("all", "All Audio Clips (by #)"),
)


class CommentaryTab(QWidget):
    """Browse, search, listen to, export and replace PES 2013 commentary clips and callnames."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.cat = None
        self._seen_sig = None
        self._left_items = []    # [(label, payload)]
        self._cur_clips = []     # [(adx_id, desc, speaker)]

        # ---- Top bar: language selector + reload + stats ----
        self.lang_combo = QComboBox()
        b_reload = QPushButton("Reload")
        self.info_lbl = QLabel("Choose your PES 2013 folder at the top to load dt0f.img and dt00_<lang>.img.")
        top = QHBoxLayout()
        top.addWidget(QLabel("Commentary language:"))
        top.addWidget(self.lang_combo)
        top.addWidget(b_reload)
        top.addWidget(self.info_lbl, 1)

        # ---- Left pane: section picker + search + item list ----
        self.sec_combo = QComboBox()
        for key, lbl in SECTIONS:
            self.sec_combo.addItem(lbl, key)
        self.filter_edit = QLineEdit(placeholderText="Search event, player, team or clip #...")
        self.list_widget = QListWidget()

        left_w = QWidget()
        lv = QVBoxLayout(left_w)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("Category"))
        lv.addWidget(self.sec_combo)
        lv.addWidget(self.filter_edit)
        lv.addWidget(self.list_widget, 1)

        # ---- Right pane: clips table + playback / export / replace + EDIT.bin callname assigner ----
        self.clip_filter = QLineEdit(placeholderText="Filter clips in this category (clip #, player/team name)...")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Clip #", "Description / Owner", "Channel", "Size", "Source"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)

        self.b_play = QPushButton("Play")
        self.b_play.setStyleSheet("QPushButton{background:#2e7d32;color:white;font-weight:bold;border-radius:5px;padding:6px 14px}"
                                  "QPushButton:hover{background:#388e3c}")
        self.b_stop = QPushButton("Stop")
        self.b_wav = QPushButton("Export WAV...")
        self.b_adx = QPushButton("Export ADX...")
        self.b_replace = QPushButton("Replace (WAV/ADX -> afs2fs)...")
        self.b_replace.setStyleSheet("QPushButton{background:#1565c0;color:white;font-weight:bold;border-radius:5px;padding:6px 14px}"
                                     "QPushButton:hover{background:#1976d2}")
        act = QHBoxLayout()
        act.addWidget(self.b_play)
        act.addWidget(self.b_stop)
        act.addWidget(self.b_wav)
        act.addWidget(self.b_adx)
        act.addStretch(1)
        act.addWidget(self.b_replace)

        self.clip_status = QLabel("Double-click any clip row (or click Play) to listen.")

        # EDIT.bin player callname assignment box
        assign_box = QGroupBox("Assign Player Callname in EDIT.bin (offset 112)")
        av = QHBoxLayout(assign_box)
        self.eb_player_filter = QLineEdit(placeholderText="Filter EDIT.bin player...")
        self.eb_player_filter.setMaximumWidth(180)
        self.eb_player_combo = QComboBox()
        self.eb_cur_call = QLabel("Current: -")
        self.b_assign = QPushButton("Assign selected Callname")
        av.addWidget(self.eb_player_filter)
        av.addWidget(self.eb_player_combo, 1)
        av.addWidget(self.eb_cur_call)
        av.addWidget(self.b_assign)

        right_w = QWidget()
        rv = QVBoxLayout(right_w)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(self.clip_filter)
        rv.addWidget(self.table, 1)
        rv.addLayout(act)
        rv.addWidget(self.clip_status)
        rv.addWidget(assign_box)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(left_w)
        split.addWidget(right_w)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)

        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addWidget(split, 1)

        # ---- Signals ----
        self.lang_combo.currentIndexChanged.connect(lambda _: self.load_catalog())
        b_reload.clicked.connect(self.reload_all)
        self.sec_combo.currentIndexChanged.connect(lambda _: self._populate_left())
        self.filter_edit.textChanged.connect(self._apply_left_filter)
        self.list_widget.currentRowChanged.connect(self._on_left_selected)
        self.clip_filter.textChanged.connect(self._render_clips_table)
        self.table.cellDoubleClicked.connect(lambda r, _: self.play_selected())
        self.b_play.clicked.connect(self.play_selected)
        self.b_stop.clicked.connect(self.stop_playback)
        self.b_wav.clicked.connect(self.export_wav)
        self.b_adx.clicked.connect(self.export_adx)
        self.b_replace.clicked.connect(self.replace_clip)
        self.eb_player_filter.textChanged.connect(self._fill_eb_players)
        self.eb_player_combo.currentIndexChanged.connect(self._update_cur_callname)
        self.b_assign.clicked.connect(self.assign_callname)

    def showEvent(self, e):
        super().showEvent(e)
        game = self.main.gdb_field.text().strip()
        sig = (game, id(self.main.eb))
        if sig != self._seen_sig:
            self._seen_sig = sig
            self.reload_all()

    def reload_all(self):
        game = self.main.gdb_field.text().strip()
        self._fill_eb_players()
        langs = c13.installed_langs(game)
        pref = c13.preferred_lang(langs)
        self.lang_combo.blockSignals(True)
        prev_code = self.lang_combo.currentData().code if self.lang_combo.currentData() else None
        self.lang_combo.clear()
        sel_idx = 0
        for i, lg in enumerate(langs):
            self.lang_combo.addItem(lg.display(), lg)
            if prev_code and lg.code == prev_code:
                sel_idx = i
            elif not prev_code and lg.code == pref.code:
                sel_idx = i
        self.lang_combo.setCurrentIndex(sel_idx)
        self.lang_combo.blockSignals(False)
        self.load_catalog()

    def load_catalog(self):
        game = self.main.gdb_field.text().strip()
        lg = self.lang_combo.currentData()
        self.cat = None
        self.list_widget.clear()
        self.table.setRowCount(0)
        if not game or not os.path.isdir(game) or lg is None:
            self.info_lbl.setText("Choose your PES 2013 folder at the top to load commentary.")
            return
        try:
            self.cat = c13.CommentaryCatalog(game, lg)
        except Exception as e:
            self.info_lbl.setText("Could not load commentary: %s" % e)
            return
        self.info_lbl.setText(
            "%d players · %d teams · %d event groups · %d audio clips in %s"
            % (len(self.cat.players), len(self.cat.teams), len(self.cat.events), self.cat.clip_count, lg.audio_img)
        )
        self._populate_left()
        self._update_cur_callname()

    def _player_label(self, pid):
        eb = self.main.eb
        if eb is not None and pid in eb.pidx:
            nm = eb.player_name(pid)
            if nm:
                return "%s (ID %d)" % (nm, pid)
        if self.cat and pid in self.cat.players_by_id:
            return "%s (ID %d)" % (self.cat.players_by_id[pid].name, pid)
        return "Player ID %d" % pid

    def _team_label(self, tid):
        eb = self.main.eb
        if eb is not None and tid in eb.teams:
            nm = eb.teams[tid].name()
            if nm:
                return "%s (ID %d)" % (nm, tid)
        return "Team ID %d" % tid

    def _populate_left(self):
        self.list_widget.clear()
        self._left_items = []
        self._cur_clips = []
        self.table.setRowCount(0)
        if self.cat is None:
            return
        sec = self.sec_combo.currentData()

        if sec == "match":
            for ev in self.cat.events:
                if ev.kind == "match" and ev.clips:
                    lbl = "%s  (%d clips · #%d..#%d)" % (ev.label, len(ev.clips), ev.clips[0], ev.clips[-1])
                    self._left_items.append((lbl, ("event", ev)))
        elif sec == "player_special":
            for ev in self.cat.events:
                if ev.kind == "player_special" and ev.clips:
                    n_own = len(set(ev.clip_owners.values()))
                    lbl = "%s  (%d players, %d clips)" % (ev.label, n_own, len(ev.clips))
                    self._left_items.append((lbl, ("event", ev)))
        elif sec == "team_special":
            for ev in self.cat.events:
                if ev.kind == "team_special" and ev.clips:
                    n_own = len(set(ev.clip_owners.values()))
                    lbl = "%s  (%d teams, %d clips)" % (ev.label, n_own, len(ev.clips))
                    self._left_items.append((lbl, ("event", ev)))
        elif sec == "players":
            for p in sorted(self.cat.players, key=lambda x: x.name.lower()):
                tags = []
                if p.pass_adx:
                    tags.append("Pass")
                if p.shot_adx:
                    tags.append("Shot")
                lbl = "%s  (ID %d%s)" % (p.name, p.callname_id, (" · " + "+".join(tags)) if tags else "")
                self._left_items.append((lbl, ("player", p)))
        elif sec == "teams":
            for t in self.cat.teams:
                if not t.clips:
                    continue
                lbl = "%s  (%d clips)" % (self._team_label(t.team_id), len(t.clips))
                self._left_items.append((lbl, ("team", t)))
            self._left_items.sort(key=lambda x: x[0].lower())
        elif sec == "all":
            # Group all 1..clip_count into clean 500-clip blocks + an Unreferenced / Free slots bucket
            total = self.cat.clip_count
            step = 500
            for a in range(1, total + 1, step):
                b = min(total, a + step - 1)
                self._left_items.append(("Clips #%05d .. #%05d" % (a, b), ("range", (a, b))))
            unref = [i for i in range(1, total + 1) if i not in self.cat.clip_tags]
            if unref:
                self._left_items.append(("Unreferenced / Free slots (%d clips)" % len(unref), ("list", unref)))

        for lbl, payload in self._left_items:
            it = QListWidgetItem(lbl)
            it.setData(Qt.UserRole, payload)
            self.list_widget.addItem(it)
        self._apply_left_filter()
        if self.list_widget.count() > 0:
            for i in range(self.list_widget.count()):
                if not self.list_widget.item(i).isHidden():
                    self.list_widget.setCurrentRow(i)
                    break

    def _apply_left_filter(self):
        q = steal.norm(self.filter_edit.text())
        q_raw = self.filter_edit.text().strip().lower()
        for i in range(self.list_widget.count()):
            it = self.list_widget.item(i)
            txt = it.text()
            ok = (not q_raw) or (q in steal.norm(txt)) or (q_raw in txt.lower())
            # Also match clip number or owner name inside event groups!
            if not ok and self.cat is not None:
                payload = it.data(Qt.UserRole)
                if payload and payload[0] == "event":
                    ev = payload[1]
                    if q_raw.isdigit() and int(q_raw) in ev.clips:
                        ok = True
                    elif ev.kind == "player_special" and q:
                        ok = any(q in steal.norm(self._player_label(oid)) for oid in set(ev.clip_owners.values()))
                    elif ev.kind == "team_special" and q:
                        ok = any(q in steal.norm(self._team_label(oid)) for oid in set(ev.clip_owners.values()))
            it.setHidden(not ok)

    def _on_left_selected(self, row):
        self._cur_clips = []
        if row < 0 or self.cat is None:
            self.table.setRowCount(0)
            return
        it = self.list_widget.item(row)
        if it is None:
            return
        kind, obj = it.data(Qt.UserRole)
        if kind == "event":
            ev = obj
            for aid in ev.clips:
                spk = "Ch %d" % ev.clip_speakers.get(aid, 0)
                if aid in ev.clip_owners:
                    oid = ev.clip_owners[aid]
                    own = self._player_label(oid) if ev.kind == "player_special" else self._team_label(oid)
                    desc = "%s — %s" % (ev.label, own)
                else:
                    desc = ev.label
                self._cur_clips.append((aid, desc, spk))
        elif kind == "player":
            p = obj
            if p.pass_adx:
                self._cur_clips.append((p.pass_adx, "Pass / Normal — %s (Callname ID %d)" % (p.name, p.callname_id), "Pass"))
            if p.shot_adx:
                self._cur_clips.append((p.shot_adx, "Shot / Excited — %s (Callname ID %d)" % (p.name, p.callname_id), "Shot"))
            for si, aid in enumerate(p.slots):
                if si not in (0, 3) and aid > 0:
                    self._cur_clips.append((aid, "Slot #%d — %s" % (si + 1, p.name), "Slot %d" % (si + 1)))
        elif kind == "team":
            t = obj
            t_lbl = self._team_label(t.team_id)
            for idx, aid in enumerate(t.clips):
                self._cur_clips.append((aid, "%s — Variant %d" % (t_lbl, idx + 1), "Team"))
        elif kind == "range":
            a, b = obj
            for aid in range(a, b + 1):
                tags = self.cat.clip_tags.get(aid)
                desc = " | ".join(tags[:2]) if tags else "Unreferenced / Free slot"
                self._cur_clips.append((aid, desc, "-"))
        elif kind == "list":
            for aid in obj:
                self._cur_clips.append((aid, "Unreferenced / Free slot", "-"))
        self._render_clips_table()

    def _render_clips_table(self):
        if self.cat is None:
            self.table.setRowCount(0)
            return
        q = steal.norm(self.clip_filter.text())
        q_raw = self.clip_filter.text().strip().lower()
        rows = []
        for aid, desc, spk in self._cur_clips:
            if q_raw:
                if (q_raw not in str(aid)) and (q not in steal.norm(desc)) and (q_raw not in desc.lower()):
                    continue
            sz, is_ov = self.cat.clip_size(aid)
            src_s = "afs2fs" if is_ov else self.cat.lang.audio_img
            rows.append((aid, desc, spk, "%.1f KB" % (sz / 1024.0) if sz else "0 B", src_s))

        self.table.setRowCount(len(rows))
        for r, (aid, desc, spk, sz_s, src_s) in enumerate(rows):
            it0 = QTableWidgetItem("#%05d" % aid)
            it0.setData(Qt.UserRole, aid)
            self.table.setItem(r, 0, it0)
            self.table.setItem(r, 1, QTableWidgetItem(desc))
            self.table.setItem(r, 2, QTableWidgetItem(spk))
            self.table.setItem(r, 3, QTableWidgetItem(sz_s))
            self.table.setItem(r, 4, QTableWidgetItem(src_s))
        self.table.resizeColumnsToContents()
        if rows:
            self.table.selectRow(0)

    def _selected_adx_id(self):
        r = self.table.currentRow()
        if r < 0:
            return None
        it = self.table.item(r, 0)
        return it.data(Qt.UserRole) if it is not None else None

    def play_selected(self):
        if self.cat is None:
            return
        aid = self._selected_adx_id()
        if aid is None:
            QMessageBox.information(self, "Commentary", "Select a clip in the table first.")
            return
        try:
            raw, src = self.cat.read_clip(aid)
            sr, ch, _, dur = c13.adx_info(raw)
            c13.play_adx(raw)
            self.clip_status.setText("Playing #%05d (%s · %d Hz · %d ch · %.2fs)" % (aid, src, sr, ch, dur))
        except Exception as e:
            QMessageBox.warning(self, "Play audio", str(e))

    def stop_playback(self):
        c13.stop_audio()
        self.clip_status.setText("Stopped.")

    def export_wav(self):
        if self.cat is None:
            return
        aid = self._selected_adx_id()
        if aid is None:
            QMessageBox.information(self, "Export WAV", "Select a clip in the table first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export WAV", "unnamed_%05d.wav" % aid, "WAV audio (*.wav)")
        if not path:
            return
        try:
            raw, _ = self.cat.read_clip(aid)
            wav = c13.decode_adx_to_wav(raw)
            with open(path, "wb") as f:
                f.write(wav)
            self.clip_status.setText("Exported WAV: %s" % path)
        except Exception as e:
            QMessageBox.warning(self, "Export WAV", str(e))

    def export_adx(self):
        if self.cat is None:
            return
        aid = self._selected_adx_id()
        if aid is None:
            QMessageBox.information(self, "Export ADX", "Select a clip in the table first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export ADX", "unnamed_%05d.adx" % aid, "CRI ADX (*.adx)")
        if not path:
            return
        try:
            raw, _ = self.cat.read_clip(aid)
            with open(path, "wb") as f:
                f.write(raw)
            self.clip_status.setText("Exported ADX: %s" % path)
        except Exception as e:
            QMessageBox.warning(self, "Export ADX", str(e))

    def replace_clip(self):
        if self.cat is None:
            return
        aid = self._selected_adx_id()
        if aid is None:
            QMessageBox.information(self, "Replace clip", "Select a clip in the table first.")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose replacement WAV or ADX audio", "", "Audio files (*.wav *.adx);;All files (*.*)"
        )
        if not path:
            return
        try:
            adx_bytes = c13.load_or_encode_adx(path)
            dest = c13.install_clip_afs2fs(self.cat.game_dir, self.cat.lang, aid, adx_bytes)
            sr, _, _, dur = c13.adx_info(adx_bytes)
            self._render_clips_table()
            self.clip_status.setText("Installed #%05d (%d Hz · %.2fs) -> %s" % (aid, sr, dur, dest))
            self.main.status.setText("Commentary clip #%05d installed via afs2fs." % aid)
        except Exception as e:
            QMessageBox.warning(self, "Replace clip", str(e))

    # ---- EDIT.bin Callname Assigner ----

    def _fill_eb_players(self):
        eb = self.main.eb
        self.eb_player_combo.blockSignals(True)
        prev_pid = self.eb_player_combo.currentData()
        self.eb_player_combo.clear()
        if eb is None:
            self.eb_player_combo.addItem("(Open EDIT.bin at top)", None)
            self.eb_player_combo.blockSignals(False)
            self._update_cur_callname()
            return
        q = steal.norm(self.eb_player_filter.text())
        q_raw = self.eb_player_filter.text().strip()
        items = []
        for pid in eb.pidx:
            nm = eb.player_name(pid)
            if not nm:
                continue
            if q and (q not in steal.norm(nm)) and (q_raw != str(pid)):
                continue
            items.append((nm, pid))
        items.sort(key=lambda x: x[0].lower())
        sel_idx = 0
        for i, (nm, pid) in enumerate(items[:400]):
            self.eb_player_combo.addItem("%s (ID %d)" % (nm, pid), pid)
            if pid == prev_pid:
                sel_idx = i
        if self.eb_player_combo.count() == 0:
            self.eb_player_combo.addItem("(No matching players)", None)
        else:
            self.eb_player_combo.setCurrentIndex(sel_idx)
        self.eb_player_combo.blockSignals(False)
        self._update_cur_callname()

    def _update_cur_callname(self):
        eb = self.main.eb
        pid = self.eb_player_combo.currentData()
        if eb is None or pid is None or pid not in eb.pidx:
            self.eb_cur_call.setText("Current: -")
            return
        cid = c13.get_player_callname(eb, pid)
        if self.cat and cid in self.cat.players_by_id:
            self.eb_cur_call.setText("Current: %s (ID %d)" % (self.cat.players_by_id[cid].name, cid))
        else:
            self.eb_cur_call.setText("Current ID: %d (no clip)" % cid)

    def assign_callname(self):
        eb = self.main.eb
        if eb is None:
            QMessageBox.warning(self, "Assign Callname", "Open your PES 2013 EDIT.bin at the top first.")
            return
        pid = self.eb_player_combo.currentData()
        if pid is None:
            QMessageBox.information(self, "Assign Callname", "Select an EDIT.bin player first.")
            return
        it = self.list_widget.currentItem()
        payload = it.data(Qt.UserRole) if it is not None else None
        if not payload or payload[0] != "player":
            QMessageBox.information(
                self, "Assign Callname",
                "Switch Category on the left to 'Player Callnames' and select a callname first.",
            )
            return
        pc = payload[1]
        c13.set_player_callname(eb, pid, pc.callname_id)
        self.main.dirty = True
        self._update_cur_callname()
        self.clip_status.setText("Assigned callname '%s' (ID %d) to %s. Click Save at top to write EDIT.bin." % (
            pc.name, pc.callname_id, eb.player_name(pid),
        ))
        self.main.status.setText("Callname updated in memory (click Save at top to write EDIT.bin).")
