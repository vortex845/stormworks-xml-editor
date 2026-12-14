from PySide6.QtWidgets import QLabel, QStyle, QStyleOption, QWidget, QVBoxLayout, QGraphicsDropShadowEffect
from PySide6.QtGui import QPainter, QColor
from PySide6.QtCore import Qt

class ShadowContainer(QWidget):
    def __init__(self, inner_widget, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)

        # Создаем Layout с отступами
        lay = QVBoxLayout(self)
        lay.setContentsMargins(5, 5, 5, 5)
        lay.addWidget(inner_widget)

        # Создаем тень и применяем её к виджету
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(25)
        shadow.setColor(QColor(0, 0, 0, 150))
        shadow.setOffset(0, 5)
        inner_widget.setGraphicsEffect(shadow)