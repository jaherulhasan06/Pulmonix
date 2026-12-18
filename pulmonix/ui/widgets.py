"""Reusable themed widgets."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIntValidator, QPainter, QPen
from PySide6.QtWidgets import (
    QLineEdit,
    QAbstractItemView, QFrame, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPushButton, QSizePolicy, QTableWidget, QVBoxLayout, QWidget,
)
from PySide6.QtGui import QPixmap

from ..core.dicom import is_dicom
from .icons import icon, pixmap
from .theme import THEME


def clear_layout(layout):
    """Remove and delete every widget in a layout (hides them immediately)."""
    while layout.count():
        it = layout.takeAt(0)
        w = it.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()


def repolish(w: QWidget):
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


class IconLabel(QLabel):
    """QLabel showing a theme-coloured icon; recolours itself when the theme changes."""

    def __init__(self, name: str, role: str = "text", size: int = 20, parent=None):
        super().__init__(parent)
        self._name, self._role, self._size = name, role, size
        self.setFixedSize(size, size)
        THEME.changed.connect(self._refresh)
        self._refresh()

    def set_icon(self, name: str, role: str | None = None):
        self._name = name
        if role:
            self._role = role
        self._refresh()

    def _refresh(self):
        self.setPixmap(pixmap(self._name, THEME.c[self._role], self._size))


class IconButton(QPushButton):
    """Button whose icon follows the theme. role_on is used when checked / for primary buttons."""

    def __init__(self, text: str = "", name: str = "", role: str = "text", role_on: str | None = None,
                 size: int = 18, parent=None):
        super().__init__(text, parent)
        self._name, self._role, self._role_on, self._isize = name, role, role_on, size
        self.setCursor(Qt.PointingHandCursor)
        THEME.changed.connect(self._refresh)
        self._refresh()

    def set_name(self, name: str):
        self._name = name
        self._refresh()

    def _refresh(self):
        if not self._name:
            return
        col = THEME.c.get(self._role, self._role)
        col_on = THEME.c.get(self._role_on, self._role_on) if self._role_on else col
        self.setIcon(icon(self._name, col, col_on, self._isize))
        self.setIconSize(QSize(self._isize, self._isize))


def badge(text: str, kind: str = "neg") -> QLabel:
    lab = QLabel(text)
    lab.setProperty("badge", kind)
    lab.setAlignment(Qt.AlignCenter)
    return lab


def set_badge(lab: QLabel, text: str, kind: str):
    lab.setText(text)
    lab.setProperty("badge", kind)
    repolish(lab)


class Card(QFrame):
    def __init__(self, title: str = "", icon_name: str | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(18, 16, 18, 16)
        self.body.setSpacing(12)
        self.title_row = None
        if title:
            row = QHBoxLayout()
            row.setSpacing(8)
            if icon_name:
                row.addWidget(IconLabel(icon_name, "primary", 18))
            t = QLabel(title)
            t.setObjectName("H2")
            row.addWidget(t)
            row.addStretch(1)
            self.title_row = row
            self.body.addLayout(row)


class Notice(QFrame):
    """Inline banner: kind = warn | error | info."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)
        self.ic = IconLabel("alert", "warn", 18)
        self.text = QLabel()
        self.text.setWordWrap(True)
        lay.addWidget(self.ic, 0, Qt.AlignTop)
        lay.addWidget(self.text, 1)
        self.hide()

    def show_message(self, messages, kind: str = "warn"):
        if isinstance(messages, str):
            messages = [messages]
        if not messages:
            self.hide()
            return
        self.setObjectName({"warn": "NoticeWarn", "error": "NoticeError", "info": "NoticeInfo"}[kind])
        self.ic.set_icon("info" if kind == "info" else "alert", {"warn": "warn", "error": "danger", "info": "primary"}[kind])
        self.text.setText("\n".join(messages))
        repolish(self)
        self.show()


class StatCard(Card):
    def __init__(self, icon_name: str, title: str, accent: str, sub: str = "", parent=None):
        super().__init__("", None, parent)
        self.body.setContentsMargins(18, 16, 18, 16)
        row = QHBoxLayout()
        row.setSpacing(14)
        self.icon_box = QLabel()
        self.icon_box.setProperty("accent", accent)
        self.icon_box.setFixedSize(52, 52)
        self.icon_box.setAlignment(Qt.AlignCenter)
        self._icon_name, self._accent = icon_name, accent
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = QLabel(title)
        self.title.setObjectName("Muted")
        self.value = QLabel("0")
        self.value.setObjectName("BigNumber")
        self.sub = QLabel(sub)
        self.sub.setObjectName("Small")
        col.addWidget(self.title)
        col.addWidget(self.value)
        col.addWidget(self.sub)
        row.addWidget(self.icon_box)
        row.addLayout(col, 1)
        self.body.addLayout(row)
        THEME.changed.connect(self._refresh)
        self._refresh()

    def _refresh(self):
        self.icon_box.setPixmap(pixmap(self._icon_name, THEME.c[self._accent], 24))

    def set_value(self, v, sub: str | None = None):
        self.value.setText(str(v))
        if sub is not None:
            self.sub.setText(sub)


class ScoreBar(QWidget):
    """Horizontal bar for a 0-1 model score with a tick at the decision threshold."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value, self.threshold, self.flagged = 0.0, 0.5, False
        self.setFixedHeight(16)
        self.setMinimumWidth(50)
        THEME.changed.connect(self.update)

    def set_data(self, value: float, threshold: float, flagged: bool):
        self.value, self.threshold, self.flagged = value, threshold, flagged
        self.update()

    def paintEvent(self, _):
        c, p = THEME.c, QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        track = QRectF(0, (h - 7) / 2, w, 7)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["border"]))
        p.drawRoundedRect(track, 3.5, 3.5)
        fill = QRectF(0, track.y(), max(0.0, min(1.0, self.value)) * w, 7)
        p.setBrush(QColor(c["danger"] if self.flagged else c["primary"]))
        p.drawRoundedRect(fill, 3.5, 3.5)
        x = max(1.0, min(w - 1.0, self.threshold * w))
        pen = QPen(QColor(c["text"]), 2)
        p.setPen(pen)
        p.drawLine(QPointF(x, 1), QPointF(x, h - 1))


class StepBar(QWidget):
    """Five-step progress indicator."""

    def __init__(self, steps, parent=None):
        super().__init__(parent)
        self.steps, self.current = list(steps), 0
        self.setFixedHeight(62)
        THEME.changed.connect(self.update)

    def set_step(self, i: int):
        self.current = i
        self.update()

    def paintEvent(self, _):
        c, p = THEME.c, QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n, w = len(self.steps), self.width()
        slot = w / n
        cy, r = 16, 12
        f = QFont(self.font())
        f.setPointSizeF(9.5)
        p.setFont(f)
        for i, label in enumerate(self.steps):
            cx = slot * i + slot / 2
            if i < n - 1:
                done = i < self.current
                p.setPen(QPen(QColor(c["primary"] if done else c["border"]), 2))
                p.drawLine(QPointF(cx + r + 4, cy), QPointF(cx + slot - r - 4, cy))
            if i < self.current:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(c["primary"]))
                p.drawEllipse(QPointF(cx, cy), r, r)
                p.drawPixmap(int(cx - 7), int(cy - 7), pixmap("check", "#FFFFFF", 14))
            elif i == self.current:
                p.setPen(QPen(QColor(c["primary"]), 2))
                p.setBrush(QColor(c["primary_soft"]))
                p.drawEllipse(QPointF(cx, cy), r, r)
                p.setPen(QColor(c["primary"]))
                p.drawText(QRectF(cx - r, cy - r, 2 * r, 2 * r), Qt.AlignCenter, str(i + 1))
            else:
                p.setPen(QPen(QColor(c["border"]), 2))
                p.setBrush(QColor(c["surface"]))
                p.drawEllipse(QPointF(cx, cy), r, r)
                p.setPen(QColor(c["muted"]))
                p.drawText(QRectF(cx - r, cy - r, 2 * r, 2 * r), Qt.AlignCenter, str(i + 1))
            p.setPen(QColor(c["text"] if i <= self.current else c["muted"]))
            p.drawText(QRectF(slot * i, cy + r + 6, slot, 20), Qt.AlignHCenter | Qt.AlignTop, label)


class ImageViewer(QGraphicsView):
    """Zoom / pan / rotate viewer on a black background."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item = QGraphicsPixmapItem()
        self._item.setTransformationMode(Qt.SmoothTransformation)
        self._scene.addItem(self._item)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#000000"))
        self.setMinimumSize(200, 200)
        self._fit, self._rot, self._size = True, 0, None

    def has_image(self) -> bool:
        return self._size is not None

    def clear(self):
        self._item.setPixmap(QPixmap())
        self._size = None

    def set_image(self, qimg, keep_view: bool = False):
        same = keep_view and self._size == (qimg.width(), qimg.height())
        self._item.setPixmap(QPixmap.fromImage(qimg))
        self._scene.setSceneRect(self._item.boundingRect())
        self._size = (qimg.width(), qimg.height())
        if not same:
            self._rot = 0
            self.fit()

    def fit(self):
        self._fit = True
        self.resetTransform()
        if self._rot:
            self.rotate(self._rot)
        if self._size:
            self.fitInView(self._scene.sceneRect(), Qt.KeepAspectRatio)

    def zoom(self, factor: float):
        self._fit = False
        self.scale(factor, factor)

    def rotate_cw(self):
        self._rot = (self._rot + 90) % 360
        self.fit()

    def wheelEvent(self, e):
        self.zoom(1.15 if e.angleDelta().y() > 0 else 1 / 1.15)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._fit and self._size:
            self.fit()


class DropZone(QFrame):
    fileChosen = Signal(str)
    browseRequested = Signal()
    EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".dcm", ".dicom", ".dic")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(10)
        ic = IconLabel("upload", "primary", 44)
        t1 = QLabel("Drag & drop a chest X-ray here")
        t1.setObjectName("H2")
        t2 = QLabel("or")
        t2.setObjectName("Muted")
        self.btn = IconButton("Browse files", "image", "#FFFFFF", "#FFFFFF")
        self.btn.setProperty("kind", "primary")
        self.btn.clicked.connect(self.browseRequested)
        t3 = QLabel("Supported: JPG, PNG, BMP, DICOM   |   Frontal chest view recommended")
        t3.setObjectName("Small")
        for w in (ic, t1, t2, self.btn, t3):
            lay.addWidget(w, 0, Qt.AlignHCenter)

    def _first_file(self, e):
        for url in e.mimeData().urls():
            p = url.toLocalFile()
            if p.lower().endswith(self.EXTS) or is_dicom(p):
                return p
        return None

    def dragEnterEvent(self, e):
        if self._first_file(e):
            self.setProperty("hover", True)
            repolish(self)
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.setProperty("hover", False)
        repolish(self)

    def dropEvent(self, e):
        self.setProperty("hover", False)
        repolish(self)
        p = self._first_file(e)
        if p:
            self.fileChosen.emit(p)


class ClickableFrame(QFrame):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        self.clicked.emit()


class ScoreRow(QWidget):
    """Read-only finding row: name, score bar with threshold marker, value, flag badge."""

    def __init__(self, label: str, score: float, threshold: float, flagged: bool, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 3, 0, 3)
        lay.setSpacing(8)
        nm = QLabel(label)
        nm.setFixedWidth(112)
        bar = ScoreBar()
        bar.set_data(score, threshold, flagged)
        val = QLabel(f"{score:.3f}")
        val.setFixedWidth(42)
        val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        b = badge("Flagged" if flagged else "Not flagged", "pos" if flagged else "neg")
        b.setFixedWidth(88)
        lay.addWidget(nm)
        lay.addWidget(bar, 1)
        lay.addWidget(val)
        lay.addWidget(b)


class Pager(QWidget):
    changed = Signal(int)

    def __init__(self, size: int = 10, parent=None):
        super().__init__(parent)
        self.size, self.page, self.total = size, 0, 0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.info = QLabel("")
        self.info.setObjectName("Muted")
        self.prev = QPushButton("Previous")
        self.next = QPushButton("Next")
        self.mid = QLabel("")
        self.mid.setObjectName("Muted")
        lay.addWidget(self.info, 1)
        lay.addWidget(self.prev)
        lay.addWidget(self.mid)
        lay.addWidget(self.next)
        self.prev.clicked.connect(lambda: self._go(self.page - 1))
        self.next.clicked.connect(lambda: self._go(self.page + 1))
        self.set_state(0, 0)

    def pages(self) -> int:
        return max(1, -(-self.total // self.size))

    def _go(self, p: int):
        if 0 <= p < self.pages():
            self.changed.emit(p)

    def set_state(self, page: int, total: int):
        self.page, self.total = page, total
        start = page * self.size + 1 if total else 0
        end = min(total, (page + 1) * self.size)
        self.info.setText(f"Showing {start}-{end} of {total}" if total else "No records")
        self.mid.setText(f"Page {page + 1} of {self.pages()}")
        self.prev.setEnabled(page > 0)
        self.next.setEnabled(page + 1 < self.pages())


def make_table(headers, stretch=()) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setShowGrid(False)
    t.setFocusPolicy(Qt.NoFocus)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    t.horizontalHeader().setHighlightSections(False)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for i in range(len(headers)):
        t.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch if i in stretch else QHeaderView.Fixed)
    return t


class AgeEdit(QLineEdit):
    """Age typed as plain digits (0 or empty = not given). Keeps the small API of a spin box."""
    valueChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("Age in years")
        self.setValidator(QIntValidator(0, 120, self))
        self.setMaxLength(3)
        self.textChanged.connect(lambda _: self.valueChanged.emit(self.value()))

    def value(self) -> int:
        t = self.text().strip()
        return min(int(t), 120) if t.isdigit() else 0

    def setValue(self, v):
        self.setText(str(int(v)) if v else "")


class ImageBox(QLabel):
    """Fixed-size black box that shows a saved image scaled to fit, or a short placeholder text."""

    def __init__(self, size: int = 172, parent=None):
        super().__init__(parent)
        self.setObjectName("ImgBox")
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)

    def show_file(self, path, placeholder: str = "No image"):
        pm = QPixmap(str(path)) if path else QPixmap()
        if pm.isNull():
            self.setPixmap(QPixmap())
            self.setText(placeholder)
            return
        self.setText("")
        self.setPixmap(pm.scaled(self.width() - 4, self.height() - 4, Qt.KeepAspectRatio, Qt.SmoothTransformation))


def confirm(parent, title: str, text: str, yes: str = "Delete") -> bool:
    """Warning dialog whose default (and Escape) action is Cancel. True only if the person chose `yes`."""
    box = QMessageBox(QMessageBox.Warning, title, text, QMessageBox.NoButton, parent)
    b_yes = box.addButton(yes, QMessageBox.DestructiveRole)
    b_no = box.addButton("Cancel", QMessageBox.RejectRole)
    box.setDefaultButton(b_no)
    box.setEscapeButton(b_no)
    box.exec()
    return box.clickedButton() is b_yes
