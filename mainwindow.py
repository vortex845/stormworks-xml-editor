# This Python file uses the following encoding: utf-8
import logging
import sys
import os
import re
import xml.etree.ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape
import shutil
import filecmp
import errno
import datetime
from dataclasses import dataclass
from functools import partial

from background_tasks import BackgroundTasks

# Импорт пользовательских модулей и окон
from settingswindow import SettingsWindow
from preferences import EditorPreferences, read_int_setting
from block_geometry import default_rotation
from filterwindow import FilterWindow
from locales import TEXTS
from ui_design import MainWindowDesign, resource_path
from visualization import iter_vehicle_components

from PySide6.QtWidgets import QApplication, QDialog, QListWidgetItem
from PySide6.QtGui import QIcon, QPixmapCache
from PySide6.QtCore import QFileSystemWatcher, QSettings, QSignalBlocker, Qt, QTimer

# Обработчик логов с ротацией по дате
from logging.handlers import TimedRotatingFileHandler

# Загрузка интерфейса из .ui файла
from PySide6.QtUiTools import loadUiType


# Компилируем регулярку один раз на уровне модуля.
# Подходит любая обычная запись числа, включая экспоненту: 1, -0.5, .5, -4.37E-08.
# [0-9] вместо \d, потому что \d пропускает и нелатинские цифры, например "１".
NUMBER_RE = re.compile(
    r"^[+-]?([0-9]+([.,][0-9]*)?|[.,][0-9]+)([eE][+-]?[0-9]+)?$")

# Атрибуты параметров колеса (единый список для всех методов)
WHEEL_ATTRS = ("wheel_size", "stiffness_factor", "damping_factor")

# Множество строк "нет файлов" для всех языков (для подсчёта в счётчике)
NO_FILES_TEXTS = {t.get("no_files", "") for t in TEXTS.values()}


class FileChanged(Exception):
    """Игра успела записать новую версию во время сохранения."""


class BackupError(Exception):
    def __init__(self, cause, prepared):
        super().__init__(str(cause))
        self.cause = cause
        self.prepared = prepared


def _check_version(path, expected):
    with open(path, "rb") as source:
        if source.read() != expected:
            raise FileChanged()


def replace_file(path, data, expected=None):
    """Заменяет содержимое файла целиком. При любом сбое прежний файл не меняется.

    Данные сначала полностью записываются рядом, во временный файл, и только
    потом он одним действием занимает место прежнего. Если писать прямо в файл,
    сбой посреди записи оставит обрывок.
    """
    temp_path = path + ".tmp"
    try:
        with open(temp_path, "wb") as f:
            f.write(data)
            # Без этого при отключении питания замена может попасть на диск
            # раньше самих данных
            f.flush()
            os.fsync(f.fileno())
        if expected is not None:
            _check_version(path, expected)
        os.replace(temp_path, path)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise


# Начало открывающего тега и один атрибут в нём
TAG_RE = re.compile(rb"<[^\s/>]+")
ATTR_RE = re.compile(rb"""\s+([^\s=/>"']+)\s*=\s*("[^"]*"|'[^']*')""")


def patch_attributes(data, changes):
    """Меняет в тексте XML только указанные атрибуты, остальное остаётся байт в байт.

    data - содержимое файла, changes - {номер элемента: {атрибут: значение}}.
    Элементы нумеруются с нуля в порядке документа, значение None удаляет атрибут.

    ElementTree.write() здесь не подходит: он собирает файл заново, теряет
    комментарии и заменяет переносы строк внутри атрибутов (Lua-скрипты) пробелами.
    """
    offsets = {}
    element_count = 0
    parser = expat.ParserCreate()

    def on_start(_name, _attributes):
        nonlocal element_count
        if element_count in changes:
            offsets[element_count] = parser.CurrentByteIndex
        element_count += 1

    parser.StartElementHandler = on_start
    parser.Parse(data, True)

    edits = []
    for index, attributes in changes.items():
        tag = TAG_RE.match(data, offsets[index]) if index in offsets else None
        if tag is None:
            raise ValueError("XML element not found")

        # Положение каждого атрибута: весь атрибут и его значение в кавычках
        spans = {}
        position = tag.end()
        attribute = ATTR_RE.match(data, position)
        while attribute:
            spans[attribute.group(1).decode("utf-8", "replace")] = (
                attribute.span(), attribute.span(2)
            )
            position = attribute.end()
            attribute = ATTR_RE.match(data, position)

        for name, value in attributes.items():
            if value is None:
                if name in spans:
                    edits.append((*spans[name][0], b""))
                continue
            quoted = '"' + escape(value, {'"': "&quot;"}) + '"'
            if name in spans:
                edits.append(
                    (*spans[name][1], quoted.encode("ascii", "xmlcharrefreplace")))
            else:
                new_attribute = f" {name}={quoted}"
                edits.append(
                    (position, position, new_attribute.encode(
                        "ascii", "xmlcharrefreplace"))
                )

    if not edits:
        return data
    # Матрица и параметры колеса могут находиться в разных тегах. Собираем
    # результат один раз, без полной копии XML на каждое изменённое поле.
    source = memoryview(data)
    parts = []
    cursor = 0
    for start, end, text in sorted(edits, key=lambda edit: edit[0]):
        parts.extend((source[cursor:start], text))
        cursor = end
    parts.append(source[cursor:])
    return b"".join(parts)


Ui_MainWindow, _ = loadUiType(resource_path("form.ui"))
# from form_ui import Ui_MainWindow

# Слова перед номером версии: "boat v2", "tank mk3"
VERSION_WORDS = frozenset((
    "v", "ver", "version", "mk", "mark", "rev"
))

# Пометки в конце названия, которые можно выбрать в окне фильтра.
VERSION_MARKS = frozenset((
    "copy", "old", "new", "final", "backup", "test", "wip", "fixed", "alpha", "beta", "save"
))


# Переводы учитываем только при проверке пометки или слова перед номером.
# Один флажок управляет всеми написаниями, независимо от языка интерфейса.
FILTER_WORD_ALIASES = {
    "копия": "copy", "kopie": "copy", "copia": "copy", "copie": "copy",
    "コピー": "copy", "副本": "copy", "複製": "copy", "複本": "copy",
    "в": "v", "версия": "version",
}


def is_filter_word(word, selected):
    return word in selected or FILTER_WORD_ALIASES.get(word) in selected


def base_vehicle_name(file_name, marks=VERSION_MARKS, version_words=VERSION_WORDS):
    """Возвращает название постройки без версии, номера и пометок вроде "copy".

    marks и version_words - пометки и слова версии, которые выбраны в фильтре.

    Две постройки похожи, если эти названия совпали. Сходство строк (difflib)
    не подходит: у "fire truck" и "dump truck" оно выше, чем у файла и его копии.

    Номер отбрасываем, только если он похож на номер версии. Короткие имена
    (Mi-8, T-34) и трёхзначные номера (Boeing 737) считаем названиями моделей:
    лучше показать лишний файл, чем скрыть другую постройку.
    """
    name = os.path.splitext(file_name)[0].lower()
    words = re.findall(r"[^\W\d_]+|\d+", name)

    while len(words) > 1:
        if is_filter_word(words[-1], marks):
            words.pop()
            continue

        # Номера в конце: одно число или несколько, как в "1.2"
        start = len(words)
        while start > 0 and words[start - 1].isdigit():
            start -= 1
        numbers = words[start:]
        if not numbers:
            break

        if start > 1 and is_filter_word(words[start - 1], version_words):
            words = words[:start - 1]
            continue

        # Иероглиф считаем за две буквы: "戦車" - полноценное название
        letter_count = sum(
            2 if ord(letter) > 0x2E80 else 1
            for word in words[:start] if not word.isdigit() for letter in word
        )
        if letter_count < 4 or any(len(number) > 2 for number in numbers):
            break
        words = words[:start]

    return " ".join(words) or name


def list_files(folder_path, name_pattern):
    """Возвращает файлы папки, имена которых подходят под регулярное выражение.

    glob здесь не подходит: скобки в пути вроде "[abc]" он считает шаблоном и
    находит файлы соседних папок, а имена, которые начинаются с точки, пропускает.
    """
    matches = re.compile(name_pattern, re.IGNORECASE).search
    paths = []
    try:
        with os.scandir(folder_path) as entries:
            for entry in entries:
                if not matches(entry.name):
                    continue
                try:
                    if entry.is_file():
                        paths.append(entry.path)
                except OSError:
                    # Например, недоступная ссылка не должна скрыть остальные файлы.
                    continue
    except OSError as e:
        logging.error(f"Failed to read folder {folder_path}: {e}")
        return []

    return paths


def _hidden_rows(names, query, hide_similar=False, marks=(), versions=()):
    """Сравнение строк не требует доступа к QListWidget."""
    seen, hidden = set(), set()
    for i, name in enumerate(names):
        if query and query not in name.lower():
            hidden.add(i)
        elif hide_similar:
            base = base_vehicle_name(name, marks, versions)
            if base in seen:
                hidden.add(i)
            seen.add(base)
    return hidden


def read_words_setting(app_settings, key, allowed):
    """Читает выбранные слова фильтра. Если их ещё не сохраняли, выбраны все."""
    value = app_settings.value(key)
    if value is None:
        return frozenset(allowed)
    if isinstance(value, (list, tuple)):
        value = "|".join(value)
    return frozenset(word for word in str(value).split("|") if word in allowed)


# Журналы приложения: app_2026-12-14.log. Если программа работает после полуночи,
# TimedRotatingFileHandler добавляет дату: app_2026-12-14.log.2026-12-14.
LOG_NAME_PATTERN = r"^app_\d{4}-\d{2}-\d{2}\.log(\.\d{4}-\d{2}-\d{2})?$"


def setup_logging(retention_weeks=1):
    """Настраивает ежедневную ротацию логов и хранение за выбранное число недель."""
    if getattr(sys, 'frozen', False):
        app_dir = os.path.dirname(sys.executable)
    else:
        app_dir = os.path.dirname(os.path.abspath(__file__))

    log_dir = os.path.join(app_dir, "logs")

    if not os.path.exists(log_dir):
        try:
            os.makedirs(log_dir, exist_ok=True)
        except Exception as e:
            print(f"Не удалось создать папку для логов: {e}")
            return

    retention_days = max(1, min(4, int(retention_weeks))) * 7

    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    for old_handler in logger.handlers[:]:
        logger.removeHandler(old_handler)
        try:
            old_handler.close()
        except Exception:
            pass

    current_date = datetime.datetime.now().strftime("%Y-%m-%d")
    log_file = os.path.join(log_dir, f"app_{current_date}.log")

    handler = TimedRotatingFileHandler(
        log_file,
        when="midnight",
        interval=1,
        backupCount=retention_days,
        encoding="utf-8"
    )

    formatter = logging.Formatter(
        '%(asctime)s [%(levelname)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    # Удаляем устаревшие файлы логов независимо от того, в какой день
    # они были созданы (приложение использует отдельное имя файла на день).
    cutoff_timestamp = datetime.datetime.now().timestamp() - retention_days * 86400
    for file_path in list_files(log_dir, LOG_NAME_PATTERN):
        try:
            if os.path.getmtime(file_path) < cutoff_timestamp:
                os.remove(file_path)
        except OSError as e:
            logging.warning(f"Failed to delete old log {file_path}: {e}")


@dataclass(frozen=True, slots=True)
class VehicleData:
    """Снимок одной версии файла. После публикации дерево только читается."""

    data: bytes
    root: ET.Element
    preview_only: bool
    titles: list
    elements: list
    positions: dict
    count: int


class MainWindow(MainWindowDesign, Ui_MainWindow):
    def __init__(self, parent=None, app_settings=None):
        super().__init__(parent)
        self.app_settings = app_settings or QSettings(
            "Vortex845", "StormworksXMLEditor")

        self.load_settings()
        self.tasks = BackgroundTasks(self)
        self._writing = None
        self._close_pending = False
        self._file_names = []
        self._hidden = {"objects": set(), "files": set()}
        self._object_elements = []
        self._object_names = []

        self.current_data = None  # содержимое выбранного файла, байты
        self.preview_only = False
        self.current_tree = None
        self.current_object_element = None
        self._component_positions = {}
        self._object_count = 0
        self.wheel_elements = []  # элементы, в которых лежат параметры колеса
        self.loaded_values = {}  # поле -> (текст в поле, значение в файле)
        self.current_file_path = None
        self.current_folder_path = None

        # Отслеживаем и замену XML через временный файл, и запись по месту.
        self._file_watcher = QFileSystemWatcher(self)
        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.timeout.connect(self._sync_selected_file)
        self._file_watcher.fileChanged.connect(self._schedule_reload)
        self._file_watcher.directoryChanged.connect(self._schedule_reload)
        self._deferred_revision = None
        self._reload_retries = 0

        self.setupUi(self)
        self.setup_design()
        for edit in self.matrix_edits + self.wheel_edits:
            edit.textEdited.connect(self._resume_deferred_reload)

        # === Debounce для фильтров поиска ===
        self._file_filter_timer = QTimer(self)
        self._file_filter_timer.setSingleShot(True)
        self._file_filter_timer.setInterval(200)
        self._file_filter_timer.timeout.connect(self.filter_files)
        self.vehicleSearchEdit.textChanged.connect(
            lambda: self._file_filter_timer.start())

        self._object_filter_timer = QTimer(self)
        self._object_filter_timer.setSingleShot(True)
        self._object_filter_timer.setInterval(200)
        self._object_filter_timer.timeout.connect(
            lambda: self.filter_objects(self.objectSearchEdit.text())
        )
        self.objectSearchEdit.textChanged.connect(
            lambda: self._object_filter_timer.start())

        self.btnFilter.clicked.connect(self.open_filter_settings)
        self.btnOpenFolder.clicked.connect(self.open_folder_and_load_xml)
        self.btnClearFolder.clicked.connect(self.clear_folder_selection)
        self.btnSettings.clicked.connect(self.open_settings)
        self.btnSaveMatrix.clicked.connect(self.save_matrix_changes)
        self.btnRestoreBackup.clicked.connect(self.restore_backup)

        # itemClicked не срабатывает при выборе с клавиатуры, поэтому следим
        # и за выделением: сохраняться должен тот объект, который выделен.
        self.vehicleList.itemClicked.connect(self.on_file_selected)
        self.vehicleList.itemSelectionChanged.connect(
            self.on_file_selection_changed)
        self.objectList.itemSelectionChanged.connect(
            self.on_object_selection_changed)

        # Применяем язык при старте (чтобы подписи полей сразу получили локализованный текст)
        self.apply_language()
        self._apply_editor_preferences()
        if self.preferences.remember_folder:
            path = self.app_settings.value("last_folder")
            if isinstance(path, str) and path and os.path.isabs(path):
                # Проверка недоступного сетевого каталога не должна задерживать запуск.
                self.tasks.start("folder", self._read_last_folder, path,
                                 success=partial(self._restore_folder, path), failure=self._task_error)

    def load_settings(self):
        """Загружает настройки прошлого запуска. Неизвестные значения заменяет обычными."""
        self.preferences = EditorPreferences.load(self.app_settings)
        saved_lang = self.app_settings.value("language", "en")
        self.current_lang = saved_lang if saved_lang in TEXTS else "en"

        saved_bg = self.app_settings.value("background", "gradient")
        self.current_bg = saved_bg if saved_bg in (
            "gradient", "white") else "gradient"

        # Храним как 0 или 1: логические значения QSettings возвращает строкой
        # "false", а непустая строка в Python считается истиной.
        self.autosave_enabled = bool(
            read_int_setting(self.app_settings, "autosave_enabled", 1, 0, 1)
        )
        self.backup_count = read_int_setting(
            self.app_settings, "backup_count", 3, 3, 10)
        self.log_retention_weeks = read_int_setting(
            self.app_settings, "log_retention_weeks", 1, 1, 4
        )

        # Фильтр похожих построек
        self.hide_similar = bool(
            read_int_setting(self.app_settings, "hide_similar", 0, 0, 1))
        self.filter_marks = read_words_setting(
            self.app_settings, "filter_marks", VERSION_MARKS)
        self.filter_version_words = read_words_setting(
            self.app_settings, "filter_version_words", VERSION_WORDS)

    def store_settings(self):
        """Сохраняет настройки для следующего запуска."""
        self.preferences.store(self.app_settings)
        self._remember_folder()
        self.app_settings.setValue("language", self.current_lang)
        self.app_settings.setValue("background", self.current_bg)
        self.app_settings.setValue(
            "autosave_enabled", int(self.autosave_enabled))
        self.app_settings.setValue("backup_count", self.backup_count)
        self.app_settings.setValue(
            "log_retention_weeks", self.log_retention_weeks)
        self.app_settings.setValue("hide_similar", int(self.hide_similar))
        # Слова храним одной строкой: пустой список QSettings не отличает
        # от отсутствующего значения
        self.app_settings.setValue(
            "filter_marks", "|".join(sorted(self.filter_marks)))
        self.app_settings.setValue(
            "filter_version_words", "|".join(sorted(self.filter_version_words)))
        self.app_settings.sync()
        if self.app_settings.status() != QSettings.NoError:
            logging.error(
                "Failed to store settings: they will be lost after restart.")

    def open_settings(self):
        """Открывает окно настроек по центру главного окна."""
        settings = SettingsWindow(
            self, self.current_lang, self.autosave_enabled, self.current_bg,
            self.backup_count, self.log_retention_weeks,
            preferences=self.preferences,
        )
        # Очистка выполняется отдельно, выбранные настройки применяем только по «Сохранить».
        settings.btn_clear_backups.clicked.connect(lambda: self.clear_all_backups(settings))
        settings.btn_clear_logs.clicked.connect(lambda: self.clear_all_logs(settings))
        settings.btn_clear_cache.clicked.connect(self.clear_cache)

        if self._exec_dialog(settings) == QDialog.Accepted:
            self.preferences = settings.get_preferences()
            new_lang_code = settings.get_selected_lang_code()
            if new_lang_code != self.current_lang:
                self.current_lang = new_lang_code
                self.apply_language()
            else:
                self._translate_widgets()

            self.autosave_enabled = settings.chk_autosave.isChecked()
            self.backup_count = settings.get_backup_count()
            new_log_retention_weeks = settings.get_log_retention_weeks()
            self.log_retention_weeks = max(
                1, min(4, int(new_log_retention_weeks)))
            # Повторно применяем срок хранения, даже если он не изменился:
            # это также удалит файлы, срок которых уже истёк.
            setup_logging(self.log_retention_weeks)

            if settings.combo_bg.currentData() != self.current_bg:
                self.current_bg = settings.combo_bg.currentData()
                self.apply_theme()

            self._apply_editor_preferences()
            self.store_settings()
            logging.info(
                f"Settings saved: Lang={new_lang_code}, "
                f"Autosave={self.autosave_enabled}, Bg={self.current_bg}, "
                f"BackupCount={self.backup_count}, "
                f"LogRetentionWeeks={self.log_retention_weeks}"
            )

        settings.deleteLater()

    def _apply_editor_preferences(self):
        self.key_router.stop()
        self.key_router.configure(self.preferences.keys)
        self.code_editor.set_syntax_colors(self.preferences.syntax_colors)
        self.code_editor.editor.configure_layout(self.preferences.code_font, self.preferences.wrap_objects)
        self.visualization.apply_preferences(self.preferences)

    def clear_cache(self):
        """Освобождает повторно создаваемые данные, не трогая файлы и правки."""
        active = self.mainTabs.currentWidget()
        if active is self.visTab or self.visualization.modified:
            self.visualization.viewer.clear_frame_cache()
            self.visualization.viewer.release_gpu()
        else:
            self.tasks.cancel("scene")
            self.visualization.clear_file()
            if self.current_tree is not None:
                self.visualization.file_changed()
        self.code_editor.editor.clear_format_cache()
        document = self.code_editor.editor.document()
        if (active is not self.codeTab and not self.code_editor.modified
                and not document.isUndoAvailable() and not document.isRedoAvailable()):
            self.code_editor.refresh(force=True)
        QPixmapCache.clear()
        self._show_success(TEXTS[self.current_lang]["cache_cleared"])

    def open_filter_settings(self):
        """Открывает окно фильтра построек по центру главного окна."""
        dialog = FilterWindow(
            self, self.current_lang, self.hide_similar,
            VERSION_MARKS, VERSION_WORDS,
            self.filter_marks, self.filter_version_words
        )
        if self._exec_dialog(dialog) == QDialog.Accepted:
            self.hide_similar = dialog.get_hide_similar()
            self.filter_marks = dialog.get_marks()
            self.filter_version_words = dialog.get_version_words()
            self.store_settings()
            self.filter_files()
            logging.info(
                f"Filter saved: HideSimilar={self.hide_similar}, "
                f"Marks={sorted(self.filter_marks)}, "
                f"VersionWords={sorted(self.filter_version_words)}"
            )

    def reset_object_selection(self):
        """Забывает выбранный объект, очищает поля и запрещает сохранение."""
        self.current_object_element = None
        self.wheel_elements = []
        self.loaded_values = {}
        self._set_save_enabled(False)
        self._show_coordinates()
        self._update_edit_summary()

        for le in self.matrix_edits:
            le.clear()
        for edit in self.wheel_edits:
            edit.clear()
            edit.setEnabled(False)

    def reset_file_selection(self):
        """Забывает выбранный файл вместе с его объектами."""
        self.tasks.cancel("vehicle", "reload", "objects", "scene", "code", "highlight")
        self._hidden["objects"].clear()
        self._object_elements = []
        self._object_names = []
        self._reload_timer.stop()
        paths = self._file_watcher.files() + self._file_watcher.directories()
        if paths:
            self._file_watcher.removePaths(paths)
        self._deferred_revision = None
        self.current_file_path = None
        self.current_data = None
        self.current_tree = None
        self._component_positions = {}
        self._object_count = 0
        self._set_preview_only(False)
        self.visualization.clear_file()
        self.code_editor.refresh()
        self.objectList.clear()
        self.objectSearchEdit.clear()
        self.reset_object_selection()

    def on_file_selection_changed(self):
        """Реагирует на смену выделения в списке построек."""
        if self._writing:
            return
        if self.code_editor.modified or self.visualization.modified:
            selected = self.vehicleList.selectedItems()
            if selected and selected[0].data(Qt.UserRole) == self.current_file_path:
                return
            if not self._confirm_discard():
                with QSignalBlocker(self.vehicleList):
                    for row in range(self.vehicleList.count()):
                        item = self.vehicleList.item(row)
                        if item.data(Qt.UserRole) == self.current_file_path:
                            self.vehicleList.setCurrentItem(item)
                            break
                return
        self.reset_file_selection()

        # При клике мышью файл загрузит itemClicked, второй раз его не читаем
        selected = self.vehicleList.selectedItems()
        if selected and QApplication.mouseButtons() == Qt.NoButton:
            self.on_file_selected(selected[0])

    def on_object_selection_changed(self):
        """Реагирует на смену выделения в списке объектов."""
        if self._deferred_revision is not None:
            self._schedule_reload()
        selected = self.objectList.selectedItems()
        if selected:
            self.on_object_selected(selected[0])
        else:
            self.reset_object_selection()

    def on_file_selected(self, item):
        """Заполняет второй список объектами из выбранного XML-файла."""
        # После отмены смены файла может прийти запоздалый itemClicked.
        if self.code_editor.modified or self.visualization.modified or self._writing:
            return
        self.reset_file_selection()

        file_path = item.data(Qt.UserRole)
        if not file_path:
            return

        # Путь запоминаем, даже если файл удалён с диска: его ещё можно
        # восстановить из бэкапа.
        self.current_file_path = file_path
        self._file_watcher.addPath(os.path.dirname(file_path))
        self._watch_current_file()
        self.tasks.start("vehicle", self._read_vehicle, file_path,
                         success=self._display_vehicle, failure=self._open_failed)

    def _open_failed(self, error):
        logging.error("Failed to open %s: %s", self.current_file_path, error)
        self._show_open_error(error)

    @classmethod
    def _read_vehicle(cls, path, previous=None, deferred=None):
        with open(path, "rb") as source:
            data = source.read()
        if data == previous:
            return None
        if deferred is not None and hash(data) == deferred:
            return False
        return cls._prepare_vehicle(data)

    @staticmethod
    def _parse_vehicle(data):
        root = ET.fromstring(data)
        # Точечная запись patch_attributes не поддерживает UTF-16.
        if b"\0" in data:
            raise LookupError("UTF-16 is not supported")
        return root

    @classmethod
    def _parse_for_display(cls, data):
        try:
            return cls._parse_vehicle(data), False
        except ET.ParseError:
            # В версии 2 есть числовые имена полей трансформаций и каналов value.
            # Разбираем копию в памяти, не передаём её в механизм записи.
            if not re.search(rb"""<vehicle\b[^>]*\bdata_version=["']2["']""", data):
                raise
            copy, count = re.subn(
                rb"<(?:(?:initial_)?local_transform|value)\b[^>]*>",
                lambda m: re.sub(rb"(\s)([0-9]{2})(?=\s*=)", rb"\1m_\2", m[0]),
                data)
            if not count:
                raise
            return cls._parse_vehicle(copy), True

    def _set_preview_only(self, enabled):
        self.preview_only = enabled
        self.update_edit_locks()
        self.btnRestoreBackup.setEnabled(not enabled)

    def update_edit_locks(self):
        locked = self.preview_only or self.code_editor.modified or self.visualization.modified
        for edit in self.matrix_edits + self.wheel_edits:
            edit.setReadOnly(locked)
        self._set_save_enabled(self.current_object_element is not None)

    def _confirm_discard(self):
        return self.visualization.confirm_discard() and self.code_editor.confirm_discard()

    def _watch_current_file(self):
        # После os.replace Qt снимает наблюдение за прежним файлом.
        path = self.current_file_path
        if path and not self._file_watcher.files() and os.path.isfile(path):
            self._file_watcher.addPath(path)

    def _schedule_reload(self):
        if self.current_file_path:
            self._reload_retries = 0
            self._reload_timer.start(180)

    def _has_pending_edits(self):
        return self.code_editor.modified or self.visualization.modified or self._has_field_edits()

    def _has_field_edits(self):
        return any(edit.text() != shown for edit, (shown, _) in self.loaded_values.items())

    def _resume_deferred_reload(self):
        if self._deferred_revision is not None and not self._has_pending_edits():
            self._schedule_reload()

    def _sync_selected_file(self, *, for_save=False):
        """Перечитываем файл после записи игрой, не затрагивая открытый черновик."""
        if not self.current_file_path:
            return
        if self._writing or self.tasks.busy("vehicle") or QApplication.activeModalWidget():
            self._reload_timer.start(300)
            return
        self._watch_current_file()
        deferred = self._deferred_revision if self._has_pending_edits() else None
        self.tasks.start("reload", self._read_vehicle, self.current_file_path, self.current_data,
                         deferred, success=self._external_result,
                         failure=self._save_read_failed if for_save else self._reload_failed)

    def _save_read_failed(self, error):
        texts = TEXTS[self.current_lang]
        self._show_message(texts["save_failed_text"].format(self._error_reason(error))
                           + "\n\n" + texts["save_failed_hint"])

    def _reload_failed(self, error):
        # Игра может ненадолго заблокировать, обнулить или удалить файл.
        if self._reload_retries < 5:
            self._reload_timer.start(200 * 2 ** self._reload_retries)
            self._reload_retries += 1
        else:
            logging.warning("Cannot refresh %s: %s", self.current_file_path, error)

    def _external_result(self, vehicle):
        if vehicle is None:
            self._deferred_revision = None
            return
        if vehicle is False:
            return
        if QApplication.activeModalWidget():
            self._schedule_reload()
            return
        if self._has_pending_edits():
            texts = TEXTS[self.current_lang]
            if not self._ask(texts["external_change"], texts["reload_file"], texts["tip_reload_file"]):
                self._deferred_revision = hash(vehicle.data)
                return
        self._display_vehicle(vehicle)
        logging.info("Reloaded externally modified file: %s", self.current_file_path)

    def _item_element(self, item):
        row = self.objectList.row(item)
        return self._object_elements[row] if 0 <= row < len(self._object_elements) else None

    def _matching_object_row(self, elements):
        """Ищет прежний объект даже после вставки или перестановки строк игрой."""
        selected = self.objectList.selectedItems()
        if not selected:
            return -1
        old = self._item_element(selected[0])
        if old is None:
            return -1

        def key(element):
            return element.tag, element.get("d", "").strip(), element.get("id")

        def position(element):
            return self._object_coordinates(element, self.find_matrix_element(element))

        old_key = key(old)
        rows = [i for i, element in enumerate(elements) if key(element) == old_key]
        if not rows:
            return -1
        old_position = position(old)
        matches = [i for i in rows if position(elements[i]) == old_position]
        if len(matches) == 1:
            return matches[0]
        # При изменении позиции у объекта с уникальным именем оставляем выбор.
        if len(rows) == 1 and len(self.objectList.findItems(selected[0].text(), Qt.MatchExactly)) == 1:
            return rows[0]
        previous = self.objectList.row(selected[0])
        return previous if previous in matches else -1

    @classmethod
    def _prepare_vehicle(cls, data, *, validate=False):
        root, preview_only = (cls._parse_vehicle(data), False) if validate else cls._parse_for_display(data)
        # Матрица именованного объекта лежит во вложенном <o>. Это тот же самый
        # объект, поэтому отдельной строкой такой <o> не показываем.
        matrix_parts = set()
        titles = []
        elements = []
        for tag in ("c", "o"):
            for el in root.iter(tag):
                title = cls._object_title(el, matrix_parts)
                if title is None:
                    continue
                if tag == "c":
                    matrix_parts.add(cls.find_matrix_element(el))
                titles.append(title)
                elements.append(el)

        positions = {}
        count = 0
        for count, (element, obj, _) in enumerate(iter_vehicle_components(root), 1):
            positions[element] = positions[obj] = count
        return VehicleData(data, root, preview_only, titles, elements, positions, count or len(elements))

    def _display_vehicle(self, vehicle, *, saved_row=None):
        """Применяет сразу весь снимок. В виджетах храним только названия."""
        self.tasks.cancel("objects", "scene", "code", "highlight")
        self._hidden["objects"].clear()
        row = self._matching_object_row(vehicle.elements) if saved_row is None else saved_row
        self._deferred_revision = None
        self.current_data = vehicle.data
        self.current_tree = ET.ElementTree(vehicle.root)
        self._object_elements = vehicle.elements
        self._object_names = vehicle.titles
        self._component_positions = vehicle.positions
        self._object_count = vehicle.count
        self._set_preview_only(vehicle.preview_only)
        with QSignalBlocker(self.objectList):
            self.objectList.clear()
            if vehicle.titles:
                self.objectList.addItems(vehicle.titles)
            else:
                self._add_placeholder(self.objectList, "no_objects")
        if 0 <= row < len(vehicle.elements):
            self.objectList.setCurrentRow(row)
        else:
            self.reset_object_selection()
        if self.objectSearchEdit.text():
            self.filter_objects(self.objectSearchEdit.text())
        self.code_editor.refresh()
        self.visualization.file_changed()

    @staticmethod
    def _object_title(element, matrix_parts=()):
        """Возвращает имя самостоятельного объекта или None для служебного элемента."""
        name = element.get("d", "")
        if name.strip():
            return name
        if element.tag == "o" and element.get("r") and element not in matrix_parts:
            return "object"
        return None

    @staticmethod
    def _object_coordinates(element, matrix_element):
        """Для выбранного объекта отсутствующие координаты считаем нулевыми."""
        vp = element.find("vp")
        if vp is None and element.tag == "c":
            # У одной постройки может быть несколько <o>. Не берём позицию
            # соседнего объекта, если у выбранного элемента матрицы нет <vp>.
            if matrix_element is element:
                matrix_element = element.find("o")
            if matrix_element is not None:
                vp = matrix_element.find("vp")
        attrs = vp.attrib if vp is not None else {}
        return {axis: attrs.get(axis) or "0" for axis in "xyz"}

    @staticmethod
    def find_matrix_element(element):
        """Возвращает элемент, в котором лежит матрица объекта.

        Игра может пропускать матрицу. Тогда это <o>, в который матрица
        попадёт, если пользователь её изменит.
        """
        if element.get("r"):
            return element

        nested = list(element.iter("o"))
        for child in nested:
            if child.get("r"):
                return child

        return nested[0] if nested else element

    def find_attribute_owner(self, element, attribute, obj=None):
        """Возвращает сам элемент или вложенный <o>, в котором есть атрибут."""
        if element.get(attribute) is not None:
            return element

        # В 3D компонент представляет конкретный <o>, а не всех его соседей.
        if obj is not None:
            return obj if obj.get(attribute) is not None else None

        for child in element.iter("o"):
            if child.get(attribute) is not None:
                return child

        return None

    def load_wheel_fields(self, element, edits, obj=None):
        """Обе формы сохраняют каждый параметр в том теге, где он был задан."""
        owners = []
        values = []
        for edit, attribute in zip(edits, WHEEL_ATTRS):
            owner = self.find_attribute_owner(element, attribute, obj)
            value = owner.get(attribute) if owner is not None else ""
            owners.append(owner)
            values.append(value)
            with QSignalBlocker(edit):
                edit.setText(value)
                edit.setCursorPosition(0)
            self._mark_invalid(edit, False)
            edit.setEnabled(owner is not None)
        return owners, values

    def _remember_loaded_values(self, matrix_values, wheel_values):
        """Запоминает значения из файла, чтобы отличать правки пользователя."""
        edits = self.matrix_edits + self.wheel_edits
        self.loaded_values = {
            edit: (edit.text(), value)
            for edit, value in zip(edits, matrix_values + wheel_values)
        }

    def _update_edit_summary(self):
        number, total = 0, self._object_count
        selected = self.objectList.selectedItems()
        if self.current_object_element is not None and selected:
            item = selected[0]
            number = self._component_positions.get(self._item_element(item))
            if number is None:
                # В упрощённых XML бывают отдельные <o> вне компонентов транспорта.
                number, total = self.objectList.row(item) + 1, self.objectList.count()
        self._set_object_summary(self.objectSummaryLabel, number, total)

    def on_object_selected(self, item):
        """Показывает координаты, матрицу и параметры колеса выбранного объекта."""
        target = self._item_element(item)
        if target is None:
            self.reset_object_selection()
            return

        # 1. Ищем матрицу (r). Если её нет в файле, показываем исходную для блока, но
        # запишем, только если пользователь её изменит.
        self.current_object_element = self.find_matrix_element(target)
        self._update_edit_summary()
        self._show_coordinates(self._object_coordinates(target, self.current_object_element))
        self._set_save_enabled(True)
        r_str = self.current_object_element.get("r") or default_rotation(target.get("d"))

        values = r_str.split(",")
        if len(values) != 9:
            values = ["0"] * 9

        for le, val in zip(self.matrix_edits, values):
            le.setText(val)

        # 2. Ищем параметры колеса и запоминаем, в каком элементе они лежат
        self.wheel_elements, wheel_values = self.load_wheel_fields(target, self.wheel_edits)

        self._remember_loaded_values(values, wheel_values)

        logging.debug("Matrix loaded: %s", [le.text()
                      for le in self.matrix_edits])
        logging.debug("Wheel params loaded: %s", [
                      le.text() for le in self.wheel_edits])

    def _filter_list(self, key, widget, names, query, *options):
        def apply(hidden):
            for row in self._hidden[key] ^ hidden:
                item = widget.item(row)
                if item:
                    item.setHidden(row in hidden)
            self._hidden[key] = hidden
            if key == "files":
                self._show_vehicle_count(len(names), len(hidden))

        args = (names, query.lower().strip(), *options)
        if len(names) >= 500:
            self.tasks.start(key, _hidden_rows, *args, success=apply, failure=self._task_error)
        else:
            self.tasks.cancel(key)
            apply(_hidden_rows(*args))

    def filter_files(self, *_):
        names = self._file_names
        if self.vehicleList.count() != len(names):
            names = [self.vehicleList.item(i).text() for i in range(self.vehicleList.count())]
            if len(names) == 1 and names[0] in NO_FILES_TEXTS:
                names = []
        self._filter_list("files", self.vehicleList, names, self.vehicleSearchEdit.text(),
                          self.hide_similar, self.filter_marks, self.filter_version_words)

    def filter_objects(self, text):
        self._filter_list("objects", self.objectList, self._object_names, text)

    def _validate_and_collect(self, edits, allow_empty=False, loaded_values=None):
        """Проверяет значения QLineEdit. Возвращает список строк и список неверных полей."""
        result = []
        invalid_edits = []
        if loaded_values is None:
            loaded_values = self.loaded_values
        for le in edits:
            # Поле не трогали: оставляем значение ровно таким, как в файле
            shown_text, file_value = loaded_values.get(le, (None, None))
            if le.text() == shown_text:
                result.append(file_value)
                continue

            raw = le.text().strip()
            if raw == "":
                if allow_empty:
                    result.append("")
                    continue
                raw = "0"
            if not NUMBER_RE.match(raw):
                logging.error(
                    f"Save aborted: invalid value in {le.objectName()}: '{le.text()}' "
                    f"(only numbers allowed)"
                )
                self._mark_invalid(le, True)
                invalid_edits.append(le)
                continue
            # В файл дробные числа пишем только с точкой: запятая в атрибуте "r"
            # разделяет значения матрицы.
            result.append(raw.replace(",", "."))
        return result, invalid_edits

    def _show_open_error(self, error):
        """Объясняет, почему выбранная постройка не открылась."""
        texts = TEXTS[self.current_lang]
        self._add_placeholder(self.objectList, "file_not_opened")

        # При разборе файла эти исключения означают незнакомую кодировку
        if isinstance(error, (LookupError, ValueError)):
            reason = texts["reason_bad_encoding"]
        else:
            reason = self._error_reason(error)
        message = texts["open_failed_text"].format(
            name=os.path.basename(self.current_file_path), reason=reason
        )
        # Если файл занят или закрыт для чтения, бэкап не поможет
        is_damaged = isinstance(error, (ET.ParseError, FileNotFoundError))
        if is_damaged and self._latest_backup():
            message += "\n\n" + texts["open_failed_hint"]
        self._show_message(message)

    def _error_reason(self, error):
        """Возвращает причину ошибки на языке интерфейса."""
        texts = TEXTS[self.current_lang]
        error_code = getattr(error, "errno", None)
        if error_code == errno.ENOSPC:
            return texts["reason_no_space"]
        if error_code in (errno.EACCES, errno.EPERM, errno.EROFS):
            return texts["reason_no_access"]
        if error_code == errno.ENOENT:
            return texts["reason_no_file"]
        if isinstance(error, ET.ParseError):
            if error.code == expat.errors.codes[expat.errors.XML_ERROR_NO_ELEMENTS]:
                return texts["reason_incomplete_file"]
            line, column = error.position
            return texts["reason_bad_xml"].format(line=line, column=column + 1)
        return texts["reason_unexpected"].format(error)

    def _latest_backup(self):
        """Возвращает самый свежий бэкап выбранного файла или None."""
        for backup_number in range(1, self.backup_count + 1):
            backup_path = f"{self.current_file_path}.bak{backup_number}"
            if os.path.exists(backup_path):
                return backup_path
        return None

    @staticmethod
    def _create_backup(path, limit):
        """Создаёт бэкап текущего файла. При ошибке бросает исключение."""
        bak1 = path + ".bak1"
        if os.path.exists(bak1) and filecmp.cmp(path, bak1, shallow=False):
            # Так бывает, если прошлая запись не удалась. Повторные попытки
            # вытеснили бы полезные бэкапы одинаковыми копиями.
            logging.info(f"Backup skipped: {bak1} already matches the file")
            return

        # Сначала делаем копию под временным именем. Если она не удастся
        # (нет места, нет прав), прежние бэкапы останутся целыми.
        temp_backup = path + ".bak.tmp"
        try:
            shutil.copy2(path, temp_backup)

            # Удаляем копии за пределами нового лимита (например, после
            # уменьшения количества с 10 до 3), затем сдвигаем bak1 -> bakN.
            folder_path, file_name = os.path.split(path)
            for old_backup in list_files(folder_path, rf"^{re.escape(file_name)}\.bak\d+$"):
                backup_number = int(re.search(r"\d+$", old_backup).group())
                if backup_number >= limit:
                    os.remove(old_backup)

            for backup_number in range(limit - 1, 0, -1):
                source = f"{path}.bak{backup_number}"
                destination = f"{path}.bak{backup_number + 1}"
                if os.path.exists(source):
                    os.replace(source, destination)

            os.replace(temp_backup, bak1)
        except Exception:
            try:
                os.remove(temp_backup)
            except OSError:
                pass
            raise

        logging.info(
            f"Backup created in {bak1}; retention limit={limit}")

    def _confirm_save_without_backup(self, error):
        """Показывает причину сбоя бэкапа и спрашивает, сохранять ли без него."""
        texts = TEXTS[self.current_lang]
        return self._ask(
            texts["backup_failed_text"].format(self._error_reason(error)),
            texts["backup_failed_save"], texts["tip_save_without_backup"]
        )

    def _collect_wheel_changes(self, form):
        values, invalid = self._validate_and_collect(
            form.wheel_edits, allow_empty=True, loaded_values=form.loaded_values)
        if invalid:
            return [], invalid
        changes = [
            (owner, attr, value or None)
            for owner, attr, edit, value in zip(form.wheel_elements, WHEEL_ATTRS, form.wheel_edits, values)
            if owner is not None and value != form.loaded_values[edit][1]
        ]
        return changes, []

    def save_matrix_changes(self):
        """Записывает значения матрицы и параметров колеса в XML-элемент."""
        texts = TEXTS[self.current_lang]

        if self._writing or self.preview_only or self.code_editor.modified or self.visualization.modified:
            return
        if self.current_object_element is None:
            logging.warning("No object selected")
            return
        if not self.current_file_path:
            logging.error("Save failed: File not found.")
            self._show_message(
                texts["save_failed_text"].format(texts["reason_no_file"]))
            return
        if self.current_tree is None:
            logging.error("Save failed: XML tree is not loaded.")
            return

        matrix_values, invalid_matrix = self._validate_and_collect(self.matrix_edits)
        changes, invalid_wheel = self._collect_wheel_changes(self)
        if invalid_matrix or invalid_wheel:
            self._show_invalid_fields(invalid_matrix + invalid_wheel)
            return

        if matrix_values != [self.loaded_values[le][1] for le in self.matrix_edits]:
            changes.append((self.current_object_element,
                           "r", ",".join(matrix_values)))

        if not changes:
            # Бэкап тоже не нужен: одинаковые копии вытеснили бы полезные
            logging.info("Nothing to save: no values were changed.")
            self._show_success(texts["save_no_changes"])
            return

        prepare = partial(self._patch_vehicle, self.current_tree, self.current_data, changes)
        self._write_selected_xml(prepare, saved_row=self.objectList.currentRow())

    def save_component_changes(self, target, matrix):
        """Выбор в 3D независим от сортировки и выделения в списке формы."""
        if (target is None or self._writing or self.preview_only
                or self.code_editor.modified or self._has_field_edits()):
            return
        changes, invalid = self._collect_wheel_changes(self.visualization)
        if invalid:
            self._show_invalid_fields(invalid)
            return
        if matrix is not None:
            changes.append((target, "r", matrix))
        if not changes:
            self.visualization.reset_matrix()
            self._show_success(TEXTS[self.current_lang]["save_no_changes"])
            return
        prepare = partial(self._patch_vehicle, self.current_tree, self.current_data, changes)
        self._write_selected_xml(prepare)

    @classmethod
    def _patch_vehicle(cls, tree, data, changes):
        pending = {}
        for element, attribute, value in changes:
            pending.setdefault(element, {})[attribute] = value
        numbered = {i: pending[el] for i, el in enumerate(tree.iter()) if el in pending}
        if len(numbered) != len(pending):
            raise ValueError("XML element not found")
        return cls._prepare_vehicle(patch_attributes(data, numbered), validate=True), None

    def _lock_write(self, operation):
        self._writing = operation
        if operation:
            self.tasks.cancel("reload")
        for widget in (self.editTab, self.codeTab, self.visTab, self.btnHomeOpen, self.btnSettings):
            widget.setEnabled(not operation)
        self._update_loading()
        if not operation:
            self._watch_current_file()
            self._resume_close()

    def _resume_close(self):
        if self._close_pending:
            self._close_pending = False
            QTimer.singleShot(0, self.close)

    @classmethod
    def _commit(cls, prepare, path, original, limit):
        prepared = prepare()
        vehicle, _ = prepared
        _check_version(path, original)
        if vehicle.data == original:
            return prepared
        if limit:
            try:
                cls._create_backup(path, limit)
            except Exception as error:
                raise BackupError(error, prepared) from error
        # Повторная проверка непосредственно перед атомарной заменой файла.
        replace_file(path, vehicle.data, expected=original)
        return prepared

    def _write_selected_xml(self, prepare, *, saved_row=None, invalid=None):
        """Единая очередь записи из формы и редактора XML."""
        if self.preview_only or self._writing or self.tasks.busy("cleanup") or not self.current_data:
            return False
        path, original = self.current_file_path, self.current_data
        self._lock_write("save")

        def submit(make_vehicle, limit):
            self.tasks.start("write", self._commit, make_vehicle, path, original, limit,
                             success=saved, failure=failed)

        def saved(prepared):
            vehicle, code = prepared
            changed = vehicle.data != original
            self._lock_write(None)
            if code is not None:
                self.code_editor.saved(vehicle.data, *code)
            self._display_vehicle(vehicle, saved_row=saved_row)
            logging.info("Saved XML: %s", path)
            self._show_success(TEXTS[self.current_lang]["save_ok" if changed else "save_no_changes"])

        def failed(error):
            if isinstance(error, BackupError):
                logging.error("Failed to create backup: %s", error.cause)
                if self._confirm_save_without_backup(error.cause):
                    prepared = error.prepared
                    submit(lambda: prepared, 0)
                    return
                self._lock_write(None)
                return
            self._lock_write(None)
            if isinstance(error, FileChanged):
                self._deferred_revision = None
                self._sync_selected_file(for_save=True)
                return
            if invalid and isinstance(error, (ET.ParseError, LookupError, UnicodeError, ValueError)):
                invalid(error)
                return
            logging.error("Save error: %s", error)
            self._save_read_failed(error)

        limit = self.backup_count if self.autosave_enabled else 0
        if self.preferences.confirm_save:
            # Проверяем синтаксис и версию до вопроса. _commit повторно проверит
            # версию после ответа, до создания резервной копии и замены файла.
            def validate():
                prepared = prepare()
                _check_version(path, original)
                return prepared

            def confirm(prepared):
                texts = TEXTS[self.current_lang]
                if prepared[0].data == original:
                    saved(prepared)
                elif self._ask(texts["confirm_save_question"].format(path),
                               texts["settings_save"], texts["tip_save"]):
                    submit(lambda: prepared, limit)
                else:
                    self._lock_write(None)

            self.tasks.start("write", validate, success=confirm, failure=failed)
        else:
            submit(prepare, limit)
        return True

    def restore_backup(self):
        """Восстановление и запись не могут выполняться одновременно."""
        if self._writing or self.preview_only or self.tasks.busy("cleanup"):
            return
        texts = TEXTS[self.current_lang]
        if not self.current_file_path:
            self._show_message(texts["no_file_selected_text"])
            return
        backup = self._latest_backup()
        if not backup:
            self._show_message(texts["no_backups_text"])
            return
        if not self._confirm_discard():
            return

        self._lock_write("restore")
        self.tasks.start("write", self._restore_vehicle, backup, self.current_file_path,
                         success=self._restored, failure=self._restore_failed)

    @classmethod
    def _restore_vehicle(cls, backup, path):
        # Разбираем копию до замены. Повреждённая копия не затрёт рабочий XML.
        vehicle = cls._read_vehicle(backup)
        os.replace(backup, path)
        return vehicle

    def _restored(self, vehicle):
        self._lock_write(None)
        self.code_editor.editor.document().setModified(False)
        # Обновляем обе вкладки как при перезаписи из игры. При повторном
        # открытии с нуля терялись выбранный блок, изоляция и положение камеры.
        self._display_vehicle(vehicle)
        self._show_success(TEXTS[self.current_lang]["restore_ok"])

    def _restore_failed(self, error):
        self._lock_write(None)
        self._show_message(TEXTS[self.current_lang]["restore_failed_text"].format(
            self._error_reason(error)))

    def _cleanup(self, parent, work, done):
        """Не даём закрыть диалог или запустить вторую очистку во время операции."""
        if self._writing or self.tasks.busy("cleanup"):
            return
        if parent:
            parent.setEnabled(False)

        def finish(callback, result):
            if parent:
                parent.setEnabled(True)
            callback(result)
            self._resume_close()

        self.tasks.start("cleanup", work, success=partial(finish, done),
                         failure=partial(finish, self._task_error))

    @staticmethod
    def _find_backups(folder):
        if not folder or not os.path.isdir(folder):
            return None
        return list_files(folder, r"\.xml\.bak\d+$")

    @staticmethod
    def _delete_backups(files):
        deleted, last_error = 0, None
        for path in files:
            try:
                os.remove(path)
                deleted += 1
            except OSError as error:
                logging.error("Failed to delete %s: %s", path, error)
                last_error = error
        return deleted, last_error

    def clear_all_backups(self, parent=None):
        folder = self.current_folder_path
        texts = TEXTS[self.current_lang]

        def confirm(files):
            if files is None:
                self._show_message(texts["no_folder_text"], parent)
            elif not files:
                self._show_message(texts["no_backups_in_folder_text"], parent)
            elif self._ask(texts["clear_backups_text"].format(folder=folder, count=len(files)),
                           texts["clear_backups_accept"], texts["tip_delete_backups"],
                           parent, destructive=True):
                self._cleanup(parent, partial(self._delete_backups, files),
                              partial(finished, len(files)))

        def finished(total, result):
            deleted, error = result
            if error is None:
                self._show_success(texts["backups_deleted"].format(deleted))
            else:
                self._show_message(texts["backups_delete_failed_text"].format(
                    failed=total - deleted, total=total, reason=self._error_reason(error)), parent)

        self._cleanup(parent, partial(self._find_backups, folder), confirm)

    @staticmethod
    def _delete_logs(retention):
        app_dir = os.path.dirname(sys.executable if getattr(sys, "frozen", False)
                                  else os.path.abspath(__file__))
        log_dir = os.path.join(app_dir, "logs")
        if not os.path.exists(log_dir):
            return 0, None

        logger = logging.getLogger()
        for handler in logger.handlers[:]:
            if isinstance(handler, TimedRotatingFileHandler):
                handler.close()
                logger.removeHandler(handler)

        deleted_count = 0
        errors = []
        for file_path in list_files(log_dir, LOG_NAME_PATTERN):
            try:
                os.remove(file_path)
                deleted_count += 1
            except OSError as e:
                errors.append((file_path, e))

        # Журнал снова открыт, теперь в него можно записать и ошибки.
        try:
            setup_logging(retention)
        except OSError as error:
            errors.append((log_dir, error))
        for path, error in errors:
            logging.error(f"Failed to clear log {path}: {error}")
        logging.info(f"Cleared {deleted_count} log file(s).")
        return deleted_count, errors[-1][1] if errors else None

    def clear_all_logs(self, parent=None):
        def finished(result):
            deleted, error = result
            texts = TEXTS[self.current_lang]
            if error:
                self._show_message(texts["logs_clear_failed"].format(self._error_reason(error)), parent)
            else:
                self._show_success(texts["logs_deleted"].format(deleted))

        self._cleanup(parent, partial(self._delete_logs, self.log_retention_weeks), finished)

    def apply_language(self):
        """Обновляет подписи и перевод Qt, сохраняя выделение в списках."""
        self._translate_widgets()
        self._update_folder_label(self.current_folder_path)
        self._set_save_enabled(self.current_object_element is not None)
        self._apply_qt_language()
        self._retranslate_lists()
        self.filter_files()
        self.filter_objects(self.objectSearchEdit.text())

    def _remember_folder(self):
        if not self.preferences.remember_folder:
            self.app_settings.remove("last_folder")
        elif self.current_folder_path:
            self.app_settings.setValue("last_folder", os.path.abspath(self.current_folder_path))
        elif not self.tasks.busy("folder"):
            self.app_settings.remove("last_folder")

    @staticmethod
    def _read_last_folder(path):
        if not os.path.isdir(path):
            return None
        return list_files(path, r"\.xml$")

    def _restore_folder(self, path, files):
        if not self.preferences.remember_folder:
            return
        if files is None:
            logging.info("Saved folder unavailable: %s", path)
            return
        self._set_folder(path)
        self._display_folder(files)
        if self.mainTabs.currentWidget() is self.homeTab:
            self._show_tab(self.editTab)

    def _set_folder(self, folder_path):
        """Меняет путь и сбрасывает выбор файла и объекта из предыдущей папки."""
        self.tasks.cancel("folder", "files")
        self._file_names = []
        self._hidden["files"].clear()
        self.current_folder_path = folder_path
        self._remember_folder()
        self._update_folder_label(folder_path)
        with QSignalBlocker(self.vehicleList):
            self.vehicleList.clear()
        self.reset_file_selection()

    def closeEvent(self, event):
        if self._writing or self.tasks.busy("cleanup"):
            self._close_pending = True
            event.ignore()
            return
        if not self._confirm_discard():
            event.ignore()
            return
        self._reload_timer.stop()
        self.tasks.shutdown()
        self.visualization.viewer.release_gpu()
        super().closeEvent(event)

    def clear_folder_selection(self):
        if self._writing:
            return
        """Возвращает редактор в состояние без открытой папки."""
        if self._has_pending_edits():
            texts = TEXTS[self.current_lang]
            if not self._ask(texts["clear_folder_warning"], texts["clear_folder_btn"],
                             texts["tip_discard"]):
                return

        self._set_folder(None)
        self.vehicleSearchEdit.clear()
        self._file_filter_timer.stop()
        self._object_filter_timer.stop()
        self._show_vehicle_count(0, 0)

    def open_folder_and_load_xml(self):
        """Открывает диалог выбора папки и загружает XML-файлы."""
        if self._writing:
            return
        folder_path = self._choose_folder()
        if not folder_path or not self._confirm_discard():
            return

        self._show_tab(self.editTab)
        self._set_folder(folder_path)
        logging.info(f"Opened folder: {folder_path}")

        self.tasks.start("folder", list_files, folder_path, r"\.xml$",
                         success=self._display_folder, failure=self._task_error)

    def _task_error(self, error):
        logging.error("Background task failed: %s", error)
        self._show_message(self._error_reason(error))

    def _display_folder(self, xml_files):

        if not xml_files:
            self._add_placeholder(self.vehicleList, "no_files")
            self.filter_files()
            return

        self._file_names = [os.path.basename(path) for path in xml_files]
        for file_path, file_name in zip(xml_files, self._file_names):
            item = QListWidgetItem(file_name)
            item.setData(Qt.UserRole, file_path)
            self.vehicleList.addItem(item)

        self.filter_files()


if __name__ == "__main__":
    app = QApplication(sys.argv)

    app_settings = QSettings("Vortex845", "StormworksXMLEditor")
    setup_logging(read_int_setting(
        app_settings, "log_retention_weeks", 1, 1, 4))

    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "vortex845.stormworks.xmleditor"
        )

    icon_path = resource_path("assets/icons/app_icon.ico")
    app.setWindowIcon(QIcon(icon_path))

    widget = MainWindow(app_settings=app_settings)
    widget.show()
    sys.exit(app.exec())
