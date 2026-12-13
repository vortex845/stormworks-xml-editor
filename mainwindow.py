# This Python file uses the following encoding: utf-8
import logging
import sys
import os
import glob
import difflib
import xml.etree.ElementTree as ET
import shutil

from settingswindow import SettingsWindow
from locales import TEXTS
from custom_widgets import VerticalLabel, ShadowContainer

from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QFileDialog, QListWidgetItem, QDialog
from PySide6.QtGui import QDesktopServices, QIcon, QFontDatabase
from PySide6.QtCore import Qt, QPoint, QUrl, QPropertyAnimation, QEasingCurve

from logging.handlers import TimedRotatingFileHandler

#from PySide6.QtUiTools import loadUiType
from ui_form import Ui_MainWindow
def resource_path(relative_path):
    """Возвращает путь к файлу"""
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

    # Создаем папку, если её нет
    if not os.path.exists(log_dir):
        try:
            os.makedirs(log_dir, exist_ok=True)
        except Exception as e:
            print(f"Не удалось создать папку для логов: {e}")
            return

    log_file = os.path.join(log_dir, "app.log")

    logger = logging.getLogger()
    logger.setLevel(logging.INFO)

    if logger.hasHandlers():
        logger.handlers.clear()

    # Обработчик с ежедневной ротацией (храним 7 дней)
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

#Ui_MainWindow, _ = loadUiType(resource_path("form.ui"))

class MainWindow(QMainWindow, Ui_MainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)

        QFontDatabase.addApplicationFont(resource_path("assets/fonts/Inter_18pt-Regular.ttf"))
        QFontDatabase.addApplicationFont(resource_path("assets/fonts/Inter_18pt-SemiBold.ttf"))

        self.current_lang = "en"
        self.autosave_enabled = True

        #сохранение дерева
        self.current_tree = None
        self.current_object_element = None

        # === ПРОЗРАЧНОСТЬ И FRAMELESS — ДО setupUi ===
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlag(Qt.FramelessWindowHint)

        self.setupUi(self)

        self.matrix_edits = [
            self.lineEditM1, self.lineEditM2, self.lineEditM3,
            self.lineEditM4, self.lineEditM5, self.lineEditM6,
            self.lineEditM7, self.lineEditM8, self.lineEditM9
        ]

        self.overlay = QWidget(self.contentWidget)
        self.overlay.setObjectName("overlay")

        self.overlay.setAttribute(Qt.WA_StyledBackground, True)

        top_offset = 0
        bottom_offset = 85
        self.overlay.setGeometry(
            0,
            top_offset,
            self.width(),
            self.height() - bottom_offset
        )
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

        # === Оверлей для настроек ===
        self.settingsOverlay = QWidget(self.centralwidget)
        self.settingsOverlay.setObjectName("settingsOverlay")
        self.settingsOverlay.setAttribute(Qt.WA_StyledBackground, True)
        self.settingsOverlay.hide()
        #---

        self.filterPanel.hide()
        self.btnFilter.clicked.connect(self.toggle_filter_panel)

        self.tabWidget.tabBar().hide()

        # === Оверлей для панели фильтра (прозрачный) ===
        self.filterOverlay = QWidget(self.editTab) # Лежит внутри вкладки Edit
        self.filterOverlay.setObjectName("filterOverlay")
        self.filterOverlay.setAttribute(Qt.WA_StyledBackground, True)

                # Занимает всю область вкладки Edit
        self.filterOverlay.setGeometry(self.editTab.rect())
        self.filterOverlay.setStyleSheet("background-color: transparent;")
        self.filterOverlay.hide()

                # Привязываем клик к закрытию панели
        self.filterOverlay.mousePressEvent = self.filter_overlay_clicked

                # Запрещаем оверлею перехватывать клики, когда он скрыт или не нужен
        self.filterOverlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)


        # Блокировка горизонтального скроллбара и обрезка текста
        self.listWidget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listWidget_2.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listWidget.setTextElideMode(Qt.ElideRight)
        self.listWidget_2.setTextElideMode(Qt.ElideRight)

        # Создаем анимацию для свойства "pos" (позиция)
        self.anim = QPropertyAnimation(self.panelContainer, b"pos")
        self.anim.setDuration(300) # Длительность в миллисекундах (0.3 сек)
        self.anim.setEasingCurve(QEasingCurve.InOutQuad) # Плавное начало и конец

        self._drag_pos = QPoint()

        #
        self.searchFile.textChanged.connect(self.filter_files)
        self.searchObject.textChanged.connect(self.filter_objects)

        # === ПОДКЛЮЧЕНИЕ КНОПОК ===
        self.btnInfo.clicked.connect(self.toggle_btnInfo)
        self.btnClose.clicked.connect(self.close)
        self.btnMinimize.clicked.connect(self.showMinimized)

        self.btnOpenFolder.clicked.connect(self.open_folder_and_load_xml)

        self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(0))

        self.btnHome.clicked.connect(lambda: self.tabWidget.setCurrentWidget(self.homeTab))
        self.btnEdit.clicked.connect(lambda: self.tabWidget.setCurrentWidget(self.editTab))

        self.btnSettings.clicked.connect(self.open_settings)

        self.btnSaveMatrix.clicked.connect(self.save_matrix_changes)

        self.btnRestoreBackup.clicked.connect(self.restore_backup)

        self.current_file_path = None
        self.current_folder_path = None

        self.listWidget.itemClicked.connect(self.on_file_selected) #подключение сигнала выбора файла
        self.listWidget_2.itemClicked.connect(self.on_object_selected)

        self.tabWidget.currentChanged.connect(self.on_tab_changed)

        self.chkRemoveSimilar.toggled.connect(self.filter_files)

        # === ПЕРЕТАСКИВАНИЕ ОКНА ЗА titleBar ===
        self.titleBar.mousePressEvent = self.titleBar_mouse_press
        self.titleBar.mouseMoveEvent = self.titleBar_mouse_move

        #---
        self.infoLabel_4.setOpenExternalLinks(True)

        self.rightContainer.setProperty("editMode", "false")

        # === QSS ===
#        qss_path = "assets/styles/main.qss"
        qss_path = resource_path("assets/styles/main.qss")

        with open(qss_path, "r", encoding="utf-8") as f:
            self.setStyleSheet(f.read())

    def open_settings(self):
        """Открывает окно настроек по центру главного окна."""
        self.settingsOverlay.setGeometry(self.centralwidget.rect())
        # 1. Показываем затемнение
        self.settingsOverlay.show()
        self.settingsOverlay.raise_()

        settings = SettingsWindow(self, self.current_lang, self.autosave_enabled)

        # Центрируем
        center_x = self.geometry().center().x() - settings.width() // 2
        center_y = self.geometry().center().y() - settings.height() // 2
        settings.move(center_x, center_y)

        if settings.exec() == QDialog.Accepted:
                # === 1. ПРОВЕРКА НА ОЧИСТКУ БЭКАПОВ ===
                if settings.clear_backups_requested:
                        self.clear_all_backups()
                else:
                        # === 1. ПРИМЕНЯЕМ ЯЗЫК ===
                        # Берем код языка напрямую из окна настроек
                        new_lang_code = settings.get_selected_lang_code()

                        if new_lang_code != self.current_lang:
                                self.current_lang = new_lang_code
                                self.apply_language()

                        # === 2. ПРИМЕНЯЕМ АВТОСОХРАНЕНИЕ ===
                        self.autosave_enabled = settings.chk_autosave.isChecked()
                        logging.info(f"Settings saved: Lang={new_lang_code}, Autosave={self.autosave_enabled}")
        self.settingsOverlay.hide()

    def on_file_selected(self, item):
        """Заполняет второй список объектами из выбранного XML-файла."""
        self.listWidget_2.clear()
        self.searchObject.clear()

        # Очищаем поля матрицы
        for le in self.matrix_edits:
                le.clear()

        file_path = item.data(Qt.UserRole)
        if not file_path or not os.path.exists(file_path):
            return

        self.current_file_path = file_path          # <-- СОХРАНЯЕМ ПУТЬ ЗДЕСЬ
        self.current_tree = None
        self.current_object_element = None

        try:
            tree = ET.parse(file_path)
            root = tree.getroot()
            self.current_tree = tree
        except ET.ParseError as e:
            self.listWidget_2.addItem(f"Parse error: {e}")
            return

        # Собираем объекты: компоненты (<c>) и подобъекты (<o>) с атрибутом d
        for tag in ("c", "o"):
            for el in root.iter(tag):
                name = el.get("d")
                if name:
                    item = QListWidgetItem(name)
                elif tag == "o" and el.get("r"):
                    vp = el.find("vp")
                    if vp is not None:
                        pos = f"x={vp.get('x','0')} y={vp.get('y','0')} z={vp.get('z','0')}"
                    else:
                        pos = "no"
                    item = QListWidgetItem(f"object cords:{pos}")
                else:
                    continue

                item.setData(Qt.UserRole, el)   # <-- сохраняем ссылку на XML-элемент
                self.listWidget_2.addItem(item)

        if self.listWidget_2.count() == 0:
            self.listWidget_2.addItem("(objects not found)")

    def on_object_selected(self, item):
                """Заполняет 9 LineEdit значениями матрицы выбранного объекта."""
                target = item.data(Qt.UserRole)
                if target is None:
                    return

                self.current_object_element = target

                # 1) Пробуем взять r у самого элемента
                r_str = target.get("r")

                # 2) Если нет — ищем у вложенных <o>
                if not r_str:
                    for child in target.iter("o"):
                        r_str = child.get("r")
                        if r_str:
                            self.current_object_element = child
                            break

                # 3) Если всё равно нет — единичная матрица
                if not r_str:
                    r_str = "1,0,0,0,1,0,0,0,1"

                values = r_str.split(",")
                if len(values) != 9:
                    values = ["0"] * 9

                for le, val in zip(self.matrix_edits, values):
                    le.setText(val)
                logging.debug("Matrix loaded:", [le.text() for le in self.matrix_edits])

    def filter_files(self, *args):
        """Фильтрует файлы по тексту и опционально убирает похожие названия."""
        search_text = self.searchFile.text().lower().strip()
        remove_similar = self.chkRemoveSimilar.isChecked()

        # 1. Сначала скрываем/показываем по тексту поиска
        for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                if search_text in item.text().lower():
                        item.setHidden(False)
                else:
                        item.setHidden(True)

        # 2. Если чекбокс не нажат, дальше не идем
        if remove_similar:
                # 3. Собираем все ВИДИМЫЕ на данный момент файлы
                visible_items = []
                for i in range(self.listWidget.count()):
                        item = self.listWidget.item(i)
                        if not item.isHidden():
                                visible_items.append(item)

                # 4. Сравниваем их между собой и скрываем похожие
                kept_names = []

                for item in visible_items:
                        name = item.text()
                        name_lower = name.lower()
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

        # === 5. ОБНОВЛЕНИЕ СЧЕТЧИКА (ДОБАВИТЬ ЭТО) ===
        # Считаем общее количество (исключая служебные сообщения типа "No files")
        total_count = 0
        hidden_count = 0

        no_files_texts = [TEXTS["ru"]["no_files"], TEXTS["en"]["no_files"]]

        for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                # Пропускаем служебные сообщения
                if item.text() in no_files_texts:
                        continue

                total_count += 1
                if item.isHidden():
                        hidden_count += 1

        # Формируем текст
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

    def save_matrix_changes(self):
        """Записывает значения из 9 LineEdit в XML-элемент и сохраняет файл."""
        # 1. Проверки
        if self.current_object_element is None:
            logging.warning("No object selected")
            return
        if not self.current_file_path or not os.path.exists(self.current_file_path):
            logging.error("Save failed: File not found.")
            return
        if self.current_tree is None:
            logging.error("Save failed: XML tree is not loaded.")
            return

        # === СОЗДАНИЕ ИСТОРИИ ИЗ 3 БЕКАПОВ ===
        if self.autosave_enabled:
                bak1 = self.current_file_path + ".bak1"
                bak2 = self.current_file_path + ".bak2"
                bak3 = self.current_file_path + ".bak3"

                try:
                        # Сдвигаем старые бекапы: bak2 -> bak3, bak1 -> bak2
                        if os.path.exists(bak2):
                                shutil.copy2(bak2, bak3)
                        if os.path.exists(bak1):
                                shutil.copy2(bak1, bak2)

                        # Делаем новый бекап (текущее состояние до сохранения) в bak1
                        shutil.copy2(self.current_file_path, bak1)
                        logging.info(f"Backup created in {bak1}")
                except Exception as e:
                        logging.error(f"Failed to create backup: {e}")
        else:
                logging.info("Autosave is disabled. Skipping backup creation.")

        # 2. Собираем значения из 9 полей
        new_values = [le.text().strip() or "0" for le in self.matrix_edits]

        new_r_str = ",".join(new_values)

        # 3. Записываем атрибут r в XML-элемент
        self.current_object_element.set("r", new_r_str)

        # 4. Сохраняем дерево обратно в файл
        try:
            self.current_tree.write(
                self.current_file_path,
                encoding="UTF-8",
                xml_declaration=True
            )
            logging.info(f"Saved in {self.current_file_path}: r={new_r_str}")
        except Exception as e:
            logging.error(f"Save error: {e}")

    def restore_backup(self):
        """Восстанавливает предыдущую версию файла из самого свежего бекапа."""
        if not self.current_file_path:
                logging.warning("File not selected.")
                return

        # Ищем самый свежий доступный бекап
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

        # Перезаписываем оригинал
        try:
                shutil.copy2(bak_to_restore, self.current_file_path)
                logging.info(f"File successfully restored from {bak_to_restore}")

                # Удаляем использованный бекап, чтобы при следующем нажатии взять более старый
                os.remove(bak_to_restore)

        except Exception as e:
                logging.error(f"Restore error: {e}")
                return

        # Обновляем интерфейс (перечитываем файл)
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

    def overlay_clicked(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_btnInfo() # Закрываем панель

    def on_tab_changed(self, index):
        # index 0 - Home, index 1 - Edit
        is_edit = (index == 1)

        # Меняем свойство
        self.rightContainer.setProperty("editMode", "true" if is_edit else "false")

        # Обязательно переприменяем стили, чтобы Qt заметил изменение
        self.rightContainer.style().unpolish(self.rightContainer)
        self.rightContainer.style().polish(self.rightContainer)

    def apply_language(self):
        texts = TEXTS[self.current_lang]

        self.btnOpenFolder.setText(texts["open_btn"])
        self.btnOpenFolder.setStyleSheet(f"font-size: {texts['open_btn_size']};")

        self.btnSaveMatrix.setText(texts["savematrix_btn"])
        self.btnSaveMatrix.setStyleSheet(f"font-size: {texts['savematrix_btn_size']};")

        self.btnSaveAdd.setText(texts["saveadd_btn"])
        self.btnSaveAdd.setStyleSheet(f"font-size: {texts['saveadd_btn_size']};")

        # Текст у Label'ов
        self.infoLabel.setText(texts["info_title"])
        self.infoLabel_2.setText(texts["info_text"])

        self.listLabel.setText(texts["vehiclelist_text"])
        self.listLabel_2.setText(texts["objectlist_text"])
        self.searchFile.setPlaceholderText(texts["search_files_placeholder"])
        self.searchObject.setPlaceholderText(texts["search_objects_placeholder"])
        self.listLabel_3.setText(texts["matrix_text"])
        self.listLabel_4.setText(texts["addsettings_text"])
        self.listLabel_5.setText(texts["values_text"])

        # Локализация панели фильтра
        self.chkRemoveSimilar.setText(texts["filter_remove_similar"])

        # Заголовок окна
        self.setWindowTitle(texts["title"])

        #
        self.filter_files()

    def toggle_btnInfo(self):
        if self.infoPanel_x == 1024:
                # Показываем затемнение
                self.overlay.show()
                self.overlay.raise_()
                self.panelContainer.raise_() # Панель поверх затемнения

                self.leftBar.raise_()

                self.anim.setStartValue(QPoint(1024, 80))
                self.anim.setEndValue(QPoint(734, 80))
                self.infoPanel_x = 734
        else:
                self.anim.setStartValue(QPoint(734, 80))
                self.anim.setEndValue(QPoint(1024, 80))
                self.infoPanel_x = 1024

                # Скрываем затемнение
                self.overlay.hide()
        self.anim.start()

    def filter_overlay_clicked(self, event):
        if event.button() == Qt.LeftButton:
                self.toggle_filter_panel()

    def toggle_filter_panel(self):
        """Мгновенно показывает или скрывает панель фильтра."""
        if self.filterPanel.isVisible():
                self.filterPanel.hide()
                self.filterOverlay.hide()
        else:
                # Получаем позицию кнопки фильтра, чтобы панель появилась под ней
                btn_pos = self.btnFilter.mapTo(self.editTab, QPoint(0, 0))

                # Сдвигаем панель так, чтобы она была под кнопкой (или рядом)
                # X - координата кнопки, Y - координата кнопки + высота кнопки + отступ
                x = btn_pos.x()  # Сдвигаем левее, чтобы панель не уходила за экран
                y = btn_pos.y() + self.btnFilter.height()+5
                self.filterPanel.move(x, y)

                # Показываем оверлей
                self.filterOverlay.setGeometry(self.editTab.rect())
                self.filterOverlay.show()
                self.filterOverlay.raise_()

                # ВКЛЮЧАЕМ перехват кликов оверлеем
                self.filterOverlay.setAttribute(Qt.WA_TransparentForMouseEvents, False)

                self.filterPanel.raise_()  # Поднимаем поверх других виджетов
                self.filterPanel.show()
                self.btnFilter.raise_()

    def open_folder_and_load_xml(self):
        self.settingsOverlay.setGeometry(self.centralwidget.rect())
        self.settingsOverlay.show()
        self.settingsOverlay.raise_()

        dialog = QFileDialog(self)
        dialog.setWindowTitle(TEXTS[self.current_lang]["select_folder"])
        dialog.setFileMode(QFileDialog.Directory)
        dialog.setOption(QFileDialog.ShowDirsOnly, True)
        dialog.setOption(QFileDialog.DontUseNativeDialog, True)

        # === УБИРАЕМ РАМКУ И ПЕРЕТАСКИВАНИЕ ===
        # FramelessWindowHint делает окно без рамки Windows,
        # поэтому треугольник и перетаскивание исчезают.
        dialog.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)

        # Так как мы убрали рамку, нам нужно вручную задать размер
        dialog.setFixedSize(620, 420)
        dialog.setSizeGripEnabled(False)

        # ВАЖНО: Чтобы можно было закрыть окно без крестика (раз он исчез),
        # нужно добавить свою кнопку или разрешить закрытие через Esc.
        # В QFileDialog по умолчанию Esc закрывает окно (вызывает reject).

        if dialog.exec() == QFileDialog.Accepted:
                folder_path = dialog.selectedFiles()[0]
        else:
                self.settingsOverlay.hide()
                return

        if not folder_path:
                self.settingsOverlay.hide()
                return

        self.current_folder_path = folder_path
        logging.info(f"Opened folder: {folder_path}")

        # 2. Очищаем список от старых файлов
        self.listWidget.clear()
        self.listWidget_2.clear()
        self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(0))

        # 3. Ищем XML-файлы
        search_pattern = os.path.join(folder_path, "*.xml")
        xml_files = glob.glob(search_pattern)

        if not xml_files:
            self.listWidget.addItem(TEXTS[self.current_lang]["no_files"])
            self.filter_files()
            return

        # 4. Заполняем список
        for file_path in xml_files:
                file_name = os.path.basename(file_path)
                item = QListWidgetItem(file_name)
                item.setData(Qt.UserRole, file_path)   # сохраняем путь
                self.listWidget.addItem(item)

        self.listWidget_2.clear()

        # 5. ОБНОВЛЯЕМ СЧЕТЧИК (количество найденных файлов)
        #file_count = len(xml_files)
        #self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(file_count))

        # 6. ПРИМЕНЯЕМ ФИЛЬТР К НОВОМУ СПИСКУ
        self.filter_files()

    # === ПЕРЕТАСКИВАНИЕ ===
    def titleBar_mouse_press(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def titleBar_mouse_move(self, event):
        if event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

if __name__ == "__main__":
    import ctypes

    setup_logging()

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("vortex845.stormworks.xmleditor")

    app = QApplication(sys.argv)

    # === УСТАНОВКА ИКОНКИ ПРИЛОЖЕНИЯ ===
    icon_path = resource_path("assets/icons/app_icon.ico")
    app.setWindowIcon(QIcon(icon_path))

    widget = MainWindow()
    widget.show()
    sys.exit(app.exec())