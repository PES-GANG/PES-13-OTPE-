"""Daily Updater tab: keep PES 2013 squads, transfers, shirt numbers, formations, starting XIs and captains
updated daily from FotMob or AI-assisted JSON import (ported from PES-GANG/pes6-daily-updater)."""

from PySide6.QtCore import QPointF, QRectF, QThread, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import daily_sources as ds, daily_updater as du, editbin as E, pesleague, steal


def _role_colour(role):
    if role == "GK":
        return QColor(210, 160, 20)
    if role in ("CB", "CWP", "LB", "RB"):
        return QColor(28, 118, 210)
    if role in ("DMF", "CMF", "LMF", "RMF", "AMF"):
        return QColor(42, 138, 52)
    return QColor(200, 42, 42)


class PitchWidget(QWidget):
    """PES 2013-style tactical pitch preview showing the 11 starters at their exact (depth, across) coordinates."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 380)
        self.plan = None

    def set_plan(self, plan):
        self.plan = plan
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        m = 10
        pw, ph = max(w - 2 * m, 40), max(h - 2 * m, 40)

        # Striped green PES pitch
        stripes = 10
        sh = ph / stripes
        for i in range(stripes):
            col = QColor(64, 126, 48) if i % 2 == 0 else QColor(74, 138, 55)
            p.fillRect(QRectF(m, m + i * sh, pw, sh + 1), col)

        # Crisp white pitch markings
        pen = QPen(QColor(235, 245, 235, 190), 1.6)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(m, m, pw, ph))
        # Halfway line & center circle
        mid_y = m + ph * 0.5
        p.drawLine(QPointF(m, mid_y), QPointF(m + pw, mid_y))
        cr = min(pw, ph) * 0.13
        p.drawEllipse(QPointF(m + pw * 0.5, mid_y), cr, cr)
        # Top & bottom penalty boxes
        bw, bh = pw * 0.56, ph * 0.15
        p.drawRect(QRectF(m + (pw - bw) * 0.5, m, bw, bh))
        p.drawRect(QRectF(m + (pw - bw) * 0.5, m + ph - bh, bw, bh))
        gw, gh = pw * 0.26, ph * 0.055
        p.drawRect(QRectF(m + (pw - gw) * 0.5, m, gw, gh))
        p.drawRect(QRectF(m + (pw - gw) * 0.5, m + ph - gh, gw, gh))

        if self.plan is None:
            p.setPen(QColor(235, 245, 235, 210))
            p.drawText(QRectF(m, m, pw, ph), Qt.AlignCenter, "Run Preview (Dry Run) to see the tactical formation")
            p.end()
            return

        pl = self.plan
        spec = du.FORMATION_SPECS.get(pl.live.formation) if pl.update_formation else None
        # Resolve exact (depth, across) coordinates that will be written to EDIT.bin
        coords = [(3, 50)]
        if spec is not None:
            coords += [(d, x) for _, d, x in spec[1:]]
        elif pl.team.t_idx is not None and hasattr(pl.src, "tadr"):
            blk = pl.src.tadr(pl.team) + E.FORM_OFF
            coords += [(pl.src.data[blk + 4 + 2 * i], pl.src.data[blk + 5 + 2 * i]) for i in range(10)]
        else:
            coords += [(d, x) for _, d, x in du.FORMATION_SPECS["4-2-3-1"][1:]]

        # Header: club name & source (left) + XI average OVR (right)
        hdr_f = QFont()
        hdr_f.setBold(True)
        hdr_f.setPointSize(9)
        p.setFont(hdr_f)
        p.setPen(QColor(255, 255, 255, 235))
        p.drawText(QRectF(m + 8, m + 4, pw - 16, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   "%s  (%s)" % (pl.team.name(), pl.live.source))
        xi_ovrs = [s.ovr for s in pl.slots[:11] if s.ovr]
        if xi_ovrs:
            p.setPen(QColor(255, 240, 150, 240))
            p.drawText(QRectF(m + 8, m + 4, pw - 16, 20), Qt.AlignRight | Qt.AlignVCenter,
                       "XI Avg: %d" % round(sum(xi_ovrs) / len(xi_ovrs)))

        # Formation label bottom-right (just like PES 2013!)
        if pl.live.formation:
            ff = QFont()
            ff.setBold(True)
            ff.setPointSize(11)
            p.setFont(ff)
            p.setPen(QColor(0, 0, 0, 180))
            p.drawText(QRectF(m + 9, m + ph - 27, pw - 18, 22), Qt.AlignRight | Qt.AlignVCenter, pl.live.formation)
            p.setPen(QColor(255, 255, 255, 240))
            p.drawText(QRectF(m + 8, m + ph - 28, pw - 18, 22), Qt.AlignRight | Qt.AlignVCenter, pl.live.formation)

        # Draw 11 starters at exact (depth, across)
        name_f = QFont()
        name_f.setBold(True)
        name_f.setPointSize(8)
        badge_f = QFont()
        badge_f.setBold(True)
        badge_f.setPointSize(7)

        for i, s in enumerate(pl.slots[:11]):
            depth, across = coords[i] if i < len(coords) else (25, 50)
            # Map across 0..100 -> left..right, depth 0..48 -> bottom..top
            px = m + pw * (0.08 + 0.84 * (across / 100.0))
            py = m + ph * (0.93 - 0.82 * (min(max(depth, 0), 48) / 48.0))

            col = _role_colour(s.role)
            # Role badge pill
            bw_p, bh_p = 36, 15
            rect = QRectF(px - bw_p * 0.5, py - bh_p * 0.5, bw_p, bh_p)
            p.setPen(QPen(QColor(15, 15, 15, 220), 1.2))
            p.setBrush(col)
            p.drawRoundedRect(rect, 3, 3)

            # Role text inside pill
            p.setFont(badge_f)
            p.setPen(Qt.white)
            p.drawText(rect, Qt.AlignCenter, s.role)

            # OVR rating prominently above badge (like PES 2013 tactical screen)
            ovr_f = QFont()
            ovr_f.setBold(True)
            ovr_f.setPointSize(9)
            p.setFont(ovr_f)
            ovr_s = str(s.ovr) if s.ovr else ""
            if i == pl.captain_slot:
                ovr_s = "C " + ovr_s
            p.setPen(QColor(0, 0, 0, 210))
            p.drawText(QRectF(px - 36, py - 22, 72, 15), Qt.AlignCenter, ovr_s)
            if i == pl.captain_slot:
                ovr_col = QColor(255, 235, 90)
            elif s.ovr and s.ovr < 55:
                ovr_col = QColor(255, 130, 110)
            elif s.ovr and s.ovr >= 75:
                ovr_col = QColor(170, 255, 160)
            else:
                ovr_col = Qt.white
            p.setPen(ovr_col)
            p.drawText(QRectF(px - 37, py - 23, 72, 15), Qt.AlignCenter, ovr_s)

            # Shirt number + player surname/name below badge
            p.setFont(name_f)
            raw_nm = s.member.name if s.member else s.match_name
            short = raw_nm if len(raw_nm) <= 15 else (raw_nm.split()[-1] if raw_nm.split() else raw_nm[:14])
            lbl = ("#%d %s" % (s.shirt, short)) if s.shirt else short
            p.setPen(QColor(0, 0, 0, 210))
            p.drawText(QRectF(px - 60, py + 9, 120, 15), Qt.AlignCenter, lbl)
            p.setPen(Qt.white)
            p.drawText(QRectF(px - 61, py + 8, 120, 15), Qt.AlignCenter, lbl)

        p.end()


class FetchWorker(QThread):
    """Background worker that resolves FotMob (primary) / Transfermarkt (secondary) / AI squads."""
    progress = Signal(int, int, str)
    club_linked = Signal(str)               # team_key updated in fotmob_links.json
    finished_plans = Signal(list, list)     # ([ClubUpdatePlan], [log_lines])

    def __init__(self, targets, opts, links, ai_imports, use_cache=True, lineup_mode="last", league_of_key=None):
        super().__init__()
        self.targets = targets              # [(key, src, team)]
        self.opts = opts
        self.links = dict(links)
        self.ai_imports = ai_imports
        self.use_cache = use_cache
        self.lineup_mode = lineup_mode
        self.league_of_key = dict(league_of_key or {})
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        plans, logs = [], []
        reserved = set()
        # Learn preferred FotMob league names per PES 2013 league from existing & newly resolved links
        learned_leagues = {}
        for k0, lnk0 in self.links.items():
            lg0 = self.league_of_key.get(k0, "")
            if lg0 and lnk0.get("league"):
                learned_leagues.setdefault(lg0, set()).add(lnk0["league"])
        total = len(self.targets)
        mode_lbl = "avg 6 matches" if self.lineup_mode == "avg6" else "last XI"
        for i, (key, src, team) in enumerate(self.targets):
            if self._cancel:
                logs.append("Cancelled by user.")
                break
            tname = team.name()
            pes_lg = self.league_of_key.get(key, "")
            self.progress.emit(i, total, "Fetching %s (%d/%d, %s)..." % (tname, i + 1, total, mode_lbl))
            live = None
            fm_err = None
            try:
                lnk = self.links.get(key)
                # 1. Explicit link (FotMob primary, or explicit Transfermarkt link)
                if lnk:
                    if lnk.get("source") == "tm" and lnk.get("slug"):
                        live = ds.fetch_transfermarkt_team(lnk["slug"], lnk["id"], use_cache=self.use_cache, lineup_mode=self.lineup_mode)
                    else:
                        try:
                            live = ds.fetch_fotmob_team(lnk["id"], use_cache=self.use_cache, lineup_mode=self.lineup_mode)
                        except Exception as e:
                            fm_err = e
                # 2. Primary auto-search: ALWAYS FotMob first (skip national teams unless explicitly linked)
                elif not team.national():
                    try:
                        pref_lgs = learned_leagues.get(pes_lg)
                        hit = ds._best_fotmob_match(tname, prefer_leagues=pref_lgs)
                        if hit is not None:
                            live = ds.fetch_fotmob_team(hit[0], use_cache=self.use_cache, lineup_mode=self.lineup_mode)
                            ds.save_link(key, hit[0], hit[1], source="fotmob", league=hit[2])
                            self.links[key] = {"source": "fotmob", "id": hit[0], "name": hit[1], "league": hit[2]}
                            if pes_lg and hit[2]:
                                learned_leagues.setdefault(pes_lg, set()).add(hit[2])
                            self.club_linked.emit(key)
                    except Exception as e:
                        fm_err = e

                # 3. Secondary source: Transfermarkt ONLY when FotMob missed, errored, or returned < 11 players
                if (live is None or len(live.members) < 11) and not team.national():
                    try:
                        self.progress.emit(i, total, "FotMob miss -> trying Transfermarkt for %s (%d/%d)..." % (tname, i + 1, total))
                        tm_hit = ds._best_tm_match(tname)
                        if tm_hit is not None:
                            tm_live = ds.fetch_transfermarkt_team(tm_hit[0], tm_hit[1], use_cache=self.use_cache, lineup_mode=self.lineup_mode)
                            if tm_live and len(tm_live.members) >= 11:
                                live = tm_live
                                if key not in self.links:
                                    ds.save_link(key, tm_hit[1], tm_hit[2], source="tm", slug=tm_hit[0])
                                    self.links[key] = {"source": "tm", "id": tm_hit[1], "name": tm_hit[2], "slug": tm_hit[0]}
                                    self.club_linked.emit(key)
                    except Exception as e:
                        if fm_err is None:
                            fm_err = e

                # 4. Manual AI import fallback
                if (live is None or not live.members) and key in self.ai_imports:
                    live = self.ai_imports[key]
                elif live is None or not live.members:
                    for ak, asq in self.ai_imports.items():
                        if steal.norm(asq.club_name) == steal.norm(tname):
                            live = asq
                            break
            except Exception as e:
                logs.append("[ERROR] %s: %s" % (tname, e))
                continue

            if live is None or not live.members:
                extra = (" (%s)" % fm_err) if fm_err else ""
                logs.append("[SKIP] %s: no FotMob, Transfermarkt, or AI import match found%s." % (tname, extra))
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


class AutoLinkWorker(QThread):
    """Fast worker that auto-links unlinked clubs (FotMob primary -> Transfermarkt secondary) without downloading full squads."""
    progress = Signal(int, int, str)
    club_linked = Signal(str)
    finished_links = Signal(list)

    def __init__(self, targets, links, league_of_key=None):
        super().__init__()
        self.targets = targets
        self.links = dict(links)
        self.league_of_key = dict(league_of_key or {})
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        logs = []
        learned_leagues = {}
        for k0, lnk0 in self.links.items():
            lg0 = self.league_of_key.get(k0, "")
            if lg0 and lnk0.get("league"):
                learned_leagues.setdefault(lg0, set()).add(lnk0["league"])
        total = len(self.targets)
        for i, (key, _, team) in enumerate(self.targets):
            if self._cancel:
                logs.append("Auto-link cancelled.")
                break
            tname = team.name()
            if key in self.links or team.national():
                continue
            pes_lg = self.league_of_key.get(key, "")
            self.progress.emit(i, total, "Auto-linking %s (%d/%d)..." % (tname, i + 1, total))
            linked = False
            try:
                hit = ds._best_fotmob_match(tname, prefer_leagues=learned_leagues.get(pes_lg))
                if hit is not None:
                    ds.save_link(key, hit[0], hit[1], source="fotmob", league=hit[2])
                    self.links[key] = {"source": "fotmob", "id": hit[0], "name": hit[1], "league": hit[2]}
                    if pes_lg and hit[2]:
                        learned_leagues.setdefault(pes_lg, set()).add(hit[2])
                    self.club_linked.emit(key)
                    logs.append("[FotMob] %s -> %s (#%d, %s)" % (tname, hit[1], hit[0], hit[2] or "?"))
                    linked = True
            except Exception:
                pass
            if not linked:
                try:
                    tm_hit = ds._best_tm_match(tname)
                    if tm_hit is not None:
                        ds.save_link(key, tm_hit[1], tm_hit[2], source="tm", slug=tm_hit[0])
                        self.links[key] = {"source": "tm", "id": tm_hit[1], "name": tm_hit[2], "slug": tm_hit[0]}
                        self.club_linked.emit(key)
                        logs.append("[TM] %s -> %s (#%d)" % (tname, tm_hit[2], tm_hit[1]))
                        linked = True
                except Exception:
                    pass
            if not linked:
                logs.append("[MISS] %s: no automatic FotMob or Transfermarkt match." % tname)
        self.progress.emit(total, total, "Auto-link done.")
        self.finished_links.emit(logs)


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
        self.b_autolink = QPushButton("Auto-link")
        self.b_autolink.setToolTip("Automatically match checked/selected unlinked clubs (FotMob primary, Transfermarkt secondary)")
        self.b_link = QPushButton("Manual link...")
        self.b_link.setToolTip("Manually paste a FotMob ID/URL or Transfermarkt club URL (or clear link) for the selected club")
        b_prompt = QPushButton("Copy AI Prompt")
        b_import = QPushButton("Import AI JSON...")

        sel_row = QHBoxLayout()
        sel_row.addWidget(b_all)
        sel_row.addWidget(b_none)
        link_row = QHBoxLayout()
        link_row.addWidget(self.b_autolink)
        link_row.addWidget(self.b_link)
        ai_row = QHBoxLayout()
        ai_row.addWidget(b_prompt)
        ai_row.addWidget(b_import)

        left = QVBoxLayout()
        left.addWidget(QLabel("PES 2013 clubs by league (check to update)"))
        left.addWidget(self.league_combo)
        left.addWidget(self.filter)
        left.addLayout(sel_row)
        left.addWidget(self.club_list, 1)
        left.addLayout(link_row)
        left.addLayout(ai_row)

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
        self.lineup_combo = QComboBox()
        self.lineup_combo.addItem("Last Starting XI (FotMob)", "last")
        self.lineup_combo.addItem("Average of last 6 matches (FotMob)", "avg6")
        self.lineup_combo.setCurrentIndex(1)  # Default to Avg of last 6 matches to avoid single-match rotation

        opts1 = QHBoxLayout()
        opts1.addWidget(self.cb_bio)
        opts1.addWidget(self.cb_stats)
        opts1.addWidget(self.cb_cache)
        opts2 = QHBoxLayout()
        opts2.addWidget(self.cb_form)
        opts2.addWidget(QLabel("Lineup:"))
        opts2.addWidget(self.lineup_combo)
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

        # ---- Preview views: Tab 1 = Tactical Pitch + Bench (like PES 2013), Tab 2 = Full Changes Table ----
        self.preview_club = QComboBox()
        self.pitch = PitchWidget()
        self.bench_list = QListWidget()
        self.bench_list.setMaximumWidth(230)
        pitch_page = QWidget()
        pv = QVBoxLayout(pitch_page)
        pv.setContentsMargins(4, 4, 4, 4)
        top_p = QHBoxLayout()
        top_p.addWidget(QLabel("Preview club:"))
        top_p.addWidget(self.preview_club, 1)
        pv.addLayout(top_p)
        body_p = QHBoxLayout()
        bench_col = QVBoxLayout()
        bench_col.addWidget(QLabel("Bench / Squad (12–32)"))
        bench_col.addWidget(self.bench_list, 1)
        body_p.addLayout(bench_col)
        body_p.addWidget(self.pitch, 1)
        pv.addLayout(body_p, 1)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["Club", "Slot", "Role", "OVR", "Player", "No.", "Age", "Action"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)

        self.preview_tabs = QTabWidget()
        self.preview_tabs.addTab(pitch_page, "Tactical Pitch")
        self.preview_tabs.addTab(self.table, "Changes Table")

        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumHeight(120)

        right = QVBoxLayout()
        right.addLayout(opts1)
        right.addLayout(opts2)
        right.addLayout(act_row)
        right.addWidget(self.pbar)
        right.addWidget(self.preview_tabs, 1)
        right.addWidget(self.log)

        root = QHBoxLayout(self)
        root.addLayout(left, 1)
        root.addLayout(right, 2)

        self.league_combo.currentIndexChanged.connect(lambda _: self.apply_filter())
        self.filter.textChanged.connect(self.apply_filter)
        self.preview_club.currentIndexChanged.connect(self._show_pitch_index)
        b_all.clicked.connect(lambda: self.check_visible(True))
        b_none.clicked.connect(lambda: self.check_visible(False))
        self.b_autolink.clicked.connect(self.run_autolink)
        self.b_link.clicked.connect(self.link_fotmob)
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

    def _badge_for(self, key, links, ais):
        if key in links:
            lnk = links[key]
            if lnk.get("source") == "tm":
                return "  [TM #%d]" % lnk["id"]
            return "  [FotMob #%d]" % lnk["id"]
        if key in ais:
            return "  [AI]"
        return ""

    def _update_club_item(self, key):
        """Update ONLY the single QListWidgetItem for `key` in place (no scroll jump, no selection loss)."""
        links = ds.load_links()
        ais = ds.load_ai_imports()
        for i in range(self.club_list.count()):
            it = self.club_list.item(i)
            if it.data(Qt.UserRole) == key:
                k, tid = it.data(Qt.UserRole + 1)
                t = self._source_of(k).teams.get(tid)
                if t is not None:
                    it.setText("  " + t.name() + self._badge_for(key, links, ais))
                break

    def fill_clubs(self):
        checked = set()
        cur_item = self.club_list.currentItem()
        cur_key = cur_item.data(Qt.UserRole) if cur_item is not None else None
        scroll_val = self.club_list.verticalScrollBar().value()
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
        restore_item = None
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
                it = QListWidgetItem("  " + t.name() + self._badge_for(key, links, ais))
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if key in checked else Qt.Unchecked)
                it.setData(Qt.UserRole, key)
                it.setData(Qt.UserRole + 1, (k, t.id))
                it.setData(Qt.UserRole + 2, lg_name)
                self.club_list.addItem(it)
                if cur_key and key == cur_key:
                    restore_item = it
        idx = self.league_combo.findText(prev_lg)
        if idx >= 0:
            self.league_combo.setCurrentIndex(idx)
        self.league_combo.blockSignals(False)
        self.apply_filter()
        if restore_item is not None:
            self.club_list.setCurrentItem(restore_item)
        self.club_list.verticalScrollBar().setValue(scroll_val)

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
        lnk = ds.load_links().get(key) or {}
        if lnk.get("source") == "tm" and lnk.get("slug"):
            cur = "https://www.transfermarkt.com/%s/kader/verein/%d" % (lnk["slug"], lnk["id"])
        else:
            cur = str(lnk.get("id", ""))
        text, ok = QInputDialog.getText(
            self, "Link club (FotMob primary / Transfermarkt secondary)",
            "Paste a FotMob URL/ID (primary) or Transfermarkt club URL (secondary) for %s\n"
            "e.g. 6455, https://www.fotmob.com/teams/6455/overview/palestino\n"
            "or   https://www.transfermarkt.com/cd-palestino/kader/verein/6536\n"
            "(leave blank to clear):" % team.name(),
            text=cur,
        )
        if not ok:
            return
        if not text.strip():
            ds.save_link(key, None)
            self._update_club_item(key)
            return
        tm = ds.parse_tm_url(text)
        if tm is not None:
            ds.save_link(key, tm[1], team.name(), source="tm", slug=tm[0])
            self._update_club_item(key)
            return
        fid = ds.parse_fotmob_id(text)
        if fid is None:
            QMessageBox.warning(self, "Daily Updater", "Could not find a FotMob ID or Transfermarkt club URL in '%s'." % text)
            return
        ds.save_link(key, fid, team.name(), source="fotmob")
        self._update_club_item(key)

    def _league_map(self):
        out = {}
        for i in range(self.club_list.count()):
            it = self.club_list.item(i)
            key = it.data(Qt.UserRole)
            if key is not None:
                out[key] = it.data(Qt.UserRole + 2) or ""
        return out

    def run_autolink(self):
        if self.main.eb is None:
            QMessageBox.warning(self, "Daily Updater", "Open your PES 2013 EDIT.bin at the top first.")
            return
        targets = self._selected_targets()
        if not targets:
            QMessageBox.information(self, "Daily Updater", "Check or select at least one club on the left.")
            return
        self.b_preview.setEnabled(False)
        self.b_autolink.setEnabled(False)
        self.b_link.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.pbar.setRange(0, len(targets))
        self.pbar.setValue(0)
        self.pbar.setVisible(True)
        self.log.clear()
        self.worker = AutoLinkWorker(targets, ds.load_links(), league_of_key=self._league_map())
        self.worker.progress.connect(self._on_progress)
        self.worker.club_linked.connect(self._update_club_item)
        self.worker.finished_links.connect(self._on_autolink_done)
        self.worker.start()

    def _on_autolink_done(self, logs):
        self.b_preview.setEnabled(True)
        self.b_autolink.setEnabled(True)
        self.b_link.setEnabled(True)
        self.b_stop.setEnabled(False)
        self.pbar.setVisible(False)
        self.log.setPlainText("\n".join(logs) if logs else "All selected clubs were already linked.")
        self.main.status.setText("Auto-link finished (%d result(s))." % len(logs))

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
        self.b_autolink.setEnabled(False)
        self.b_link.setEnabled(False)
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
        self.worker = FetchWorker(
            targets, opts, ds.load_links(), ds.load_ai_imports(),
            use_cache=self.cb_cache.isChecked(),
            lineup_mode=self.lineup_combo.currentData() or "last",
            league_of_key=self._league_map(),
        )
        self.worker.progress.connect(self._on_progress)
        self.worker.club_linked.connect(self._update_club_item)
        self.worker.finished_plans.connect(self._on_finished)
        self.worker.start()

    def stop_worker(self):
        if self.worker is not None:
            self.worker.cancel()

    def _on_progress(self, done, total, msg):
        self.pbar.setMaximum(max(total, 1))
        self.pbar.setValue(done)
        self.main.status.setText(msg)

    def _show_pitch_index(self, idx):
        self.bench_list.clear()
        if idx < 0 or idx >= len(self.plans):
            self.pitch.set_plan(None)
            return
        pl = self.plans[idx]
        self.pitch.set_plan(pl)
        for s in pl.slots[11:]:
            nm = s.member.name if s.member else s.match_name
            pos = s.member.position if s.member else "Sub"
            ovr_s = ("%2d" % s.ovr) if s.ovr else "--"
            tag = " [NEW]" if s.action == "New player" else (" [IN]" if s.action == "Transfer in" else "")
            self.bench_list.addItem("%s  #%2d %-3s %s%s" % (ovr_s, s.shirt, pos, nm, tag))
        if pl.released:
            self.bench_list.addItem("── Released (%d) ──" % len(pl.released))
            for _, rname in pl.released:
                self.bench_list.addItem("  - " + rname)

    def _on_finished(self, plans, logs):
        self.plans = plans
        self.b_preview.setEnabled(True)
        self.b_autolink.setEnabled(True)
        self.b_link.setEnabled(True)
        self.b_stop.setEnabled(False)
        self.b_apply.setEnabled(bool(plans))
        self.pbar.setVisible(False)
        self.log.setPlainText("\n".join(logs))

        self.preview_club.blockSignals(True)
        self.preview_club.clear()
        for pl in plans:
            xi_ovrs = [s.ovr for s in pl.slots[:11] if s.ovr]
            avg_s = (" · XI avg %d" % round(sum(xi_ovrs) / len(xi_ovrs))) if xi_ovrs else ""
            self.preview_club.addItem("%s (%s%s)" % (pl.team.name(), pl.live.formation or "current", avg_s))
        self.preview_club.blockSignals(False)
        self._show_pitch_index(0 if plans else -1)

        rows = []
        for pl in plans:
            for s in pl.slots:
                nm = s.member.name if s.member else s.match_name
                age = str(s.member.age) if (s.member and s.member.age) else "-"
                ovr_s = str(s.ovr) if s.ovr else "-"
                act = s.action
                if s.action == "Transfer in" and s.from_club:
                    act = "Transfer in (from %s)" % s.from_club
                elif s.action == "New player" and s.new_pid:
                    act = "New player (ID %d)" % s.new_pid
                rows.append((pl.team.name(), str(s.slot + 1), s.role, ovr_s, nm, str(s.shirt), age, act))
            for pid, rname in pl.released:
                rows.append((pl.team.name(), "-", "-", "-", rname, "-", "-", "Released (ID %d)" % pid))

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
