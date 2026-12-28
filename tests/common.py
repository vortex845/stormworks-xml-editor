"""Общая подготовка тестов.

Окна создаются настоящие, но не показываются на экране. Настройки, журналы и
файлы транспорта лежат во временной папке, данные пользователя тесты не трогают.
"""
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent

# Должно быть задано до импорта Qt
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt" and os.environ["QT_QPA_PLATFORM"] in ("offscreen", "minimal"):
    # FreeType не читает часть системных шрифтов Windows. Используем шрифты проекта.
    os.environ.setdefault("QT_QPA_FONTDIR", str(ROOT / "assets" / "fonts"))
# В форме и стилях пути к изображениям указаны от корня проекта
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

import PySide6  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6 import QtUiTools  # noqa: E402
from PySide6.QtCore import QEvent, QSettings, Qt, QtMsgType, qFormatLogMessage, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QFileDialog, QMainWindow, QPushButton,
)


def load_ui_type(ui_file):
    """Замена loadUiType, которая не зависит от установки Python.

    Настоящая функция ищет pyside6-uic в папке Scripts и, если не находит,
    возвращает None. Сама программа uic всегда лежит внутри пакета PySide6.
    """
    uic = Path(PySide6.__file__).parent / ("uic.exe" if os.name == "nt" else "libexec/uic")
    result = subprocess.run([str(uic), "-g", "python", ui_file], check=True, capture_output=True)
    namespace = {}
    exec(result.stdout.decode("utf-8"), namespace)
    return namespace["Ui_MainWindow"], QMainWindow


_HEADLESS_WARNINGS = {
    "This plugin does not support propagateSizeHints()",
    "This plugin does not support raise()",
    "This plugin does not support grabbing the keyboard",
}


def _qt_test_message(kind, context, message):
    """Внеэкранный плагин не управляет окнами ОС. Остальную диагностику сохраняем."""
    if kind == QtMsgType.QtWarningMsg and message in _HEADLESS_WARNINGS:
        return
    if _previous_qt_handler is not None:
        _previous_qt_handler(kind, context, message)
    else:
        print(qFormatLogMessage(kind, context, message), file=sys.stderr, flush=True)


app = QApplication.instance() or QApplication([])
_previous_qt_handler = None
if app.platformName() in ("offscreen", "minimal"):
    _previous_qt_handler = qInstallMessageHandler(_qt_test_message)
    if os.name == "nt":
        # XML-редактор рассчитывает номер столбца по ширине моноширинного символа.
        for font in Path(os.environ["WINDIR"], "Fonts").glob("consola*.ttf"):
            QFontDatabase.addApplicationFont(str(font))

with mock.patch.object(QtUiTools, "loadUiType", load_ui_type):
    import mainwindow  # noqa: E402
from ui import settingswindow  # noqa: E402
from ui import dialogs, ui_design  # noqa: E402
from core.locales import TEXTS  # noqa: E402

# Если assets вложена дважды (assets/assets), окно всё равно можно проверить.
# На саму вложенность указывает тест test_resources_are_in_place.
RESOURCES = ROOT if (ROOT / "assets/styles/main.qss").exists() else ROOT / "assets"
os.chdir(RESOURCES)
dialogs.resource_path = ui_design.resource_path = lambda path: str(RESOURCES / path)

IDENTITY = "1,0,0,0,1,0,0,0,1"

# Файл транспорта со всеми видами объектов. Комментарий, CRLF, одинарные кавычки и
# перенос строки внутри атрибута нужны, чтобы заметить лишние изменения в файле.
VEHICLE = (
    b'<?xml version="1.0" encoding="UTF-8"?>\r\n'
    b"<!-- comment --><vehicle data_version='3'>\r\n"
    b'\t<c d="wheel"><o r="1,0,0,0,-4.37E-08,1,0,-1,0" wheel_size=\'2\' stiffness_factor="0.5">'
    b'<vp x="-1"/></o></c>\r\n'
    b'\t<c d="door"><o sc="1"/></c>\r\n'
    b'\t<c><o r="0,0,1,0,1,0,-1,0,0"><vp x="3" z="-2"/></o></c>\r\n'
    b'\t<c><o r="1,0,0,0,1,0,0,0,1" sc="6"/></c>\r\n'
    b'\t<c d="lua"><o script="-- note\nx = 1"/></c>\r\n'
    b"</vehicle>\r\n"
)


class TempFolderTestCase(unittest.TestCase):
    """Тест с временной папкой и временным местом для журналов."""

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="sw_xml_test_"))
        self.addCleanup(shutil.rmtree, self.temp, ignore_errors=True)

        # Папка logs создаётся рядом с mainwindow.py, поэтому подменяем его путь
        self.logs = self.temp / "program" / "logs"
        self.logs.parent.mkdir()
        self.patch(mainwindow, "__file__", str(self.logs.parent / "mainwindow.py"))

        root_logger = logging.getLogger()
        self.addCleanup(setattr, root_logger, "handlers", root_logger.handlers[:])
        self.addCleanup(self.close_log_files)
        root_logger.handlers = [logging.NullHandler()]

    @staticmethod
    def close_log_files():
        for handler in logging.getLogger().handlers[:]:
            handler.close()

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)


class WindowTestCase(TempFolderTestCase):
    """Тест с настоящим главным окном и открытой папкой транспорта."""

    language = "ru"

    def setUp(self):
        super().setUp()
        self.texts = TEXTS[self.language]
        self.folder = self.temp / "vehicles"
        self.folder.mkdir()

        # Окна сообщений не показываем: запоминаем текст и нажимаем кнопку
        self.messages = []
        self.accept_question = False
        self.patch(dialogs.WarningDialog, "exec", lambda box: self.answer_message(box))

        self.settings_path = str(self.temp / "settings.ini")
        self.settings = QSettings(self.settings_path, QSettings.IniFormat)
        self.settings.setValue("language", self.language)
        self.window = self.create_window()

    def create_window(self, settings=None):
        window = mainwindow.MainWindow(app_settings=settings or self.settings)
        self.addCleanup(self.delete_window, window)
        return window

    @staticmethod
    def delete_window(window):
        # Удаляем сразу: накопившиеся окна замедляют следующие тесты
        window.close()
        window.deleteLater()
        app.sendPostedEvents(window, QEvent.DeferredDelete)

    def answer_message(self, box):
        self.messages.append(box.message.toPlainText())
        confirm = box.findChild(QPushButton, "btnConfirmWarning")
        if confirm:
            button = confirm if self.accept_question else box.findChild(QPushButton, "btnCancelWarning")
        else:
            button = box.findChild(QPushButton, "btnDismissWarning")
        button.click()
        return box.result()

    # --- Файлы

    def write(self, name, data=VEHICLE):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def backups(self, name="ship.xml"):
        return sorted(p.name[len(name) + 1:] for p in self.folder.glob(name + ".*"))

    # --- Действия пользователя

    def wait_tasks(self):
        """Ждём сигналы настоящего пула, включая задачи, запущенные из обработчиков."""
        until = time.monotonic() + 10
        while self.window.tasks.busy() and time.monotonic() < until:
            QTest.qWait(5)
        self.assertFalse(self.window.tasks.busy(), "Не завершились фоновые операции")

    def open_folder(self, folder=None, accepted=True):
        result = QFileDialog.Accepted if accepted else QFileDialog.Rejected
        with mock.patch.object(QFileDialog, "exec", lambda _self: result), \
                mock.patch.object(QFileDialog, "selectedFiles", lambda _self: [str(folder or self.folder)]):
            self.window.open_folder_and_load_xml()
            self.wait_tasks()

    def open_vehicle(self, data=VEHICLE, name="ship.xml", target=None):
        """Сохраняет файл транспорта в папке, открывает его и при необходимости выбирает объект."""
        path = self.write(name, data)
        self.open_folder()
        self.select(self.window.vehicleList, name)
        if target is not None:
            self.select(self.window.objectList, target)
        return path

    def select(self, list_widget, text):
        items = list_widget.findItems(text, Qt.MatchExactly)
        self.assertTrue(items, f"нет строки {text!r}, есть {self.rows(list_widget)}")
        list_widget.setCurrentItem(items[0])
        self.wait_tasks()

    def save(self, matrix=None, wheel=None):
        """Вводит значения по номерам полей и нажимает «Сохранить Значения»."""
        for index, value in (matrix or {}).items():
            self.window.matrix_edits[index].setText(value)
        for index, value in (wheel or {}).items():
            self.window.wheel_edits[index].setText(value)
        self.window.btnSaveMatrix.click()
        self.wait_tasks()

    def use_settings(self, action):
        """Открывает окно настроек и выполняет в нём action(dialog)."""
        def run(dialog):
            action(dialog)
            return dialog.result()

        with mock.patch.object(settingswindow.SettingsWindow, "exec", run):
            self.window.open_settings()

    def set_hide_similar(self, checked):
        """Меняет флажок через диалог фильтра и применяет выбор."""
        def run(dialog):
            dialog.findChild(QCheckBox, "hideSimilarCheckBox").setChecked(checked)
            dialog.findChild(QPushButton, "btnApplyFilter").click()
            return dialog.result()

        with mock.patch.object(mainwindow.FilterWindow, "exec", run):
            self.window.btnFilter.click()
            self.wait_tasks()

    def press(self, dialog, key):
        text = TEXTS[self.window.current_lang][key]
        next(b for b in dialog.findChildren(QPushButton) if b.text() == text).click()
        self.wait_tasks()

    # --- Что видно на экране

    @staticmethod
    def rows(list_widget, only_shown=False):
        items = [list_widget.item(i) for i in range(list_widget.count())]
        return [item.text() for item in items if not (only_shown and item.isHidden())]

    def objects(self):
        return self.rows(self.window.objectList)

    def matrix(self):
        return [edit.text() for edit in self.window.matrix_edits]

    def notice(self):
        """Текст уведомления об успехе или None, если его нет."""
        toast = self.window.statusToast
        return None if toast.isHidden() else toast.text()
