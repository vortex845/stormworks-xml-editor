"""Главное окно, навигация, темы и локализация."""

import logging
import os
from html import escape
from PySide6.QtCore import QEasingCurve, QLibraryInfo, QPoint, QPropertyAnimation, Qt, QTimer, QTranslator
from PySide6.QtGui import QColor, QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QGraphicsColorizeEffect, QHBoxLayout, QLabel,
    QListWidgetItem, QMainWindow, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)
from ui.code_editor import CodeTab
from core.locales import TEXTS
from core.keybindings import GENERAL, CAMERA, KeyRouter, display_key, shortcut_texts
from rendering.visualization import VisualizationTab
from ui.effects import (
    LoadingPanel, ToolTipSizeFilter, _add_shadow, _tinted_pixmap, _add_button_shadows, GlassToast,
    WindowShadow,
)
from core.resources import resource_path
from ui.dialogs import _dialog_overlay, exec_dialog, WarningDialog, FolderDialog


# Роль элемента списка, в которой лежит ключ перевода служебной строки,
# например "(объекты не найдены)". По нему строка переводится при смене языка.
PLACEHOLDER_ROLE = Qt.UserRole + 1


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
            return exec_dialog(dialog) == QDialog.Accepted
        finally:
            dialog.deleteLater()

    def _choose_folder(self):
        """Возвращает путь к выбранной папке или None при отмене."""
        dialog = FolderDialog(self, TEXTS[self.current_lang], self.current_bg)
        try:
            if exec_dialog(dialog) == QDialog.Accepted:
                return dialog.selectedFiles()[0]
            return None
        finally:
            # После закрытия освобождаем модель файлов и наблюдение за каталогами.
            dialog.deleteLater()


