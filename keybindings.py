"""Горячие клавиши приложения, локальные команды поиска и движение камеры."""

import re

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit


# Имя команды, ключ перевода, сочетание по умолчанию.
GENERAL = (
    ("openFolder", "open_btn", "Ctrl+O"), ("searchVehicles", "search_nav", "Ctrl+F"),
    ("save", "settings_save", "Ctrl+S"), ("undo", "key_undo", "Ctrl+Z"),
    ("redo", "key_redo", "Ctrl+Y"), ("nextMatch", "next_nav", "Return"),
    ("previousMatch", "previous_nav", "Shift+Return"),
    ("home", "home_nav", "Ctrl+1"), ("editor", "edit_nav", "Ctrl+2"),
    ("view", "vis_nav", "Ctrl+3"), ("code", "code_nav", "Ctrl+4"),
    ("settings", "settings_title", "Ctrl+`"), ("settingsAlt", "key_settings_alt", "Ctrl+,"),
    ("guide", "info_title", "F1"), ("closeGuide", "escape_nav", "Esc"),
)
CAMERA = (
    ("forward", "key_forward", "W"), ("back", "key_back", "S"),
    ("left", "key_left", "A"), ("right", "key_right", "D"),
    ("down", "key_down", "Q"), ("up", "key_up", "E"),
    ("boost", "key_boost", "Shift"), ("focus", "key_focus", "F"),
    ("reset", "key_reset", "R"),
)
DEFAULT_KEYS = {name: key for name, _, key in GENERAL + CAMERA}
CAMERA_KEYS = {name for name, _, _ in CAMERA}
MODIFIERS = {Qt.Key_Shift: "Shift", Qt.Key_Control: "Ctrl", Qt.Key_Alt: "Alt", Qt.Key_Meta: "Meta"}
# На русской раскладке используем те же физические клавиши, в том числе для WASD.
_RU = str.maketrans("ЁЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ", "`QWERTYUIOP[]ASDFGHJKL;'ZXCVBNM,.")


def key_text(event):
    key = event.key()
    if key in MODIFIERS:
        return MODIFIERS[key]
    if not key or key == Qt.Key_unknown:
        return ""
    if key == Qt.Key_Enter:
        key = Qt.Key_Return
    if 0x400 <= key < 0x500:
        key = ord(chr(key).upper().translate(_RU))
    mods = event.modifiers() & ~Qt.KeypadModifier
    return QKeySequence(mods.value | key).toString(QKeySequence.PortableText)


def display_key(key):
    return key.replace("Return", "Enter")


def load_keys(settings):
    keys = DEFAULT_KEYS.copy()
    for name in keys:
        value = settings.value("keys/" + name)
        if not isinstance(value, str) or not value:
            continue
        if name == "boost" and value in MODIFIERS.values():
            keys[name] = value
            continue
        seq = QKeySequence.fromString(value, QKeySequence.PortableText)
        if seq.count() == 1 and seq.toString() and seq[0].key() != Qt.Key_unknown:
            keys[name] = seq.toString()
    return keys if len(set(keys.values())) == len(keys) else DEFAULT_KEYS.copy()


def shortcut_texts(texts, keys):
    """Подстановки в копии перевода, включая подсказки и пошаговое руководство."""
    result = texts.copy()
    for name in ("step_save", "guide_open", "guide_numbers", "guide_vis", "guide_code",
                 "tip_previous", "tip_next"):
        actions = {"Ctrl+O": "openFolder", "Ctrl+S": "save", "Ctrl+F": "searchVehicles",
                   "Shift+Enter": "previousMatch", "Enter": "nextMatch"}
        result[name] = re.sub(r"Ctrl\+[OSF]|Shift\+Enter|Enter",
                              lambda m: display_key(keys[actions[m[0]]]), result[name])
    return result


class KeyRouter(QObject):
    """Маршрутизация команд только в активном главном окне, без перехвата диалогов."""

    def __init__(self, ui):
        super().__init__(ui)
        self.ui = ui
        self.actions = {
            "openFolder": ui.btnOpenFolder.click, "searchVehicles": ui._focus_search,
            "save": ui._save_from_keyboard, "home": ui.btnHome.click, "editor": ui.btnEdit.click,
            "view": ui.btnVis.click, "code": ui.btnCode.click, "settings": ui.btnSettings.click,
            "settingsAlt": ui.btnSettings.click, "guide": ui.btnInfo.click, "closeGuide": ui._escape,
        }
        self.configure(DEFAULT_KEYS)
        QApplication.instance().installEventFilter(self)

    def configure(self, keys):
        self.mapping = {key: name for name, key in keys.items()}
        self.boost = keys["boost"]
        self.pressed = {}

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in (QEvent.KeyPress, QEvent.KeyRelease, QEvent.WindowDeactivate, QEvent.FocusIn,
                        QEvent.Hide):
            return False
        ui = self.ui
        if kind in (QEvent.WindowDeactivate, QEvent.Hide):
            if self.pressed and (obj is ui or obj is ui.visualization.viewer):
                self.stop()
            return False
        writing = isinstance(obj, (QLineEdit, QPlainTextEdit, QTextEdit))
        if kind == QEvent.FocusIn:
            if writing and self.pressed:
                self.stop()
            return False
        if not ui.isVisible() or not hasattr(obj, "window") or obj.window() is not ui:
            return False
        key = event.key()
        view = ui.visualization.viewer
        if kind == QEvent.KeyRelease:
            if not event.isAutoRepeat() and key in self.pressed:
                view.release_control(self.pressed.pop(key))
            return False
        text = key_text(event)
        action = self.mapping.get(text)
        if action is None and self.boost in MODIFIERS.values() and text.startswith(self.boost + "+"):
            candidate = self.mapping.get(text[len(self.boost) + 1:])
            if candidate in CAMERA_KEYS:
                action = candidate
        if action in CAMERA_KEYS:
            if writing or not view.isVisible() or ui.overlay.isVisible() or ui.loadingPanel.isVisible():
                return False
            if not event.isAutoRepeat() and key not in self.pressed:
                self.pressed[key] = action
                view.press_control(action)
            return True
        if writing:
            if obj is ui.code_editor.search:
                if action in ("nextMatch", "previousMatch"):
                    ui.code_editor.find(backwards=action == "previousMatch")
                    return True
                if action == "closeGuide":
                    ui.code_editor.editor.setFocus()
                    return True
            if action in ("undo", "redo"):
                getattr(obj, action)()
                return True
            if action is None and text in ("Ctrl+Z", "Ctrl+Y", "Ctrl+Shift+Z"):
                if text == "Ctrl+Shift+Z" and self.mapping.get("Ctrl+Y") == "redo":
                    obj.redo()
                return True
            if len(text) == 1 or (event.text().isprintable() and event.text()
                                   and event.modifiers() == Qt.ShiftModifier):
                return False
        if action in self.actions:
            if not event.isAutoRepeat():
                self.actions[action]()
            return True
        return False

    def stop(self):
        self.pressed.clear()
        self.ui.visualization.viewer.stop_controls()
