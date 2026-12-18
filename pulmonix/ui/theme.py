"""Light / dark palettes and the application stylesheet."""
from string import Template

from PySide6.QtCore import QObject, Signal

DARK = dict(
    bg="#0A1120", surface="#111B2F", surface2="#17233B", border="#24334F", hover="#1A2842",
    text="#E8EEF8", muted="#8FA0BD", input="#0D1627", sidebar="#0C1426",
    primary="#2F6BFF", primary_hover="#4B80FF", primary_soft="#16294F", primary_dis="#1D3466", primary_dis_text="#7F98CC",
    violet="#A78BFA", violet_soft="#2A2150", success="#34D399", success_soft="#0F2D26",
    danger="#F87171", danger_soft="#3A1A25", warn="#FBBF24", warn_soft="#34290E",
    viewer="#000000",
)
LIGHT = dict(
    bg="#F3F6FB", surface="#FFFFFF", surface2="#F0F4FA", border="#DCE4F0", hover="#E8F0FF",
    text="#0F1B2D", muted="#5D6E88", input="#FFFFFF", sidebar="#FFFFFF",
    primary="#2563EB", primary_hover="#1D4ED8", primary_soft="#E3ECFF", primary_dis="#B9CCF6", primary_dis_text="#FFFFFF",
    violet="#7C3AED", violet_soft="#EDE5FF", success="#059669", success_soft="#D9F5EA",
    danger="#DC2626", danger_soft="#FDE3E3", warn="#B45309", warn_soft="#FDF0CF",
    viewer="#000000",
)

QSS = Template(r"""
QMainWindow, QDialog { background: $bg; }
QWidget { color: $text; font-size: 13px; }
QWidget#Page { background: $bg; }
QLabel { background: transparent; }
QToolTip { background: $surface2; color: $text; border: 1px solid $border; padding: 5px 8px; }

QFrame#Sidebar { background: $sidebar; border-right: 1px solid $border; }
QFrame#Header { background: $bg; }
QFrame#Card { background: $surface; border: 1px solid $border; border-radius: 14px; }
QFrame#Banner { background: $primary_soft; border: 1px solid $border; border-radius: 14px; }
QFrame#NoticeWarn { background: $warn_soft; border: 1px solid $warn; border-radius: 10px; }
QFrame#NoticeError { background: $danger_soft; border: 1px solid $danger; border-radius: 10px; }
QFrame#NoticeInfo { background: $primary_soft; border: 1px solid $primary; border-radius: 10px; }
QFrame#ActivityRow { background: $surface2; border: 1px solid $border; border-radius: 12px; }
QFrame#ActivityRow:hover { border-color: $primary; }
QFrame#FindingRow { background: transparent; border: 1px solid transparent; border-radius: 10px; }
QFrame#FindingRow:hover { background: $hover; }
QFrame#FindingRow[selected="true"] { background: $primary_soft; border: 1px solid $primary; }
QFrame#DropZone { background: transparent; border: 2px dashed $border; border-radius: 14px; }
QFrame#DropZone[hover="true"] { border-color: $primary; background: $primary_soft; }
QFrame#Viewer { background: $viewer; border: 1px solid $border; border-radius: 12px; }

QLabel#H1 { font-size: 24px; font-weight: 700; }
QLabel#H2 { font-size: 15px; font-weight: 600; }
QLabel#H3 { font-size: 13px; font-weight: 600; }
QLabel#Muted { color: $muted; }
QLabel#Small { color: $muted; font-size: 11px; }
QLabel#Brand { font-size: 17px; font-weight: 700; }
QLabel#BigNumber { font-size: 30px; font-weight: 700; }
QLabel#StepNum { background: $primary; color: #FFFFFF; border-radius: 12px; font-weight: 700; }
QLabel#ViewerTag { background: rgba(10,17,32,200); color: #E8EEF8; border-radius: 8px; padding: 3px 10px; font-size: 11px; font-weight: 600; }
QLabel[accent="primary"] { background: $primary_soft; border-radius: 12px; }
QLabel[accent="violet"]  { background: $violet_soft; border-radius: 12px; }
QLabel[accent="success"] { background: $success_soft; border-radius: 12px; }
QLabel[badge="pos"]  { background: $danger_soft; color: $danger; border-radius: 10px; padding: 3px 10px; font-weight: 600; font-size: 12px; }
QLabel[badge="neg"]  { background: $surface2; color: $muted; border-radius: 10px; padding: 3px 10px; font-weight: 600; font-size: 12px; }
QLabel[badge="ok"]   { background: $success_soft; color: $success; border-radius: 10px; padding: 3px 10px; font-weight: 600; font-size: 12px; }
QLabel[badge="warn"] { background: $warn_soft; color: $warn; border-radius: 10px; padding: 3px 10px; font-weight: 600; font-size: 12px; }

QPushButton { background: $surface2; border: 1px solid $border; border-radius: 10px; padding: 9px 18px; color: $text; }
QPushButton:hover { background: $hover; }
QPushButton:disabled { color: $muted; background: $surface; }
QPushButton[kind="primary"] { background: $primary; border: 1px solid $primary; color: #FFFFFF; font-weight: 600; }
QPushButton[kind="primary"]:hover { background: $primary_hover; border-color: $primary_hover; }
QPushButton[kind="primary"]:disabled { background: $primary_dis; border-color: $primary_dis; color: $primary_dis_text; }
QPushButton[kind="ghost"] { background: transparent; border: 1px solid transparent; }
QPushButton[kind="ghost"]:hover { background: $hover; }
QPushButton[kind="action"] { padding: 16px 18px; border-radius: 12px; font-size: 14px; font-weight: 600; }
QPushButton[kind="segment"] { border-radius: 8px; padding: 6px 14px; background: transparent; border: 1px solid $border; }
QPushButton[kind="segment"]:checked { background: $primary; border-color: $primary; color: #FFFFFF; }
QPushButton#Nav { text-align: left; padding: 11px 14px; border: none; border-radius: 10px; background: transparent; color: $muted; font-size: 14px; font-weight: 500; }
QPushButton#Nav:hover { background: $hover; color: $text; }
QPushButton#Nav:checked { background: $primary; color: #FFFFFF; font-weight: 600; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 6px; }
QToolButton:hover { background: $hover; border-color: $border; }
QToolButton:checked { background: $primary_soft; border-color: $primary; }

QLineEdit, QSpinBox, QComboBox, QPlainTextEdit { background: $input; border: 1px solid $border; border-radius: 9px; padding: 8px 10px; selection-background-color: $primary; selection-color: #FFFFFF; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid $primary; }
QLineEdit:read-only { color: $muted; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; selection-background-color: $primary; selection-color: #FFFFFF; color: $text; outline: 0; }
QSpinBox::up-button, QSpinBox::down-button { width: 0; border: none; }
QCheckBox { spacing: 8px; background: transparent; }
QRadioButton { spacing: 8px; background: transparent; }

QSlider::groove:horizontal { height: 4px; background: $border; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $primary; border-radius: 2px; }
QSlider::handle:horizontal { background: $primary; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }

QTableWidget { background: transparent; border: none; gridline-color: transparent; outline: 0; }
QTableWidget::item { padding: 4px 8px; border-bottom: 1px solid $border; }
QTableWidget::item:hover { background: $hover; }
QTableWidget::item:selected { background: $primary_soft; color: $text; }
QHeaderView { background: transparent; }
QHeaderView::section { background: transparent; color: $muted; border: none; border-bottom: 1px solid $border; padding: 8px; font-weight: 600; }
QTableCornerButton::section { background: transparent; border: none; }
QMessageBox { background: $surface; }
QPushButton[kind="danger"] { background: transparent; border: 1px solid $danger; color: $danger; }
QPushButton[kind="danger"]:hover { background: $danger_soft; }
QFrame#MiniStat { background: $surface2; border: 1px solid $border; border-radius: 10px; }
QLabel#ImgBox { background: #000000; border-radius: 8px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { height: 0; }
""")


class ThemeManager(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.mode = "dark"

    @property
    def c(self) -> dict:
        return DARK if self.mode == "dark" else LIGHT

    def stylesheet(self) -> str:
        return QSS.substitute(self.c)

    def set_mode(self, mode: str, app=None):
        self.mode = "light" if mode == "light" else "dark"
        if app is not None:
            app.setStyleSheet(self.stylesheet())
        self.changed.emit()


THEME = ThemeManager()
