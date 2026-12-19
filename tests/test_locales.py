"""Переводы: у всех языков одинаковый набор текстов."""
import os
import string
import unittest

from common import ROOT, TEXTS
from PySide6.QtCore import QLibraryInfo


def placeholders(text):
    return sorted(field for _, field, _, _ in string.Formatter().parse(text) if field is not None)


class LocalesTest(unittest.TestCase):
    def test_languages(self):
        """Список языков"""
        self.assertEqual(list(TEXTS), ["ru", "en", "de", "es", "fr", "ja", "zh_CN", "zh_TW"])

    def test_same_keys(self):
        """Совпадение ключей переводов"""
        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                self.assertEqual(set(texts), set(TEXTS["en"]))

    def test_texts_are_filled_and_have_same_placeholders(self):
        """Полнота переводов и подстановки"""
        for code, texts in TEXTS.items():
            for key, text in texts.items():
                with self.subTest(language=code, key=key):
                    self.assertTrue(text.strip())
                    self.assertEqual(placeholders(text), placeholders(TEXTS["en"][key]))

    def test_hint_names_the_real_button(self):
        """Название кнопки в подсказке"""
        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                self.assertIn(texts["restore_backup_btn"], texts["open_failed_hint"])

    def test_qt_has_translations(self):
        """Из них берутся надписи окна выбора папки."""
        folder = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
        for code in TEXTS:
            with self.subTest(language=code):
                self.assertTrue(os.path.exists(os.path.join(folder, f"qtbase_{code}.qm")))

    def test_installer_languages(self):
        """Мастер установки передаёт редактору его коды языков и переводит обе галочки."""
        script = (ROOT / "build_tools/installer.iss").read_text(encoding="utf-8-sig")
        languages = {line.split('"')[1] for line in script.splitlines()
                     if line.startswith("Name: ") and "MessagesFile:" in line}
        self.assertEqual(languages, set(TEXTS))
        for code in languages:
            for key in ("WelcomeLabel1", "WelcomeLabel2", "DesktopLink", "MenuLink"):
                with self.subTest(language=code, message=key):
                    self.assertRegex(script, rf"(?m)^{code}\.{key}=\S.+$")


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
