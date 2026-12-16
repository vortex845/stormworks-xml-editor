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

# Импорт пользовательских модулей и окон
from settingswindow import SettingsWindow
from filterwindow import FilterWindow
from locales import TEXTS
from ui_design import MainWindowDesign, resource_path
from visualization import iter_vehicle_components

from PySide6.QtWidgets import QApplication, QDialog, QListWidgetItem
from PySide6.QtGui import QIcon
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


def replace_file(path, data):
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

    # Идём с конца файла, чтобы найденные смещения оставались верными
    for index in sorted(changes, reverse=True):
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

        edits = []
        for name, value in changes[index].items():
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

        for start, end, text in sorted(edits, key=lambda edit: edit[0], reverse=True):
            data = data[:start] + text + data[end:]

    return data


Ui_MainWindow, _ = loadUiType(resource_path("form.ui"))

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
    try:
        names = os.listdir(folder_path)
    except OSError as e:
        logging.error(f"Failed to read folder {folder_path}: {e}")
        return []

    paths = [
        os.path.join(folder_path, name) for name in names
        if re.search(name_pattern, name, flags=re.IGNORECASE)
    ]
    return [path for path in paths if os.path.isfile(path)]


def read_words_setting(app_settings, key, allowed):
    """Читает выбранные слова фильтра. Если их ещё не сохраняли, выбраны все."""
    value = app_settings.value(key)
    if value is None:
        return frozenset(allowed)
    if isinstance(value, (list, tuple)):
        value = "|".join(value)
    return frozenset(word for word in str(value).split("|") if word in allowed)


def read_int_setting(app_settings, key, default, minimum, maximum):
    """Читает целое число из настроек, испорченное значение заменяет на default."""
    try:
        value = int(app_settings.value(key, default))
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, value))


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


class MainWindow(MainWindowDesign, Ui_MainWindow):
    def __init__(self, parent=None, app_settings=None):
        super().__init__(parent)
        self.app_settings = app_settings or QSettings(
            "Vortex845", "StormworksXMLEditor")

        self.load_settings()

        self.current_data = None  # содержимое выбранного файла, байты
        self.preview_only = False
        self.current_tree = None
        self.current_object_element = None
        self._component_positions = None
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

    def load_settings(self):
        """Загружает настройки прошлого запуска. Неизвестные значения заменяет обычными."""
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
        )
        # Очистка выполняется отдельно, выбранные настройки применяем только по «Сохранить».
        settings.btn_clear_backups.clicked.connect(lambda: self.clear_all_backups(settings))
        settings.btn_clear_logs.clicked.connect(lambda: self.clear_all_logs(settings))

        if self._exec_dialog(settings) == QDialog.Accepted:
            new_lang_code = settings.get_selected_lang_code()
            if new_lang_code != self.current_lang:
                self.current_lang = new_lang_code
                self.apply_language()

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

            self.store_settings()
            logging.info(
                f"Settings saved: Lang={new_lang_code}, "
                f"Autosave={self.autosave_enabled}, Bg={self.current_bg}, "
                f"BackupCount={self.backup_count}, "
                f"LogRetentionWeeks={self.log_retention_weeks}"
            )

        settings.deleteLater()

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
        self._reload_timer.stop()
        paths = self._file_watcher.files() + self._file_watcher.directories()
        if paths:
            self._file_watcher.removePaths(paths)
        self._deferred_revision = None
        self.current_file_path = None
        self.current_data = None
        self.current_tree = None
        self._component_positions = None
        self._set_preview_only(False)
        self.visualization.clear_file()
        self.code_editor.refresh()
        self.objectList.clear()
        self.objectSearchEdit.clear()
        self.reset_object_selection()

    def on_file_selection_changed(self):
        """Реагирует на смену выделения в списке построек."""
        if self.code_editor.modified:
            selected = self.vehicleList.selectedItems()
            if selected and selected[0].data(Qt.UserRole) == self.current_file_path:
                return
            if not self.code_editor.confirm_discard():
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
        if self.code_editor.modified:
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
        try:
            with open(file_path, "rb") as f:
                data = f.read()
            root, preview_only = self._parse_for_display(data)
        except Exception as e:
            logging.error(f"Failed to open {file_path}: {e}")
            self._show_open_error(e)
            return
        self._display_vehicle(data, root, preview_only=preview_only)

    @staticmethod
    def _parse_vehicle(data):
        root = ET.fromstring(data)
        # Точечная запись patch_attributes не поддерживает UTF-16.
        if b"\0" in data:
            raise LookupError("UTF-16 is not supported")
        return root

    def _parse_for_display(self, data):
        try:
            return self._parse_vehicle(data), False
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
            return self._parse_vehicle(copy), True

    def _set_preview_only(self, enabled):
        self.preview_only = enabled
        for edit in self.matrix_edits + self.wheel_edits:
            edit.setReadOnly(enabled or self.code_editor.modified)
        self.btnRestoreBackup.setEnabled(not enabled)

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
        return self.code_editor.modified or self._has_field_edits()

    def _has_field_edits(self):
        return any(edit.text() != shown for edit, (shown, _) in self.loaded_values.items())

    def _resume_deferred_reload(self):
        if self._deferred_revision is not None and not self._has_pending_edits():
            self._schedule_reload()

    def _sync_selected_file(self, *, for_save=False):
        """Возвращает True только если байты на диске совпадают с открытой версией."""
        path = self.current_file_path
        if not path:
            return False
        if not for_save and QApplication.activeModalWidget():
            self._reload_timer.start(300)
            return False

        self._watch_current_file()
        texts = TEXTS[self.current_lang]
        try:
            with open(path, "rb") as source:
                data = source.read()
            if data == self.current_data:
                self._deferred_revision = None
                return True
            dirty = self._has_pending_edits()
            if dirty and not for_save and hash(data) == self._deferred_revision:
                return False
            root, preview_only = self._parse_for_display(data)
        except (OSError, ET.ParseError, LookupError, ValueError) as error:
            # Игра может ненадолго заблокировать, обнулить или удалить файл.
            # Оставляем на экране последнюю целую версию до окончания записи.
            if for_save:
                self._show_message(texts["save_failed_text"].format(self._error_reason(error))
                                   + "\n\n" + texts["save_failed_hint"])
            elif self._reload_retries < 5:
                self._reload_timer.start(200 * 2 ** self._reload_retries)
                self._reload_retries += 1
            else:
                logging.warning("Cannot refresh %s: %s", path, error)
            return False

        if dirty and not self._ask(texts["external_change"], texts["reload_file"], texts["tip_reload_file"]):
            # События от других файлов в папке не должны повторять тот же вопрос.
            self._deferred_revision = hash(data)
            return False

        self._deferred_revision = None
        self._display_vehicle(data, root, preview_only=preview_only)
        logging.info("Reloaded externally modified file: %s", path)
        return False

    def _matching_object_row(self, elements):
        """Ищет прежний объект даже после вставки или перестановки строк игрой."""
        selected = self.objectList.selectedItems()
        if not selected:
            return -1
        old = selected[0].data(Qt.UserRole)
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

    def _display_vehicle(self, data, root, *, preview_only=False):
        """Заменяет список и значения полей только после успешного разбора XML."""
        # Матрица именованного объекта лежит во вложенном <o>. Это тот же самый
        # объект, поэтому отдельной строкой такой <o> не показываем.
        matrix_parts = set()
        titles = []
        elements = []
        for tag in ("c", "o"):
            for el in root.iter(tag):
                title = self._object_title(el, matrix_parts)
                if title is None:
                    continue
                if tag == "c":
                    matrix_parts.add(self.find_matrix_element(el))
                titles.append(title)
                elements.append(el)

        row = self._matching_object_row(elements)
        self.current_data = data
        self.current_tree = ET.ElementTree(root)
        self._component_positions = None
        self._set_preview_only(preview_only)
        with QSignalBlocker(self.objectList):
            self.objectList.clear()
        if row < 0:
            self.reset_object_selection()
        if not titles:
            self._add_placeholder(self.objectList, "no_objects")
            self.code_editor.refresh()
            self.visualization.file_changed()
            return

        # В большой постройке десятки тысяч объектов. Добавлять строки по одной
        # в несколько раз дольше, чем все сразу.
        self.objectList.addItems(titles)
        with QSignalBlocker(self.objectList.model()):
            for i, el in enumerate(elements):
                self.objectList.item(i).setData(Qt.UserRole, el)
        if self.objectSearchEdit.text():
            self.filter_objects(self.objectSearchEdit.text())
        if row >= 0:
            self.objectList.setCurrentRow(row)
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

    def find_matrix_element(self, element):
        """Возвращает элемент, в котором лежит матрица объекта.

        Игра не записывает единичную матрицу. Тогда это <o>, в который матрица
        попадёт, если пользователь её изменит.
        """
        if element.get("r"):
            return element

        nested = list(element.iter("o"))
        for child in nested:
            if child.get("r"):
                return child

        return nested[0] if nested else element

    def find_attribute_owner(self, element, attribute):
        """Возвращает сам элемент или вложенный <o>, в котором есть атрибут."""
        if element.get(attribute) is not None:
            return element

        for child in element.iter("o"):
            if child.get(attribute) is not None:
                return child

        return None

    def _remember_loaded_values(self, matrix_values, wheel_values):
        """Запоминает значения из файла, чтобы отличать правки пользователя."""
        edits = self.matrix_edits + self.wheel_edits
        self.loaded_values = {
            edit: (edit.text(), value)
            for edit, value in zip(edits, matrix_values + wheel_values)
        }

    def _update_edit_summary(self):
        selected = self.objectList.selectedItems()
        if self.current_object_element is None or not selected:
            self.objectSummaryLabel.clear()
            self.objectSummaryLabel.setToolTip("")
            return

        # Edit группирует имена и безымянные объекты, а 3D идёт по XML.
        # Строим индекс один раз при первом выборе, без создания 3D-модели.
        if self._component_positions is None:
            components = list(iter_vehicle_components(self.current_tree.getroot()))
            self._component_positions = {}
            for number, (element, obj, body_id) in enumerate(components, 1):
                position = (number, len(components), body_id)
                self._component_positions[element] = self._component_positions[obj] = position

        item = selected[0]
        position = self._component_positions.get(item.data(Qt.UserRole))
        if position is None:
            # В упрощённых XML бывают отдельные <o> вне компонентов транспорта.
            position = (self.objectList.row(item) + 1, self.objectList.count(), "")
        self._set_object_summary(self.objectSummaryLabel, *position)

    def on_object_selected(self, item):
        """Показывает координаты, матрицу и параметры колеса выбранного объекта."""
        target = item.data(Qt.UserRole)
        if target is None:
            self.reset_object_selection()
            return

        # 1. Ищем матрицу (r). Если её нет в файле, показываем единичную, но
        # запишем, только если пользователь её изменит.
        self.current_object_element = self.find_matrix_element(target)
        self._update_edit_summary()
        self._show_coordinates(self._object_coordinates(target, self.current_object_element))
        self._set_save_enabled(True)
        r_str = self.current_object_element.get("r") or "1,0,0,0,1,0,0,0,1"

        values = r_str.split(",")
        if len(values) != 9:
            values = ["0"] * 9

        for le, val in zip(self.matrix_edits, values):
            le.setText(val)

        # 2. Ищем параметры колеса и запоминаем, в каком элементе они лежат
        self.wheel_elements = [
            self.find_attribute_owner(target, attribute) for attribute in WHEEL_ATTRS
        ]
        wheel_values = []
        for edit, owner, attribute in zip(self.wheel_edits, self.wheel_elements, WHEEL_ATTRS):
            value = owner.get(attribute) if owner is not None else ""
            wheel_values.append(value)
            edit.setText(value)
            edit.setEnabled(owner is not None)

        self._remember_loaded_values(values, wheel_values)

        logging.debug("Matrix loaded: %s", [le.text()
                      for le in self.matrix_edits])
        logging.debug("Wheel params loaded: %s", [
                      le.text() for le in self.wheel_edits])

    def filter_files(self, *_):
        """Фильтрует файлы по тексту и опционально скрывает похожие названия."""
        search_text = self.vehicleSearchEdit.text().lower().strip()
        remove_similar = self.hide_similar

        for i in range(self.vehicleList.count()):
            item = self.vehicleList.item(i)
            if search_text in item.text().lower():
                item.setHidden(False)
            else:
                item.setHidden(True)

        if remove_similar:
            # Из каждой группы похожих оставляем первый подходящий под поиск файл
            shown_names = set()
            for i in range(self.vehicleList.count()):
                item = self.vehicleList.item(i)
                if item.isHidden():
                    continue
                name = base_vehicle_name(
                    item.text(), self.filter_marks, self.filter_version_words)
                if name in shown_names:
                    item.setHidden(True)
                else:
                    shown_names.add(name)

        total_count = 0
        hidden_count = 0

        for i in range(self.vehicleList.count()):
            item = self.vehicleList.item(i)
            if item.text() in NO_FILES_TEXTS:
                continue
            total_count += 1
            if item.isHidden():
                hidden_count += 1

        self._show_vehicle_count(total_count, hidden_count)

    def filter_objects(self, text):
        """Скрывает объекты, не подходящие под поиск."""
        search_text = text.lower().strip()
        for i in range(self.objectList.count()):
            item = self.objectList.item(i)
            if search_text in item.text().lower():
                item.setHidden(False)
            else:
                item.setHidden(True)

    def _validate_and_collect(self, edits, allow_empty=False):
        """Проверяет значения QLineEdit. Возвращает список строк и список неверных полей."""
        result = []
        invalid_edits = []
        for le in edits:
            # Поле не трогали: оставляем значение ровно таким, как в файле
            shown_text, file_value = self.loaded_values.get(le, (None, None))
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

    def _create_backup(self):
        """Создаёт бэкап текущего файла. При ошибке бросает исключение."""
        bak1 = self.current_file_path + ".bak1"
        if os.path.exists(bak1) and filecmp.cmp(self.current_file_path, bak1, shallow=False):
            # Так бывает, если прошлая запись не удалась. Повторные попытки
            # вытеснили бы полезные бэкапы одинаковыми копиями.
            logging.info(f"Backup skipped: {bak1} already matches the file")
            return

        # Сначала делаем копию под временным именем. Если она не удастся
        # (нет места, нет прав), прежние бэкапы останутся целыми.
        temp_backup = self.current_file_path + ".bak.tmp"
        try:
            shutil.copy2(self.current_file_path, temp_backup)

            # Удаляем копии за пределами нового лимита (например, после
            # уменьшения количества с 10 до 3), затем сдвигаем bak1 -> bakN.
            folder_path, file_name = os.path.split(self.current_file_path)
            for old_backup in list_files(folder_path, rf"^{re.escape(file_name)}\.bak\d+$"):
                backup_number = int(re.search(r"\d+$", old_backup).group())
                if backup_number >= self.backup_count:
                    os.remove(old_backup)

            for backup_number in range(self.backup_count - 1, 0, -1):
                source = f"{self.current_file_path}.bak{backup_number}"
                destination = f"{self.current_file_path}.bak{backup_number + 1}"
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
            f"Backup created in {bak1}; retention limit={self.backup_count}")

    def _confirm_save_without_backup(self, error):
        """Показывает причину сбоя бэкапа и спрашивает, сохранять ли без него."""
        texts = TEXTS[self.current_lang]
        return self._ask(
            texts["backup_failed_text"].format(self._error_reason(error)),
            texts["backup_failed_save"], texts["tip_save_without_backup"]
        )

    def save_matrix_changes(self):
        """Записывает значения матрицы и параметров колеса в XML-элемент."""
        texts = TEXTS[self.current_lang]

        if self.preview_only or self.code_editor.modified:
            return
        if self.current_object_element is None:
            logging.warning("No object selected")
            return
        if not self.current_file_path or not os.path.exists(self.current_file_path):
            logging.error("Save failed: File not found.")
            self._show_message(
                texts["save_failed_text"].format(texts["reason_no_file"]))
            return
        if self.current_tree is None:
            logging.error("Save failed: XML tree is not loaded.")
            return

        matrix_values, invalid_matrix = self._validate_and_collect(self.matrix_edits)
        wheel_values, invalid_wheel = self._validate_and_collect(
            self.wheel_edits, allow_empty=True
        )
        if invalid_matrix or invalid_wheel:
            self._show_invalid_fields(invalid_matrix + invalid_wheel)
            return

        # 1. Собираем только то, что изменил пользователь
        # (элемент, атрибут, новое значение или None для удаления)
        changes = []
        if matrix_values != [self.loaded_values[le][1] for le in self.matrix_edits]:
            changes.append((self.current_object_element,
                           "r", ",".join(matrix_values)))
        for owner, attribute, le, new_value in zip(
            self.wheel_elements, WHEEL_ATTRS, self.wheel_edits, wheel_values
        ):
            if owner is not None and new_value != self.loaded_values[le][1]:
                changes.append((owner, attribute, new_value or None))

        if not changes:
            # Бэкап тоже не нужен: одинаковые копии вытеснили бы полезные
            logging.info("Nothing to save: no values were changed.")
            self._show_success(texts["save_no_changes"])
            return

        # 2. Подготавливаем новую версию XML
        try:
            element_numbers = {id(el): i for i, el in enumerate(
                self.current_tree.iter())}
            numbered_changes = {}
            for element, attribute, value in changes:
                number = element_numbers[id(element)]
                numbered_changes.setdefault(number, {})[attribute] = value

            new_data = patch_attributes(self.current_data, numbered_changes)
        except Exception as error:
            self._show_message(texts["save_failed_text"].format(self._error_reason(error))
                               + "\n\n" + texts["save_failed_hint"])
            return
        if not self._write_selected_xml(new_data):
            return

        # 3. Файл записан, повторяем те же изменения в памяти
        self.current_data = new_data
        for element, attribute, value in changes:
            if value is None:
                element.attrib.pop(attribute, None)
                # Удалённый параметр остаётся видимым, как и отсутствующий при загрузке.
                if attribute in WHEEL_ATTRS:
                    index = WHEEL_ATTRS.index(attribute)
                    self.wheel_elements[index] = None
                    self.wheel_edits[index].clear()
                    self.wheel_edits[index].setEnabled(False)
            else:
                element.set(attribute, value)
        self._remember_loaded_values(matrix_values, wheel_values)
        self.code_editor.refresh()
        self.visualization.file_changed()

        changes_text = ", ".join(
            f"{attribute} removed" if value is None else f"{attribute}={value}"
            for _element, attribute, value in changes
        )
        logging.info(f"Saved in {self.current_file_path}: {changes_text}")
        self._show_success(texts["save_ok"])

    def _write_selected_xml(self, new_data):
        """Общая проверка версии, создание бэкапа и запись из формы и из кода."""
        if self.preview_only:
            return False
        texts = TEXTS[self.current_lang]
        # Сохранение может опередить уведомление от файловой системы.
        if not self._sync_selected_file(for_save=True):
            return False

        # Сохраняем бэкап
        if self.autosave_enabled:
            try:
                self._create_backup()
            except Exception as e:
                logging.error(f"Failed to create backup: {e}")
                if not self._confirm_save_without_backup(e):
                    logging.info("Save cancelled: no backup was created.")
                    return False
                logging.warning(
                    "Saving without a backup at the user's request.")
        else:
            logging.info("Autosave is disabled. Skipping backup creation.")

        try:
            # Пока создавался бэкап или пользователь отвечал на вопрос,
            # игра могла снова сохранить файл.
            if not self._sync_selected_file(for_save=True):
                return False
            replace_file(self.current_file_path, new_data)
        except Exception as e:
            logging.error(f"Save error: {e}")
            message = texts["save_failed_text"].format(self._error_reason(e))
            self._show_message(message + "\n\n" + texts["save_failed_hint"])
            return False

        self._watch_current_file()
        return True

    def restore_backup(self):
        """Восстанавливает предыдущую версию файла из самого свежего бекапа."""
        if self.preview_only:
            return
        texts = TEXTS[self.current_lang]

        if not self.current_file_path:
            logging.warning("File not selected.")
            self._show_message(texts["no_file_selected_text"])
            return

        bak_to_restore = self._latest_backup()
        if not bak_to_restore:
            logging.warning("No backups found.")
            self._show_message(texts["no_backups_text"])
            return

        if not self.code_editor.confirm_discard():
            return

        # Бэкап занимает место постройки одним действием: при сбое на месте
        # останутся и прежний файл, и бэкап
        try:
            os.replace(bak_to_restore, self.current_file_path)
            logging.info(f"File successfully restored from {bak_to_restore}")
        except Exception as e:
            logging.error(f"Restore error: {e}")
            self._show_message(
                texts["restore_failed_text"].format(self._error_reason(e)))
            return

        self.code_editor.refresh(force=True)
        self._show_success(texts["restore_ok"])

        file_name = os.path.basename(self.current_file_path)
        for i in range(self.vehicleList.count()):
            item = self.vehicleList.item(i)
            if item.text() == file_name:
                self.on_file_selected(item)
                break

    def _find_backups(self):
        """Возвращает бэкапы в открытой папке. Если папка не открыта, возвращает None."""
        folder_path = self.current_folder_path
        if not folder_path or not os.path.isdir(folder_path):
            return None

        # Берём только имена, которые создаёт приложение: ship.xml.bak1. Номер
        # может быть больше текущего лимита.
        return list_files(folder_path, r"\.xml\.bak\d+$")

    def clear_all_backups(self, parent=None):
        """Удаляет только те файлы, для которых пользователь подтвердил очистку."""
        texts = TEXTS[self.current_lang]
        backup_files = self._find_backups()
        if backup_files is None:
            self._show_message(texts["no_folder_text"], parent)
            return
        if not backup_files:
            self._show_message(texts["no_backups_in_folder_text"], parent)
            return

        if not self._ask(
            texts["clear_backups_text"].format(
                folder=self.current_folder_path, count=len(backup_files)
            ),
            texts["clear_backups_accept"], texts["tip_delete_backups"],
            parent, destructive=True,
        ):
            return

        deleted_count = 0
        last_error = None
        for bak_file in backup_files:
            try:
                os.remove(bak_file)
                logging.info(f"Deleted backup: {bak_file}")
                deleted_count += 1
            except OSError as e:
                logging.error(f"Failed to delete {bak_file}: {e}")
                last_error = e

        logging.info(
            f"Cleared {deleted_count} backup(s) in folder: {self.current_folder_path}")
        if last_error is None:
            self._show_success(texts["backups_deleted"].format(deleted_count))
        else:
            self._show_message(texts["backups_delete_failed_text"].format(
                failed=len(backup_files) - deleted_count, total=len(backup_files),
                reason=self._error_reason(last_error)
            ), parent)

    def clear_all_logs(self, parent=None):
        """Удаляет все журналы приложения из папки 'logs', чужие файлы не трогает."""
        if getattr(sys, 'frozen', False):
            app_dir = os.path.dirname(sys.executable)
        else:
            app_dir = os.path.dirname(os.path.abspath(__file__))

        log_dir = os.path.join(app_dir, "logs")

        texts = TEXTS[self.current_lang]
        if not os.path.exists(log_dir):
            self._show_success(texts["logs_deleted"].format(0))
            return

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
            setup_logging(self.log_retention_weeks)
        except OSError as error:
            errors.append((log_dir, error))
        for path, error in errors:
            logging.error(f"Failed to clear log {path}: {error}")
        logging.info(f"Cleared {deleted_count} log file(s).")
        if errors:
            self._show_message(texts["logs_clear_failed"].format(
                self._error_reason(errors[-1][1])), parent)
        else:
            self._show_success(texts["logs_deleted"].format(deleted_count))

    def apply_language(self):
        """Обновляет подписи и перевод Qt, сохраняя выделение в списках."""
        self._translate_widgets()
        self._update_folder_label(self.current_folder_path)
        self._set_save_enabled(self.current_object_element is not None)
        self._apply_qt_language()
        self._retranslate_lists()
        self.filter_files()
        self.filter_objects(self.objectSearchEdit.text())

    def _set_folder(self, folder_path):
        """Меняет путь и сбрасывает выбор файла и объекта из предыдущей папки."""
        self.current_folder_path = folder_path
        self._update_folder_label(folder_path)
        with QSignalBlocker(self.vehicleList):
            self.vehicleList.clear()
        self.reset_file_selection()

    def closeEvent(self, event):
        if not self.code_editor.confirm_discard():
            event.ignore()
            return
        super().closeEvent(event)

    def clear_folder_selection(self):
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
        folder_path = self._choose_folder()
        if not folder_path or not self.code_editor.confirm_discard():
            return

        self._show_tab(self.editTab)
        self._set_folder(folder_path)
        logging.info(f"Opened folder: {folder_path}")

        xml_files = list_files(folder_path, r"\.xml$")

        if not xml_files:
            self._add_placeholder(self.vehicleList, "no_files")
            self.filter_files()
            return

        for file_path in xml_files:
            file_name = os.path.basename(file_path)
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
