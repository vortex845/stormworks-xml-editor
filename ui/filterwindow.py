from core.locales import TEXTS
from ui.dialogs import FilterWindowDesign


class FilterWindow(FilterWindowDesign):
    """Состояние фильтра похожих файлов транспорта и выбор слов для сравнения."""

    def __init__(self, parent, current_lang, hide_similar,
                 marks, version_words, chosen_marks, chosen_version_words):
        super().__init__(parent, TEXTS[current_lang], marks, version_words)
        self.chk_hide_similar.setChecked(hide_similar)
        for word, box in self.mark_boxes.items():
            box.setChecked(word in chosen_marks)
        for word, box in self.version_boxes.items():
            box.setChecked(word in chosen_version_words)

        self.btn_select_all.clicked.connect(lambda: self._check_all(True))
        self.btn_clear_all.clicked.connect(lambda: self._check_all(False))

    def _check_all(self, checked):
        for box in list(self.mark_boxes.values()) + list(self.version_boxes.values()):
            box.setChecked(checked)

    def get_hide_similar(self):
        return self.chk_hide_similar.isChecked()

    def get_marks(self):
        """Отмеченные пометки в конце названия."""
        return frozenset(word for word, box in self.mark_boxes.items() if box.isChecked())

    def get_version_words(self):
        """Отмеченные слова перед номером версии."""
        return frozenset(word for word, box in self.version_boxes.items() if box.isChecked())
