from math import floor, hypot

from krita import DockWidget, Extension, Krita, Selection
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPointF, Qt, QTimer
from PyQt5.QtGui import QImage, QKeySequence, QPainter, qRgba
from PyQt5.QtWidgets import (
    QFormLayout,
    QLabel,
    QMdiArea,
    QPushButton,
    QScrollArea,
    QWidget,
)

from .region import difference_map, coverage, restrict, component
from .masks import selection, with_outline, adjusted, close_passages
from .options import Options

PANEL_ID = "dynamic_magic_wand_panel"
CANVASES = ("KisOpenGLCanvas2", "KisQPainterCanvas")


class Overlay(QWidget):
    """Capture wand gestures on the active view and draw an in-memory mask."""

    def __init__(self, surface, panel, view):
        super().__init__(surface)
        self.panel = panel
        self.view = view
        self.diff = None
        self.image = QImage()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.preview)
        self.setGeometry(surface.rect())
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_NoSystemBackground)
        surface.installEventFilter(self)
        self.show()
        self.raise_()
        self.setFocus()

    def eventFilter(self, obj, event):
        if obj == self.parentWidget() and event.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
        return False

    def transform(self):
        image_to_flake, valid = self.view.flakeToImageTransform().inverted()
        if not valid:
            raise ValueError("The view transform is unavailable.")
        return image_to_flake * self.view.flakeToCanvasTransform()

    def mousePressEvent(self, event):
        event.accept()
        if event.button() != Qt.LeftButton:
            return
        try:
            doc = self.view.document()
            inverse, valid = self.transform().inverted()
            pos = inverse.map(event.localPos())
            x, y = floor(pos.x()), floor(pos.y())
            w, h = doc.width(), doc.height()
            if not valid or not (0 <= x < w and 0 <= y < h):
                return
            opts = self.panel.options
            self.w, self.h = w, h
            self.seed = y * w + x
            self.pixels = opts.sample(doc, w, h)
            self.boundary = opts.kind.checkedId() == 1
            c = opts.boundary
            ref = (
                (c.blue(), c.green(), c.red(), c.alpha())
                if self.boundary
                else self.pixels[self.seed * 4 : self.seed * 4 + 4]
            )
            self.diff = difference_map(self.pixels, ref, w, h)
            self.origin = event.localPos()
            self.base = self.target = opts.base.value()
            self.last = None
            self.mode = opts.mode(event.modifiers())
            self.allowed = None
            old = doc.selection() if opts.limit.isChecked() else None
            if old:
                allowed = bytes(old.pixelData(0, 0, w, h))
                if allowed[self.seed]:
                    self.allowed = allowed
            self.preview()
        except Exception as exc:
            self.clear(str(exc))

    def move_threshold(self, event):
        delta = event.localPos() - self.origin
        self.target = min(100, self.base + int(hypot(delta.x(), delta.y()) / 12.75))

    def mouseMoveEvent(self, event):
        event.accept()
        if self.diff is not None:
            self.move_threshold(event)
            if self.last != self.target and not self.timer.isActive():
                self.timer.start(30)

    def preview(self):
        if self.diff is None or self.target == self.last:
            return
        try:
            opts = self.panel.options
            mask = coverage(self.diff, self.target, opts.spread.value(), self.boundary)
            if self.allowed is not None:
                mask = restrict(mask, self.allowed)
            if opts.contiguous.isChecked():
                if opts.gap.value():
                    mask = close_passages(
                        mask, self.w, self.h, self.seed, opts.gap.value()
                    )
                else:
                    mask = component(mask, self.w, self.seed)
            self.mask = adjusted(
                mask,
                self.w,
                self.h,
                self.pixels,
                opts.grow.value(),
                opts.darkest.isChecked(),
                opts.feather.value(),
                opts.aa.isChecked(),
            )
            self.image = QImage(
                self.mask, self.w, self.h, self.w, QImage.Format_Indexed8
            ).copy()
            self.image.setColorTable(
                [qRgba(30, 155, 255, (v * 130) // 255) for v in range(256)]
            )
            self.last = self.target
            self.panel.status.setText("Tolerance %d · %s" % (self.target, self.mode))
            self.update()
        except Exception as exc:
            self.clear(str(exc))

    def paintEvent(self, event):
        if self.image.isNull():
            return
        painter = QPainter(self)
        painter.setTransform(self.transform())
        painter.drawImage(QPointF(0, 0), self.image)
        painter.end()

    def mouseReleaseEvent(self, event):
        event.accept()
        if event.button() != Qt.LeftButton or self.diff is None:
            return
        self.timer.stop()
        self.move_threshold(event)
        self.preview()
        if self.diff is None:
            return
        try:
            doc = self.view.document()
            if self.mode != "replace":
                old = doc.selection()
                region = selection(self.mask, self.w, self.h)
                result = old.duplicate() if old else Selection()
                getattr(result, self.mode)(region)
                final = bytes(result.pixelData(0, 0, self.w, self.h))
            else:
                final = self.mask
            if self.panel.options.invert.isChecked():
                final = final.translate(bytes(range(255, -1, -1)))
            doc.setSelection(with_outline(doc, final, self.w, self.h))
            self.clear("Selection applied · drag again or press Esc to exit.")
        except Exception as exc:
            self.clear(str(exc))

    def clear(self, message):
        self.timer.stop()
        self.diff = self.pixels = self.allowed = self.mask = None
        self.image = QImage()
        self.update()
        self.panel.status.setText(message)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.panel.button.setChecked(False)
            event.accept()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        if self.diff is not None:
            self.clear("Drag cancelled.")
        super().focusOutEvent(event)


class Panel(DockWidget):
    def __init__(self):
        super().__init__()
        self.overlay = None
        self.setWindowTitle("Dynamic Magic Wand")
        body = QWidget(self)
        form = QFormLayout(body)
        form.setContentsMargins(5, 5, 5, 5)
        form.setVerticalSpacing(3)
        self.button = QPushButton("Activate wand")
        self.button.setCheckable(True)
        form.addRow(self.button)
        self.options = Options(form)
        self.status = QLabel("Ctrl adds · Shift subtracts")
        self.status.setWordWrap(True)
        form.addRow(self.status)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.setWidget(scroll)
        self.button.toggled.connect(self.toggle)
        self.visibilityChanged.connect(self.visibility_changed)

    def visibility_changed(self, visible):
        if not visible:
            self.button.setChecked(False)

    def canvasChanged(self, canvas):
        if hasattr(self, "button"):
            self.button.setChecked(False)

    def toggle(self, active):
        if self.overlay is not None and not sip.isdeleted(self.overlay):
            self.overlay.clear("Ctrl adds · Shift subtracts")
            self.overlay.hide()
            self.overlay.deleteLater()
        self.overlay = None
        self.button.setText("Deactivate wand" if active else "Activate wand")
        if not active:
            return
        win = Krita.instance().activeWindow()
        view = win.activeView() if win else None
        area = win.qwindow().findChild(QMdiArea) if win else None
        sub = area.activeSubWindow() if area else None
        candidates = (
            [
                w
                for w in sub.findChildren(QWidget)
                if w.isVisible() and any(w.inherits(c) for c in CANVASES)
            ]
            if sub
            else []
        )
        if (
            len(candidates) != 1
            or not view
            or not hasattr(view, "flakeToImageTransform")
        ):
            self.button.setChecked(False)
            self.status.setText(
                "Open a document in a standard canvas view in Krita 5.2.2 or later."
            )
            return
        self.overlay = Overlay(candidates[0], self, view)
        self.status.setText("Drag outward to widen the match, inward to narrow it.")


class WandAction(Extension):
    def setup(self):
        pass

    def createActions(self, window):
        action = window.createAction(
            "dynamic_magic_wand_activate", "Dynamic Magic Wand", "tools/scripts"
        )
        if action.shortcut().isEmpty():
            action.setShortcut(QKeySequence("Shift+Q"))

        main_window = window.qwindow()

        def activate():
            panel = main_window.findChild(Panel, PANEL_ID)
            if panel:
                panel.show()
                panel.raise_()
                panel.button.toggle()

        action.triggered.connect(activate)
