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
from locales import TEXTS
from custom_widgets import ShadowContainer

# Импорт компонентов PySide6
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QFileDialog, QListWidgetItem, QDialog, QMessageBox, QLabel
from PySide6.QtGui import QDesktopServices, QIcon, QFontDatabase
from PySide6.QtCore import Qt, QPoint, QUrl, QPropertyAnimation, QEasingCurve, QTimer, QSettings, QTranslator, QLibraryInfo, QSignalBlocker

# Обработчик логов с ротацией по дате
from logging.handlers import TimedRotatingFileHandler

# Загрузка интерфейса из .ui файла
from PySide6.QtUiTools import loadUiType


# Компилируем регулярку один раз на уровне модуля.
# Подходит любая обычная запись числа, включая экспоненту: 1, -0.5, .5, -4.37E-08.
# [0-9] вместо \d, потому что \d пропускает и нелатинские цифры, например "１".
NUMBER_RE = re.compile(r"^[+-]?([0-9]+([.,][0-9]*)?|[.,][0-9]+)([eE][+-]?[0-9]+)?$")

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
                edits.append((*spans[name][1], quoted.encode("ascii", "xmlcharrefreplace")))
            else:
                new_attribute = f" {name}={quoted}"
                edits.append(
                    (position, position, new_attribute.encode("ascii", "xmlcharrefreplace"))
                )

        for start, end, text in sorted(edits, key=lambda edit: edit[0], reverse=True):
            data = data[:start] + text + data[end:]

    return data


# Роль элемента списка, в которой лежит ключ перевода служебной строки,
# например "(объекты не найдены)". По нему строка переводится при смене языка.
PLACEHOLDER_ROLE = Qt.UserRole + 1


def resource_path(relative_path):
    """Возвращает абсолютный путь к ресурсу (работает в PyInstaller и при запуске из скрипта)."""
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


# Слова перед номером версии: "boat v2", "tank mk3"
VERSION_WORDS = frozenset((
    "v", "ver", "version", "mk", "mark", "rev", "в", "версия",
))

# Пометки в конце названия, которые не делают постройку другой. Первая строка -
# то, что добавляет к имени копии Windows на языках приложения.
VERSION_MARKS = frozenset((
    "copy", "копия", "kopie", "copia", "copie", "コピー", "副本", "複製", "複本",
    "old", "new", "final", "backup", "test", "wip", "fixed", "alpha", "beta",
    "старый", "старая", "старое", "новый", "новая", "новое", "финал", "тест",
    "save"
))


def base_vehicle_name(file_name):
    """Возвращает название постройки без версии, номера и пометок вроде "copy".

    Две постройки похожи, если эти названия совпали. Сходство строк (difflib)
    не подходит: у "fire truck" и "dump truck" оно выше, чем у файла и его копии.

    Номер отбрасываем, только если он похож на номер версии. Короткие имена
    (Mi-8, T-34) и трёхзначные номера (Boeing 737) считаем названиями моделей:
    лучше показать лишний файл, чем скрыть другую постройку.
    """
    name = os.path.splitext(file_name)[0].lower()
    words = re.findall(r"[^\W\d_]+|\d+", name)

    while len(words) > 1:
        if words[-1] in VERSION_MARKS:
            words.pop()
            continue

        # Номера в конце: одно число или несколько, как в "1.2"
        start = len(words)
        while start > 0 and words[start - 1].isdigit():
            start -= 1
        numbers = words[start:]
        if not numbers:
            break

        if start > 1 and words[start - 1] in VERSION_WORDS:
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

    logging.info("Application is running")

    # Удаляем устаревшие файлы логов независимо от того, в какой день
    # они были созданы (приложение использует отдельное имя файла на день).
    cutoff_timestamp = datetime.datetime.now().timestamp() - retention_days * 86400
    for file_path in list_files(log_dir, LOG_NAME_PATTERN):
        try:
            if os.path.getmtime(file_path) < cutoff_timestamp:
                os.remove(file_path)
        except OSError as e:
            logging.warning(f"Failed to delete old log {file_path}: {e}")


Ui_MainWindow, _ = loadUiType(resource_path("form.ui"))


class MainWindow(QMainWindow, Ui_MainWindow):
    def __init__(self, parent=None, app_settings=None):
        super().__init__(parent)
        self.app_settings = app_settings or QSettings("Vortex845", "StormworksXMLEditor")

        QFontDatabase.addApplicationFont(resource_path("assets/fonts/Inter_18pt-Regular.ttf"))
        QFontDatabase.addApplicationFont(resource_path("assets/fonts/Inter_18pt-SemiBold.ttf"))

        self.load_settings()
        self.qt_translator = QTranslator(self)  # надписи самого Qt

        self.current_data = None  # содержимое выбранного файла, байты
        self.current_tree = None
        self.current_object_element = None
        self.wheel_elements = []  # элементы, в которых лежат параметры колеса
        self.loaded_values = {}  # поле -> (текст в поле, значение в файле)
        self.current_file_path = None
        self.current_folder_path = None

        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlag(Qt.FramelessWindowHint)

        self.setupUi(self)

        # === Общие коллекции полей ===
        self.matrix_edits = [
            self.lineEditM1, self.lineEditM2, self.lineEditM3,
            self.lineEditM4, self.lineEditM5, self.lineEditM6,
            self.lineEditM7, self.lineEditM8, self.lineEditM9
        ]
        self.add_edits = [self.lineEditAdd1, self.lineEditAdd2, self.lineEditAdd3]
        self.add_labels = [self.labelAdd1, self.labelAdd2, self.labelAdd3]
        for label, edit in zip(self.add_labels, self.add_edits):
            label.hide()
            edit.hide()
        # Отметка об ошибке снимается, как только поле исправляют
        for edit in self.matrix_edits + self.add_edits:
            edit.textChanged.connect(lambda _text, e=edit: self._mark_invalid(e, False))

        # === ОСТАЛЬНОЙ КОД ===
        self.overlay = QWidget(self.contentWidget)
        self.overlay.setObjectName("overlay")
        self.overlay.setAttribute(Qt.WA_StyledBackground, True)
        self.overlay.setGeometry(0, 0, self.width(), self.height() - 85)
        self.overlay.setStyleSheet("""
            QWidget#overlay {
                background-color: rgba(0, 0, 0, 150);
                margin: 8px;
                border-radius: 16px;
            }
        """)
        self.overlay.hide()
        self.overlay.raise_()
        self.overlay.mousePressEvent = self.overlay_clicked

        self.setFixedSize(1024, 720)
        self.move(100, 100)

        self.panelContainer = ShadowContainer(self.infoPanel, self.centralwidget)
        self.panelContainer.setGeometry(1000, 1000, 300, 400)
        self.panelContainer.raise_()
        self.infoPanel_x = 1024

        self.settingsOverlay = QWidget(self.centralwidget)
        self.settingsOverlay.setObjectName("settingsOverlay")
        self.settingsOverlay.setAttribute(Qt.WA_StyledBackground, True)
        self.settingsOverlay.hide()

        # Уведомление об успешном действии, само исчезает через 4 секунды
        self.statusToast = QLabel(self.centralwidget)
        self.statusToast.setObjectName("statusToast")
        self.statusToast.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.statusToast.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(4000)
        self._toast_timer.timeout.connect(self.statusToast.hide)

        self.filterPanel.hide()
        self.btnFilter.clicked.connect(self.toggle_filter_panel)

        self.tabWidget.tabBar().hide()

        self.filterOverlay = QWidget(self.editTab)
        self.filterOverlay.setObjectName("filterOverlay")
        self.filterOverlay.setAttribute(Qt.WA_StyledBackground, True)
        self.filterOverlay.setGeometry(self.editTab.rect())
        self.filterOverlay.setStyleSheet("background-color: transparent;")
        self.filterOverlay.hide()
        self.filterOverlay.mousePressEvent = self.filter_overlay_clicked
        self.filterOverlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self.listWidget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listWidget_2.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listWidget.setTextElideMode(Qt.ElideRight)
        self.listWidget_2.setTextElideMode(Qt.ElideRight)

        self.anim = QPropertyAnimation(self.panelContainer, b"pos")
        self.anim.setDuration(300)
        self.anim.setEasingCurve(QEasingCurve.InOutQuad)

        self._drag_pos = QPoint()

        # === Debounce для фильтров поиска ===
        self._file_filter_timer = QTimer(self)
        self._file_filter_timer.setSingleShot(True)
        self._file_filter_timer.setInterval(200)
        self._file_filter_timer.timeout.connect(self.filter_files)
        self.searchFile.textChanged.connect(lambda: self._file_filter_timer.start())

        self._object_filter_timer = QTimer(self)
        self._object_filter_timer.setSingleShot(True)
        self._object_filter_timer.setInterval(200)
        self._object_filter_timer.timeout.connect(
            lambda: self.filter_objects(self.searchObject.text())
        )
        self.searchObject.textChanged.connect(lambda: self._object_filter_timer.start())

        self.btnInfo.clicked.connect(self.toggle_btnInfo)
        self.btnClose.clicked.connect(self.close)
        self.btnMinimize.clicked.connect(self.showMinimized)
        self.btnOpenFolder.clicked.connect(self.open_folder_and_load_xml)
        self.btnHome.clicked.connect(lambda: self.tabWidget.setCurrentWidget(self.homeTab))
        self.btnEdit.clicked.connect(lambda: self.tabWidget.setCurrentWidget(self.editTab))
        self.btnSettings.clicked.connect(self.open_settings)
        self.btnSaveMatrix.clicked.connect(self.save_matrix_changes)
        # Кнопка становится доступной только после выбора объекта
        self.btnSaveMatrix.setEnabled(False)
        self.btnRestoreBackup.clicked.connect(self.restore_backup)

        self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(0))

        # itemClicked не срабатывает при выборе с клавиатуры, поэтому следим
        # и за выделением: сохраняться должен тот объект, который выделен.
        self.listWidget.itemClicked.connect(self.on_file_selected)
        self.listWidget.itemSelectionChanged.connect(self.on_file_selection_changed)
        self.listWidget_2.itemSelectionChanged.connect(self.on_object_selection_changed)

        self.tabWidget.currentChanged.connect(self.on_tab_changed)

        self.chkRemoveSimilar.toggled.connect(self.filter_files)

        self.titleBar.mousePressEvent = self.titleBar_mouse_press
        self.titleBar.mouseMoveEvent = self.titleBar_mouse_move

        self.infoLabel_4.setOpenExternalLinks(True)

        self.rightContainer.setProperty("editMode", "false")

        qss_path = resource_path("assets/styles/main.qss")
        with open(qss_path, "r", encoding="utf-8") as f:
            self.setStyleSheet(f.read())

        self.apply_background_style()

        # Применяем язык при старте (чтобы подписи полей сразу получили локализованный текст)
        self.apply_language()

    def load_settings(self):
        """Загружает настройки прошлого запуска. Неизвестные значения заменяет обычными."""
        saved_lang = self.app_settings.value("language", "en")
        self.current_lang = saved_lang if saved_lang in TEXTS else "en"

        saved_bg = self.app_settings.value("background", "gradient")
        self.current_bg = saved_bg if saved_bg in ("gradient", "white") else "gradient"

        # Храним как 0 или 1: логические значения QSettings возвращает строкой
        # "false", а непустая строка в Python считается истиной.
        self.autosave_enabled = bool(
            read_int_setting(self.app_settings, "autosave_enabled", 1, 0, 1)
        )
        self.backup_count = read_int_setting(self.app_settings, "backup_count", 3, 3, 10)
        self.log_retention_weeks = read_int_setting(
            self.app_settings, "log_retention_weeks", 1, 1, 4
        )

    def store_settings(self):
        """Сохраняет настройки для следующего запуска."""
        self.app_settings.setValue("language", self.current_lang)
        self.app_settings.setValue("background", self.current_bg)
        self.app_settings.setValue("autosave_enabled", int(self.autosave_enabled))
        self.app_settings.setValue("backup_count", self.backup_count)
        self.app_settings.setValue("log_retention_weeks", self.log_retention_weeks)
        self.app_settings.sync()
        if self.app_settings.status() != QSettings.NoError:
            logging.error("Failed to store settings: they will be lost after restart.")

    def apply_background_style(self):
        """Применяет выбранный стиль фона к rightContainer."""
        self.rightContainer.setProperty("bgStyle", self.current_bg)
        self.rightContainer.style().unpolish(self.rightContainer)
        self.rightContainer.style().polish(self.rightContainer)

    def open_settings(self):
        """Открывает окно настроек по центру главного окна."""
        self.settingsOverlay.setGeometry(self.centralwidget.rect())
        self.settingsOverlay.show()
        self.settingsOverlay.raise_()

        settings = SettingsWindow(
            self, self.current_lang, self.autosave_enabled, self.current_bg,
            self.backup_count, self.log_retention_weeks,
            confirm_clear_backups=self._confirm_clear_backups
        )

        center_x = self.geometry().center().x() - settings.width() // 2
        center_y = self.geometry().center().y() - settings.height() // 2
        settings.move(center_x, center_y)

        if settings.exec() == QDialog.Accepted:
            new_lang_code = settings.get_selected_lang_code()
            if new_lang_code != self.current_lang:
                self.current_lang = new_lang_code
                self.apply_language()

            self.autosave_enabled = settings.chk_autosave.isChecked()
            self.backup_count = settings.get_backup_count()
            new_log_retention_weeks = settings.get_log_retention_weeks()
            self.log_retention_weeks = max(1, min(4, int(new_log_retention_weeks)))
            # Повторно применяем срок хранения, даже если он не изменился:
            # это также удалит файлы, срок которых уже истёк.
            setup_logging(self.log_retention_weeks)

            if settings.combo_bg.currentIndex() == 1:
                self.current_bg = "white"
            else:
                self.current_bg = "gradient"
            self.apply_background_style()

            self.store_settings()
            logging.info(
                f"Settings saved: Lang={new_lang_code}, "
                f"Autosave={self.autosave_enabled}, Bg={self.current_bg}, "
                f"BackupCount={self.backup_count}, "
                f"LogRetentionWeeks={self.log_retention_weeks}"
            )

            # Кнопки очистки тоже закрывают окно, поэтому остальные настройки
            # к этому моменту уже сохранены и не теряются.
            if settings.clear_backups_requested:
                self.clear_all_backups()
            elif settings.clear_logs_requested:
                self.clear_all_logs()

        self.settingsOverlay.hide()

    def reset_object_selection(self):
        """Забывает выбранный объект, очищает поля и запрещает сохранение."""
        self.current_object_element = None
        self.wheel_elements = []
        self.loaded_values = {}
        self.btnSaveMatrix.setEnabled(False)

        for le in self.matrix_edits:
            le.clear()
        for label, edit in zip(self.add_labels, self.add_edits):
            edit.clear()
            edit.setEnabled(False)
            label.hide()
            edit.hide()

    def reset_file_selection(self):
        """Забывает выбранный файл вместе с его объектами."""
        self.current_file_path = None
        self.current_data = None
        self.current_tree = None
        self.listWidget_2.clear()
        self.searchObject.clear()
        self.reset_object_selection()

    def on_file_selection_changed(self):
        """Реагирует на смену выделения в списке построек."""
        self.reset_file_selection()

        # При клике мышью файл загрузит itemClicked, второй раз его не читаем
        selected = self.listWidget.selectedItems()
        if selected and QApplication.mouseButtons() == Qt.NoButton:
            self.on_file_selected(selected[0])

    def on_object_selection_changed(self):
        """Реагирует на смену выделения в списке объектов."""
        selected = self.listWidget_2.selectedItems()
        if selected:
            self.on_object_selected(selected[0])
        else:
            self.reset_object_selection()

    def on_file_selected(self, item):
        """Заполняет второй список объектами из выбранного XML-файла."""
        self.reset_file_selection()

        file_path = item.data(Qt.UserRole)
        if not file_path:
            return

        # Путь запоминаем, даже если файл удалён с диска: его ещё можно
        # восстановить из бэкапа.
        self.current_file_path = file_path

        try:
            with open(file_path, "rb") as f:
                data = f.read()
            root = ET.fromstring(data)
            # Нулевые байты в исправном XML бывают только в UTF-16. Точечная
            # запись (patch_attributes) на неё не рассчитана и испортила бы файл.
            if b"\0" in data:
                raise LookupError("UTF-16 is not supported")
            self.current_data = data
            self.current_tree = ET.ElementTree(root)
        except Exception as e:
            logging.error(f"Failed to open {file_path}: {e}")
            self._show_open_error(e)
            return

        # Матрица именованного объекта лежит во вложенном <o>. Это тот же самый
        # объект, поэтому отдельной строкой такой <o> не показываем.
        matrix_parts = {
            id(self.find_matrix_element(el)) for el in root.iter("c") if el.get("d")
        }
        titles = []
        elements = []
        for tag in ("c", "o"):
            for el in root.iter(tag):
                if id(el) in matrix_parts and not el.get("d"):
                    continue
                title = self._object_title(el)
                if title is not None:
                    titles.append(title)
                    elements.append(el)

        if not titles:
            self._add_placeholder(self.listWidget_2, "no_objects")
            return

        # В большой постройке десятки тысяч объектов. Добавлять строки по одной
        # в несколько раз дольше, чем все сразу.
        self.listWidget_2.addItems(titles)
        with QSignalBlocker(self.listWidget_2.model()):
            for i, el in enumerate(elements):
                self.listWidget_2.item(i).setData(Qt.UserRole, el)

    def _object_title(self, element):
        """Возвращает название для списка объектов или None, если показывать нечего."""
        name = element.get("d")
        if name:
            return name
        if element.tag != "o" or not element.get("r"):
            return None

        texts = TEXTS[self.current_lang]
        vp = element.find("vp")
        if vp is None:
            return texts["unnamed_object_no_coords"]
        return texts["unnamed_object"].format(
            x=vp.get("x", "0"), y=vp.get("y", "0"), z=vp.get("z", "0")
        )

    def _add_placeholder(self, list_widget, key):
        """Добавляет в список служебную строку вместо файлов или объектов."""
        item = QListWidgetItem(TEXTS[self.current_lang][key])
        item.setData(PLACEHOLDER_ROLE, key)
        list_widget.addItem(item)

    def _retranslate_lists(self):
        """Переводит строки, которые уже показаны в списках."""
        texts = TEXTS[self.current_lang]
        for list_widget in (self.listWidget, self.listWidget_2):
            for i in range(list_widget.count()):
                item = list_widget.item(i)
                key = item.data(PLACEHOLDER_ROLE)
                if key:
                    item.setText(texts[key])

        for i in range(self.listWidget_2.count()):
            item = self.listWidget_2.item(i)
            element = item.data(Qt.UserRole)
            if element is not None:
                item.setText(self._object_title(element))

        # Названия изменились, поэтому поиск по ним применяем заново
        self.filter_objects(self.searchObject.text())

    def _apply_qt_language(self):
        """Переводит надписи самого Qt, например в окне выбора папки."""
        QApplication.removeTranslator(self.qt_translator)
        folder_path = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
        if self.qt_translator.load(f"qtbase_{self.current_lang}", folder_path):
            QApplication.installTranslator(self.qt_translator)
        elif self.current_lang != "en":  # английский встроен в Qt
            logging.warning(f"Qt translation not found: {self.current_lang}")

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

    def _remember_loaded_values(self, matrix_values, add_values):
        """Запоминает значения из файла, чтобы отличать правки пользователя."""
        edits = self.matrix_edits + self.add_edits
        self.loaded_values = {
            edit: (edit.text(), value)
            for edit, value in zip(edits, matrix_values + add_values)
        }

    def on_object_selected(self, item):
        """Заполняет 9 LineEdit значениями матрицы и доп. параметрами колеса."""
        target = item.data(Qt.UserRole)
        if target is None:
            self.reset_object_selection()
            return

        # 1. Ищем матрицу (r). Если её нет в файле, показываем единичную, но
        # запишем, только если пользователь её изменит.
        self.current_object_element = self.find_matrix_element(target)
        self.btnSaveMatrix.setEnabled(True)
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
        add_values = []
        for edit, label, owner, attribute in zip(
            self.add_edits, self.add_labels, self.wheel_elements, WHEEL_ATTRS
        ):
            if owner is not None:
                add_values.append(owner.get(attribute))
                edit.setText(owner.get(attribute))
                edit.setEnabled(True)
                label.show()
                edit.show()
            else:
                add_values.append("")
                edit.clear()
                edit.setEnabled(False)
                label.hide()
                edit.hide()

        self._remember_loaded_values(values, add_values)

        logging.debug("Matrix loaded: %s", [le.text() for le in self.matrix_edits])
        logging.debug("Wheel params loaded: %s", [le.text() for le in self.add_edits])

    def filter_files(self, *_):
        """Фильтрует файлы по тексту и опционально скрывает похожие названия."""
        search_text = self.searchFile.text().lower().strip()
        remove_similar = self.chkRemoveSimilar.isChecked()

        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            if search_text in item.text().lower():
                item.setHidden(False)
            else:
                item.setHidden(True)

        if remove_similar:
            # Из каждой группы похожих оставляем первый подходящий под поиск файл
            shown_names = set()
            for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                if item.isHidden():
                    continue
                name = base_vehicle_name(item.text())
                if name in shown_names:
                    item.setHidden(True)
                else:
                    shown_names.add(name)

        total_count = 0
        hidden_count = 0

        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            if item.text() in NO_FILES_TEXTS:
                continue
            total_count += 1
            if item.isHidden():
                hidden_count += 1

        if hidden_count > 0:
            text = TEXTS[self.current_lang]["file_count_filtered"].format(total_count, hidden_count)
        else:
            text = TEXTS[self.current_lang]["file_count"].format(total_count)

        self.fileCount.setText(text)

    def filter_objects(self, text):
        """Скрывает объекты, не подходящие под поиск."""
        search_text = text.lower().strip()
        for i in range(self.listWidget_2.count()):
            item = self.listWidget_2.item(i)
            if search_text in item.text().lower():
                item.setHidden(False)
            else:
                item.setHidden(True)

    def _validate_and_collect(self, edits, label_prefix, allow_empty=False):
        """Проверяет значения QLineEdit. Возвращает список строк и список неверных полей."""
        result = []
        invalid_edits = []
        for i, le in enumerate(edits, start=1):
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
                    f"Save aborted: invalid value in {label_prefix}{i}: '{le.text()}' "
                    f"(only numbers allowed)"
                )
                self._mark_invalid(le, True)
                invalid_edits.append(le)
                continue
            # В файл дробные числа пишем только с точкой: запятая в атрибуте "r"
            # разделяет значения матрицы.
            result.append(raw.replace(",", "."))
        return result, invalid_edits

    def _mark_invalid(self, edit, invalid):
        """Выделяет поле с неверным значением или снимает выделение."""
        value = "true" if invalid else "false"
        if edit.property("invalid") == value:
            return
        edit.setProperty("invalid", value)
        edit.style().unpolish(edit)
        edit.style().polish(edit)

    def _show_invalid_fields(self, invalid_edits):
        """Перечисляет неверные поля и ставит курсор в первое из них."""
        texts = TEXTS[self.current_lang]
        names = [
            texts["field_matrix"].format(i)
            for i, edit in enumerate(self.matrix_edits, start=1) if edit in invalid_edits
        ]
        names += [
            label.text()
            for label, edit in zip(self.add_labels, self.add_edits) if edit in invalid_edits
        ]
        self._show_message(texts["invalid_values_text"].format("\n".join(names)))
        invalid_edits[0].setFocus()
        invalid_edits[0].selectAll()

    def _show_success(self, text):
        """Показывает короткое уведомление, которое не нужно закрывать."""
        self.statusToast.setText(text)
        self.statusToast.adjustSize()
        x = (self.centralwidget.width() - self.statusToast.width()) // 2
        self.statusToast.move(x, 20)
        self.statusToast.show()
        self.statusToast.raise_()
        self._toast_timer.start()

    def _create_message_box(self, text, parent=None):
        """Создаёт окно предупреждения без кнопок."""
        box = QMessageBox(parent or self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(TEXTS[self.current_lang]["title"])
        box.setTextFormat(Qt.PlainText)
        box.setText(text)
        return box

    def _show_message(self, text, parent=None):
        """Показывает предупреждение, которое пользователь закрывает сам."""
        # Прежнее уведомление об успехе рядом с ошибкой сбивало бы с толку
        self.statusToast.hide()
        box = self._create_message_box(text, parent)
        box.addButton(QMessageBox.Ok)
        box.exec()

    def _ask(self, text, accept_text, parent=None):
        """Спрашивает согласие. Возвращает True, только если нажата кнопка accept_text."""
        self.statusToast.hide()
        box = self._create_message_box(text, parent)
        btn_accept = box.addButton(accept_text, QMessageBox.AcceptRole)
        btn_cancel = box.addButton(
            TEXTS[self.current_lang]["settings_cancel"], QMessageBox.RejectRole
        )
        # Enter, Esc и закрытие окна не должны означать согласие
        box.setDefaultButton(btn_cancel)
        box.setEscapeButton(btn_cancel)
        box.exec()
        return box.clickedButton() == btn_accept

    def _show_open_error(self, error):
        """Объясняет, почему выбранная постройка не открылась."""
        texts = TEXTS[self.current_lang]
        self._add_placeholder(self.listWidget_2, "file_not_opened")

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

        logging.info(f"Backup created in {bak1}; retention limit={self.backup_count}")

    def _confirm_save_without_backup(self, error):
        """Показывает причину сбоя бэкапа и спрашивает, сохранять ли без него."""
        texts = TEXTS[self.current_lang]
        return self._ask(
            texts["backup_failed_text"].format(self._error_reason(error)),
            texts["backup_failed_save"]
        )

    def save_matrix_changes(self):
        """Записывает значения матрицы и параметров колеса в XML-элемент."""
        texts = TEXTS[self.current_lang]

        if self.current_object_element is None:
            logging.warning("No object selected")
            return
        if not self.current_file_path or not os.path.exists(self.current_file_path):
            logging.error("Save failed: File not found.")
            self._show_message(texts["save_failed_text"].format(texts["reason_no_file"]))
            return
        if self.current_tree is None:
            logging.error("Save failed: XML tree is not loaded.")
            return

        matrix_values, invalid_matrix = self._validate_and_collect(
            self.matrix_edits, "matrix cell M"
        )
        add_values, invalid_add = self._validate_and_collect(
            self.add_edits, "additional field Add", allow_empty=True
        )
        if invalid_matrix or invalid_add:
            self._show_invalid_fields(invalid_matrix + invalid_add)
            return

        # 1. Собираем только то, что изменил пользователь
        changes = []  # (элемент, атрибут, новое значение или None для удаления)
        if matrix_values != [self.loaded_values[le][1] for le in self.matrix_edits]:
            changes.append((self.current_object_element, "r", ",".join(matrix_values)))
        for owner, attribute, le, new_value in zip(
            self.wheel_elements, WHEEL_ATTRS, self.add_edits, add_values
        ):
            if new_value != self.loaded_values[le][1]:
                changes.append((owner, attribute, new_value or None))

        if not changes:
            # Бэкап тоже не нужен: одинаковые копии вытеснили бы полезные
            logging.info("Nothing to save: no values were changed.")
            self._show_success(texts["save_no_changes"])
            return

        # 2. Сохраняем бэкапы
        if self.autosave_enabled:
            try:
                self._create_backup()
            except Exception as e:
                logging.error(f"Failed to create backup: {e}")
                if not self._confirm_save_without_backup(e):
                    logging.info("Save cancelled: no backup was created.")
                    return
                logging.warning("Saving without a backup at the user's request.")
        else:
            logging.info("Autosave is disabled. Skipping backup creation.")

        # 3. Сохраняем файл
        try:
            element_numbers = {id(el): i for i, el in enumerate(self.current_tree.iter())}
            numbered_changes = {}
            for element, attribute, value in changes:
                number = element_numbers[id(element)]
                numbered_changes.setdefault(number, {})[attribute] = value

            new_data = patch_attributes(self.current_data, numbered_changes)
            replace_file(self.current_file_path, new_data)
        except Exception as e:
            logging.error(f"Save error: {e}")
            message = texts["save_failed_text"].format(self._error_reason(e))
            self._show_message(message + "\n\n" + texts["save_failed_hint"])
            return

        # 4. Файл записан, повторяем те же изменения в памяти
        self.current_data = new_data
        for element, attribute, value in changes:
            if value is None:
                element.attrib.pop(attribute, None)
            else:
                element.set(attribute, value)
        self._remember_loaded_values(matrix_values, add_values)

        changes_text = ", ".join(
            f"{attribute} removed" if value is None else f"{attribute}={value}"
            for _element, attribute, value in changes
        )
        logging.info(f"Saved in {self.current_file_path}: {changes_text}")
        self._show_success(texts["save_ok"])

    def restore_backup(self):
        """Восстанавливает предыдущую версию файла из самого свежего бекапа."""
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

        # Бэкап занимает место постройки одним действием: при сбое на месте
        # останутся и прежний файл, и бэкап
        try:
            os.replace(bak_to_restore, self.current_file_path)
            logging.info(f"File successfully restored from {bak_to_restore}")
        except Exception as e:
            logging.error(f"Restore error: {e}")
            self._show_message(texts["restore_failed_text"].format(self._error_reason(e)))
            return

        self._show_success(texts["restore_ok"])

        file_name = os.path.basename(self.current_file_path)
        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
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

    def _confirm_clear_backups(self, parent):
        """Спрашивает, удалять ли все бэкапы. Вызывается из окна настроек."""
        texts = TEXTS[self.current_lang]
        backup_files = self._find_backups()
        if backup_files is None:
            self._show_message(texts["no_folder_text"], parent)
            return False
        if not backup_files:
            self._show_message(texts["no_backups_in_folder_text"], parent)
            return False

        return self._ask(
            texts["clear_backups_text"].format(
                folder=self.current_folder_path, count=len(backup_files)
            ),
            texts["clear_backups_accept"],
            parent
        )

    def clear_all_backups(self):
        """Удаляет все бэкапы в открытой папке. Согласие уже получено в окне настроек."""
        texts = TEXTS[self.current_lang]
        backup_files = self._find_backups()
        if backup_files is None:
            logging.warning("No folder selected. Cannot clear backups.")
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

        logging.info(f"Cleared {deleted_count} backup(s) in folder: {self.current_folder_path}")
        if last_error is None:
            self._show_success(texts["backups_deleted"].format(deleted_count))
        else:
            self._show_message(texts["backups_delete_failed_text"].format(
                failed=len(backup_files) - deleted_count, total=len(backup_files),
                reason=self._error_reason(last_error)
            ))

    def clear_all_logs(self):
        """Удаляет все журналы приложения из папки 'logs', чужие файлы не трогает."""
        if getattr(sys, 'frozen', False):
            app_dir = os.path.dirname(sys.executable)
        else:
            app_dir = os.path.dirname(os.path.abspath(__file__))

        log_dir = os.path.join(app_dir, "logs")

        if not os.path.exists(log_dir):
            logging.warning("Logs folder does not exist.")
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
                errors.append(f"Failed to delete log {file_path}: {e}")

        # Журнал снова открыт, теперь в него можно записать и ошибки
        setup_logging(self.log_retention_weeks)
        for error in errors:
            logging.error(error)

        if deleted_count > 0:
            logging.info(f"Cleared {deleted_count} log file(s).")
        else:
            logging.info("No log files found to clear.")

    def overlay_clicked(self, event):
        """Закрывает панель информации при клике на затемнение."""
        if event.button() == Qt.LeftButton:
            self.toggle_btnInfo()

    def on_tab_changed(self, index):
        """Меняет фон при переключении вкладок."""
        is_edit = (index == 1)
        self.rightContainer.setProperty("editMode", "true" if is_edit else "false")
        self.rightContainer.style().unpolish(self.rightContainer)
        self.rightContainer.style().polish(self.rightContainer)

    def apply_language(self):
        """Обновляет текст интерфейса при смене языка."""
        texts = TEXTS[self.current_lang]

        self.btnOpenFolder.setText(texts["open_btn"])
        self.btnOpenFolder.setStyleSheet(f"font-size: {texts['open_btn_size']};")
        self.btnSaveMatrix.setText(texts["savematrix_btn"])
        self.btnSaveMatrix.setStyleSheet(f"font-size: {texts['savematrix_btn_size']};")
        self.btnRestoreBackup.setText(texts["restore_backup_btn"])

        self.infoLabel.setText(texts["info_title"])
        self.infoLabel_2.setText(texts["info_text"])
        self.listLabel.setText(texts["vehiclelist_text"])
        self.listLabel_2.setText(texts["objectlist_text"])
        self.searchFile.setPlaceholderText(texts["search_files_placeholder"])
        self.searchObject.setPlaceholderText(texts["search_objects_placeholder"])
        self.listLabel_3.setText(texts["matrix_text"])
        self.listLabel_4.setText(texts["addsettings_text"])

        self.infoLabel_3.setText(texts["home_title"])
        self.infoLabel_4.setText(texts["home_links"])

        self.chkRemoveSimilar.setText(texts["filter_remove_similar"])

        self.setWindowTitle(texts["title"])

        # Обновляем подписи дополнительных полей (они всегда видимы)
        wheel_display_names = [
            texts["param_wheel_size"],
            texts["param_stiffness"],
            texts["param_damping"],
        ]
        for i, lbl in enumerate(self.add_labels):
                lbl.setText(wheel_display_names[i])

        self._apply_qt_language()
        self._retranslate_lists()
        self.filter_files()

    def toggle_btnInfo(self):
        """Показывает/скрывает панель информации."""
        if self.infoPanel_x == 1024:
            self.overlay.show()
            self.overlay.raise_()
            self.panelContainer.raise_()
            self.leftBar.raise_()

            self.anim.setStartValue(QPoint(1024, 80))
            self.anim.setEndValue(QPoint(734, 80))
            self.infoPanel_x = 734
        else:
            self.anim.setStartValue(QPoint(734, 80))
            self.anim.setEndValue(QPoint(1024, 80))
            self.infoPanel_x = 1024
            self.overlay.hide()
        self.anim.start()

    def filter_overlay_clicked(self, event):
        """Закрывает панель фильтра при клике вне её."""
        if event.button() == Qt.LeftButton:
            self.toggle_filter_panel()

    def toggle_filter_panel(self):
        """Мгновенно показывает или скрывает панель фильтра."""
        if self.filterPanel.isVisible():
            self.filterPanel.hide()
            self.filterOverlay.hide()
        else:
            btn_pos = self.btnFilter.mapTo(self.editTab, QPoint(0, 0))
            x = btn_pos.x()
            y = btn_pos.y() + self.btnFilter.height() + 5
            self.filterPanel.move(x, y)

            self.filterOverlay.setGeometry(self.editTab.rect())
            self.filterOverlay.show()
            self.filterOverlay.raise_()
            self.filterOverlay.setAttribute(Qt.WA_TransparentForMouseEvents, False)

            self.filterPanel.raise_()
            self.filterPanel.show()
            self.btnFilter.raise_()

    def open_folder_and_load_xml(self):
        """Открывает диалог выбора папки и загружает XML-файлы."""
        self.settingsOverlay.setGeometry(self.centralwidget.rect())
        self.settingsOverlay.show()
        self.settingsOverlay.raise_()

        try:
            dialog = QFileDialog(self)
            dialog.setWindowTitle(TEXTS[self.current_lang]["select_folder"])
            dialog.setFileMode(QFileDialog.Directory)
            dialog.setOption(QFileDialog.ShowDirsOnly, True)
            dialog.setOption(QFileDialog.DontUseNativeDialog, True)
            dialog.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
            dialog.setFixedSize(620, 420)
            dialog.setSizeGripEnabled(False)

            if dialog.exec() == QFileDialog.Accepted:
                folder_path = dialog.selectedFiles()[0]
            else:
                return

            if not folder_path:
                return

            self.current_folder_path = folder_path
            logging.info(f"Opened folder: {folder_path}")

            # Файл и объект из прежней папки больше не выбраны
            self.listWidget.clear()
            self.reset_file_selection()
            self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(0))

            xml_files = list_files(folder_path, r"\.xml$")

            if not xml_files:
                self._add_placeholder(self.listWidget, "no_files")
                self.filter_files()
                return

            for file_path in xml_files:
                file_name = os.path.basename(file_path)
                item = QListWidgetItem(file_name)
                item.setData(Qt.UserRole, file_path)
                self.listWidget.addItem(item)

            self.listWidget_2.clear()
            self.filter_files()

        finally:
            self.settingsOverlay.hide()

    def titleBar_mouse_press(self, event):
        """Запоминает позицию для перетаскивания окна."""
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def titleBar_mouse_move(self, event):
        """Перетаскивает окно за заголовок с ограничением по границам экрана."""
        if event.buttons() & Qt.LeftButton:
            new_pos = event.globalPosition().toPoint() - self._drag_pos
            screen = QApplication.primaryScreen().availableGeometry()
            x = max(screen.left(), min(new_pos.x(), screen.right() - self.width()))
            y = max(screen.top(), min(new_pos.y(), screen.bottom() - self.height()))
            self.move(x, y)
            event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)

    app_settings = QSettings("Vortex845", "StormworksXMLEditor")
    setup_logging(read_int_setting(app_settings, "log_retention_weeks", 1, 1, 4))

    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "vortex845.stormworks.xmleditor"
        )

    icon_path = "assets/icons/app_icon.ico"
    app.setWindowIcon(QIcon(icon_path))

    widget = MainWindow(app_settings=app_settings)
    widget.show()
    sys.exit(app.exec())