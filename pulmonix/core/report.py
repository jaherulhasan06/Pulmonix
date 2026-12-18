"""Two-page A4 report in the style of a radiology-centre letterhead.

Page 1  "Chest X-ray report": findings, impression and advice written by the reporting clinician, plus the X-ray.
Page 2  "AI analysis and clinical review": model scores, Grad-CAM, an automatic summary, a box for the clinician's
        review, limitations and signatures.

One drawing routine feeds the PDF file, the preview window, the printer and the on-screen thumbnail, so they can
never disagree. Only Qt's built-in PDF writer is used. The software never writes clinical findings by itself:
page 1 text comes from the clinician (empty fields print as ruled lines), and page 2 states model outputs only,
with the app's wording rules (model score, Flagged / Not flagged, no overall verdict, Grad-CAM as attribution aid).
"""
from __future__ import annotations

import re
from datetime import datetime

from PySide6.QtCore import QMarginsF, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPageSize, QPainter, QPdfWriter, QPen, QPolygonF

from ..paths import APP_NAME, APP_VERSION
from .constants import DEFAULT_THRESHOLDS, FINDINGS
from .engine import LOW_RELIABILITY

PAGE_W, PAGE_H = 595, 842          # A4 in points; every coordinate below is in these units
PAGES = 2
L, R = 22, 573                     # left / right content edge
CW = R - L

NAVY, INK, MUTED, RULE = QColor("#0B2A5B"), QColor("#16233A"), QColor("#5D6E88"), QColor("#C9D6E8")
BLUE, BLUE2, BLUE_SOFT, TRACK = QColor("#1F5A94"), QColor("#3B7CC0"), QColor("#D7E5F6"), QColor("#DDE6F1")
DANGER = QColor("#C62828")

DISCLAIMER = ("Research prototype - not a medical device. Scores are model outputs, not diagnoses or probabilities "
              "of disease, and must be reviewed by a qualified clinician. Do not use this report for clinical decisions.")
GATE_TEXT = {"pass": "Passed", "warn": "Passed with a warning", "reject": "Rejected",
             "unavailable": "Not verified (gate files not installed)"}
DEFAULT_OPTIONS = {"institution": "", "unit": "", "prepared_by": "", "include_name": True, "phone": "", "email": "",
                   "website": "", "address": "", "services": "", "sig_tech": "", "sig_rad": "", "sig_cons": ""}
FOOTERS = ("Research prototype: this report must be reviewed and signed by a qualified clinician.",
           "This page contains AI-assisted review details for clinical reference. Research prototype.")


def build_report_data(db, analysis_id: int, thresholds: dict | None = None, options: dict | None = None) -> dict | None:
    d = db.get_analysis(analysis_id)
    if d is None:
        return None
    thr = {l: (thresholds or {}).get(l, DEFAULT_THRESHOLDS[l]) for l in FINDINGS}
    return {
        "report_id": f"PMX-{d['id']:05d}", "generated": datetime.now(), "a": d, "thr": thr,
        "image_path": db.image_path(d["image_file"]),
        "heatmap_path": db.image_path(d["heatmap_file"]) if d["heatmap_file"] else None,
        "opts": {**DEFAULT_OPTIONS, **(options or {})},
    }


def default_file_name(data: dict) -> str:
    a = data["a"]
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in a["pid"])
    return f"Pulmonix_report_{safe}_{datetime.fromisoformat(a['created_at']):%Y%m%d}_{data['report_id']}.pdf"


# ------------------------------------------------------------------------------ small drawing helpers
def _font(px: float, bold: bool = False, italic: bool = False) -> QFont:
    f = QFont("Segoe UI")
    f.setPixelSize(max(1, int(round(px))))
    f.setBold(bold)
    f.setItalic(italic)
    return f


def _text(p, x, y, w, h, text, px=10.0, bold=False, color=INK, align=Qt.AlignLeft | Qt.AlignVCenter, italic=False):
    p.setFont(_font(px, bold, italic))
    p.setPen(color)
    text = QFontMetricsF(p.font()).elidedText(str(text), Qt.ElideRight, w)
    p.drawText(QRectF(x, y, w, h), int(align), text)


def _width(p, text, px, bold=False) -> float:
    p.setFont(_font(px, bold))
    return QFontMetricsF(p.font()).horizontalAdvance(text)


def _spaced(p, x, y, text, px, bold, color, spacing=0.0, fit=None, right=False):
    """Letter-spaced single line drawn character by character; `fit` stretches the spacing to that width."""
    p.setFont(_font(px, bold))
    fm = QFontMetricsF(p.font())
    adv = [fm.horizontalAdvance(c) for c in text]
    if fit is not None and len(text) > 1:
        spacing = max(0.0, (fit - sum(adv)) / (len(text) - 1))
    total = sum(adv) + spacing * (len(text) - 1)
    cx = x - total if right else x
    p.setPen(color)
    for c, a in zip(text, adv):
        p.drawText(QPointF(cx, y), c)
        cx += a + spacing
    return total


def _wrap(p, text, w, px) -> list:
    p.setFont(_font(px))
    fm = QFontMetricsF(p.font())
    lines = []
    for para in str(text).split("\n"):
        cur = ""
        for word in para.split():
            trial = (cur + " " + word).strip()
            if fm.horizontalAdvance(trial) <= w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def _para(p, x, y, w, max_h, text, px=10.0, color=INK, pitch=None, bullet=False, italic=False) -> float:
    """Wrapped text that never leaves its box: extra lines are cut with '...'. Returns the height used."""
    pitch = pitch or px * 1.35
    items = [t for t in (text if isinstance(text, list) else [text]) if str(t).strip()]
    max_lines = max(1, int(max_h // pitch))
    inner = w - (12 if bullet else 0)
    lines = []
    for it in items:
        for i, ln in enumerate(_wrap(p, it, inner, px)):
            lines.append((ln, bullet and i == 0))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = (lines[-1][0].rstrip(" .,;") + " ...", lines[-1][1])
    for i, (ln, dot) in enumerate(lines):
        ty = y + i * pitch
        if dot:
            p.setPen(Qt.NoPen)
            p.setBrush(NAVY)
            p.drawEllipse(QPointF(x + 3, ty + pitch / 2), 1.8, 1.8)
        _text(p, x + (12 if bullet else 0), ty, inner, pitch, ln, px, color=color, italic=italic)
    return len(lines) * pitch


def _ruled(p, x, y, w, n, pitch=17.0):
    p.setPen(QPen(RULE, 0.7))
    for i in range(n):
        p.drawLine(QPointF(x, y + (i + 1) * pitch), QPointF(x + w, y + (i + 1) * pitch))


def _icon(p, name, x, y, size, color="#1F5A94"):
    from ..ui.icons import pixmap
    pm = pixmap(name, color, 64)
    p.drawPixmap(QRectF(x, y, size, size), pm, QRectF(pm.rect()))


def _ribbon(p, x, y, w, text, h=18.0):
    """Dark-blue ribbon heading with a slanted end and a pale fading tail, like the mockups."""
    s = 7.0
    g = QLinearGradient(x, 0, x + w, 0)
    g.setColorAt(0, BLUE)
    g.setColorAt(1, BLUE2)
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + w, y), QPointF(x + w - s, y + h), QPointF(x, y + h)]))
    t = QLinearGradient(x + w, 0, x + w + 140, 0)          # opaque colours only: alpha gradients are unreliable in PDF viewers
    t.setColorAt(0, QColor("#CFE0F5"))
    t.setColorAt(1, QColor("#FFFFFF"))
    p.setBrush(t)
    p.drawPolygon(QPolygonF([QPointF(x + w - 1, y), QPointF(x + w + 140, y), QPointF(x + w + 140 - s, y + h), QPointF(x + w - s - 1, y + h)]))
    _text(p, x + 10, y, w - 14, h, text.upper(), 10.5, bold=True, color=Qt.white)


def _band(p, y, h, right_text=None):
    """Full-width blue band with slanted stripes at the left (services strip and footer)."""
    p.setPen(Qt.NoPen)
    p.setBrush(BLUE)
    p.drawRect(QRectF(0, y, PAGE_W, h))
    g = QLinearGradient(0, 0, PAGE_W * 0.5, 0)
    g.setColorAt(0, QColor("#4F86C4"))
    g.setColorAt(1, BLUE)
    p.setBrush(g)
    p.drawRect(QRectF(0, y, PAGE_W * 0.5, h))
    p.setBrush(QColor("#8FB5E3"))
    for i in range(3):
        x0 = 26 + i * 13
        p.drawPolygon(QPolygonF([QPointF(x0 + 6, y), QPointF(x0 + 13, y), QPointF(x0 + 7, y + h), QPointF(x0, y + h)]))
    if right_text:
        _spaced(p, R - 4, y + h / 2 + 3.4, right_text.upper(), 9.5, True, Qt.white, spacing=1.4, right=True)


def _load(path, max_side: int = 1600) -> QImage:
    img = QImage(str(path)) if path else QImage()
    if not img.isNull() and max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return img


def _picture(p, rect: QRectF, img: QImage, placeholder: str):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#000000"))
    p.drawRect(rect)
    if img.isNull():
        p.setFont(_font(9))
        p.setPen(QColor("#9AA8C2"))
        p.drawText(rect.adjusted(8, 0, -8, 0), int(Qt.AlignCenter | Qt.TextWordWrap), placeholder)
        return
    k = min(rect.width() / img.width(), rect.height() / img.height())
    w, h = img.width() * k, img.height() * k
    p.drawImage(QRectF(rect.center().x() - w / 2, rect.center().y() - h / 2, w, h), img)


def _qr(p, rect: QRectF, content: str):
    try:
        import segno
    except ImportError:          # the QR code is a nicety; the report works without it
        return
    m = segno.make(content, error="m", micro=False).matrix
    n = len(m)
    cell = rect.width() / n
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#111111"))
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                p.drawRect(QRectF(rect.x() + c * cell, rect.y() + r * cell, cell + 0.15, cell + 0.15))


# ------------------------------------------------------------------------------ page furniture
def _brand(data):
    o = data["opts"]
    return (o["institution"] or APP_NAME).upper(), (o["unit"] or "Chest X-ray analysis").upper()


def _letterhead(p, data):
    o = data["opts"]
    name, tag = _brand(data)
    _icon(p, "lungs", 30, 8, 52, "#2B6CB0")
    p.setPen(QPen(QColor("#2B6CB0"), 2.2))                       # small cross in the middle of the lungs
    p.drawLine(QPointF(56, 36), QPointF(56, 46))
    p.drawLine(QPointF(51, 41), QPointF(61, 41))
    p.setPen(QPen(RULE, 1))
    p.drawLine(QPointF(93, 12), QPointF(93, 58))
    px = 34.0                                                    # brand name sized to fit, tagline stretched to match it
    while px > 15 and _width(p, name, px, True) > 232:
        px -= 1
    bw = _width(p, name, px, True)
    p.setFont(_font(px, True))
    p.setPen(NAVY)
    p.drawText(QPointF(104, 12 + px * 0.82), name)
    _spaced(p, 104, 52, tag, 10.5, True, BLUE2, fit=bw)
    p.setPen(QPen(RULE, 1))
    p.drawLine(QPointF(352, 12), QPointF(352, 58))
    rows = [(n, o[k]) for n, k in (("phone", "phone"), ("mail", "email"), ("globe", "website")) if o[k]]
    for i, (ic, val) in enumerate(rows):
        yy = 11 + i * 17
        _icon(p, ic, 364, yy + 1, 12)
        _text(p, 382, yy, R - 382, 14, val, 9.5)
    if o["address"]:
        w = min(_width(p, o["address"], 8.8) + 16, CW)
        x0 = (PAGE_W - w) / 2
        _icon(p, "pin", x0, 62, 11)
        _text(p, x0 + 14, 60, w, 14, o["address"], 8.8)
    _band(p, 77, 19, o["services"] or "Chest X-ray  |  AI-assisted analysis")


def _view_label(a) -> str:
    m = re.search(r"\b(PA|AP|LL|RL|LAT)\b", a["source"] or "")
    if m:
        return "Lateral View" if m.group(1) in ("LL", "RL", "LAT") else f"{m.group(1)} View"
    return "Lateral View" if a["view"] == "lateral" else "Frontal View"


def _fmt(v) -> str:
    v = datetime.fromisoformat(v) if isinstance(v, str) else v
    return f"{v:%d %b %Y, %I:%M %p}"


def _patient_strip(p, data):
    a, o = data["a"], data["opts"]
    name = (a["name"] or "Patient") if o["include_name"] else "Not included"
    _text(p, L + 2, 104, 190, 20, name, 14, bold=True, color=INK if o["include_name"] else MUTED)
    _text(p, L + 2, 124, 190, 14, f"Age : {a['age']} Years" if a["age"] else "Age : -", 10.5)
    _text(p, L + 2, 139, 190, 14, f"Sex : {a['sex'] or '-'}", 10.5)
    _qr(p, QRectF(158, 111, 46, 46), f"{data['report_id']}|{a['pid']}|{a['created_at'][:10]}")
    p.setPen(QPen(RULE, 1))
    for x in (214, 440):
        p.drawLine(QPointF(x, 106), QPointF(x, 160))
    for i, (k, v) in enumerate((("Patient ID", a["pid"]), ("Appointment ID", a["appointment_id"] or "-"),
                                ("Ref. Physician", a["ref_physician"] or "-"))):
        yy = 109 + i * 17
        _text(p, 226, yy, 84, 15, k, 10)
        _text(p, 310, yy, 6, 15, ":", 10)
        _text(p, 318, yy, 118, 15, v, 10, bold=(k != "Appointment ID"))
    for i, (k, v) in enumerate((("Date Registered :", _fmt(a["created_at"])), ("Date Reported :", _fmt(data["generated"])))):
        _text(p, 452, 106 + i * 29, R - 452, 13, k, 9.5, bold=True)
        _text(p, 452, 119 + i * 29, R - 452, 13, v, 9.5)
    p.setPen(QPen(RULE, 1))
    p.drawLine(QPointF(L, 168), QPointF(R, 168))


def _title(p, title, sub):
    p.setPen(QPen(BLUE, 1.6))
    w = _width(p, title, 22, True)
    cx = PAGE_W / 2
    p.drawLine(QPointF(cx - w / 2 - 48, 190), QPointF(cx - w / 2 - 14, 190))
    p.drawLine(QPointF(cx + w / 2 + 14, 190), QPointF(cx + w / 2 + 48, 190))
    _text(p, 0, 174, PAGE_W, 32, title, 22, bold=True, color=NAVY, align=Qt.AlignCenter)
    sw = _width(p, sub, 11.5, True) + 44
    p.setPen(Qt.NoPen)
    p.setBrush(BLUE_SOFT)
    x0 = cx - sw / 2
    p.drawPolygon(QPolygonF([QPointF(x0 + 8, 207), QPointF(x0 + sw, 207), QPointF(x0 + sw - 8, 225), QPointF(x0, 225)]))
    _text(p, x0, 207, sw, 18, sub, 11.5, bold=True, color=NAVY, align=Qt.AlignCenter)


def _watermark(p, data):
    name, tag = _brand(data)
    p.save()
    p.setOpacity(0.11)
    _icon(p, "lungs", 506, 432, 52, "#2B6CB0")
    _text(p, 478, 488, 100, 22, name, 16, bold=True, color=BLUE, align=Qt.AlignCenter)
    _text(p, 478, 509, 100, 12, tag, 7, bold=True, color=BLUE, align=Qt.AlignCenter)
    p.restore()


def _signatures(p, data):
    o = data["opts"]
    p.setPen(QPen(BLUE, 1))
    p.drawLine(QPointF(L, 742), QPointF(R, 742))
    cols = [("Radiologic Technologist", o["sig_tech"]), ("Reporting Radiologist", o["sig_rad"]), ("Consultant Radiologist", o["sig_cons"])]
    cw = CW / 3
    for i, (role, name) in enumerate(cols):
        x = L + i * cw
        if i:
            p.setPen(QPen(RULE, 1))
            p.drawLine(QPointF(x, 748), QPointF(x, 797))
        p.setPen(QPen(MUTED, 0.6))
        p.drawLine(QPointF(x + 22, 768), QPointF(x + cw - 22, 768))            # the space above this line is for the signature
        _text(p, x, 770, cw, 14, role, 10, bold=True, align=Qt.AlignCenter)
        _text(p, x + 6, 783, cw - 12, 12, name, 8.8, color=MUTED, align=Qt.AlignCenter)


def _footer(p, data, page, text):
    pb = data["opts"]["prepared_by"]
    _text(p, L, 801, CW, 10, f"{data['report_id']}  |  generated locally by {APP_NAME} v{APP_VERSION}" + (f"  |  Prepared by {pb}" if pb else ""), 7.2, color=MUTED)
    _band(p, 812, 30)
    p.setPen(QPen(Qt.white, 1.2))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(88, 827), 7, 7)
    _text(p, 81, 820, 14, 14, "i", 9, bold=True, color=Qt.white, align=Qt.AlignCenter)
    _text(p, 102, 817, 380, 20, text, 8.6, color=Qt.white)
    p.setPen(QPen(QColor(255, 255, 255, 140), 1))
    p.drawLine(QPointF(490, 818), QPointF(490, 836))
    _text(p, 496, 817, R - 496, 20, f"Page {page} of {PAGES}", 9.5, color=Qt.white, align=Qt.AlignRight | Qt.AlignVCenter)


def _bullets(text: str) -> list:
    return [re.sub(r"^\s*[-*\u2022]+\s*", "", ln).strip() for ln in (text or "").splitlines() if ln.strip()]


# ------------------------------------------------------------------------------ page 1: clinician report
def _page1(p, data):
    a = data["a"]
    _title(p, "CHEST X-RAY REPORT", _view_label(a))
    _ribbon(p, L, 236, 150, "Findings")
    f = _bullets(a["rep_findings"])
    if f:
        _para(p, L + 4, 262, CW - 130, 112, f, 10.5, pitch=15.5, bullet=True)
    else:
        _ruled(p, L + 4, 258, CW - 8, 6, 18.5)
    _ribbon(p, L, 382, 150, "Impression")
    im = (a["rep_impression"] or "").strip()
    if im:
        _para(p, L + 4, 408, CW - 130, 34, im, 10.5, pitch=15.5)
    else:
        _ruled(p, L + 4, 404, CW - 8, 2, 18)
    _ribbon(p, L, 452, 150, "Advice")
    ad = (a["rep_advice"] or "").strip()
    if ad:
        _para(p, L + 4, 478, CW - 130, 22, ad, 10.5, pitch=15.5, italic=True)
    else:
        _ruled(p, L + 4, 476, CW - 8, 1, 18)
    _picture(p, QRectF(PAGE_W / 2 - 128, 508, 256, 226), _load(data["image_path"]), "Original image file is missing")


# ------------------------------------------------------------------------------ page 2: AI analysis
def _page2(p, data):
    a, thr = data["a"], data["thr"]
    _title(p, "AI ANALYSIS & CLINICAL REVIEW", "Chest X-Ray Support Page")
    mid = 289
    p.setPen(QPen(RULE, 1))
    p.drawLine(QPointF(mid, 236), QPointF(mid, 386))

    _ribbon(p, L, 236, 150, "Detailed findings")                  # facts about this run, not clinical statements
    g = a["gate"] or {}
    gate = GATE_TEXT.get(g.get("status", "unavailable"), str(g.get("status")))
    if g.get("score") is not None:
        gate += f" (score {g['score']:.0f})"
    fl = [l for l in FINDINGS if a["flags"].get(l)]
    nf = [l for l in FINDINGS if l in a["flags"] and not a["flags"].get(l)]
    items = [f"Source: {a['source'] or 'Image file'}; {_view_label(a).lower()}.", f"Image check: {gate}.",
             ("Flagged by the model: " + ", ".join(fl) + ".") if fl else "No finding scored above its decision threshold.",
             ("Not flagged: " + ", ".join(nf) + ".") if nf and fl else None,
             f"Model: {a['model_version'] or '-'}; thresholds fixed from validation data."]
    notes = g.get("notes") or []
    if notes:
        items.append(notes[0])
    _para(p, L + 4, 262, mid - L - 14, 122, [i for i in items if i], 9.4, pitch=12.4, bullet=True)

    x0 = mid + 12
    _ribbon(p, x0, 236, 130, "AI analysis")
    _text(p, x0 + 2, 258, 90, 14, "Finding", 9.5, bold=True)
    _text(p, x0 + 94, 258, 120, 14, "Model score", 9.5, bold=True)
    _text(p, R - 42, 258, 42, 14, "Status", 9.5, bold=True, align=Qt.AlignRight | Qt.AlignVCenter)
    p.setPen(QPen(RULE, 0.8))
    p.drawLine(QPointF(x0, 273), QPointF(R, 273))
    for i, lab in enumerate(FINDINGS):
        yy = 276 + i * 15.4
        flagged, score = bool(a["flags"].get(lab)), a["scores"].get(lab)
        _text(p, x0 + 2, yy, 92, 15, lab + ("*" if lab in LOW_RELIABILITY else ""), 9.4, bold=flagged)
        bx, bw = x0 + 94, 102
        p.setPen(Qt.NoPen)
        p.setBrush(TRACK)
        p.drawRoundedRect(QRectF(bx, yy + 4.5, bw, 6.5), 3.2, 3.2)
        if score is not None:
            p.setBrush(DANGER if flagged else BLUE2)
            p.drawRoundedRect(QRectF(bx, yy + 4.5, max(2.0, bw * min(1.0, score)), 6.5), 3.2, 3.2)
            p.setPen(QPen(INK, 1.2))
            tx = bx + bw * thr[lab]
            p.drawLine(QPointF(tx, yy + 2.5), QPointF(tx, yy + 13))
            _text(p, bx + bw + 5, yy, 26, 15, f"{score:.2f}", 9.4)
        _text(p, R - 40, yy, 40, 15, "Flagged" if flagged else "-", 8.6, bold=flagged, color=DANGER if flagged else MUTED, align=Qt.AlignRight | Qt.AlignVCenter)
    p.setPen(QPen(RULE, 0.8))
    p.drawLine(QPointF(x0, 369), QPointF(R, 369))
    _text(p, x0, 371, R - x0, 11, "Marker | = decision threshold.  * Atelectasis: lower reliability.", 7.4, color=MUTED, italic=True)
    _text(p, x0, 381, R - x0, 11, "AI output is supportive and requires clinician review.", 7.4, color=MUTED, italic=True)

    _ribbon(p, L, 398, 200, "Grad-CAM visual explanation")
    label = a["heatmap_label"]
    has_heat = bool(data["heatmap_path"]) and bool(label)
    iw, ih = 160, 118
    _picture(p, QRectF(PAGE_W / 2 - iw - 12, 421, iw, ih), _load(data["image_path"]), "Original image file is missing")
    _picture(p, QRectF(PAGE_W / 2 + 12, 421, iw, ih), _load(data["heatmap_path"]) if has_heat else QImage(), "No heatmap was saved with this analysis")
    cap = (f"Highlighted regions show where the model's score for {label} was influenced most (attribution aid, not a lesion location)."
           if has_heat else "No heatmap was saved with this analysis.")
    _text(p, L, 541, CW, 13, cap, 8.6, color=MUTED, italic=True, align=Qt.AlignCenter)

    _ribbon(p, L, 560, 150, "Impression")                          # automatic, model-only wording
    s = ("Model scores exceeded the decision threshold for: " + ", ".join(fl) + ". "
         if fl else "No finding exceeded its decision threshold among the six screened findings. This does not exclude disease. ")
    s += "This is a model output for review by a qualified clinician, not a diagnosis."
    _para(p, L + 4, 583, CW - 8, 28, s, 9.8, pitch=13.2)
    _ribbon(p, L, 615, 190, "Clinician review / notes")
    p.setPen(QPen(RULE, 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(L, 638, CW, 50), 6, 6)
    rv = (a["rep_review"] or "").strip()
    if rv:
        _para(p, L + 8, 642, CW - 16, 44, rv, 9.8, pitch=13.2)
    else:
        _ruled(p, L + 10, 639, CW - 20, 3, 14.5)
    _ribbon(p, L, 695, 150, "Limitations")
    _para(p, L + 4, 717, CW - 8, 23, "Generated by a research-prototype model from a single chest radiograph (six findings only); it is not a "
          "medical device, was not clinically validated, and supports, not replaces, radiologist interpretation. Clinical correlation is advised.",
          8.4, pitch=10.4)


def draw_report(p: QPainter, target: QRectF, data: dict, page: int = 0):
    """Draw one page (0 or 1) onto `target` (device units) of the painter's device."""
    p.save()
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    p.setViewport(target.toRect())
    p.setWindow(0, 0, PAGE_W, PAGE_H)
    p.fillRect(QRectF(0, 0, PAGE_W, PAGE_H), Qt.white)
    _letterhead(p, data)
    _patient_strip(p, data)
    _watermark(p, data)
    (_page1 if page == 0 else _page2)(p, data)
    _signatures(p, data)
    _footer(p, data, page + 1, FOOTERS[page])
    p.restore()


# ------------------------------------------------------------------------------ outputs
def save_pdf(data: dict, path) -> None:
    w = QPdfWriter(str(path))
    w.setPageSize(QPageSize(QPageSize.A4))
    w.setPageMargins(QMarginsF(0, 0, 0, 0))
    w.setResolution(300)
    w.setTitle(f"{APP_NAME} analysis report {data['report_id']}")
    w.setCreator(f"{APP_NAME} {APP_VERSION}")
    p = QPainter(w)
    if not p.isActive():
        raise OSError(f"Could not write {path}")
    for i in range(PAGES):
        if i:
            w.newPage()
        draw_report(p, QRectF(QRect(0, 0, w.width(), w.height())), data, i)
    p.end()


def paint_to_printer(printer, data: dict) -> None:
    p = QPainter(printer)
    for i in range(PAGES):
        if i:
            printer.newPage()
        draw_report(p, QRectF(printer.pageRect(printer.Unit.DevicePixel)), data, i)
    p.end()


def render_image(data: dict, width: int = 720, page: int = 0) -> QImage:
    h = round(width * PAGE_H / PAGE_W)
    img = QImage(width, h, QImage.Format_RGB32)
    img.fill(Qt.white)
    p = QPainter(img)
    draw_report(p, QRectF(0, 0, width, h), data, page)
    p.end()
    return img


def render_pages(data: dict, width: int = 1000) -> list:
    return [render_image(data, width, i) for i in range(PAGES)]
