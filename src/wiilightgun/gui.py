"""Qt 6 (PySide6) interface: main window + full-screen calibration wizard."""
from __future__ import annotations

import math
import sys

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QSlider, QVBoxLayout, QWidget)

from . import config
from .calibration import CalibrationSession
from .engine import Engine
from .geometry import CAM_H, CAM_W, Calibration
from .i18n import tr
from .wiimote import BaseSource, Frame, Wiimote

GREEN, ORANGE, RED, BLUE = QColor("#3ddc84"), QColor("#ffb020"), QColor("#ff5252"), QColor("#4aa8ff")


def quality(rms: float) -> tuple[str, QColor]:
    if rms < 0.005:
        return tr("q_great"), GREEN
    if rms < 0.012:
        return tr("q_good"), ORANGE
    return tr("q_poor"), RED


class Bridge(QObject):
    """Carries frames from the Wiimote thread to the Qt thread (queued signal)."""
    frame = Signal(object)
    status = Signal(bool, str)


def draw_camera(p: QPainter, r: QRectF, pts, ok: bool | None = None):
    """View of the Wiimote IR camera (4:3) with the detected points."""
    p.save()
    p.setPen(QPen(GREEN if ok else (ORANGE if pts else QColor(120, 120, 120)), 2))
    p.setBrush(QColor(8, 10, 14))
    p.drawRoundedRect(r, 6, 6)
    p.setPen(Qt.NoPen)
    for i, (x, y) in enumerate(pts):
        c = QPointF(r.left() + x / CAM_W * r.width(), r.top() + y / CAM_H * r.height())
        p.setBrush(GREEN if ok else ORANGE)
        p.drawEllipse(c, 6, 6)
    p.restore()


# =========================================================================== #
# Calibration wizard
# =========================================================================== #
class CalibrationWindow(QWidget):
    done = Signal(object)   # Calibration | None

    def __init__(self, source: BaseSource, bridge: Bridge, screen, region, sim: bool, margin: float = 0.10):
        super().__init__()
        self.margin = margin
        self.src, self.bridge, self.qscreen, self.region, self.sim = source, bridge, screen, region, sim
        g = screen.geometry()
        self.aspect = g.width() / max(g.height(), 1)
        self.session = CalibrationSession(margin=margin, aspect=self.aspect)
        self.state = "intro"            # intro -> capture -> verify
        self.auto = False
        self.points = []                # raw IR points (for the mini view)
        self.flash = None               # (colour, expiry time)
        self.shots: list = []           # shots fired during verification
        self.cal: Calibration | None = None
        self.pointer = None
        self._t = 0.0
        self.setWindowTitle(tr("w_title"))
        self.setCursor(Qt.BlankCursor if not sim else Qt.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.bridge.frame.connect(self.on_frame)
        self.timer = QTimer(self, interval=16, timeout=self._tick)
        self.timer.start()

    # -- show on the right screen -------------------------------------------------
    def open(self):
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.show()
        if self.windowHandle():
            self.windowHandle().setScreen(self.qscreen)
        self.setGeometry(self.qscreen.geometry())
        self.showFullScreen()
        self.activateWindow()
        self.setFocus()

    def closeEvent(self, e):
        self.timer.stop()
        try:
            self.bridge.frame.disconnect(self.on_frame)
        except (RuntimeError, TypeError):
            pass
        e.accept()

    def finish(self, cal):
        self.done.emit(cal)
        self.close()

    # -- input -------------------------------------------------------------------------
    def on_frame(self, f: Frame):
        self.points = f.ir
        self._t = f.t
        self.session.feed(f)
        if self.state == "verify" and self.cal and self.session.uv is not None:
            self.pointer = self.cal.screen_pos(self.session.uv)
        if self.state == "capture" and self.auto and self.session.auto_progress(f.t) >= 1.0:
            self._shot(f.t, auto=True)
        for b in f.pressed:
            if b in ("b", "c"):
                self._shot(f.t)
            elif b == "minus" and self.state == "capture":
                self._back()
            elif b == "plus" and self.state == "capture":
                self._cycle_margin()
            elif b == "two":
                self._two()
            elif b == "one" and self.state == "verify":
                self._restart()
            elif b == "a" and self.state == "verify":
                self.finish(self.cal)
            elif b == "home":
                self.finish(None)

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            self.finish(None)
        elif k in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self._shot(self._t)
        elif k == Qt.Key_Backspace and self.state == "capture":
            self._back()
        elif k in (Qt.Key_Plus, Qt.Key_M) and self.state == "capture":
            self._cycle_margin()
        elif k == Qt.Key_H:
            self._two()
        elif k == Qt.Key_R and self.state == "verify":
            self._restart()
        elif k == Qt.Key_S and self.state == "verify":
            self.finish(self.cal)

    def mouseMoveEvent(self, e):
        if self.sim:
            self.src.set_aim(e.position().x() / self.width(), e.position().y() / self.height())

    def mousePressEvent(self, e):
        if self.sim:
            self.mouseMoveEvent(e)
            self.src.press("b")
            QTimer.singleShot(60, lambda: self.src.release("b"))
        else:
            self._shot(self._t)

    # -- actions -----------------------------------------------------------------------
    def _shot(self, t: float, auto: bool = False):
        s = self.session
        if self.state == "intro":
            if s.led_ok:
                self.state = "capture"
        elif self.state == "capture":
            ok = s.capture_auto(t) if auto else s.capture(t)
            self.flash = (GREEN if ok else RED, self._now() + 0.25)
            if ok:
                self.src.rumble(40)
                if s.finished:
                    self.cal = s.fit(self.region)
                    self.state = "verify"
                    self.shots = []
        elif self.state == "verify" and self.pointer:
            self.shots.append(self.pointer)
            self.src.rumble(40)

    def _back(self):
        s = self.session
        i = max(0, (s.idx if s.idx < len(s.targets) else len(s.targets)) - 1)
        s.redo(i)

    def _two(self):
        if self.state == "capture":
            self.auto = not self.auto
        elif self.state == "verify" and self.cal and self.cal.rms >= 0.005:
            self.session.redo(self.cal.worst)
            self.state, self.cal = "capture", None

    def _cycle_margin(self):
        """+ : move the targets away from the edges (10 -> 15 -> 20 -> 25 -> 10 %) and start over."""
        self.margin = {0.10: 0.15, 0.15: 0.20, 0.20: 0.25}.get(round(self.margin, 2), 0.10)
        self.session = CalibrationSession(margin=self.margin, aspect=self.aspect)
        self.cal = None
        self.flash = (BLUE, self._now() + 0.3)

    def _restart(self):
        self.session.redo()
        self.state, self.cal, self.shots = "capture", None, []

    @staticmethod
    def _now():
        import time
        return time.monotonic()

    def _tick(self):
        self.update()

    # -- painting ----------------------------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(6, 8, 12))
        W, H = self.width(), self.height()
        s = self.session
        ok = s.led_ok

        def text(msg, y, size=0.026, color=QColor(235, 238, 242), bold=False):
            f = QFont(); f.setPixelSize(int(H * size)); f.setBold(bold); p.setFont(f); p.setPen(color)
            p.drawText(QRectF(0, y * H, W, H * size * 1.6), Qt.AlignHCenter | Qt.AlignVCenter, msg)

        cam = QRectF(W - 0.14 * W - 0.02 * W, 0.235 * H, 0.14 * W, 0.14 * W * 3 / 4)
        if self.state == "intro":
            text(tr("w_title"), 0.10, 0.05, bold=True)
            for i, k in enumerate(("w_intro1", "w_intro2", "w_intro3")):
                text(tr(k), 0.22 + i * 0.065, 0.028, QColor(190, 196, 206))
            big = QRectF(W / 2 - 0.16 * W, 0.46 * H, 0.32 * W, 0.32 * W * 3 / 4)
            draw_camera(p, big, s.display_pts, ok)
            n = s.visible
            text(tr("w_leds", n=n), 0.40, 0.03, GREEN if ok else ORANGE, bold=True)
            text(tr("w_start") if ok else tr("w_noled"), 0.88, 0.032, GREEN if ok else ORANGE, bold=True)
            if ok and s.stability < 0.9:
                text(tr("w_unstable", pct=int(s.stability * 100)), 0.82, 0.024, ORANGE)
        elif self.state == "capture":
            draw_camera(p, cam, s.display_pts, ok)
            tx, ty = s.target
            c = QPointF(tx * W, ty * H)
            pulse = 1 + 0.08 * math.sin(self._now() * 6)
            R = H * 0.05 * pulse
            col = RED if ok else QColor(110, 110, 110)
            for k, (rad, fill) in enumerate(((R, col), (R * 0.66, QColor(255, 255, 255)), (R * 0.33, col))):
                p.setPen(Qt.NoPen); p.setBrush(fill); p.drawEllipse(c, rad, rad)
            p.setPen(QPen(QColor(255, 255, 255, 180), 2))
            p.drawLine(QPointF(c.x() - R * 1.5, c.y()), QPointF(c.x() + R * 1.5, c.y()))
            p.drawLine(QPointF(c.x(), c.y() - R * 1.5), QPointF(c.x(), c.y() + R * 1.5))
            if self.auto:
                prog = s.auto_progress(self._t)
                p.setPen(QPen(GREEN, 6)); p.setBrush(Qt.NoBrush)
                p.drawArc(QRectF(c.x() - R * 1.4, c.y() - R * 1.4, R * 2.8, R * 2.8), 90 * 16, -int(prog * 360 * 16))
            if self.flash and self._now() < self.flash[1]:
                p.setPen(QPen(self.flash[0], 8)); p.setBrush(Qt.NoBrush); p.drawEllipse(c, R * 1.9, R * 1.9)
            text(tr("w_target", i=min(s.idx + 1, len(s.targets)), n=len(s.targets)), 0.27, 0.034, bold=True)
            if not ok:
                lost = s.now - s.last_good_t > 1.0
                text(tr("w_outofview", m=int(self.margin * 100)) if lost else tr("w_noled_t"), 0.38, 0.026, ORANGE)
            elif s.stability < 0.9:
                text(tr("w_unstable", pct=int(s.stability * 100)), 0.38, 0.024, ORANGE)
            text(tr("w_hint", auto="ON" if self.auto else "OFF"), 0.93, 0.022, QColor(150, 156, 166))
            for i in range(len(s.targets)):          # progress
                p.setPen(Qt.NoPen); p.setBrush(GREEN if s.samples[i] is not None else QColor(60, 66, 76))
                p.drawEllipse(QPointF(W / 2 + (i - 4) * H * 0.03, 0.34 * H), H * 0.009, H * 0.009)
        else:  # verify
            cal = self.cal
            for (tx, ty), err in zip(s.targets, cal.errors):
                c = QPointF(tx * W, ty * H)
                p.setPen(QPen(QColor(255, 255, 255, 120), 2)); p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, H * 0.035, H * 0.035)
            for sx, sy in self.shots:
                p.setPen(Qt.NoPen); p.setBrush(QColor(255, 220, 60)); p.drawEllipse(QPointF(sx * W, sy * H), 6, 6)
            if self.pointer:
                c = QPointF(min(max(self.pointer[0], 0), 1) * W, min(max(self.pointer[1], 0), 1) * H)
                p.setPen(QPen(GREEN, 3))
                p.drawEllipse(c, 16, 16)
                p.drawLine(QPointF(c.x() - 28, c.y()), QPointF(c.x() + 28, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - 28), QPointF(c.x(), c.y() + 28))
            qn, qc = quality(cal.rms)
            text(tr("w_done", q=qn, rms=cal.rms * 100), 0.26, 0.04, qc, bold=True)
            text(tr("w_verify"), 0.33, 0.026, QColor(200, 205, 214))
            if cal.rms >= 0.012:
                text(tr("w_advice"), 0.38, 0.024, ORANGE)
            two = tr("w_redo_worst", k=cal.worst + 1) if cal.rms >= 0.005 else ""
            text(tr("w_verify_keys", two=two).replace("     ", "    "), 0.93, 0.022, QColor(150, 156, 166))
            draw_camera(p, cam, s.display_pts, ok)
        p.end()


# =========================================================================== #
# Camera view of the main window
# =========================================================================== #
class CameraView(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(360, 270)
        self.pts, self.ok = [], False

    def set_points(self, pts):
        self.pts, self.ok = pts, len(pts) == 4
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = min(self.width(), self.height() * 4 / 3)
        r = QRectF((self.width() - w) / 2, (self.height() - w * 3 / 4) / 2, w, w * 3 / 4)
        draw_camera(p, r, self.pts, self.ok)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(r.adjusted(0, 0, 0, 22).translated(0, r.height() + 4), Qt.AlignHCenter | Qt.AlignTop,
                   tr("leds") + f" : {len(self.pts)}/4")


# =========================================================================== #
# Main window
# =========================================================================== #
class MainWindow(QWidget):
    def __init__(self, simulate: bool = False, presets: list[str] | None = None, counts: float | None = None):
        super().__init__()
        self.simulate = simulate
        self.presets = presets or []    # e.g. ["hotd"] (see presets.py)
        self.counts = counts
        self.cfg = config.load_config()
        self.bridge = Bridge()
        if simulate:
            from .sim import SimWiimote
            self.src: BaseSource = SimWiimote()
        else:
            self.src = Wiimote(grab=bool(self.cfg["pointer"]["grab"]))
        self.src.add_listener(self.bridge.frame.emit)
        self.src.add_status_listener(self.bridge.status.emit)
        self.bridge.frame.connect(self._on_frame)
        self.engine: Engine | None = None
        self.status_msg = "waiting"
        self.wizard: CalibrationWindow | None = None
        self.last_pts: list = []
        self._build()
        self.bridge.status.connect(self._on_status)
        self.src.start()
        t = QTimer(self, interval=250, timeout=self._refresh)
        t.start()
        self._refresh()

    # -- construction -------------------------------------------------------------------
    def _build(self):
        self.setWindowTitle("wiilightgun")
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        self.cam = CameraView()
        left.addWidget(self.cam, 1)
        root.addLayout(left, 3)

        right = QVBoxLayout()
        title = QLabel("<b style='font-size:20pt'>wiilightgun</b><br>" + tr("app_sub"))
        right.addWidget(title)
        self.lbl_wm, self.lbl_pt, self.lbl_cal = QLabel(), QLabel(), QLabel()
        for name, lbl in (("wiimote", self.lbl_wm), ("pointer", self.lbl_pt), ("calib", self.lbl_cal)):
            lbl.setWordWrap(True)
            lbl.setTextFormat(Qt.RichText)
            right.addWidget(lbl)
        self.btn_cal = QPushButton(tr("btn_cal"))
        self.btn_cal.setMinimumHeight(40)
        self.btn_cal.clicked.connect(self.open_wizard)
        self.btn_on = QPushButton(tr("btn_on"))
        self.btn_on.setCheckable(True)
        self.btn_on.setMinimumHeight(40)
        self.btn_on.clicked.connect(self.toggle_engine)
        right.addWidget(self.btn_cal)
        right.addWidget(self.btn_on)

        box = QGroupBox(tr("grp_set"))
        bl = QVBoxLayout(box)
        self.lbl_smooth = QLabel()
        self.sld = QSlider(Qt.Horizontal)
        self.sld.setRange(0, 100)
        self.sld.setValue(int(float(self.cfg["pointer"]["smoothing"]) * 100))
        self.sld.valueChanged.connect(self._smooth_changed)
        self.sld.sliderReleased.connect(lambda: config.set_pointer_option("smoothing", self.sld.value() / 100))
        self._smooth_changed(self.sld.value())
        bl.addWidget(self.lbl_smooth)
        bl.addWidget(self.sld)
        self.chk_rumble = QCheckBox(tr("rumble"))
        self.chk_rumble.setChecked(bool(self.cfg["pointer"]["rumble"]))
        self.chk_rumble.toggled.connect(self._rumble_changed)
        self.chk_grab = QCheckBox(tr("grab"))
        self.chk_grab.setChecked(bool(self.cfg["pointer"]["grab"]))
        self.chk_grab.toggled.connect(lambda v: config.set_pointer_option("grab", v))
        bl.addWidget(self.chk_rumble)
        bl.addWidget(self.chk_grab)
        bl.addWidget(QLabel(tr("screen")))
        self.cmb_screen = QComboBox()
        for i, s in enumerate(QGuiApplication.screens()):
            g = s.geometry()
            self.cmb_screen.addItem(f"{s.name()}  {g.width()}×{g.height()}", i)
        bl.addWidget(self.cmb_screen)
        bl.addWidget(QLabel(tr("margin")))
        self.cmb_margin = QComboBox()
        cur = float(self.cfg.get("calibration", {}).get("margin", 0.10))
        for m in (0.10, 0.15, 0.20, 0.25):
            self.cmb_margin.addItem(f"{int(m * 100)} %", m)
            if abs(m - cur) < 1e-6:
                self.cmb_margin.setCurrentIndex(self.cmb_margin.count() - 1)
        self.cmb_margin.currentIndexChanged.connect(
            lambda _: config.set_pointer_option("margin", self.cmb_margin.currentData(), section="calibration"))
        bl.addWidget(self.cmb_margin)
        right.addWidget(box)

        row = QHBoxLayout()
        b_reset = QPushButton(tr("reset")); b_reset.clicked.connect(self._reset_cal)
        b_help = QPushButton(tr("help")); b_help.clicked.connect(self._help)
        row.addWidget(b_reset); row.addWidget(b_help)
        right.addLayout(row)
        right.addStretch(1)
        root.addLayout(right, 2)
        self.resize(900, 520)

    # -- settings ------------------------------------------------------------------------
    def _smooth_changed(self, v):
        self.lbl_smooth.setText(f"{tr('smooth')} : {v} %")
        if self.engine:
            self.engine.set_smoothing(v / 100)

    def _rumble_changed(self, v):
        self.cfg["pointer"]["rumble"] = v
        config.set_pointer_option("rumble", v)

    def _reset_cal(self):
        if self.engine:
            self.btn_on.setChecked(False); self.toggle_engine()
        config.clear_calibrations()
        self._refresh()

    def _help(self):
        QMessageBox.information(self, tr("help_title"), tr("help_body"))

    # -- state ---------------------------------------------------------------------------------
    def _on_frame(self, f: Frame):
        self.last_pts = f.ir

    def _on_status(self, connected: bool, msg: str):
        self.status_msg = msg if not connected else "connected"
        if not connected and self.engine:
            pass  # the engine stays active: it resumes on reconnection

    def _refresh(self):
        self.cam.set_points(self.last_pts)
        def row(color, label, value):
            return f"<span style='color:{color}'>●</span> <b>{label}</b> : {value}"
        if self.simulate:
            self.lbl_wm.setText(row("#3ddc84", tr("wiimote"), tr("st_sim")))
        elif self.src.connected:
            self.lbl_wm.setText(row("#3ddc84", tr("wiimote"), tr("st_conn")))
        elif self.status_msg == "permission":
            self.lbl_wm.setText(row("#ff5252", tr("wiimote"), tr("st_perm")))
        else:
            self.lbl_wm.setText(row("#ffb020", tr("wiimote"), tr("st_wait")))
        self.lbl_pt.setText(row("#3ddc84" if self.engine else "#888888", tr("pointer"),
                                tr("pt_on") if self.engine else tr("pt_off")))
        cal = config.get_calibration(self.src.uniq) if self.src.uniq or self.simulate else config.get_calibration("last")
        if cal:
            qn, _ = quality(cal.rms)
            self.lbl_cal.setText(row("#3ddc84" if cal.rms < 0.012 else "#ffb020", tr("calib"),
                                     tr("cal_ok", q=qn, rms=cal.rms * 100, date=cal.created[:10])))
        else:
            self.lbl_cal.setText(row("#ff5252", tr("calib"), tr("cal_none")))
        self.btn_on.setEnabled(bool(cal) and (self.src.connected or self.simulate))
        self.btn_on.setText(tr("btn_off") if self.engine else tr("btn_on"))

    # -- wizard ---------------------------------------------------------------------------------
    def open_wizard(self):
        idx = self.cmb_screen.currentData() or 0
        screens = QGuiApplication.screens()
        screen = screens[min(idx, len(screens) - 1)]
        vg = screens[0].virtualGeometry()
        g = screen.geometry()
        region = ((g.x() - vg.x()) / vg.width(), (g.y() - vg.y()) / vg.height(),
                  g.width() / vg.width(), g.height() / vg.height())
        self.wizard = CalibrationWindow(self.src, self.bridge, screen, region, self.simulate,
                                        margin=float(self.cmb_margin.currentData()))
        self.wizard.done.connect(self._wizard_done)
        self.wizard.open()

    def _wizard_done(self, cal):
        if cal is not None:
            if self.wizard:   # remember the margin chosen during the wizard (+ key)
                i = self.cmb_margin.findData(round(self.wizard.margin, 2))
                if i >= 0:
                    self.cmb_margin.setCurrentIndex(i)
            config.save_calibration(self.src.uniq or "last", cal)
            if self.engine:
                self.engine.calibration = cal
        self._refresh()
        self.raise_()
        self.activateWindow()

    # -- engine ---------------------------------------------------------------------------------------
    def toggle_engine(self):
        if self.engine:
            self.engine.stop()
            self.engine = None
        else:
            try:
                self.cfg = config.load_config()
                if self.presets:
                    from .presets import apply_preset
                    for name in self.presets:
                        self.cfg = apply_preset(self.cfg, name)
                if self.counts:
                    self.cfg["output"]["relative_counts"] = self.counts
                self.engine = Engine(self.src, self.cfg, dry_run=False)
                self.engine.set_smoothing(self.sld.value() / 100)
                self.engine.start()
            except RuntimeError:
                self.engine = None
                QMessageBox.warning(self, "wiilightgun", tr("need_cal"))
            except (PermissionError, FileNotFoundError, OSError) as e:
                self.engine = None
                QMessageBox.critical(self, "wiilightgun", tr("uinput_err", e=e))
        self.btn_on.setChecked(self.engine is not None)
        self._refresh()

    def closeEvent(self, e):
        if self.engine:
            self.engine.stop()
        self.src.stop()
        e.accept()


def run_gui(simulate: bool = False, calibrate: bool = False, presets: list[str] | None = None,
            counts: float | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("wiilightgun")
    app.setDesktopFileName("wiilightgun")
    w = MainWindow(simulate=simulate, presets=presets, counts=counts)
    w.show()
    if calibrate:
        QTimer.singleShot(300, w.open_wizard)
    return app.exec()
