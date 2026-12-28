from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QPushButton
from core.keybindings import DEFAULT_KEYS

from core.locales import TEXTS
from core.preferences import EditorPreferences, QUALITY_MODES, SLIDER_DIVISIONS, SYNTAX_COLORS
from ui.dialogs import SettingsWindowDesign, SyntaxColorDialog


class SettingsWindow(SettingsWindowDesign):
    """Заполняет настройки и передаёт главному окну выбор пользователя."""

    def __init__(self, parent=None, current_lang="en", autosave_enabled=True,
                 current_bg="gradient", current_backup_count=3,
                 current_log_retention_weeks=1, *, preferences=None, use_vulkan=None):
        texts = TEXTS[current_lang]
        super().__init__(parent, texts, current_bg)
        self.texts = texts
        preferences = preferences or EditorPreferences()

        self.lang_codes = list(TEXTS)
        for code, lang_texts in TEXTS.items():
            self.combo_lang.addItem(lang_texts.get("_language_name", code.upper()))
        self.combo_lang.setCurrentIndex(self.lang_codes.index(current_lang))

        # Сохраняем прежние коды тем для совместимости с настройками.
        self.combo_bg.addItem(texts["theme_beige"], "gradient")
        self.combo_bg.addItem(texts["theme_bw"], "white")
        self.combo_bg.setCurrentIndex(max(0, self.combo_bg.findData(current_bg)))

        self.combo_backup_count.addItems([str(count) for count in range(3, 11)])
        self.combo_backup_count.setCurrentIndex(max(3, min(10, int(current_backup_count))) - 3)
        self.combo_log_retention.addItems([
            texts["settings_log_retention_1_week"],
            texts["settings_log_retention_2_weeks"],
            texts["settings_log_retention_3_weeks"],
            texts["settings_log_retention_4_weeks"],
        ])
        self.combo_log_retention.setCurrentIndex(
            max(1, min(4, int(current_log_retention_weeks))) - 1
        )
        self.chk_autosave.setChecked(autosave_enabled)
        self.chk_remember_folder.setChecked(preferences.remember_folder)
        self.chk_confirm_save.setChecked(preferences.confirm_save)
        self.code_font.setValue(preferences.code_font)
        self.chk_wrap_objects.setChecked(preferences.wrap_objects)
        self.combo_renderer.setCurrentIndex(self.combo_renderer.findData(preferences.renderer))
        self.chk_fps.setChecked(preferences.show_fps)
        self.chk_diagnostics.setChecked(preferences.diagnostics)
        self.wasd_speed.valueChanged.connect(lambda value: self.wasd_value.setText(f"{value} %"))
        for mode in QUALITY_MODES:
            self.combo_quality.addItem(texts["quality_" + mode], mode)
        self._cpu_quality = preferences.quality
        self._use_vulkan = use_vulkan
        self.combo_quality.currentIndexChanged.connect(self._show_quality_hint)
        self.combo_renderer.currentIndexChanged.connect(self._sync_quality)
        self._sync_quality()
        self.sensitivity.valueChanged.connect(
            lambda value: self.sensitivity_value.setText(f"{value} %"))
        for divisions in SLIDER_DIVISIONS:
            self.combo_step.addItem(f"{1 / divisions:g}", divisions)
        self.slider_min.valueChanged.connect(lambda value: self.slider_max.setMinimum(value + 1))
        self._set_view(preferences)
        self.reset_view.clicked.connect(lambda: self._set_view(EditorPreferences()))
        for kind, button in self.color_buttons.items():
            button.clicked.connect(lambda checked=False, k=kind: self._pick_color(k))
        self._set_colors(preferences.syntax_colors)
        self.reset_colors.clicked.connect(lambda: self._set_colors(SYNTAX_COLORS))
        self._set_keys(preferences.keys)
        for field in self.bindings.values():
            field.textChanged.connect(self._validate_keys)
        self.reset_keys.clicked.connect(lambda: self._set_keys(DEFAULT_KEYS))

    def _set_keys(self, keys):
        for name, field in self.bindings.items():
            field.assign(keys[name])
        self._validate_keys()

    def _validate_keys(self):
        keys = [field.sequence for field in self.bindings.values()]
        valid = len(set(keys)) == len(keys)
        for field in self.bindings.values():
            conflict = keys.count(field.sequence) > 1
            if field.property("conflict") != conflict:
                field.setProperty("conflict", conflict)
                field.style().polish(field)
        self.findChild(QPushButton, "btnSaveSettings").setEnabled(valid)
        self.key_hint.setText(self.texts["key_hint" if valid else "key_conflict"])
        return valid

    def accept(self):
        if self._validate_keys():
            super().accept()

    def _sync_quality(self):
        """Показываем фиксированное качество GPU, сохраняя выбор для CPU."""
        renderer = self.combo_renderer.currentData()
        gpu = self._use_vulkan(renderer) if self._use_vulkan else renderer != "cpu"
        self.combo_quality.setEnabled(not gpu)
        mode = "high" if gpu else self._cpu_quality
        self.combo_quality.setCurrentIndex(self.combo_quality.findData(mode))
        self._show_quality_hint()

    def _show_quality_hint(self):
        if self.combo_quality.isEnabledTo(self):
            self._cpu_quality = self.combo_quality.currentData()
            self.quality_hint.setText(self.texts["quality_hint_" + self._cpu_quality])
        else:
            self.quality_hint.setText(self.texts["quality_hint_gpu"])

    def _set_view(self, preferences):
        if self.combo_quality.isEnabledTo(self):
            self.combo_quality.setCurrentIndex(self.combo_quality.findData(preferences.quality))
        self.sensitivity.setValue(preferences.sensitivity)
        self.sensitivity_value.setText(f"{preferences.sensitivity} %")
        self.wasd_speed.setValue(preferences.wasd_speed)
        self.wasd_value.setText(f"{preferences.wasd_speed} %")
        self.slider_min.setValue(preferences.slider_min)
        self.slider_max.setMinimum(preferences.slider_min + 1)
        self.slider_max.setValue(preferences.slider_max)
        self.combo_step.setCurrentIndex(self.combo_step.findData(preferences.divisions))

    def _pick_color(self, kind):
        dialog = SyntaxColorDialog(
            self, self.texts, self.texts["syntax_" + kind], QColor(self.colors[kind]))
        try:
            color = dialog.choose()
            if color.isValid():
                self._set_colors({**self.colors, kind: color.name().upper()})
        finally:
            dialog.deleteLater()

    def _set_colors(self, colors):
        self.colors = colors.copy()
        for kind, button in self.color_buttons.items():
            swatch = QPixmap(20, 20)
            swatch.fill(QColor(colors[kind]))
            button.setIcon(QIcon(swatch))
            button.setText(colors[kind])
        self.preview_highlighter.set_colors(colors)
        self.preview_highlighter.rehighlight()

    def get_preferences(self):
        return EditorPreferences(
            keys={k: f.sequence for k, f in self.bindings.items()},
            remember_folder=self.chk_remember_folder.isChecked(),
            confirm_save=self.chk_confirm_save.isChecked(),
            syntax_colors=self.colors.copy(),
            quality=self._cpu_quality,
            sensitivity=self.sensitivity.value(),
            wasd_speed=self.wasd_speed.value(),
            code_font=self.code_font.value(),
            wrap_objects=self.chk_wrap_objects.isChecked(),
            renderer=self.combo_renderer.currentData(),
            show_fps=self.chk_fps.isChecked(),
            diagnostics=self.chk_diagnostics.isChecked(),
            slider_min=self.slider_min.value(),
            slider_max=self.slider_max.value(),
            divisions=self.combo_step.currentData(),
        )

    def reject(self):
        if self.isEnabled():
            super().reject()

    def get_selected_lang_code(self):
        return self.lang_codes[self.combo_lang.currentIndex()]

    def get_backup_count(self):
        """Возвращает выбранное количество резервных копий (от 3 до 10)."""
        return int(self.combo_backup_count.currentText())

    def get_log_retention_weeks(self):
        """Возвращает срок хранения логов в неделях (от 1 до 4)."""
        return self.combo_log_retention.currentIndex() + 1
