"""Оформление главного окна, диалогов и общих элементов интерфейса."""

import logging
import math
import os
import sys
from html import escape

from PySide6.QtCore import (
    QEasingCurve, QEvent, QFileInfo, QLibraryInfo, QObject, QPoint, QPropertyAnimation, Qt,
    QPointF, QRect, QRectF, QSize, QTimer, QTranslator, QVariantAnimation,
)
from PySide6.QtGui import (
    QColor, QFontDatabase, QIcon, QPainter,
    QPainterPath, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFileIconProvider, QFrame, QGraphicsColorizeEffect, QGraphicsDropShadowEffect, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidgetItem, QMainWindow,
    QPlainTextEdit, QPushButton, QSizePolicy, QSlider, QSpinBox, QSplitter, QTabWidget,
    QScrollArea, QTextEdit, QToolButton, QTreeView,
    QVBoxLayout, QWidget,
)

from code_editor import CodeTab, XmlHighlighter
from locales import TEXTS
from keybindings import (GENERAL, CAMERA, MODIFIERS, KeyRouter, display_key, key_text,
                         shortcut_texts)
from preferences import SLIDER_LIMIT, SYNTAX_COLORS
from visualization import VisualizationTab


def resource_path(relative_path):
    """Путь к ресурсам при запуске из исходников и в сборке PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative_path)


def _glass_backdrop(widget, area, scales=(9,)):
    """Снимок области вместе с дочерними виджетами до появления стекла."""
    image = widget.grab(area)
    # Постепенное уменьшение и увеличение сглаживает контуры на большой панели.
    for scale in scales:
        image = image.scaled(area.size() / scale, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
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


# Роль элемента списка, в которой лежит ключ перевода служебной строки,
# например "(объекты не найдены)". По нему строка переводится при смене языка.
PLACEHOLDER_ROLE = Qt.UserRole + 1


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


class MainWindowDesign(QMainWindow):
    """Дополняет форму из Qt Designer и управляет отображением её элементов."""

    GUIDE_SHADOW_BLUR = 16

    def __init__(self, parent=None):
        super().__init__(parent)
        QFontDatabase.addApplicationFont(
            resource_path("assets/fonts/Inter_18pt-Regular.ttf"))
        QFontDatabase.addApplicationFont(resource_path(
            "assets/fonts/Inter_18pt-SemiBold.ttf"))

        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlag(Qt.FramelessWindowHint)

    def setup_design(self):
        """Вызывается после setupUi, когда виджеты формы уже созданы."""
        self.qt_translator = QTranslator(self)

        # Поля в порядке атрибутов XML
        self.matrix_edits = [
            self.matrixRow1Col1Edit, self.matrixRow1Col2Edit, self.matrixRow1Col3Edit,
            self.matrixRow2Col1Edit, self.matrixRow2Col2Edit, self.matrixRow2Col3Edit,
            self.matrixRow3Col1Edit, self.matrixRow3Col2Edit, self.matrixRow3Col3Edit
        ]
        self.wheel_edits = [self.wheelSizeEdit, self.wheelStiffnessEdit, self.wheelDampingEdit]
        self.wheel_labels = [
            self.wheelSizeLabel, self.wheelStiffnessLabel, self.wheelDampingLabel
        ]
        self.coordinate_labels = {
            "x": self.coordinateXLabel,
            "y": self.coordinateYLabel,
            "z": self.coordinateZLabel,
        }
        for i, edit in enumerate(self.matrix_edits):
            edit.setProperty("role", "factor" if i % 4 == 0 else "number")
        for label in (*self.coordinate_labels.values(), *self.wheel_labels, *self.wheel_edits):
            label.setProperty("role", "number")
        for edit in (self.vehicleSearchEdit, self.objectSearchEdit):
            edit.setClearButtonEnabled(True)
        for edit in self.wheel_edits:
            edit.setEnabled(False)
            edit.setPlaceholderText("—")
        # Отметка об ошибке снимается, как только поле исправляют
        for edit in self.matrix_edits + self.wheel_edits:
            edit.textChanged.connect(
                lambda _text, e=edit: self._mark_invalid(e, False))

        self._setup_window_shadow()
        self._setup_overlays()
        self._setup_status_toast()
        self._setup_home()
        self.visualization = VisualizationTab(self)
        self.code_editor = CodeTab(self)
        self.key_router = KeyRouter(self)
        # Отдельный слой для обесцвечивания значков. Так Qt не затемняет
        # скруглённые углы панели и не заменяет эффекты самих кнопок.
        self.navigationIcons = QWidget(self.navigationBar)
        self.navigationIcons.setLayout(self.navigationLayout)
        layout = QVBoxLayout(self.navigationBar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.navigationIcons)
        _add_shadow(self.navigationBar, blur=25, offset=5, opacity=150)
        _add_button_shadows(self)

        self._nav_buttons = QButtonGroup(self)
        for tab, button in ((self.homeTab, self.btnHome), (self.editTab, self.btnEdit),
                            (self.visTab, self.btnVis), (self.codeTab, self.btnCode)):
            button.setCheckable(True)
            self._nav_buttons.addButton(button, self.mainTabs.indexOf(tab))
        self._return_to_edit = False
        self.loadingPanel = LoadingPanel(self.mainTabs, self.windowBackground)
        self._opening_preview = False
        self.tasks.changed.connect(self._update_loading)
        self.mainTabs.tabBar().hide()
        self.mainTabs.setCurrentWidget(self.homeTab)
        self.mainTabs.currentChanged.connect(self.on_tab_changed)
        self.on_tab_changed(self.mainTabs.currentIndex())
        for view in (self.vehicleList, self.objectList):
            view.setUniformItemSizes(True)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            view.setTextElideMode(Qt.ElideRight)

        # Справка открывается поверх текущей вкладки и не входит в её группу.
        self.btnInfo.setCheckable(True)
        self.btnInfo.clicked.connect(self.toggle_btnInfo)
        self.btnClose.clicked.connect(self.close)
        self.btnMinimize.clicked.connect(self.showMinimized)
        self.btnHome.clicked.connect(lambda: self._show_tab(self.homeTab))
        self.btnEdit.clicked.connect(lambda: self._show_tab(self.editTab))
        for button in (self.btnHomeEdit, self.btnVisEdit, self.btnCodeEdit):
            button.clicked.connect(self.btnEdit.click)
        self.btnEditVis.clicked.connect(self.visualization.show_from_editor)
        self.btnEditCode.clicked.connect(lambda: self._show_tab(self.codeTab, from_editor=True))
        self.btnHomeOpen.clicked.connect(self.btnOpenFolder.click)
        self.btnCode.clicked.connect(lambda: self._show_tab(self.codeTab))
        self._drag_pos = QPoint()
        self.titleBar.mousePressEvent = self.titleBar_mouse_press
        self.titleBar.mouseMoveEvent = self.titleBar_mouse_move

        # Подсказки Qt — отдельные окна, общие для редактора и диалогов.
        self._tooltip_filter = ToolTipSizeFilter(self)
        QApplication.instance().installEventFilter(self._tooltip_filter)
        self.apply_theme()

    def _setup_window_shadow(self):
        # Прозрачное поле под тень снаружи исходного размера формы.
        margin = 16
        self.setContentsMargins(margin, margin, margin, margin)
        self.setFixedSize(self.width() + 2 * margin, self.height() + 2 * margin)
        self.move(100 - margin, 100 - margin)
        self.windowShadow = WindowShadow(self.windowRoot, margin)

    def _setup_overlays(self):
        self.overlay = QWidget(self.workspace)
        self.overlay.setObjectName("overlay")
        self.overlay.setAttribute(Qt.WA_StyledBackground, True)
        self.overlay.hide()
        self.overlay.raise_()
        self.overlay.mousePressEvent = self.overlay_clicked

        # Рисуем тень прямо в окне, чтобы контейнер не обрезал её по углам.
        self.workspaceLayout.removeWidget(self.infoPanel)
        self.infoPanel.setParent(self.windowRoot)
        self.infoPanel.setFixedWidth(self.infoPanel.maximumWidth())
        _add_shadow(self.infoPanel, blur=self.GUIDE_SHADOW_BLUR, offset=0, opacity=150)
        self.infoPanel.move(self.contentsRect().width() + self.GUIDE_SHADOW_BLUR, 0)

        self.anim = QPropertyAnimation(self.infoPanel, b"pos")
        self.anim.setDuration(300)
        self.anim.setEasingCurve(QEasingCurve.InOutQuad)

        self.settingsOverlay = _dialog_overlay(self.windowRoot)

    def _setup_status_toast(self):
        # Уведомление об успешном действии, само исчезает через 4 секунды
        self.statusToast = GlassToast(self.windowRoot)
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(4000)
        self._toast_timer.timeout.connect(self.statusToast.hide)

    def apply_theme(self):
        """Общий стиль окон и цветовые переопределения монохромной темы."""
        monochrome = self.current_bg == "white"
        self.windowRoot.setProperty("theme", self.current_bg)
        with open(resource_path("assets/styles/main.qss"), encoding="utf-8") as f:
            style = f.read()
        with open(resource_path("assets/styles/code_editor.qss"), encoding="utf-8") as f:
            style += "\n" + f.read()
        if monochrome:
            with open(resource_path("assets/styles/monochrome.qss"), encoding="utf-8") as f:
                style += "\n" + f.read()
        with open(resource_path("assets/styles/disabled_buttons.qss"), encoding="utf-8") as f:
            style += "\n" + f.read()
        self.setStyleSheet(style)
        for button, name in ((self.btnEditVis, "vis-normal"), (self.btnEditCode, "code-normal"),
                             (self.btnVisEdit, "folder-back"), (self.btnCodeEdit, "folder-back")):
            icon = QIcon(resource_path(f"assets/icons/{name}.svg"))
            if monochrome:
                pixmap = icon.pixmap(button.iconSize(), button.devicePixelRatioF())
                icon = QIcon(_tinted_pixmap(pixmap, QColor("#111111")))
            button.setIcon(icon)
        self.visualization.apply_theme(monochrome)
        if not self.loadingPanel.isHidden():
            self.loadingPanel.refresh_backdrop()
        if monochrome:
            effect = QGraphicsColorizeEffect(self.navigationIcons)
            effect.setColor(Qt.black)
            self.navigationIcons.setGraphicsEffect(effect)
        else:
            self.navigationIcons.setGraphicsEffect(None)

        repo = "https://github.com/vortex845/stormworks-xml-editor"
        links = (
            ("GitHub", repo),
            ("Stormworks Wiki", "https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki"),
            ("SRS", repo + "/blob/main/SRS.md"),
            ("StRS", repo + "/blob/main/StRS.md"),
        )
        color = "#111111" if monochrome else "#276348"
        self.infoLinks.setText(" &nbsp; ".join(
            f'<a href="{url}" style="color:{color}">{name} ↗</a>' for name, url in links
        ))

    def _setup_home(self):
        for layout in (self.startLayout, self.shortcutsLayout):
            layout.setContentsMargins(22, 20, 22, 20)
            layout.setSpacing(12)
            layout.setStretch(1, 1)
        self.homeLabels = {
            "home_title": self.homeTitle, "home_intro": self.homeIntro,
            "home_start": self.startTitle, "home_path": self.pathTitle,
            "home_shortcuts": self.shortcutsTitle, "links_title": self.linksTitle,
        }
        self.stepsLayout.setHorizontalSpacing(12)
        steps = (("step_open", "openFolder"), ("step_select", "selectObject"), ("step_save", "save"))
        for row, (key, name) in enumerate(steps):
            number = QLabel(str(row + 1))
            number.setObjectName(f"{name}StepNumber")
            number.setProperty("role", "stepNumber")
            number.setAlignment(Qt.AlignCenter)
            number.setFixedSize(28, 28)
            label = QLabel()
            label.setObjectName(f"{name}StepText")
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            self.homeLabels[key] = label
            self.stepsLayout.addWidget(number, row, 0)
            self.stepsLayout.addWidget(label, row, 1)

        self.shortcutsLayout.removeWidget(self.shortcutsTitle)
        heading = QHBoxLayout()
        heading.addWidget(self.shortcutsTitle, 1)
        self.keyGroup = QPushButton("3D")
        self.keyGroup.setObjectName("keyGroup")
        self.keyGroup.setCheckable(True)
        self.keyGroup.setCursor(Qt.PointingHandCursor)
        heading.addWidget(self.keyGroup)
        self.shortcutsLayout.insertLayout(0, heading)
        self.shortcutsLayout.setSpacing(6)
        self.shortcutsLayout.setContentsMargins(20, 14, 20, 14)
        self.keysLayout.setVerticalSpacing(2)
        self.keyRows = []
        for row in range(len(GENERAL)):
            label, badge = QLabel(), QLabel()
            label.setProperty("role", "shortcut")
            badge.setProperty("role", "keyBadge")
            badge.setAlignment(Qt.AlignCenter)
            line = QHBoxLayout()
            line.setSpacing(6)
            line.addWidget(label, 1)
            line.addWidget(badge, 0, Qt.AlignRight)
            self.keysLayout.addLayout(line, row, 0)
            self.keyRows.append((label, badge))
        self.keyGroup.clicked.connect(self._refresh_keys)

    def _refresh_keys(self):
        texts = TEXTS[self.current_lang]
        keys = self.preferences.keys
        camera = self.keyGroup.isChecked()
        self.keyGroup.setText("←" if camera else "3D")
        self.keyGroup.setToolTip(texts["tip_keys_general" if camera else "tip_keys_3d"])
        self.shortcutsTitle.setText(texts["vis_nav" if camera else "home_shortcuts"])
        rows = CAMERA if camera else GENERAL
        for i, (label, badge) in enumerate(self.keyRows):
            for widget in (label, badge):
                widget.setVisible(i < len(rows))
            if i < len(rows):
                name, title, _ = rows[i]
                label.setObjectName(name + "ShortcutLabel")
                badge.setObjectName(name + "KeyBadge")
                label.setText(texts[title])
                key = display_key(keys[name])
                badge.setText(key)
                badge.setStyleSheet("font-size: 11px; padding: 1px 4px;" if len(key) > 12 else "")
        for search in (self.vehicleSearchEdit, self.visualization.search, self.code_editor.search):
            search.setToolTip(display_key(keys["searchVehicles"]))

    def _close_guide(self):
        if not self.overlay.isHidden():
            self.toggle_btnInfo()

    def _escape(self):
        if not self.overlay.isHidden():
            self._close_guide()
        elif self._return_to_edit:
            self._show_tab(self.editTab)
        elif self.code_editor.search.hasFocus():
            self.code_editor.editor.setFocus()

    def _show_tab(self, tab, *, from_editor=False):
        self._close_guide()
        self.mainTabs.setCurrentWidget(tab)
        self._return_to_edit = from_editor

    def _update_loading(self):
        # Открываем панель только при переходе на вкладку. Сигналы задач
        # могут сменить этап на уже открытой панели или убрать её.
        if not self._opening_preview and self.loadingPanel.isHidden():
            return
        tab = self.mainTabs.currentWidget()
        if tab in (self.visTab, self.codeTab):
            if tab is self.visTab:
                stage, target, radius = "scene", self.visViewport, 12
            else:
                stage, target, radius = "code", self.codeContainer, 11
            if self.tasks.busy("vehicle"):
                stage = "vehicle"
            if self.tasks.busy(stage):
                self.loadingPanel.display(TEXTS[self.current_lang]["loading_" + stage], target, radius)
                return
        self.loadingPanel.dismiss()

    def _focus_search(self):
        if not self.loadingPanel.isHidden():
            return
        if self.mainTabs.currentWidget() is self.codeTab:
            self._close_guide()
            self.code_editor.focus_search()
            return
        if self.mainTabs.currentWidget() is self.visTab and self.visualization.file_mode:
            self._close_guide()
            self.visualization.search.setFocus()
            self.visualization.search.selectAll()
            return
        self._show_tab(self.editTab)
        self.vehicleSearchEdit.setFocus()
        self.vehicleSearchEdit.selectAll()

    def _save_from_keyboard(self):
        if self.overlay.isVisible() or not self.loadingPanel.isHidden():
            return
        if self.mainTabs.currentWidget() is self.codeTab:
            self.code_editor.save()
        elif self.mainTabs.currentWidget() is self.editTab:
            self.btnSaveMatrix.click()
        elif self.mainTabs.currentWidget() is self.visTab:
            self.btnVisSave.click()

    def overlay_clicked(self, event):
        """Закрывает панель информации при клике на затемнение."""
        if event.button() == Qt.LeftButton:
            self.toggle_btnInfo()

    def on_tab_changed(self, index):
        """Готовит данные только для открытой вкладки."""
        self._return_to_edit = False
        self._nav_buttons.button(index).setChecked(True)
        self.loadingPanel.dismiss()
        tab = self.mainTabs.widget(index)
        if tab not in (self.visTab, self.codeTab):
            return
        # Пул сообщает о новой задаче до её запуска. В этот момент можно
        # снять фон и отрисовать вкладку без конкуренции с разбором XML.
        self._opening_preview = True
        try:
            if tab is self.codeTab:
                self.code_editor.refresh()
            else:
                self.visualization.refresh()
            # При возврате на вкладку задача уже могла выполняться.
            if self.loadingPanel.isHidden():
                self._update_loading()
        finally:
            self._opening_preview = False

    def _update_guide_tooltip(self):
        key = "tip_show_guide" if self.overlay.isHidden() else "tip_hide_guide"
        self.btnInfo.setToolTip(TEXTS[self.current_lang][key])

    def toggle_btnInfo(self):
        """Показывает/скрывает панель информации."""
        self.anim.stop()
        opening = self.overlay.isHidden()
        self.btnInfo.setChecked(opening)
        if opening:
            # Выравниваем руководство по боковой панели при любой высоте заголовка.
            top = self.navigationBar.mapTo(self.windowRoot, QPoint()).y()
            self.infoPanel.setGeometry(
                self.infoPanel.x(), top, self.infoPanel.width(), self.navigationBar.height())
            target_x = self.windowRoot.width() - self.infoPanel.width()
            self.overlay.setGeometry(self.workspace.rect())
            self.overlay.show()
            self.overlay.raise_()
            self.infoPanel.raise_()
            self.navigationBar.raise_()
        else:
            target_x = self.windowRoot.width() + self.GUIDE_SHADOW_BLUR
            self.overlay.hide()
        self.anim.setStartValue(self.infoPanel.pos())
        self.anim.setEndValue(QPoint(target_x, self.infoPanel.y()))
        self._update_guide_tooltip()
        self.anim.start()

    def titleBar_mouse_press(self, event):
        """Запоминает позицию для перетаскивания окна."""
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def titleBar_mouse_move(self, event):
        """Перетаскивает окно за заголовок с ограничением по границам экрана."""
        if event.buttons() & Qt.LeftButton:
            cursor = event.globalPosition().toPoint()
            new_pos = cursor - self._drag_pos
            screen = (QApplication.screenAt(cursor) or self.screen()).availableGeometry()
            # contentsRect включает прозрачную строку состояния под видимой формой.
            form = self.windowRoot.geometry()
            x = max(screen.left() - form.left(), min(new_pos.x(), screen.right() - form.right()))
            y = max(screen.top() - form.top(), min(new_pos.y(), screen.bottom() - form.bottom()))
            self.move(x, y)
            event.accept()

    def _apply_qt_language(self):
        """Переводит надписи самого Qt, например в окне выбора папки."""
        QApplication.removeTranslator(self.qt_translator)
        folder_path = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
        if self.qt_translator.load(f"qtbase_{self.current_lang}", folder_path):
            QApplication.installTranslator(self.qt_translator)
        elif self.current_lang != "en":  # английский встроен в Qt
            logging.warning(f"Qt translation not found: {self.current_lang}")

    def _translate_widgets(self):
        """Обновляет текст интерфейса при смене языка."""
        texts = shortcut_texts(TEXTS[self.current_lang], self.preferences.keys)

        self.btnOpenFolder.setText(texts["open_btn"])
        self.btnOpenFolder.setStyleSheet(
            f"font-size: {texts['open_btn_size']};")
        self.btnSaveMatrix.setText(texts["savematrix_btn"])
        self.btnSaveMatrix.setStyleSheet(
            f"font-size: {texts['savematrix_btn_size']};")
        self.btnRestoreBackup.setText(texts["restore_backup_btn"])

        self.btnEditVis.setText(texts["vis_nav"])
        self.btnEditVis.setToolTip(texts["tip_visualization"])
        self.btnEditCode.setText(texts["code_nav"])
        self.btnEditCode.setToolTip(texts["tip_code"])
        for button in (self.btnVisEdit, self.btnCodeEdit):
            button.setText(texts["edit_nav"])
            button.setToolTip(texts["tip_back_to_edit"])
        self.btnMinimize.setToolTip(texts["tip_minimize"])
        self.btnClose.setToolTip(texts["tip_close"])
        self.btnHome.setToolTip(texts["tip_home"])
        self.btnEdit.setToolTip(texts["tip_edit"])
        self.visualization.translate(texts)
        self.code_editor.translate(texts)
        self._update_loading()
        self.btnSettings.setToolTip(texts["tip_settings"])
        self.btnOpenFolder.setToolTip(texts["tip_open_folder"])
        self.btnClearFolder.setToolTip(texts["tip_close"])
        self.btnClearFolder.setAccessibleName(texts["tip_clear_folder"])
        for search in (self.vehicleSearchEdit, self.objectSearchEdit,
                       self.visualization.search, self.code_editor.search):
            clear = search.findChild(QToolButton)
            if clear is not None:
                clear.setToolTip(texts["tip_close"])
        self.btnFilter.setToolTip(texts["tip_filter"])
        self.btnRestoreBackup.setToolTip(texts["tip_restore"])
        self._update_guide_tooltip()

        self._translate_guide(texts)
        self.vehicleListTitle.setText(texts["vehiclelist_text"])
        self.objectListTitle.setText(texts["objectlist_text"])
        self._update_edit_summary()
        self.vehicleSearchEdit.setPlaceholderText(texts["search_files_placeholder"])
        self.objectSearchEdit.setPlaceholderText(
            texts["search_objects_placeholder"])
        self.matrixTitle.setText(texts["matrix_text"])
        self.wheelParametersTitle.setText(texts["addsettings_text"])

        for key, label in self.homeLabels.items():
            label.setText(texts[key])
        self._refresh_keys()
        self.btnHomeOpen.setText(texts["open_btn"])
        self.btnHomeOpen.setToolTip(texts["tip_open_folder"])
        self.btnHomeEdit.setText(texts["edit_nav"])
        self.btnHomeEdit.setToolTip(texts["tip_edit"])

        self.setWindowTitle(texts["title"])

        # Обновляем подписи дополнительных полей (они всегда видимы)
        wheel_display_names = [
            texts["param_wheel_size"],
            texts["param_stiffness"],
            texts["param_damping"],
        ]
        for i, lbl in enumerate(self.wheel_labels):
            lbl.setText(wheel_display_names[i])

    def _translate_guide(self, texts):
        self.guideTitle.setText(texts["info_title"])
        sections = (
            ("home_start", texts["guide_open"], texts["filter_hint"]),
            ("edit_nav", texts["guide_edit"], texts["guide_fields"], texts["guide_numbers"]),
            ("vis_nav", texts["guide_vis"], texts["vis_controls"],
             " · ".join(f"{display_key(self.preferences.keys[name])} — {texts[label]}"
                        for name, label, _ in CAMERA)),
            ("code_nav", texts["guide_code"]),
            ("guide_files", texts["guide_sync"], texts["guide_backup"].format(texts["restore_backup_btn"])),
            ("settings_clear_cache", texts["tip_clear_cache"]),
        )
        paragraphs = []
        for title, *notes in sections:
            paragraphs.append(f'<p style="margin:0 0 6px"><b>{escape(texts[title])}</b></p>')
            for note in notes:
                paragraphs.append(f'<p align="justify" style="margin:0 0 12px">{escape(note, quote=False)}</p>')
        self.guideText.setText("".join(paragraphs))
        self.guideScroll.verticalScrollBar().setValue(0)

    def _update_folder_label(self, folder_path):
        """Показывает открытую папку или сообщает, что папка не открыта."""
        texts = TEXTS[self.current_lang]
        self.btnClearFolder.setEnabled(bool(folder_path))
        self.folderPathLabel.setProperty("empty", not folder_path)
        self.folderPathLabel.style().unpolish(self.folderPathLabel)
        self.folderPathLabel.style().polish(self.folderPathLabel)
        if not folder_path:
            self.folderPathLabel.setText(texts["folder_none"])
            self.folderPathLabel.setToolTip("")
            return

        path = os.path.normpath(folder_path)
        prefix = texts["folder_current"].format("")
        # Длинный путь сокращаем в середине: важны и диск, и последняя папка
        room = self.folderPathLabel.width() - 20 - \
            self.folderPathLabel.fontMetrics().horizontalAdvance(prefix)
        shown = self.folderPathLabel.fontMetrics().elidedText(path, Qt.ElideMiddle, room)
        self.folderPathLabel.setText(texts["folder_current"].format(shown))
        self.folderPathLabel.setToolTip(path)

    def _show_vehicle_count(self, total_count, hidden_count):
        if hidden_count > 0:
            text = TEXTS[self.current_lang]["file_count_filtered"].format(
                total_count, hidden_count)
        else:
            text = TEXTS[self.current_lang]["file_count"].format(total_count)

        self.vehicleCountLabel.setText(text)

    def _set_save_enabled(self, selected):
        locked = self.code_editor.modified or self.visualization.modified or self.preview_only
        self.btnSaveMatrix.setEnabled(selected and not locked)
        key = "tip_save" if selected else "tip_select_object"
        if self.preview_only:
            key = "tip_vis_read_only"
        elif self.visualization.modified:
            key = "tip_vis_pending"
        elif locked:
            key = "tip_code_pending"
        self.btnSaveMatrix.setToolTip(TEXTS[self.current_lang][key])

    def _set_object_summary(self, label, number, total):
        label.setText(TEXTS[self.current_lang]["vis_count"].format(number, total))

    def _show_coordinates(self, coordinates=None):
        for axis, label in self.coordinate_labels.items():
            value = coordinates[axis] if coordinates is not None else "—"
            text = f"{axis.upper()}  ·  {value}"
            shown = label.fontMetrics().elidedText(text, Qt.ElideRight, label.contentsRect().width())
            label.setText(shown)
            label.setToolTip(text if shown != text else "")

    def _add_placeholder(self, list_widget, key):
        """Добавляет в список служебную строку вместо файлов или объектов."""
        item = QListWidgetItem(TEXTS[self.current_lang][key])
        item.setData(PLACEHOLDER_ROLE, key)
        list_widget.addItem(item)

    def _retranslate_lists(self):
        """Переводит строки, которые уже показаны в списках."""
        texts = TEXTS[self.current_lang]
        for list_widget in (self.vehicleList, self.objectList):
            # Служебная строка всегда единственная. Имена из XML и «object»
            # одинаковы для всех языков.
            if list_widget.count() != 1:
                continue
            item = list_widget.item(0)
            key = item.data(PLACEHOLDER_ROLE)
            if key:
                item.setText(texts[key])

    def _mark_invalid(self, edit, invalid):
        """Выделяет поле с неверным значением или снимает выделение."""
        value = "true" if invalid else "false"
        if edit.property("invalid") == value:
            return
        edit.setProperty("invalid", value)
        edit.style().unpolish(edit)
        edit.style().polish(edit)

    def _show_invalid_fields(self, invalid_edits):
        """Перечисляет неверные поля и ставит курсор в первое из них."""
        texts = TEXTS[self.current_lang]
        names = [
            texts["field_matrix"].format(i)
            for i, edit in enumerate(self.matrix_edits, start=1) if edit in invalid_edits
        ]
        names += [
            label.text()
            for form in (self, self.visualization)
            for label, edit in zip(form.wheel_labels, form.wheel_edits) if edit in invalid_edits
        ]
        self._show_message(
            texts["invalid_values_text"].format("\n".join(names)))
        if invalid_edits[0] in self.visualization.wheel_edits:
            self.visSliderScroll.ensureWidgetVisible(invalid_edits[0], 0, 8)
        invalid_edits[0].setFocus()
        invalid_edits[0].selectAll()

    def _show_success(self, text):
        """Показывает короткое уведомление, которое не нужно закрывать."""
        self.statusToast.present(self, text, self._toast_timer.interval())
        self._toast_timer.start()

    def _show_message(self, text, parent=None):
        """Показывает предупреждение, которое пользователь закрывает сам."""
        self._ask(text, parent=parent)

    def _ask(self, text, accept_text=None, accept_tip=None, parent=None, *, destructive=False):
        self.statusToast.hide()
        dialog = WarningDialog(
            parent or self, TEXTS[self.current_lang], self.current_bg, text,
            accept_text, accept_tip, destructive=destructive,
        )
        try:
            return self._exec_dialog(dialog) == QDialog.Accepted
        finally:
            dialog.deleteLater()

    @staticmethod
    def _exec_dialog(dialog):
        """Затемняет только родительское окно и центрирует диалог над ним."""
        parent = dialog.parentWidget()
        # У настроек свой слой, чтобы при ответе на вопрос главное окно оставалось затемнённым.
        overlay = parent.settingsOverlay
        overlay.setGeometry(overlay.parentWidget().rect())
        overlay.show()
        overlay.raise_()
        try:
            dialog.move(parent.geometry().center() - dialog.rect().center())
            return dialog.exec()
        finally:
            overlay.hide()

    def _choose_folder(self):
        """Возвращает путь к выбранной папке или None при отмене."""
        dialog = FolderDialog(self, TEXTS[self.current_lang], self.current_bg)
        try:
            if self._exec_dialog(dialog) == QDialog.Accepted:
                return dialog.selectedFiles()[0]
            return None
        finally:
            # После закрытия освобождаем модель файлов и наблюдение за каталогами.
            dialog.deleteLater()


def _dialog_overlay(parent):
    overlay = QWidget(parent)
    overlay.setObjectName("settingsOverlay")
    overlay.setAttribute(Qt.WA_StyledBackground)
    overlay.hide()
    return overlay


def _setup_dialog(dialog, title, theme):
    dialog.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
    dialog.setAttribute(Qt.WA_TranslucentBackground)
    dialog.setWindowTitle(title)
    dialog.setProperty("theme", theme)
    layout = dialog.layout()
    layout.setContentsMargins(26, 20, 26, 24)
    layout.setSpacing(14)


def _dialog_header(dialog, title_name, close_name, close_tip, cancel_text):
    row = QHBoxLayout()
    title = QLabel(dialog.windowTitle())
    title.setObjectName(title_name)
    title.setProperty("role", "dialogTitle")
    close = QPushButton("✕")
    close.setObjectName(close_name)
    close.setProperty("role", "close")
    close.setToolTip(close_tip)
    close.setAccessibleName(cancel_text)
    close.setAutoDefault(False)
    close.clicked.connect(dialog.reject)
    row.addWidget(title)
    row.addStretch()
    row.addWidget(close)
    return row


def _prepare_dropdown(popup):
    """За скруглёнными углами списка не должно быть фона и системной тени окна."""
    # При разворачивании списка Qt временно показывает непрозрачный снимок окна.
    QApplication.setEffectEnabled(Qt.UI_AnimateCombo, False)
    popup.setWindowFlags(popup.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    popup.setAttribute(Qt.WA_TranslucentBackground)
    # Стиль Windows 11 добавляет собственную тень поверх системных настроек.
    popup.ensurePolished()
    popup.setGraphicsEffect(None)


def _apply_dialog_style(dialog, panel_name):
    """Общая рамка и размер из QSS с учётом длины переведённых подписей."""
    panel = QFrame(dialog)
    panel.setObjectName(panel_name)
    panel.setProperty("role", "dialogPanel")
    panel.lower()
    with open(resource_path("assets/styles/dialogs.qss"), encoding="utf-8") as f:
        style = f.read()
    if isinstance(dialog, QFileDialog):
        with open(resource_path("assets/styles/folder_dialog.qss"), encoding="utf-8") as f:
            style += "\n" + f.read()
    with open(resource_path("assets/styles/disabled_buttons.qss"), encoding="utf-8") as f:
        style += "\n" + f.read()
    dialog.setStyleSheet(style)
    for combo in dialog.findChildren(QComboBox):
        _prepare_dropdown(combo.view().window())
    dialog.ensurePolished()
    _add_button_shadows(dialog)
    if isinstance(dialog, WarningDialog):
        dialog.fit_message()
    if isinstance(dialog, SyntaxColorDialog):
        # Встроенная палитра Qt при показе фиксирует свой размер по sizeHint.
        # Считаем его заранее, иначе у диалога обрезается правая колонка RGB.
        dialog.picker.layout().activate()
    dialog.setFixedSize(dialog.minimumSize().expandedTo(dialog.minimumSizeHint()))
    panel.setGeometry(dialog.rect())
    return panel


class FolderIconProvider(QFileIconProvider):
    """Общие значки для адресной строки, боковой панели и списка папок."""

    def __init__(self, theme):
        super().__init__()
        monochrome = theme == "white"
        folder = "assets/icons/folder-mono.svg" if monochrome else "assets/icons/folder.svg"
        self.folder = self._icon(folder)
        self.drive = self._icon("assets/icons/folder-drive.svg")
        self.computer = self._icon(
            "assets/icons/folder-computer.svg",
            "assets/icons/folder-computer-selected.svg" if monochrome else None,
        )

    @staticmethod
    def _icon(normal, selected=None):
        # Без явного Selected Qt тонирует значок системным цветом выделения.
        icon = QIcon(resource_path(normal))
        icon.addFile(resource_path(selected or normal), QSize(), QIcon.Selected)
        return icon

    def icon(self, source):
        if source == self.IconType.Computer:
            return self.computer
        if source == self.IconType.Folder:
            return self.folder
        if source == self.IconType.Drive:
            return self.drive
        if isinstance(source, QFileInfo):
            # До загрузки содержимого Qt может передать диск как «C:» без «/».
            path = source.filePath()
            if source.isRoot() or (len(path) == 2 and path.endswith(":")):
                return self.drive
            if source.isDir() and not source.isSymLink():
                return self.folder
        return super().icon(source)


class FolderDialog(QFileDialog):
    """Выбор папки со штатной навигацией и моделью файлов Qt."""

    def __init__(self, parent, texts, theme):
        super().__init__(parent)
        self.setOption(QFileDialog.DontUseNativeDialog)
        self.setFileMode(QFileDialog.Directory)
        self.setOption(QFileDialog.ShowDirsOnly)
        _setup_dialog(self, texts["select_folder"], theme)
        self.setSizeGripEnabled(False)
        self.folder_icons = FolderIconProvider(theme)
        self.setIconProvider(self.folder_icons)

        # Оставляем родные виджеты Qt с их сигналами, историей и автодополнением.
        self._setup_layout(texts)
        self._setup_views()
        self.main_widget = _apply_dialog_style(self, "folderDialogPanel")
        self._style_disabled_icons()
        self._setup_path_suggestions()

    def _style_disabled_icons(self):
        # По умолчанию Qt обесцвечивает SVG одинаково в обеих темах.
        for button in self.findChildren(QToolButton, options=Qt.FindDirectChildrenOnly):
            normal = button.icon().pixmap(button.iconSize(), button.devicePixelRatioF())
            if normal.isNull():
                continue
            disabled = _tinted_pixmap(normal, button.palette().color(QPalette.Disabled, QPalette.ButtonText))
            icon = QIcon(normal)
            icon.addPixmap(disabled, QIcon.Disabled)
            button.setIcon(icon)

    def _setup_path_suggestions(self):
        # У автодополнения список сам является окном. Наследуем QSS диалога
        # и оставляем прозрачной только подложку под рамкой списка.
        popup = self.findChild(QLineEdit, "fileNameEdit").completer().popup()
        popup.setObjectName("pathSuggestions")
        popup.setParent(self, Qt.Popup)
        _prepare_dropdown(popup)
        popup.setAttribute(Qt.WA_NoSystemBackground, False)
        palette = popup.palette()
        palette.setColor(QPalette.Window, Qt.transparent)
        popup.setPalette(palette)

    def _setup_layout(self, texts):
        grid = self.layout()
        header = _dialog_header(
            self, "folderDialogTitle", "btnCloseFolderDialog",
            texts["tip_close"], texts["settings_cancel"],
        )

        # В режиме выбора папки у списка типов файлов нет других вариантов.
        self.findChild(QLabel, "fileTypeLabel").hide()
        self.findChild(QComboBox, "fileTypeCombo").hide()
        self.findChild(QLabel, "lookInLabel").hide()

        toolbar = self.findChild(QHBoxLayout, "hboxLayout")
        toolbar = grid.takeAt(grid.indexOf(toolbar))
        toolbar.setSpacing(6)
        location = self.findChild(QComboBox, "lookInCombo")
        toolbar.removeWidget(location)
        toolbar.insertWidget(3, location, 1)
        modes = (("listModeButton", QFileDialog.List), ("detailModeButton", QFileDialog.Detail))
        for name, mode in modes:
            button = self.findChild(QToolButton, name)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setChecked(self.viewMode() == mode)

        buttons = self.findChild(QDialogButtonBox)
        buttons.setOrientation(Qt.Horizontal)
        buttons.setLayoutDirection(Qt.RightToLeft)
        buttons.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        choose = buttons.button(QDialogButtonBox.Open)
        choose.setObjectName("btnChooseFolder")
        choose.setProperty("role", "accept")
        choose.setToolTip(texts["tip_choose_folder"])
        cancel = buttons.button(QDialogButtonBox.Cancel)
        cancel.setObjectName("btnCancelFolder")
        cancel.setToolTip(texts["tip_cancel_folder"])

        path = self.findChild(QLineEdit, "fileNameEdit")
        path.setPlaceholderText(texts["folder_path_placeholder"])
        grid.addLayout(header, 0, 0, 1, 2)
        grid.addLayout(toolbar, 1, 0, 1, 2)
        grid.addWidget(self.findChild(QSplitter, "splitter"), 2, 0, 1, 2)
        grid.setRowStretch(2, 1)
        grid.addWidget(self.findChild(QLabel, "fileNameLabel"), 3, 0)
        grid.addWidget(path, 3, 1)
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(buttons)
        grid.addLayout(footer, 4, 0, 1, 2)

    def _setup_views(self):
        splitter = self.findChild(QSplitter, "splitter")
        splitter.setChildrenCollapsible(False)
        splitter.setSizes([178, 580])

        # У всех строк один тип, размер папки Qt не показывает.
        tree = self.findChild(QTreeView, "treeView")
        tree.setColumnHidden(1, True)
        tree.setColumnHidden(2, True)
        tree.header().setStretchLastSection(False)
        tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        tree.setColumnWidth(3, 188)


class _StyledDialog(QDialog):
    """Общая компоновка настроек, фильтра и предупреждений."""

    def __init__(self, parent, texts, *, theme, title_name, title_text, close_name,
                 role="options", close_tip=None):
        super().__init__(parent)
        self.setProperty("role", role)
        self.content_layout = QVBoxLayout(self)
        _setup_dialog(self, title_text, theme)
        self.header = _dialog_header(
            self, title_name, close_name, texts["tip_close"],
            close_tip or texts["settings_cancel"],
        )
        self.content_layout.addLayout(self.header)

    @staticmethod
    def _button(name, label, tooltip, role="secondary"):
        button = QPushButton(label)
        button.setObjectName(name)
        button.setProperty("role", role)
        button.setToolTip(tooltip)
        return button

    def _section(self, name, caption=None, stretch=0, *, container=None):
        """Раздел с общей шапкой и отступами для полей или флажков."""
        panel = QFrame()
        panel.setObjectName(f"{name}Panel")
        panel.setProperty("role", "section")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(0)
        if caption:
            title = QLabel(caption)
            title.setObjectName(f"{name}Title")
            title.setProperty("role", "sectionTitle")
            layout.addWidget(title)
        fields = QWidget()
        body = QVBoxLayout(fields)
        body.setContentsMargins(12, 12, 12, 12)
        body.setSpacing(10)
        layout.addWidget(fields, 1)
        if container is not None:
            body.setContentsMargins(12, 7, 12, 7)
            body.setSpacing(6)
            container.addWidget(panel, stretch)
        else:
            self.content_layout.addWidget(panel, stretch)
        return body

    def _add_footer(self, texts, *, cancel_name, accept_name, accept_text, accept_tip, actions=()):
        row = QHBoxLayout()
        row.setSpacing(6)
        for action in actions:
            row.addWidget(action)
        row.addStretch()
        cancel = self._button(cancel_name, texts["settings_cancel"], texts["tip_discard"])
        cancel.clicked.connect(self.reject)
        accept = self._button(accept_name, accept_text, accept_tip, "accept")
        accept.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(accept)
        self.content_layout.addLayout(row)


class WarningDialog(_StyledDialog):
    """Сообщение или запрос подтверждения с безопасной кнопкой по умолчанию."""

    def __init__(self, parent, texts, theme, text, accept_text=None, accept_tip=None,
                 *, destructive=False):
        super().__init__(
            parent, texts, theme=theme, title_name="warningTitle", role="warning",
            title_text=texts["warning_title"], close_name="btnCloseWarning",
            close_tip=texts["tip_cancel_action"] if accept_text else texts["tip_dismiss"],
        )
        mark = QLabel("!")
        mark.setObjectName("warningMark")
        mark.setAlignment(Qt.AlignCenter)
        self.header.insertWidget(0, mark)
        self.header.setSpacing(10)

        body = self._section("warning")
        self.message = QTextEdit()
        self.message.setObjectName("warningText")
        self.message.setReadOnly(True)
        self.message.setFrameShape(QFrame.NoFrame)
        self.message.setPlainText(text)
        self.message.setFocusPolicy(Qt.ClickFocus)
        self.message.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body.addWidget(self.message)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        footer.addStretch()
        if accept_text:
            cancel = self._button("btnCancelWarning", texts["settings_cancel"], texts["tip_cancel_action"])
            cancel.clicked.connect(self.reject)
            footer.addWidget(cancel)
            accept = self._button("btnConfirmWarning", accept_text, accept_tip,
                                  "clear" if destructive else "accept")
            accept.setAutoDefault(False)
            default = cancel
        else:
            accept = self._button("btnDismissWarning", texts["warning_ok"], texts["tip_dismiss"], "accept")
            default = accept
        accept.clicked.connect(self.accept)
        footer.addWidget(accept)
        default.setDefault(True)
        default.setFocus()
        self.content_layout.addLayout(footer)
        self.main_widget = _apply_dialog_style(self, "warningDialogPanel")

    def fit_message(self):
        # Переносим даже длинные пути без пробелов. Для больших отчётов оставляем прокрутку.
        document = self.message.document()
        document.setDocumentMargin(0)
        document.setTextWidth(self.message.width())
        self.message.setFixedHeight(min(300, math.ceil(document.size().height())))


class SyntaxColorDialog(_StyledDialog):
    """Системная палитра Qt внутри общей рамки приложения."""

    def __init__(self, parent, texts, title, color):
        super().__init__(
            parent, texts, theme=parent.property("theme"), role="palette",
            title_name="colorTitle", title_text=title, close_name="btnCloseColor",
        )
        self.picker = QColorDialog(color, self)
        self.picker.setOptions(QColorDialog.DontUseNativeDialog | QColorDialog.NoButtons)
        self.picker.setWindowFlags(Qt.Widget)
        self.picker.setObjectName("colorPicker")
        self.picker.layout().setContentsMargins(0, 0, 0, 0)
        for field in self.picker.findChildren(QSpinBox):
            field.lineEdit().setTextMargins(7, 0, 0, 0)
        self.picker.accepted.connect(self.accept)
        self.picker.rejected.connect(self.reject)
        self._section("color").addWidget(self.picker)
        self._add_footer(
            texts, cancel_name="btnCancelColor", accept_name="btnApplyColor",
            accept_text=texts["settings_save"], accept_tip=texts["tip_pick_color"],
        )
        self.main_widget = _apply_dialog_style(self, "colorMainWidget")

    def choose(self):
        if MainWindowDesign._exec_dialog(self) == QDialog.Accepted:
            return self.picker.currentColor()
        return QColor()


class ShortcutField(QLineEdit):
    """Запись одного сочетания, включая Enter, Escape и отдельный модификатор ускорения."""

    def __init__(self, name):
        super().__init__()
        self.setObjectName(name + "Binding")
        self.setProperty("role", "binding")
        self.setFixedSize(175, 30)
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.allow_modifier = name == "boost"
        self.sequence = ""

    def assign(self, sequence):
        self.sequence = sequence
        self.setText(display_key(sequence))

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride:
            event.accept()
            return True
        if event.type() == QEvent.KeyPress and event.key() not in (Qt.Key_Tab, Qt.Key_Backtab):
            text = key_text(event)
            if text and not event.isAutoRepeat() and (self.allow_modifier or text not in MODIFIERS.values()):
                self.assign(text)
            return True
        return super().event(event)


class SettingsWindowDesign(_StyledDialog):
    """Элементы и расположение настроек приложения."""

    def __init__(self, parent, texts, theme):
        super().__init__(
            parent, texts, theme=theme, title_name="settingsTitle",
            title_text=texts["settings_title"], close_name="btnCloseSettings",
        )
        self.tabs = QTabWidget()
        self.tabs.setObjectName("settingsTabs")
        self.tabs.tabBar().setExpanding(True)
        self.tabs.tabBar().setDrawBase(False)
        self.content_layout.addWidget(self.tabs, 1)
        general = self._page(texts["settings_general"])
        interface = self._section("interface", texts["settings_interface"], container=general)
        self.combo_lang = self._add_combo(interface, "language", texts["settings_language_label"])
        self.combo_bg = self._add_combo(interface, "theme", texts["settings_theme_label"])
        self.chk_remember_folder = QCheckBox(texts["settings_remember"])
        self.chk_remember_folder.setObjectName("rememberFolderCheckBox")
        self.chk_remember_folder.setToolTip(texts["tip_remember"])
        interface.addWidget(self.chk_remember_folder)
        self.chk_confirm_save = QCheckBox(texts["settings_confirm"])
        self.chk_confirm_save.setObjectName("confirmSaveCheckBox")
        self.chk_confirm_save.setToolTip(texts["tip_confirm"])
        interface.addWidget(self.chk_confirm_save)

        storage = self._section("storage", texts["settings_storage"], container=general)
        self.chk_autosave = QCheckBox(texts["settings_autosave"])
        self.chk_autosave.setObjectName("autoBackupCheckBox")
        self.chk_autosave.setToolTip(texts["tip_autosave"])
        storage.addWidget(self.chk_autosave)
        self.combo_backup_count = self._add_combo(
            storage, "backupCount", texts["settings_backup_count_label"])
        self.combo_log_retention = self._add_combo(
            storage, "logRetention", texts["settings_log_retention_label"])

        self.btn_clear_backups = self._button(
            "btnClearBackups", texts["settings_clear_backups"], texts["tip_clear_backups"], "clear")
        self.btn_clear_logs = self._button(
            "btnClearLogs", texts["settings_clear_logs"], texts["tip_clear_logs"], "clear")
        cleanup = QHBoxLayout()
        cleanup.setSpacing(12)
        cleanup.addWidget(self.btn_clear_backups, 1)
        cleanup.addWidget(self.btn_clear_logs, 1)
        storage.addLayout(cleanup)

        self._syntax_page(texts)
        self._view_page(texts)
        self._keys_page(texts)
        diagnostics = self._page(texts["diagnostics"])
        graphics = self._section("graphics", texts["renderer"], container=diagnostics)
        self.combo_renderer = self._add_combo(graphics, "renderer", texts["render_api"])
        for mode, caption in (("auto", texts["quality_auto"]), ("cpu", "CPU"), ("vulkan", "Vulkan")):
            self.combo_renderer.addItem(caption, mode)
        description = QLabel(texts["renderer_hint"])
        description.setWordWrap(True)
        graphics.addWidget(description)
        indicators = self._section("indicators", texts["diagnostics"], container=diagnostics)
        self.chk_fps = QCheckBox(texts["show_fps"])
        self.chk_diagnostics = QCheckBox(texts["show_stats"])
        self.chk_fps.setToolTip(texts["tip_show_fps"])
        self.chk_diagnostics.setToolTip(texts["tip_show_stats"])
        indicators.addWidget(self.chk_fps)
        indicators.addWidget(self.chk_diagnostics)
        diagnostics.addStretch()
        self.btn_clear_cache = self._button(
            "btnClearCache", texts["settings_clear_cache"], texts["tip_clear_cache"])
        self._add_footer(
            texts, cancel_name="btnCancelSettings", accept_name="btnSaveSettings",
            accept_text=texts["settings_save"], accept_tip=texts["tip_save_settings"],
            actions=(self.btn_clear_cache,),
        )
        self.main_widget = _apply_dialog_style(self, "settingsMainWidget")
        self.settingsOverlay = _dialog_overlay(self)

    def _page(self, title):
        page = QWidget()
        self.tabs.addTab(page, title)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        return layout

    def _keys_page(self, texts):
        page = self._page(texts["key_tab"])
        bar = QHBoxLayout()
        self.key_hint = QLabel(texts["key_hint"])
        bar.addWidget(self.key_hint, 1)
        self.reset_keys = self._button("btnResetKeys", texts["settings_reset"], texts["tip_keys_reset"])
        bar.addWidget(self.reset_keys)
        page.addLayout(bar)
        scroll = QScrollArea()
        scroll.setObjectName("bindingScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("bindingContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 5, 0)
        self.bindings = {}
        for title, entries in (("settings_general", GENERAL), ("vis_nav", CAMERA)):
            group = self._section("binding" + title, texts[title], container=layout)
            for name, caption, _ in entries:
                row = QHBoxLayout()
                field = ShortcutField(name)
                field.setAccessibleName(texts[caption])
                self.bindings[name] = field
                row.addWidget(QLabel(texts[caption]), 1)
                row.addWidget(field)
                group.addLayout(row)
        scroll.setWidget(content)
        page.addWidget(scroll, 1)

    def _syntax_page(self, texts):
        page = self._page(texts["code_nav"])
        layout = QHBoxLayout()
        self.code_font = QSpinBox()
        self.code_font.setRange(10, 32)
        self.code_font.lineEdit().setTextMargins(11, 0, 0, 0)
        self.code_font.setSuffix(" px")
        self.code_font.setAccessibleName(texts["code_font"])
        self.chk_wrap_objects = QCheckBox(texts["wrap_objects"])
        self.chk_wrap_objects.setToolTip(texts["tip_wrap_objects"])
        layout.addWidget(QLabel(texts["code_font"]))
        layout.addWidget(self.code_font)
        layout.addStretch()
        layout.addWidget(self.chk_wrap_objects)
        page.addLayout(layout)
        palette = self._section("syntax", texts["settings_syntax"], container=page)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        self.color_buttons = {}
        for column, kind in enumerate(SYNTAX_COLORS):
            label = QLabel(texts["syntax_" + kind])
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
            button = self._button("syntax_" + kind, "#FFFFFF", texts["tip_pick_color"], "swatch")
            button.setAccessibleName(label.text())
            button.setIconSize(QSize(20, 20))
            grid.addWidget(label, 0, column)
            grid.addWidget(button, 1, column)
            grid.setColumnStretch(column, 1)
            self.color_buttons[kind] = button
        palette.addLayout(grid)
        self.reset_colors = self._button("btnResetColors", texts["settings_reset"], texts["tip_reset_colors"])
        palette.addWidget(self.reset_colors, 0, Qt.AlignRight)
        sample = self._section("syntaxPreview", texts["vis_badge"], stretch=1, container=page)
        self.syntax_preview = QPlainTextEdit()
        self.syntax_preview.setObjectName("syntaxSample")
        self.syntax_preview.setReadOnly(True)
        self.syntax_preview.setFocusPolicy(Qt.NoFocus)
        self.preview_highlighter = XmlHighlighter(self.syntax_preview.document())
        self.syntax_preview.setPlainText(
            f'<!-- {texts["syntax_comment"]} -->\n<c d="wheel_advanced_3_sus">\n'
            '    <o r="2,0,0,0,1,0,0,0,1" wheel_size="2">\n'
            '        <vp x="-1" z="-12"/>\n    </o>\n</c>')
        sample.addWidget(self.syntax_preview)
        self.code_font.valueChanged.connect(
            lambda size: self.syntax_preview.setStyleSheet(f"font-size: {size}px;"))

    def _view_page(self, texts):
        page = self._page(texts["vis_nav"])
        view = self._section("render", texts["settings_quality"], container=page)
        self.combo_quality = self._add_combo(view, "quality", texts["quality_mode"])
        self.quality_hint = QLabel()
        self.quality_hint.setWordWrap(True)
        self.quality_hint.setMinimumHeight(40)
        view.addWidget(self.quality_hint)
        row = QHBoxLayout()
        self.sensitivity = QSlider(Qt.Horizontal)
        self.sensitivity.setRange(25, 300)
        self.sensitivity.setObjectName("cameraSensitivity")
        self.sensitivity.setProperty("control", "speed")
        self.sensitivity.setAccessibleName(texts["settings_sensitivity"])
        self.sensitivity_value = QLabel()
        self.sensitivity_value.setFixedWidth(64)
        self.sensitivity_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(QLabel(texts["settings_sensitivity"]), 3)
        row.addWidget(self.sensitivity, 2)
        row.addWidget(self.sensitivity_value)
        view.addLayout(row)
        self.sensitivity.setToolTip(texts["camera_hint"])
        keyboard = QHBoxLayout()
        self.wasd_speed = QSlider(Qt.Horizontal)
        self.wasd_speed.setRange(25, 300)
        self.wasd_speed.setObjectName("wasdSpeed")
        self.wasd_speed.setProperty("control", "speed")
        self.wasd_speed.setAccessibleName(texts["wasd_speed"])
        self.wasd_value = QLabel()
        self.wasd_value.setFixedWidth(64)
        self.wasd_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        keyboard.addWidget(QLabel(texts["wasd_speed"]), 3)
        keyboard.addWidget(self.wasd_speed, 2)
        keyboard.addWidget(self.wasd_value)
        view.addLayout(keyboard)
        sliders = self._section("sliders", texts["settings_range"], container=page)
        self.slider_min = QSpinBox()
        self.slider_max = QSpinBox()
        for field in (self.slider_min, self.slider_max):
            field.lineEdit().setTextMargins(11, 0, 0, 0)
        self.slider_min.setRange(-SLIDER_LIMIT, SLIDER_LIMIT - 1)
        self.slider_max.setRange(-SLIDER_LIMIT + 1, SLIDER_LIMIT)
        self.combo_step = QComboBox()
        fields = QGridLayout()
        fields.setHorizontalSpacing(12)
        for i, (name, field) in enumerate((("slider_min", self.slider_min),
                                           ("slider_max", self.slider_max),
                                           ("slider_step", self.combo_step))):
            field.setObjectName(name)
            label = QLabel(texts[name])
            label.setBuddy(field)
            fields.addWidget(label, 0, i)
            fields.addWidget(field, 1, i)
            fields.setColumnStretch(i, 1)
        sliders.addLayout(fields)
        hint = QLabel(texts["range_hint"])
        hint.setWordWrap(True)
        sliders.addWidget(hint)
        self.reset_view = self._button("btnResetView", texts["settings_reset"], texts["tip_reset_view"])
        page.addWidget(self.reset_view, 0, Qt.AlignRight)

    @staticmethod
    def _add_combo(section, name, caption):
        row = QHBoxLayout()
        label = QLabel(caption)
        label.setObjectName(f"{name}Label")
        combo = QComboBox()
        combo.setObjectName(f"{name}ComboBox")
        label.setBuddy(combo)
        row.addWidget(label, 3)
        row.addWidget(combo, 2)
        section.addLayout(row)
        return combo


class FilterWindowDesign(_StyledDialog):
    """Элементы фильтра построек и сетки флажков."""

    COLUMNS = 4

    def __init__(self, parent, texts, marks, version_words):
        super().__init__(
            parent, texts, theme=getattr(parent, "current_bg", "gradient"), title_name="filterTitle",
            title_text=texts["filter_title"], close_name="btnCloseFilter",
        )
        summary = self._section("similarFiles")
        summary.setSpacing(6)
        self.chk_hide_similar = QCheckBox(texts["filter_remove_similar"])
        self.chk_hide_similar.setObjectName("hideSimilarCheckBox")
        summary.addWidget(self.chk_hide_similar)

        hint = QLabel(texts["filter_hint"])
        hint.setObjectName("filterHint")
        hint.setWordWrap(True)
        hint.setIndent(27)
        summary.addWidget(hint)
        self.mark_boxes = self._add_group("filterMark", texts["filter_marks_label"], marks)
        self.version_boxes = self._add_group("versionWord", texts["filter_version_label"], version_words)

        self.btn_select_all = self._button(
            "btnSelectAllWords", texts["filter_select_all"], texts["tip_select_all"])
        self.btn_clear_all = self._button(
            "btnClearAllWords", texts["filter_clear_all"], texts["tip_clear_all"])
        self._add_footer(
            texts, cancel_name="btnCancelFilter", accept_name="btnApplyFilter",
            accept_text=texts["filter_apply"], accept_tip=texts["tip_apply_filter"],
            actions=(self.btn_select_all, self.btn_clear_all),
        )
        self.main_widget = _apply_dialog_style(self, "filterDialogPanel")

    def _add_group(self, group_name, caption, words):
        """Добавляет подпись и сетку флажков. Возвращает флажки по словам."""
        rows = (len(words) + self.COLUMNS - 1) // self.COLUMNS
        section = self._section(group_name, caption, stretch=rows + 2)
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(6)
        for column in range(self.COLUMNS):
            grid.setColumnStretch(column, 1)
        boxes = {}
        for index, word in enumerate(sorted(words)):
            box = QCheckBox(word)
            box.setObjectName(f"{group_name}{word.capitalize()}CheckBox")
            grid.addWidget(box, index // self.COLUMNS, index % self.COLUMNS)
            boxes[word] = box
        section.addLayout(grid)
        return boxes
