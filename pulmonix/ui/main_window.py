from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QStackedWidget, QVBoxLayout, QWidget,
)

from ..core.settings import AppSettings
from ..core.engine import InferenceEngine
from ..paths import APP_NAME, APP_VERSION, model_dir
from .icons import logo_pixmap
from .pages.dashboard import DashboardPage
from .pages.history import HistoryPage
from .pages.new_analysis import NewAnalysisPage
from .pages.patients import PatientsPage
from .pages.reports import ReportsPage
from .pages.settings import SettingsPage
from .theme import THEME
from .widgets import IconButton, badge, set_badge
from .workers import run_async, wait_all


class MainWindow(QMainWindow):
    def __init__(self, db, engine_loader=None):
        super().__init__()
        self.db = db
        self.engine = None
        self.engine_error = ""
        self.persist_window = False      # main.py turns this on so the window size is remembered
        self.settings = AppSettings(db.path.parent / "settings.json")
        self._engine_loader = engine_loader or (lambda: InferenceEngine(model_dir()))
        self.setWindowTitle(f"{APP_NAME} - Chest X-Ray Analysis")
        self.setWindowIcon(QIcon(logo_pixmap(256)))
        self.resize(1420, 860)
        self.setMinimumSize(1280, 740)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())

        main = QVBoxLayout()
        main.setContentsMargins(26, 18, 26, 18)
        main.setSpacing(14)
        main.addWidget(self._build_header())
        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)
        outer.addLayout(main, 1)

        get_engine = lambda: self.engine
        self.pages = {
            "dashboard": DashboardPage(db),
            "new": NewAnalysisPage(db, get_engine),
            "patients": PatientsPage(db),
            "history": HistoryPage(db, get_engine),
            "reports": ReportsPage(db, get_engine, self.settings.report_options),
            "settings": SettingsPage(get_engine, db, self.settings, lambda: self.engine_error),
        }
        for p in self.pages.values():
            self.stack.addWidget(p)
        self.pages["dashboard"].newAnalysis.connect(lambda: self.show_page("new"))
        self.pages["dashboard"].openHistory.connect(lambda: self.show_page("history"))
        self.pages["dashboard"].openAnalysis.connect(self.focus_history)
        self.pages["new"].saved.connect(self.pages["dashboard"].refresh)
        self.pages["history"].openInViewer.connect(self.open_saved)
        self.pages["history"].reportRequested.connect(self.open_report)
        self.pages["new"].reportRequested.connect(self.open_report)
        self.pages["history"].changed.connect(self.pages["dashboard"].refresh)
        self.pages["patients"].newAnalysisFor.connect(self.new_for_patient)
        self.pages["patients"].openAnalysis.connect(self.open_saved)
        self.pages["patients"].changed.connect(self.pages["dashboard"].refresh)
        self.pages["settings"].themeRequested.connect(self.set_theme)
        self.pages["settings"].dataChanged.connect(self._data_changed)

        THEME.changed.connect(self._sync_theme_button)
        self._sync_theme_button()
        self.nav["dashboard"].setChecked(True)
        self.show_page("dashboard")
        self._load_engine()

    # ------------------------------------------------------------------ layout
    def _build_sidebar(self) -> QFrame:
        sb = QFrame()
        sb.setObjectName("Sidebar")
        sb.setFixedWidth(250)
        lay = QVBoxLayout(sb)
        lay.setContentsMargins(16, 20, 16, 16)
        lay.setSpacing(6)

        brand = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(logo_pixmap(44))
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel(APP_NAME)
        t.setObjectName("Brand")
        s = QLabel("AI-Assisted X-Ray Analysis")
        s.setObjectName("Small")
        col.addWidget(t)
        col.addWidget(s)
        brand.addWidget(logo)
        brand.addLayout(col, 1)
        lay.addLayout(brand)
        lay.addSpacing(22)

        self.nav, group = {}, QButtonGroup(self)
        items = [("dashboard", "Dashboard", "dashboard"), ("new", "New Analysis", "scan"),
                 ("patients", "Patients", "users"), ("history", "Analysis History", "history"),
                 ("reports", "Reports", "report")]
        for key, text, ic in items:
            lay.addWidget(self._nav_button(key, text, ic, group))
        lay.addStretch(1)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: rgba(128,150,190,60);")
        lay.addWidget(line)
        lay.addSpacing(6)
        lay.addWidget(self._nav_button("settings", "Settings", "settings", group))
        ver = QLabel(f"v{APP_VERSION}   |   Research use only")
        ver.setObjectName("Small")
        lay.addSpacing(8)
        lay.addWidget(ver)
        return sb

    def _nav_button(self, key, text, icon_name, group):
        b = IconButton("   " + text, icon_name, "muted", "#FFFFFF", 20)
        b.setObjectName("Nav")
        b.setCheckable(True)
        b.setMinimumHeight(44)
        b.clicked.connect(lambda: self.show_page(key))
        group.addButton(b)
        self.nav[key] = b
        return b

    def _build_header(self) -> QFrame:
        h = QFrame()
        h.setObjectName("Header")
        lay = QHBoxLayout(h)
        lay.setContentsMargins(0, 0, 0, 0)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.h_title, self.h_sub = QLabel(""), QLabel("")
        self.h_title.setObjectName("H1")
        self.h_sub.setObjectName("Muted")
        col.addWidget(self.h_title)
        col.addWidget(self.h_sub)
        lay.addLayout(col, 1)
        self.status = badge("Loading model...", "warn")
        lay.addWidget(self.status)
        self.theme_btn = IconButton("", "sun", "text", size=20)
        self.theme_btn.setProperty("kind", "ghost")
        self.theme_btn.setToolTip("Switch light / dark theme")
        self.theme_btn.clicked.connect(lambda: self.set_theme("light" if THEME.mode == "dark" else "dark"))
        lay.addWidget(self.theme_btn)
        return h

    # ----------------------------------------------------------------- actions
    def show_page(self, key: str):
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        self.nav[key].setChecked(True) if key in self.nav else None
        if key == "settings":
            self.nav["settings"].setChecked(True)
            page.refresh()
        if key in ("dashboard", "patients", "history", "reports"):
            page.refresh()
        self.h_title.setText(page.title)
        self.h_sub.setText(page.subtitle)

    def open_saved(self, analysis_id: int):
        if self.pages["new"].open_saved(analysis_id):
            self.show_page("new")

    def new_for_patient(self, patient_id: int):
        self.pages["new"].start_for_patient(patient_id)
        self.show_page("new")

    def open_report(self, analysis_id: int):
        self.show_page("reports")
        self.pages["reports"].focus_analysis(analysis_id)

    def focus_history(self, analysis_id: int):
        self.show_page("history")
        self.pages["history"].focus_analysis(analysis_id)

    def set_theme(self, mode: str):
        THEME.set_mode(mode, QApplication.instance())
        QSettings().setValue("theme", THEME.mode)
        self.pages["settings"].sync_theme()

    def _sync_theme_button(self):
        self.theme_btn.set_name("sun" if THEME.mode == "dark" else "moon")

    def _load_engine(self):
        run_async(self, self._engine_loader, self._engine_ready, self._engine_failed)

    def _engine_ready(self, engine):
        self.engine = engine
        set_badge(self.status, "Model ready", "ok")
        self.status.setToolTip(engine.version)
        self.pages["new"].engine_ready()
        if self.stack.currentWidget() is self.pages["settings"]:
            self.pages["settings"].refresh_model()
            self.pages["settings"].refresh_system()

    def _engine_failed(self, msg: str):
        self.engine_error = msg
        set_badge(self.status, "Model error", "pos")
        self.status.setToolTip(msg)
        if self.stack.currentWidget() is self.pages["settings"]:
            self.pages["settings"].refresh_system()

    def _data_changed(self):
        """Data was restored or deleted from Settings: every page must forget what it showed."""
        self.pages["new"].start_over()
        for key in ("dashboard", "patients", "history", "reports"):
            self.pages[key].refresh()

    def closeEvent(self, e: QCloseEvent):
        if self.persist_window:
            QSettings().setValue("geometry", self.saveGeometry())
        wait_all()
        super().closeEvent(e)
