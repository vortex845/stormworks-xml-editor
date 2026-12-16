"""Оформление главного окна, диалогов и общих элементов интерфейса."""

import logging
import math
import os
import sys

from PySide6.QtCore import (
    QEasingCurve, QEvent, QFileInfo, QLibraryInfo, QObject, QPoint, QPropertyAnimation, Qt,
    QPointF, QRect, QRectF, QSize, QTimer, QTranslator, QVariantAnimation,
)
from PySide6.QtGui import (
    QColor, QFontDatabase, QIcon, QKeySequence, QPainter,
    QPainterPath, QPalette, QPen, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFileIconProvider, QFrame, QGraphicsColorizeEffect, QGraphicsDropShadowEffect, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidgetItem, QMainWindow,
    QPushButton, QSizePolicy, QSplitter, QTextEdit, QToolButton, QTreeView,
    QVBoxLayout, QWidget,
)

from code_editor import CodeTab
from locales import TEXTS
from visualization import VisualizationTab


def resource_path(relative_path):
    """Путь к ресурсам при запуске из исходников и в сборке PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative_path)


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
        self.backdrop = window.windowBackground.grab(area).scaled(
            self.size() / 9, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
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
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        rect = QRectF(self.rect())
        glass = QPainterPath()
        glass.addRoundedRect(rect, 8, 8)
        painter.setOpacity(self.opacity)
        painter.setClipPath(glass)
        painter.drawPixmap(self.rect(), self.backdrop)
        painter.setClipping(False)
        y = rect.center().y()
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


class ShadowContainer(QWidget):
    def __init__(self, inner_widget, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.addWidget(inner_widget)

        _add_shadow(inner_widget, blur=25, offset=5, opacity=150)


# Роль элемента списка, в которой лежит ключ перевода служебной строки,
# например "(объекты не найдены)". По нему строка переводится при смене языка.
PLACEHOLDER_ROLE = Qt.UserRole + 1


class MainWindowDesign(QMainWindow):
    """Дополняет форму из Qt Designer и управляет отображением её элементов."""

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
        for search in (self.vehicleSearchEdit, self.visualization.search, self.code_editor.search):
            search.setToolTip("Ctrl+F")
        # Отдельный слой для обесцвечивания значков. Так Qt не затемняет
        # скруглённые углы панели и не заменяет эффекты самих кнопок.
        self.navigationIcons = QWidget(self.navigationBar)
        self.navigationIcons.setLayout(self.navigationLayout)
        layout = QVBoxLayout(self.navigationBar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.navigationIcons)
        _add_button_shadows(self)

        self.mainTabs.tabBar().hide()
        self.mainTabs.setCurrentWidget(self.homeTab)
        self.mainTabs.currentChanged.connect(self.on_tab_changed)
        self.on_tab_changed(self.mainTabs.currentIndex())
        for view in (self.vehicleList, self.objectList):
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            view.setTextElideMode(Qt.ElideRight)

        self.btnInfo.clicked.connect(self.toggle_btnInfo)
        self.btnClose.clicked.connect(self.close)
        self.btnMinimize.clicked.connect(self.showMinimized)
        self.btnHome.clicked.connect(lambda: self._show_tab(self.homeTab))
        self.btnEdit.clicked.connect(lambda: self._show_tab(self.editTab))
        self.btnHomeEdit.clicked.connect(self.btnEdit.click)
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
        _add_shadow(self.windowRoot, blur=14, offset=3, opacity=90, color=(40, 32, 24))

    def _setup_overlays(self):
        self.overlay = QWidget(self.workspace)
        self.overlay.setObjectName("overlay")
        self.overlay.setAttribute(Qt.WA_StyledBackground, True)
        self.overlay.hide()
        self.overlay.raise_()
        self.overlay.mousePressEvent = self.overlay_clicked

        self.panelContainer = ShadowContainer(
            self.infoPanel, self.windowRoot)
        self.panelContainer.move(self.contentsRect().width(), 0)
        self.panelContainer.raise_()

        self.anim = QPropertyAnimation(self.panelContainer, b"pos")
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

        self.visualization.apply_theme(monochrome)
        for widget in (self.navigationIcons, self.homeArt):
            if monochrome:
                effect = QGraphicsColorizeEffect(widget)
                effect.setColor(Qt.black)
                widget.setGraphicsEffect(effect)
            else:
                widget.setGraphicsEffect(None)

        repo = "https://github.com/vortex845/stormworks-xml-editor"
        links = (
            ("GitHub", repo),
            ("Stormworks Wiki", "https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki"),
            ("SRS", repo + "/blob/main/SRS.md"),
            ("StRS", repo + "/blob/main/StRS.md"),
        )
        color = "#111111" if monochrome else "#276348"
        self.infoLinks.setText("<br>".join(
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

        # Одна таблица для подсказок на главной и самих сочетаний клавиш.
        actions = (
            ("open_btn", "openFolder", "Ctrl+O", self.btnOpenFolder.click),
            ("search_nav", "searchVehicles", "Ctrl+F", self._focus_search),
            ("savematrix_btn", "save", "Ctrl+S", self._save_from_keyboard),
            ("home_nav", "home", "Ctrl+1", self.btnHome.click),
            ("edit_nav", "editor", "Ctrl+2", self.btnEdit.click),
            ("settings_title", "settings", "Ctrl+,", self.btnSettings.click),
            ("info_title", "guide", "F1", self.btnInfo.click),
        )
        for row, (key, name, keys, action) in enumerate(actions):
            label = QLabel()
            label.setObjectName(f"{name}ShortcutLabel")
            self.homeLabels[key] = label
            badge = QLabel(keys)
            badge.setObjectName(f"{name}KeyBadge")
            badge.setProperty("role", "keyBadge")
            badge.setAlignment(Qt.AlignCenter)
            self.keysLayout.addWidget(label, row, 0)
            self.keysLayout.addWidget(badge, row, 1, Qt.AlignRight)
            QShortcut(QKeySequence(keys), self, action)
        QShortcut(QKeySequence("Esc"), self, self._close_guide)

    def _close_guide(self):
        if not self.overlay.isHidden():
            self.toggle_btnInfo()

    def _show_tab(self, tab):
        self._close_guide()
        self.mainTabs.setCurrentWidget(tab)

    def _focus_search(self):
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
        if self.overlay.isVisible():
            return
        if self.mainTabs.currentWidget() is self.codeTab:
            self.code_editor.save()
        elif self.mainTabs.currentWidget() is self.editTab:
            self.btnSaveMatrix.click()

    def overlay_clicked(self, event):
        """Закрывает панель информации при клике на затемнение."""
        if event.button() == Qt.LeftButton:
            self.toggle_btnInfo()

    def on_tab_changed(self, index):
        """Меняет фон при переключении вкладок."""
        is_edit = self.mainTabs.widget(index) is self.editTab
        if self.mainTabs.widget(index) is self.codeTab:
            self.code_editor.refresh()
        elif self.mainTabs.widget(index) is self.visTab:
            self.visualization.refresh()
        self.windowBackground.setProperty(
            "editMode", "true" if is_edit else "false")
        self.windowBackground.style().unpolish(self.windowBackground)
        self.windowBackground.style().polish(self.windowBackground)

    def _update_guide_tooltip(self):
        key = "tip_show_guide" if self.overlay.isHidden() else "tip_hide_guide"
        self.btnInfo.setToolTip(TEXTS[self.current_lang][key])

    def toggle_btnInfo(self):
        """Показывает/скрывает панель информации."""
        self.anim.stop()
        target_x = self.windowRoot.width()
        if self.overlay.isHidden():
            # Выравниваем руководство по боковой панели при любой высоте заголовка.
            margins = self.panelContainer.layout().contentsMargins()
            top = self.navigationBar.mapTo(self.windowRoot, QPoint()).y() - margins.top()
            height = self.navigationBar.height() + margins.top() + margins.bottom()
            self.panelContainer.setGeometry(self.panelContainer.x(), top, self.infoPanel.width(), height)
            target_x -= self.infoPanel.width() - 10
            self.overlay.setGeometry(self.workspace.rect())
            self.overlay.show()
            self.overlay.raise_()
            self.panelContainer.raise_()
            self.navigationBar.raise_()
        else:
            self.overlay.hide()
        self.anim.setStartValue(self.panelContainer.pos())
        self.anim.setEndValue(QPoint(target_x, self.panelContainer.y()))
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
            new_pos = event.globalPosition().toPoint() - self._drag_pos
            screen = QApplication.primaryScreen().availableGeometry()
            # К краю экрана прижимаем саму форму, а не прозрачное поле тени.
            form = self.contentsRect()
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
        texts = TEXTS[self.current_lang]

        self.btnOpenFolder.setText(texts["open_btn"])
        self.btnOpenFolder.setStyleSheet(
            f"font-size: {texts['open_btn_size']};")
        self.btnSaveMatrix.setText(texts["savematrix_btn"])
        self.btnSaveMatrix.setStyleSheet(
            f"font-size: {texts['savematrix_btn_size']};")
        self.btnRestoreBackup.setText(texts["restore_backup_btn"])

        self.btnMinimize.setToolTip(texts["tip_minimize"])
        self.btnClose.setToolTip(texts["tip_close"])
        self.btnHome.setToolTip(texts["tip_home"])
        self.btnEdit.setToolTip(texts["tip_edit"])
        self.visualization.translate(texts)
        self.code_editor.translate(texts)
        self.btnSettings.setToolTip(texts["tip_settings"])
        self.btnOpenFolder.setToolTip(texts["tip_open_folder"])
        self.btnClearFolder.setToolTip(texts["tip_clear_folder"])
        self.btnClearFolder.setAccessibleName(texts["tip_clear_folder"])
        self.btnFilter.setToolTip(texts["tip_filter"])
        self.btnRestoreBackup.setToolTip(texts["tip_restore"])
        self._update_guide_tooltip()

        self.guideTitle.setText(texts["info_title"])
        self.guideText.setText("\n\n".join((
            texts["tip_open_folder"] + " (Ctrl+O)",
            texts["step_select"], texts["step_save"], texts["guide_fields"],
            texts["guide_backup"].format(texts["restore_backup_btn"]),
        )))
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
        locked = self.code_editor.modified or self.preview_only
        self.btnSaveMatrix.setEnabled(selected and not locked)
        key = "tip_save" if selected else "tip_select_object"
        if self.preview_only:
            key = "tip_vis_read_only"
        elif locked:
            key = "tip_code_pending"
        self.btnSaveMatrix.setToolTip(TEXTS[self.current_lang][key])

    def _set_object_summary(self, label, number, total, body_id):
        text = TEXTS[self.current_lang]["vis_count"].format(number, total)
        if body_id:
            text += f"   ·   ID {body_id}"
        shown = label.fontMetrics().elidedText(text, Qt.ElideRight, label.contentsRect().width())
        label.setText(shown)
        label.setToolTip(text)

    def _show_coordinates(self, coordinates=None):
        for axis, label in self.coordinate_labels.items():
            value = coordinates[axis] if coordinates is not None else "—"
            text = f"{axis.upper()}: {value}"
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
            for label, edit in zip(self.wheel_labels, self.wheel_edits) if edit in invalid_edits
        ]
        self._show_message(
            texts["invalid_values_text"].format("\n".join(names)))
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

    def _exec_dialog(self, dialog):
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
            disabled = normal.copy()
            painter = QPainter(disabled)
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            painter.fillRect(disabled.rect(), button.palette().color(QPalette.Disabled, QPalette.ButtonText))
            painter.end()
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
            texts["tip_cancel_folder"], texts["settings_cancel"],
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
            self, title_name, close_name, close_tip or texts["tip_discard"],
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

    def _section(self, name, caption=None, stretch=0):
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


class SettingsWindowDesign(_StyledDialog):
    """Элементы и расположение настроек приложения."""

    def __init__(self, parent, texts, theme):
        super().__init__(
            parent, texts, theme=theme, title_name="settingsTitle",
            title_text=texts["settings_title"], close_name="btnCloseSettings",
        )
        interface = self._section("interface", texts["settings_interface"], stretch=2)
        self.combo_lang = self._add_combo(interface, "language", texts["settings_language_label"])
        self.combo_bg = self._add_combo(interface, "theme", texts["settings_theme_label"])

        storage = self._section("storage", texts["settings_storage"], stretch=3)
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

        self._add_footer(
            texts, cancel_name="btnCancelSettings", accept_name="btnSaveSettings",
            accept_text=texts["settings_save"], accept_tip=texts["tip_save_settings"],
        )
        self.main_widget = _apply_dialog_style(self, "settingsMainWidget")
        self.settingsOverlay = _dialog_overlay(self)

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
