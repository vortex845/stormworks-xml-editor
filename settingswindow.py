from locales import TEXTS
from ui_design import SettingsWindowDesign


class SettingsWindow(SettingsWindowDesign):
    """Заполняет настройки и передаёт главному окну выбор пользователя."""

    def __init__(self, parent=None, current_lang="en", autosave_enabled=True,
                 current_bg="gradient", current_backup_count=3,
                 current_log_retention_weeks=1):
        texts = TEXTS[current_lang]
        super().__init__(parent, texts, current_bg)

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

    def get_selected_lang_code(self):
        return self.lang_codes[self.combo_lang.currentIndex()]

    def get_backup_count(self):
        """Возвращает выбранное количество резервных копий (от 3 до 10)."""
        return int(self.combo_backup_count.currentText())

    def get_log_retention_weeks(self):
        """Возвращает срок хранения логов в неделях (от 1 до 4)."""
        return self.combo_log_retention.currentIndex() + 1
