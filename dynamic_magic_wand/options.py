from krita import Krita
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyleOptionProgressBar,
    QStylePainter,
    QToolButton,
    QWidget,
)


def strip():
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(1)
    return row, layout


def tool_button(label, icon):
    button = QToolButton()
    button.setToolTip(label)
    button.setAccessibleName(label)
    button.setCheckable(True)
    button.setIcon(Krita.instance().icon(icon))
    button.setIconSize(QSize(16, 16))
    button.setAutoRaise(True)
    if button.icon().isNull():
        button.setText(label)
    return button


def buttons(form, heading, choices, initial=0):
    row, layout = strip()
    group = QButtonGroup(row)
    for idx, (label, icon) in enumerate(choices):
        button = tool_button(label, icon)
        group.addButton(button, idx)
        layout.addWidget(button)
    group.button(initial).setChecked(True)
    layout.addStretch()
    form.addRow(heading, row)
    return group


def separator(form):
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setFrameShadow(QFrame.Sunken)
    form.addRow(line)


class ValueSlider(QSlider):
    """Single-row, draggable value bar with direct numeric entry."""

    def __init__(self, label, low, high, value, suffix, parent):
        super().__init__(Qt.Horizontal, parent)
        self.label, self.suffix = label, suffix
        self.setRange(low, high)
        self.setValue(value)
        self.setAccessibleName(label)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip("Drag to adjust. Double-click or right-click to enter a value.")
        self.edit = QSpinBox(parent)
        self.edit.setRange(low, high)
        self.edit.setSuffix(suffix)
        self.edit.setPrefix(label + ": ")
        self.edit.setAccessibleName(label)
        parent.addWidget(self)
        parent.addWidget(self.edit)
        self.edit.editingFinished.connect(self.finish_edit)

    def finish_edit(self):
        self.setValue(self.edit.value())
        self.parentWidget().setCurrentWidget(self)

    def start_edit(self):
        self.edit.setValue(self.value())
        self.parentWidget().setCurrentWidget(self.edit)
        self.edit.setFocus()
        self.edit.selectAll()

    def paintEvent(self, event):
        opt = QStyleOptionProgressBar()
        opt.initFrom(self)
        opt.minimum, opt.maximum, opt.progress = (
            self.minimum(),
            self.maximum(),
            self.value(),
        )
        opt.text = "%s: %d%s" % (self.label, self.value(), self.suffix)
        opt.textVisible = True
        opt.textAlignment = Qt.AlignCenter
        painter = QStylePainter(self)
        painter.drawControl(QStyle.CE_ProgressBar, opt)

    def position_value(self, event):
        self.setValue(
            QStyle.sliderValueFromPosition(
                self.minimum(),
                self.maximum(),
                event.pos().x(),
                max(1, self.width() - 1),
                self.isRightToLeft(),
            )
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.start_edit()
        elif event.button() == Qt.LeftButton:
            self._original = self.value()
            self.position_value(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.position_value(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setValue(getattr(self, "_original", self.value()))
            self.start_edit()


def value_bar(label, low, high, value, suffix=""):
    holder = QStackedWidget()
    slider = ValueSlider(label, low, high, value, suffix, holder)
    holder.setFixedHeight(slider.edit.sizeHint().height())
    return holder, slider


def check(form, label, checked=False):
    box = QCheckBox(label)
    box.setChecked(checked)
    form.addRow(box)
    return box


class Options:
    def __init__(self, form):
        separator(form)
        self.action = buttons(
            form,
            "Action",
            [
                ("Replace", "selection_replace"),
                ("Intersect", "selection_intersect"),
                ("Add", "selection_add"),
                ("Subtract", "selection_subtract"),
                ("Symmetric difference", "selection_symmetric_difference"),
            ],
        )
        separator(form)
        self.reference = buttons(
            form,
            "Reference",
            [
                ("Current layer", "current-layer"),
                ("All layers", "all-layers"),
                ("Color-labeled layers", "tag"),
            ],
            1,
        )
        labels, label_row = strip()
        self.labels = []
        for name, color in (
            ("No label", "#888888"),
            ("Blue", "#548ce0"),
            ("Green", "#58a964"),
            ("Yellow", "#e4cf52"),
            ("Orange", "#ec9951"),
            ("Brown", "#996d48"),
            ("Red", "#cf6065"),
            ("Purple", "#a780ca"),
            ("Gray", "#aaaaaa"),
        ):
            button = QToolButton()
            button.setFixedSize(18, 18)
            button.setText("×" if name == "No label" else "")
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.setCheckable(True)
            button.setStyleSheet(
                "QToolButton {background:%s; border:1px solid palette(mid);}"
                "QToolButton:checked {border:3px solid palette(highlight);}" % color
            )
            label_row.addWidget(button)
            self.labels.append(button)
        label_row.addStretch()
        form.addRow(labels)
        self.reference.button(2).toggled.connect(labels.setVisible)
        labels.hide()

        separator(form)
        self.kind = buttons(
            form,
            "Selection Extent",
            [
                ("Similar pixels", "region-filling-flood-fill"),
                ("Until boundary color", "region-filling-boundary-fill"),
            ],
        )
        self.boundary = QColor(Qt.black)
        color = QPushButton("Boundary color · #000000")

        def choose_color():
            pick = QColorDialog.getColor(
                self.boundary, color, "Boundary color", QColorDialog.ShowAlphaChannel
            )
            if pick.isValid():
                self.boundary = pick
                color.setText("Boundary color · " + pick.name(QColor.HexArgb))

        color.clicked.connect(choose_color)
        form.addRow(color)
        self.kind.button(1).toggled.connect(color.setVisible)
        color.hide()
        for field, label, low, high, value, suffix in [
            ("base", "Threshold", 1, 100, 4, ""),
            ("spread", "Spread", 0, 100, 100, " %"),
            ("gap", "Close gap", 0, 32, 0, " px"),
        ]:
            holder, slider = value_bar(label, low, high, value, suffix)
            form.addRow(holder)
            setattr(self, field, slider)
        self.limit = check(form, "Use selection as boundary")

        separator(form)
        form.addRow(QLabel("Adjustments"))
        self.aa = check(form, "Anti-aliasing")
        grow_row, grow_layout = strip()
        grow, self.grow = value_bar("Grow", -100, 100, 0, " px")
        grow_layout.addWidget(grow, 1)
        self.darkest = tool_button(
            "Stop growing at the darkest pixel", "stop-at-boundary"
        )
        grow_layout.addWidget(self.darkest)
        form.addRow(grow_row)
        self.grow.valueChanged.connect(lambda v: self.darkest.setEnabled(v > 0))
        self.darkest.setEnabled(False)
        feather, self.feather = value_bar("Feather", 0, 100, 0, " px")
        form.addRow(feather)
        separator(form)
        self.contiguous = check(form, "Contiguous only", True)
        self.contiguous.toggled.connect(self.gap.parentWidget().setEnabled)
        self.invert = check(form, "Invert final selection")

    def mode(self, modifiers):
        add = bool(modifiers & Qt.ControlModifier)
        subtract = bool(modifiers & (Qt.ShiftModifier | Qt.AltModifier))
        if add and subtract:
            return "intersect"
        if add:
            return "add"
        if subtract:
            return "subtract"
        return ("replace", "intersect", "add", "subtract", "symmetricdifference")[
            self.action.checkedId()
        ]

    def sample(self, doc, w, h):
        index = self.reference.checkedId()
        if index == 2:
            labels = {i for i, action in enumerate(self.labels) if action.isChecked()}
            if not labels:
                raise ValueError("Choose at least one reference layer label.")
            doc = doc.clone()
            if not doc:
                raise ValueError("Could not copy the document for labeled sampling.")

            def filter_layers(parent):
                found = False
                for node in parent.childNodes():
                    if node.type().endswith("mask"):
                        continue
                    keep = node.colorLabel() in labels
                    if node.type() == "grouplayer" and not keep:
                        keep = filter_layers(node)
                    if not keep:
                        node.setVisible(False)
                    found |= keep and node.visible()
                return found

            if not filter_layers(doc.rootNode()):
                raise ValueError("No visible layers have the chosen labels.")
            doc.refreshProjection()
            doc.waitForDone()
        source = doc.activeNode() if index == 0 else doc
        if not source or (source.colorModel(), source.colorDepth()) != ("RGBA", "U8"):
            raise ValueError("Choose an 8-bit RGB/Alpha sampling source.")
        data = (
            source.projectionPixelData(0, 0, w, h)
            if index == 0
            else source.pixelData(0, 0, w, h)
        )
        if len(data) != w * h * 4:
            raise ValueError("Could not read the sampling source.")
        return bytes(data)
