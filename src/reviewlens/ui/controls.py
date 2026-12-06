"""Accessible numeric controls and theme-independent checkbox checkmark."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIntValidator, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLineEdit,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class ContrastCheckBox(QCheckBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor('#ffffff'))
        pen.setWidthF(2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        x, y = rect.x(), rect.y()
        w, h = rect.width(), rect.height()
        middle = QPointF(x + w * .42, y + h * .72)
        painter.drawLine(QPointF(x + w * .22, y + h * .51), middle)
        painter.drawLine(middle, QPointF(x + w * .79, y + h * .29))
        painter.end()


def next_limit(value, direction, minimum, maximum):
    scaled = value * (11 if direction > 0 else 9)
    rounded = ((scaled + 50) // 100 * 10) if scaled > 100 else (scaled + 5) // 10
    if direction > 0 and rounded <= value:
        rounded = value + 1 if value < 10 else (value // 10 + 1) * 10
    if direction < 0 and rounded >= value:
        rounded = value - 1 if value <= 10 else (value - 1) // 10 * 10
    return max(minimum, min(maximum, rounded))


class LimitEdit(QLineEdit):
    def __init__(self):
        super().__init__('1')
        self._minimum = 1
        self._maximum = 2147483647
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(84)
        self.setMaximumWidth(110)
        self.setMinimumHeight(36)
        self.setObjectName('limitEdit')
        self.setValidator(QIntValidator(self._minimum, self._maximum, self))

    def setRange(self, minimum, maximum):
        self._minimum, self._maximum = minimum, maximum
        self.validator().setRange(minimum, maximum)
        self.setToolTip(f'Целое число от {minimum} до {maximum}')

    def minimum(self):
        return self._minimum

    def maximum(self):
        return self._maximum

    def setValue(self, value):
        self.setText(str(max(self._minimum, min(self._maximum, value))))

    def hasAcceptableInput(self):
        value = self.text()
        return (value.isascii() and value.isdecimal() and len(value) <= 10
                and self._minimum <= int(value) <= self._maximum)

    def value(self):
        return int(self.text()) if self.hasAcceptableInput() else self._minimum

    def step(self, direction):
        self.setValue(next_limit(self.value(), direction, self.minimum(), self.maximum()))


def external_spin_controls(spin):
    widget = QWidget()
    row = QHBoxLayout(widget)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    row.addWidget(spin)
    column = QVBoxLayout()
    column.setSpacing(2)
    column.setContentsMargins(0, 0, 0, 0)
    for direction, text, caption in ((1, '▲', 'Увеличить лимит'), (-1, '▼', 'Уменьшить лимит')):
        button = QToolButton(widget)
        button.setObjectName('limitArrow')
        button.setText(text)
        button.setAccessibleName(caption)
        button.setToolTip(caption)
        button.setAutoRepeat(True)
        button.setFixedSize(32, 17)
        button.clicked.connect(lambda checked=False, d=direction: spin.step(d))
        column.addWidget(button)
    row.addLayout(column)
    widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return widget
