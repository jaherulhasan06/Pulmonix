from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..icons import logo_pixmap
from ..theme import THEME
from ..utils import cached_thumb, fmt_when
from PySide6.QtWidgets import QPushButton

from ..widgets import Card, ClickableFrame, IconButton, IconLabel, StatCard, badge, clear_layout


class DashboardPage(QWidget):
    title = "Dashboard"
    subtitle = "Overview of your chest X-ray analyses"
    newAnalysis = Signal()
    openHistory = Signal()
    openAnalysis = Signal(int)

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.db = db
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(18)

        stats = QHBoxLayout()
        stats.setSpacing(18)
        self.s_patients = StatCard("users", "Total Patients", "primary")
        self.s_analyses = StatCard("history", "Total Analyses", "violet")
        self.s_recent = StatCard("pulse", "Recent Analyses", "success", "Last 7 days")
        for s in (self.s_patients, self.s_analyses, self.s_recent):
            stats.addWidget(s, 1)
        root.addLayout(stats)

        mid = QHBoxLayout()
        mid.setSpacing(18)
        actions = Card("Quick Actions")
        a1 = IconButton("  New X-Ray Analysis", "scan", "#FFFFFF", "#FFFFFF", 22)
        a1.setProperty("kind", "primary")
        a1.setMinimumHeight(64)
        a1.clicked.connect(self.newAnalysis)
        sub1 = QLabel("Upload and analyse a chest X-ray")
        sub1.setObjectName("Small")
        a2 = IconButton("  Analysis History", "history", "text", "text", 22)
        a2.setProperty("kind", "action")
        a2.setMinimumHeight(64)
        a2.clicked.connect(self.openHistory)
        sub2 = QLabel("Search, filter and reopen saved analyses")
        sub2.setObjectName("Small")
        for w in (a1, sub1, a2, sub2):
            actions.body.addWidget(w)
        actions.body.addStretch(1)

        self.activity = Card("Recent Activity", "history")
        self.act_list = QVBoxLayout()
        self.act_list.setSpacing(8)
        view_all = QPushButton("View all")
        view_all.setProperty("kind", "ghost")
        view_all.setCursor(Qt.PointingHandCursor)
        view_all.clicked.connect(self.openHistory)
        self.activity.title_row.addWidget(view_all)
        self.activity.body.addLayout(self.act_list)
        self.activity.body.addStretch(1)
        mid.addWidget(actions, 4)
        mid.addWidget(self.activity, 6)
        root.addLayout(mid, 1)

        banner = QFrame()
        banner.setObjectName("Banner")
        b = QHBoxLayout(banner)
        b.setContentsMargins(22, 18, 22, 18)
        b.setSpacing(18)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(56))
        txt = QVBoxLayout()
        h = QLabel("AI-assisted chest X-ray analysis")
        h.setObjectName("H2")
        d = QLabel("Scores six findings (lung opacity, pleural effusion, edema, atelectasis, cardiomegaly, "
                   "pneumothorax) with Grad-CAM visual explanations. Runs entirely on this device.")
        d.setObjectName("Muted")
        d.setWordWrap(True)
        txt.addWidget(h)
        txt.addWidget(d)
        b.addWidget(logo)
        b.addLayout(txt, 1)
        root.addWidget(banner)
        self.refresh()

    def refresh(self):
        st = self.db.stats()
        self.s_patients.set_value(st["patients"])
        self.s_analyses.set_value(st["analyses"])
        self.s_recent.set_value(st["last7"])
        clear_layout(self.act_list)
        rows = self.db.recent(4)
        if not rows:
            empty = QLabel("No analyses yet. Start a new analysis and save it to see activity here.")
            empty.setObjectName("Muted")
            empty.setWordWrap(True)
            self.act_list.addWidget(empty)
            return
        for r in rows:
            f = ClickableFrame()
            f.setObjectName("ActivityRow")
            f.clicked.connect(lambda aid=r["id"]: self.openAnalysis.emit(aid))
            lay = QHBoxLayout(f)
            lay.setContentsMargins(10, 8, 12, 8)
            lay.setSpacing(12)
            th = QLabel()
            th.setPixmap(cached_thumb(self.db.image_path(r["image_file"]), 44))
            th.setFixedSize(44, 44)
            col = QVBoxLayout()
            col.setSpacing(0)
            name = f'{r["pid"]}' + (f'  -  {r["name"]}' if r["name"] else "")
            t = QLabel(name)
            t.setObjectName("H3")
            s = QLabel(fmt_when(r["created_at"]))
            s.setObjectName("Small")
            col.addWidget(t)
            col.addWidget(s)
            n = len(r["flagged"])
            chip = badge(f"{n} flagged" if n else "None flagged", "pos" if n else "ok")
            lay.addWidget(th)
            lay.addLayout(col, 1)
            lay.addWidget(chip)
            self.act_list.addWidget(f)
