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
        """Приложение поддерживает все восемь языков в заданном порядке"""
        self.assertEqual(list(TEXTS), ["ru", "en", "de", "es", "fr", "ja", "zh_CN", "zh_TW"])

    def test_same_keys(self):
        """Во всех восьми языках есть один и тот же набор надписей"""
        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                self.assertEqual(set(texts), set(TEXTS["en"]))

    def test_texts_are_filled_and_have_same_placeholders(self):
        """Переводы заполнены, а места для подстановки значений совпадают"""
        for code, texts in TEXTS.items():
            for key, text in texts.items():
                with self.subTest(language=code, key=key):
                    self.assertTrue(text.strip())
                    self.assertEqual(placeholders(text), placeholders(TEXTS["en"][key]))

    def test_hint_names_the_real_button(self):
        """При ошибке открытия файла подсказка называет кнопку восстановления на выбранном языке"""
        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                self.assertIn(texts["restore_backup_btn"], texts["open_failed_hint"])

    def test_qt_has_translations(self):
        """Для окна выбора папки Qt доступны переводы на все языки приложения"""
        folder = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
        for code in TEXTS:
            with self.subTest(language=code):
                self.assertTrue(os.path.exists(os.path.join(folder, f"qtbase_{code}.qm")))

    def test_installer_languages(self):
        """Установщик и редактор используют одни коды языков, переведены приветствие и оба ярлыка"""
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
