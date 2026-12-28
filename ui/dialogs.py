"""Диалоги Qt, поля сочетаний клавиш и оформление меню."""

import math
from PySide6.QtCore import QEvent, QFileInfo, Qt, QSize
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFileIconProvider, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QSizePolicy, QSlider, QSpinBox, QSplitter, QTabWidget, QScrollArea,
    QTextEdit, QToolButton, QTreeView, QVBoxLayout, QWidget,
)
from ui.code_editor import XmlHighlighter
from core.keybindings import GENERAL, CAMERA, MODIFIERS, display_key, key_text
from core.preferences import SLIDER_LIMIT, SYNTAX_COLORS
from ui.effects import _tinted_pixmap, _add_button_shadows
from core.resources import resource_path


def exec_dialog(dialog):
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
        if exec_dialog(self) == QDialog.Accepted:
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
    """Элементы фильтра транспорта и сетки флажков."""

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
