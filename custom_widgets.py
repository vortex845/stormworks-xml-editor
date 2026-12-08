from PySide6.QtWidgets import QLabel, QStyle, QStyleOption, QWidget, QVBoxLayout, QGraphicsDropShadowEffect
from PySide6.QtGui import QPainter, QColor
from PySide6.QtCore import Qt

class VerticalLabel(QLabel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Убираем WA_TranslucentBackground, чтобы QSS мог рисовать фон
        self.setAttribute(Qt.WA_StyledBackground, True)

    def paintEvent(self, event):
        painter = QPainter(self)
        
        # 1. Рисуем фон и рамку (берем стили из QSS)
        opt = QStyleOption()
        opt.initFrom(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, painter, self)
        
        # 2. Настраиваем шрифт и цвет текста
        painter.setPen(self.palette().windowText().color())
        painter.setFont(self.font())
        
        # 3. Поворачиваем и рисуем текст
        painter.translate(0, self.height())
        painter.rotate(-90)
        painter.drawText(0, 0, self.height(), self.width(), Qt.AlignCenter, self.text())

class ShadowContainer(QWidget):
    def __init__(self, inner_widget, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)

        # Создаем Layout с отступами
        lay = QVBoxLayout(self)
        lay.setContentsMargins(5, 5, 5, 5) # Отступы для тени
        lay.addWidget(inner_widget)

        # Создаем тень и применяем её к ВНУТРЕННЕМУ виджету
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(25)
        shadow.setColor(QColor(0, 0, 0, 150))
        shadow.setOffset(0, 5) # Смещение вниз
        inner_widget.setGraphicsEffect(shadow)