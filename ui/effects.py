"""Подсказки, тени, стеклянные уведомления и панель загрузки."""

import math
from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, Qt, QPointF, QRect, QRectF,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialogButtonBox, QFrame, QGraphicsDropShadowEffect, QLabel, QPushButton, QToolButton,
)


def _glass_backdrop(widget, area, scales=(9,)):
    """Снимок области вместе с дочерними виджетами до появления стекла."""
    image = widget.grab(area) if not area.isEmpty() else QPixmap()
    if image.isNull():
        # До первого показа окна область уведомления может быть за границами фона.
        image = QPixmap(1, 1)
        image.fill(widget.palette().window().color())
        return image
    # Постепенное уменьшение и увеличение сглаживает контуры на большой панели.
    for scale in scales:
        size = area.size() / scale
        image = image.scaled(max(1, size.width()), max(1, size.height()),
                             Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return image


def _draw_glass(painter, rect, backdrop, radius=8):
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    glass = QPainterPath()
    glass.addRoundedRect(QRectF(rect), radius, radius)
    painter.setClipPath(glass)
    painter.drawPixmap(rect, backdrop)
    painter.setClipping(False)


class LoadingPanel(QFrame):
    """Покрывает только область 3D-просмотра или редактора кода."""

    def __init__(self, parent, background):
        super().__init__(parent)
        self._background = background
        self._radius = 0
        self.backdrop = QPixmap()
        self.setObjectName("loadingPanel")
        self.setFocusPolicy(Qt.StrongFocus)
        self.label = QLabel(self)
        self.label.setObjectName("loadingCaption")
        self.label.setAlignment(Qt.AlignCenter)
        self.track = QFrame(self)
        self.track.setObjectName("loadingTrack")
        self.track.setFixedSize(340, 8)
        self.indicator = QFrame(self.track)
        self.indicator.setObjectName("loadingBar")
        self.indicator.setFixedSize(104, 8)
        self.animation = QPropertyAnimation(self.indicator, b"pos", self)
        self.animation.setStartValue(QPoint(0, 0))
        self.animation.setKeyValueAt(0.5, QPoint(236, 0))
        self.animation.setEndValue(QPoint(0, 0))
        self.animation.setEasingCurve(QEasingCurve.InOutSine)
        self.animation.setDuration(1900)
        self.animation.setLoopCount(-1)
        self.hide()

    def display(self, caption, target, radius):
        area = QRect(target.mapTo(self.parentWidget(), QPoint()), target.size())
        capture = self.isHidden() or self.label.text() != caption or self.geometry() != area
        self._radius = radius
        self.setGeometry(area)
        self.label.setText(caption)
        self.label.setGeometry(0, self.height() // 2 - 52, self.width(), 32)
        track_rect = self.track.geometry()
        track_rect.moveCenter(self.rect().center())
        self.track.setGeometry(track_rect)
        if capture:
            self.refresh_backdrop()
            self.animation.start()
            # show() только планирует отрисовку. Быстрый результат из пула
            # может прийти до первого Paint и сразу скрыть индикатор.
            self.repaint()

    def refresh_backdrop(self):
        # При переходе между вкладками не захватываем предыдущую панель
        # с её надписью и индикатором. Снимок остаётся на весь этап загрузки.
        self.hide()
        area = QRect(self.mapTo(self._background, QPoint()), self.size())
        self.backdrop = _glass_backdrop(self._background, area, scales=(8, 14, 18, 14, 8))
        image = self.backdrop.toImage()
        dark = image.pixelColor(image.rect().center()).lightnessF() < 0.5
        if self.property("dark") != dark:
            self.setProperty("dark", dark)
            _add_shadow(self.label, blur=4, offset=0, opacity=220,
                        color=(0, 0, 0) if dark else (255, 255, 255))
            for widget in (self.label, self.track, self.indicator):
                widget.style().polish(widget)
        self.raise_()
        self.show()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            _draw_glass(painter, self.rect(), self.backdrop, self._radius)

    def dismiss(self):
        self.animation.stop()
        self.hide()


class ToolTipSizeFilter(QObject):
    """Подгоняет рамку по тексту при первом показе и смене подсказки."""

    def eventFilter(self, widget, event):
        if (isinstance(widget, QLabel) and widget.windowType() == Qt.ToolTip
                and event.type() in (QEvent.Resize, QEvent.StyleChange, QEvent.Show)):
            # QLabel учитывает рамку из QSS и реальные шрифты всех символов.
            size = widget.sizeHint()
            if size.isValid() and widget.size() != size:
                widget.resize(size)
        return False


def _add_shadow(widget, blur, offset, opacity, color=(0, 0, 0)):
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(blur)
    shadow.setOffset(0, offset)
    shadow.setColor(QColor(*color, opacity))
    widget.setGraphicsEffect(shadow)


def _tinted_pixmap(source, color):
    pixmap = source.copy()
    with QPainter(pixmap) as painter:
        painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
        painter.fillRect(pixmap.rect(), color)
    return pixmap


def _add_button_shadows(window):
    """Мягкая тень для кнопок с текстом и более лёгкая для значков."""
    for button in window.findChildren(QPushButton):
        if button is getattr(window, "btnFilter", None) or isinstance(button.parentWidget(), QDialogButtonBox):
            continue
        if button.parentWidget() is getattr(window, "navigationIcons", None):
            _add_shadow(button, blur=4, offset=2, opacity=52)
        elif button.text() and button.property("role") != "close":
            _add_shadow(button, blur=6, offset=2, opacity=44)
        else:
            _add_shadow(button, blur=4, offset=1, opacity=32)

    for button in window.findChildren(QToolButton, options=Qt.FindDirectChildrenOnly):
        _add_shadow(button, blur=4, offset=1, opacity=38)

    # В проводнике кнопки вплотную прилегают к краям контейнера.
    # Тень на самом контейнере не обрезается по их границам.
    for box in window.findChildren(QDialogButtonBox):
        _add_shadow(box, blur=6, offset=2, opacity=44)


class GlassToast(QLabel):
    """Уведомление с размытием фона без цветной подложки."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("statusToast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        _add_shadow(self, blur=8, offset=2, opacity=68)
        self.opacity = 0.0
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.0)
        self.animation.setKeyValueAt(0.09, 1.0)
        self.animation.setKeyValueAt(0.94, 1.0)
        self.animation.setEndValue(0.0)
        self.animation.valueChanged.connect(self._animate)
        self.hide()

    def present(self, window, text, duration):
        self.animation.stop()
        self.setText(text)
        self.adjustSize()
        x = max((window.windowRoot.width() - self.width()) // 2,
                window.versionLabel.geometry().right() + 12)
        self.rest_y = (window.titleBar.height() - self.height()) // 2
        # Размываем лишь участок за плашкой и только один раз за показ.
        area = QRect(QPoint(x, self.rest_y), self.size())
        self.backdrop = _glass_backdrop(window.windowBackground, area)
        self.move(x, self.rest_y)
        self._animate(0.0)
        self.show()
        self.raise_()
        self.animation.setDuration(duration)
        self.animation.start()

    def _animate(self, progress):
        self.opacity = 1 - (1 - progress) ** 3
        self.move(self.x(), round((self.rest_y + self.height()) * self.opacity - self.height()))
        self.update()

    def hideEvent(self, event):
        self.animation.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setOpacity(self.opacity)
        _draw_glass(painter, self.rect(), self.backdrop)
        y = self.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#198757"))
        painter.drawEllipse(QPointF(21, y), 9, 9)
        check = QPainterPath(QPointF(17, y))
        check.lineTo(20, y + 3)
        check.lineTo(25, y - 3)
        painter.strokePath(check, QPen(Qt.white, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setPen(QColor("#162F26"))
        painter.drawText(self.contentsRect(), Qt.AlignCenter, self.text())
        painter.end()


class WindowShadow(QLabel):
    """Отдельная подложка. Содержимое вкладок не участвует в отрисовке тени."""

    def __init__(self, surface, margin):
        super().__init__(surface.parentWidget())
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.stackUnder(surface)
        self._margin = margin
        surface.installEventFilter(self)

    def eventFilter(self, surface, event):
        if event.type() in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.DevicePixelRatioChange):
            m = self._margin
            self.setGeometry(surface.geometry().adjusted(-m, -m, m, m))
            ratio = self.devicePixelRatioF()
            size = self.size() * ratio
            cached = self.pixmap()
            if cached.size() != size or cached.devicePixelRatio() != ratio:
                self.setPixmap(self._make_shadow(size, ratio))
        return False

    def _make_shadow(self, size, ratio):
        image = QPixmap(size)
        image.setDevicePixelRatio(ratio)
        image.fill(Qt.transparent)
        m = self._margin
        body = QRectF(self.rect()).adjusted(m, m, -m, -m).translated(0, 3)
        with QPainter(image) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setCompositionMode(QPainter.CompositionMode_Source)
            painter.setPen(Qt.NoPen)
            # Плавное размытие контура с максимальной непрозрачностью 90/255.
            for step in range(round(14 * ratio), -round(14 * ratio) - 1, -1):
                spread = step / ratio
                alpha = round(45 * math.erfc(spread / 5.2))
                painter.setBrush(QColor(40, 32, 24, alpha))
                radius = max(0, 8 + spread)
                painter.drawRoundedRect(body.adjusted(-spread, -spread, spread, spread), radius, radius)
        return image
