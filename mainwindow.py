# This Python file uses the following encoding: utf-8
import logging
import sys
import os
import glob
import difflib
import re
import xml.etree.ElementTree as ET
import shutil
import datetime

# Импорт пользовательских модулей и окон
from settingswindow import SettingsWindow
from locales import TEXTS
from custom_widgets import VerticalLabel, ShadowContainer

# Импорт компонентов PySide6
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QFileDialog, QListWidgetItem, QDialog
from PySide6.QtGui import QDesktopServices, QIcon, QFontDatabase
from PySide6.QtCore import Qt, QPoint, QUrl, QPropertyAnimation, QEasingCurve, QTimer

# Обработчик логов с ротацией по дате
from logging.handlers import TimedRotatingFileHandler

# Загрузка интерфейса из .ui файла
from PySide6.QtUiTools import loadUiType


# Компилируем регулярку один раз на уровне модуля
NUMBER_RE = re.compile(r"^-?\d+([.,]\d+)?$")

# Атрибуты параметров колеса (единый список для всех методов)
WHEEL_ATTRS = ("wheel_size", "stiffness_factor", "damping_factor")

# Множество строк "нет файлов" для всех языков (для подсчёта в счётчике)
NO_FILES_TEXTS = {t.get("no_files", "") for t in TEXTS.values()}


def resource_path(relative_path):
    """Возвращает абсолютный путь к ресурсу (работает в PyInstaller и при запуске из скрипта)."""
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def setup_logging():
    """Настраивает ежедневную ротацию логов в папке 'logs' рядом с программой."""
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

    current_date = datetime.datetime.now().strftime("%Y-%m-%d")
    log_file = os.path.join(log_dir, f"app_{current_date}.log")

    logger = logging.getLogger()
    logger.setLevel(logging.INFO)

    if logger.hasHandlers():
        logger.handlers.clear()

    handler = TimedRotatingFileHandler(
        log_file,
        when="midnight",
        interval=1,
        backupCount=7,
        encoding="utf-8"
    )

    formatter = logging.Formatter(
        '%(asctime)s [%(levelname)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    logging.info("Application is running")


Ui_MainWindow, _ = loadUiType(resource_path("form.ui"))


class MainWindow(QMainWindow, Ui_MainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)

        QFontDatabase.addApplicationFont(resource_path("assets/fonts/Inter_18pt-Regular.ttf"))
        QFontDatabase.addApplicationFont(resource_path("assets/fonts/Inter_18pt-SemiBold.ttf"))

        self.current_lang = "en"
        self.autosave_enabled = True
        self.current_bg = "gradient"

        self.current_tree = None
        self.current_object_element = None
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
        self.btnRestoreBackup.clicked.connect(self.restore_backup)

        self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(0))

        self.listWidget.itemClicked.connect(self.on_file_selected)
        self.listWidget_2.itemClicked.connect(self.on_object_selected)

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

        settings = SettingsWindow(self, self.current_lang, self.autosave_enabled, self.current_bg)

        center_x = self.geometry().center().x() - settings.width() // 2
        center_y = self.geometry().center().y() - settings.height() // 2
        settings.move(center_x, center_y)

        if settings.exec() == QDialog.Accepted:
            if settings.clear_backups_requested:
                self.clear_all_backups()
            elif settings.clear_logs_requested:
                self.clear_all_logs()
            else:
                new_lang_code = settings.get_selected_lang_code()
                if new_lang_code != self.current_lang:
                    self.current_lang = new_lang_code
                    self.apply_language()

                self.autosave_enabled = settings.chk_autosave.isChecked()

                if settings.combo_bg.currentIndex() == 1:
                    self.current_bg = "white"
                else:
                    self.current_bg = "gradient"
                self.apply_background_style()

                logging.info(
                    f"Settings saved: Lang={new_lang_code}, "
                    f"Autosave={self.autosave_enabled}, Bg={self.current_bg}"
                )

        self.settingsOverlay.hide()

    def on_file_selected(self, item):
        """Заполняет второй список объектами из выбранного XML-файла."""
        self.listWidget_2.clear()
        self.searchObject.clear()

        # Сбрасываем поля матрицы и доп. значения
        for le in self.matrix_edits:
            le.clear()
        for label, edit in zip(self.add_labels, self.add_edits):
                edit.clear()
                edit.setEnabled(False)

                label.hide()
                edit.hide()

        file_path = item.data(Qt.UserRole)
        if not file_path or not os.path.exists(file_path):
            return

        self.current_file_path = file_path
        self.current_tree = None
        self.current_object_element = None

        try:
            tree = ET.parse(file_path)
            root = tree.getroot()
            self.current_tree = tree
        except ET.ParseError as e:
            self.listWidget_2.addItem(f"Parse error: {e}")
            return

        for tag in ("c", "o"):
            for el in root.iter(tag):
                name = el.get("d")
                if name:
                    obj_item = QListWidgetItem(name)
                elif tag == "o" and el.get("r"):
                    vp = el.find("vp")
                    if vp is not None:
                        pos = f"x={vp.get('x','0')} y={vp.get('y','0')} z={vp.get('z','0')}"
                    else:
                        pos = "no"
                    obj_item = QListWidgetItem(f"object cords:{pos}")
                else:
                    continue

                obj_item.setData(Qt.UserRole, el)
                self.listWidget_2.addItem(obj_item)

        if self.listWidget_2.count() == 0:
            self.listWidget_2.addItem("(objects not found)")

    def find_attribute(self, element, attribute):
        """Ищет атрибут в текущем XML-элементе и его дочерних элементах <o>."""
        if element is None:
                return None

        value = element.get(attribute)
        if value is not None:
                return value

        for child in element.iter("o"):
                value = child.get(attribute)
                if value is not None:
                        return value

        return None

    def on_object_selected(self, item):
        """Заполняет 9 LineEdit значениями матрицы и доп. параметрами колеса."""
        target = item.data(Qt.UserRole)
        if target is None:
            return

        self.current_object_element = target

        # 1. Ищем матрицу (r)
        r_str = target.get("r")

        if not r_str:
            for child in target.iter("o"):
                r_str = child.get("r")
                if r_str:
                    self.current_object_element = child
                    break

        if not r_str:
            r_str = "1,0,0,0,1,0,0,0,1"

        values = r_str.split(",")
        if len(values) != 9:
            values = ["0"] * 9

        for le, val in zip(self.matrix_edits, values):
            le.setText(val)

        # 2. Ищем специфичные параметры колеса
        texts = TEXTS[self.current_lang]
        wheel_display_names = [
            texts["param_wheel_size"],
            texts["param_stiffness"],
            texts["param_damping"],
        ]

        for i, attr_name in enumerate(WHEEL_ATTRS):
            found_val = target.get(attr_name)

            # Если у самого элемента нет, ищем у вложенных <o>
            if found_val is None:
                for child in target.iter("o"):
                    found_val = child.get(attr_name)
                    if found_val is not None:
                        break

            for edit, label, attribute in zip(
                self.add_edits,
                self.add_labels,
                WHEEL_ATTRS
            ):
                value = self.find_attribute(target, attribute)

                if value is not None:
                        edit.setText(value)
                        edit.setEnabled(True)
                        label.show()
                        edit.show()
                else:
                        edit.clear()
                        edit.setEnabled(False)
                        label.hide()
                        edit.hide()

        logging.debug("Matrix loaded: %s", [le.text() for le in self.matrix_edits])
        logging.debug("Wheel params loaded: %s", [le.text() for le in self.add_edits])

    def filter_files(self, *_):
        """Фильтрует файлы по тексту и опционально убирает похожие названия."""
        search_text = self.searchFile.text().lower().strip()
        remove_similar = self.chkRemoveSimilar.isChecked()

        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            if search_text in item.text().lower():
                item.setHidden(False)
            else:
                item.setHidden(True)

        if remove_similar:
            visible_items = []
            for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                if not item.isHidden():
                    visible_items.append(item)

            kept_names = []
            for item in visible_items:
                name_lower = item.text().lower()
                name_clean = name_lower.replace(".xml", "")

                is_similar = False
                for kept_name in kept_names:
                    matcher = difflib.SequenceMatcher(None, name_clean, kept_name)
                    if matcher.ratio() > 0.5:
                        is_similar = True
                        break

                if is_similar:
                    item.setHidden(True)
                else:
                    kept_names.append(name_clean)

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
        """Проверяет значения QLineEdit и возвращает список строк или None при ошибке."""
        result = []
        for i, le in enumerate(edits, start=1):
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
                return None
            result.append(raw)
        return result

    def save_matrix_changes(self):
        """Записывает значения матрицы и параметров колеса в XML-элемент."""
        if self.current_object_element is None:
            logging.warning("No object selected")
            return
        if not self.current_file_path or not os.path.exists(self.current_file_path):
            logging.error("Save failed: File not found.")
            return
        if self.current_tree is None:
            logging.error("Save failed: XML tree is not loaded.")
            return

        matrix_values = self._validate_and_collect(self.matrix_edits, "matrix cell M")
        if matrix_values is None:
            return

        add_values = self._validate_and_collect(self.add_edits, "additional field Add", allow_empty=True)
        if add_values is None:
            return

        # 1. Сохраняем бэкапы
        if self.autosave_enabled:
            bak1 = self.current_file_path + ".bak1"
            bak2 = self.current_file_path + ".bak2"
            bak3 = self.current_file_path + ".bak3"

            try:
                if os.path.exists(bak2):
                    shutil.copy2(bak2, bak3)
                if os.path.exists(bak1):
                    shutil.copy2(bak1, bak2)
                shutil.copy2(self.current_file_path, bak1)
                logging.info(f"Backup created in {bak1}")
            except Exception as e:
                logging.error(f"Failed to create backup: {e}")
        else:
            logging.info("Autosave is disabled. Skipping backup creation.")

        # 2. Сохраняем матрицу
        new_r_str = ",".join(matrix_values)
        self.current_object_element.set("r", new_r_str)

        # 3. Сохраняем параметры колеса
        target_el = self.current_object_element
        for attr_name, new_val in zip(WHEEL_ATTRS, add_values):
            if new_val:
                target_el.set(attr_name, new_val)
            else:
                if attr_name in target_el.attrib:
                    del target_el.attrib[attr_name]

        # 4. Сохраняем файл
        try:
            self.current_tree.write(
                self.current_file_path,
                encoding="UTF-8",
                xml_declaration=True
            )
            # Пишем wheel в лог только если хотя бы одно значение непустое
            non_empty_wheel = [
                (attr, val) for attr, val in zip(WHEEL_ATTRS, add_values) if val
            ]
            if non_empty_wheel:
                wheel_str = ", ".join(f"{attr}={val}" for attr, val in non_empty_wheel)
                logging.info(
                    f"Saved in {self.current_file_path}: r={new_r_str}, "
                    f"wheel=[{wheel_str}]"
                )
            else:
                logging.info(
                    f"Saved in {self.current_file_path}: r={new_r_str}"
                )
        except Exception as e:
            logging.error(f"Save error: {e}")

    def restore_backup(self):
        """Восстанавливает предыдущую версию файла из самого свежего бекапа."""
        if not self.current_file_path:
            logging.warning("File not selected.")
            return

        bak1 = self.current_file_path + ".bak1"
        bak2 = self.current_file_path + ".bak2"
        bak3 = self.current_file_path + ".bak3"

        bak_to_restore = None
        if os.path.exists(bak1):
            bak_to_restore = bak1
        elif os.path.exists(bak2):
            bak_to_restore = bak2
        elif os.path.exists(bak3):
            bak_to_restore = bak3

        if not bak_to_restore:
            logging.warning("No backups found.")
            return

        try:
            shutil.copy2(bak_to_restore, self.current_file_path)
            logging.info(f"File successfully restored from {bak_to_restore}")
            os.remove(bak_to_restore)
        except Exception as e:
            logging.error(f"Restore error: {e}")
            return

        file_name = os.path.basename(self.current_file_path)
        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            if item.text() == file_name:
                self.on_file_selected(item)
                break

    def clear_all_backups(self):
        """Удаляет ВСЕ .bak файлы в текущей открытой папке."""
        if not self.current_folder_path or not os.path.exists(self.current_folder_path):
            logging.warning("No folder selected. Cannot clear backups.")
            return

        folder_path = self.current_folder_path
        deleted_count = 0

        for ext in (".bak1", ".bak2", ".bak3"):
            search_pattern = os.path.join(folder_path, f"*{ext}")
            backup_files = glob.glob(search_pattern)

            for bak_file in backup_files:
                try:
                    os.remove(bak_file)
                    logging.info(f"Deleted backup: {bak_file}")
                    deleted_count += 1
                except Exception as e:
                    logging.error(f"Failed to delete {bak_file}: {e}")

        if deleted_count > 0:
            logging.info(f"Cleared {deleted_count} backup(s) in folder: {folder_path}")
        else:
            logging.info(f"No backups found to clear in folder: {folder_path}")

    def clear_all_logs(self):
        """Удаляет все файлы логов из папки 'logs'."""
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
        for file_name in os.listdir(log_dir):
            file_path = os.path.join(log_dir, file_name)
            if os.path.isfile(file_path):
                try:
                    os.remove(file_path)
                    deleted_count += 1
                except Exception as e:
                    print(f"Failed to delete log file {file_path}: {e}")

        setup_logging()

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

            self.listWidget.clear()
            self.listWidget_2.clear()
            self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(0))

            search_pattern = os.path.join(folder_path, "*.xml")
            xml_files = glob.glob(search_pattern)

            if not xml_files:
                self.listWidget.addItem(TEXTS[self.current_lang]["no_files"])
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
    setup_logging()

    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "vortex845.stormworks.xmleditor"
        )

    app = QApplication(sys.argv)

    icon_path = "assets/icons/app_icon.ico"
    app.setWindowIcon(QIcon(icon_path))

    widget = MainWindow()
    widget.show()
    sys.exit(app.exec())