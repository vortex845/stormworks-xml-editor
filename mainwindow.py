# This Python file uses the following encoding: utf-8
import sys
import os
import glob
import xml.etree.ElementTree as ET
import shutil

from locales import TEXTS
from custom_widgets import VerticalLabel, ShadowContainer

from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QFileDialog, QListWidgetItem
from PySide6.QtGui import QDesktopServices, QIcon, QFontDatabase
from PySide6.QtCore import Qt, QPoint, QUrl, QPropertyAnimation, QEasingCurve

from PySide6.QtUiTools import loadUiType
#from ui_form import Ui_MainWindow
def resource_path(relative_path):
    """Возвращает путь к файлу"""
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)
Ui_MainWindow, _ = loadUiType(resource_path("form.ui"))

class MainWindow(QMainWindow, Ui_MainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)

        QFontDatabase.addApplicationFont(resource_path("assets/fonts/Inter_18pt-Regular.ttf"))
        QFontDatabase.addApplicationFont(resource_path("assets/fonts/Inter_18pt-SemiBold.ttf"))

        self.current_lang = "en"

        #сохранение дерева
        self.current_tree = None
        self.current_object_element = None

        # === ПРОЗРАЧНОСТЬ И FRAMELESS — ДО setupUi ===
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlag(Qt.FramelessWindowHint)

        self.setupUi(self)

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

        self.btnLanguage.setText("EN")

        self.setFixedSize(1024, 720)
        self.move(100, 100)

        self.panelContainer = ShadowContainer(self.infoPanel, self.centralwidget)
        self.panelContainer.setGeometry(1000, 1000, 300, 400)
        self.panelContainer.raise_()
        self.infoPanel_x = 1024


        self.tabWidget.tabBar().hide()

        #Блокировка горизонтального скроллбара и обрезка текста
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
        self.btnGithub.clicked.connect(self.open_github)
        self.btnClose.clicked.connect(self.close)
        self.btnMinimize.clicked.connect(self.showMinimized)

        self.btnOpenFolder.clicked.connect(self.open_folder_and_load_xml)

        self.btnLanguage.clicked.connect(self.toggle_language)

        self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(0))

        self.btnHome.clicked.connect(lambda: self.tabWidget.setCurrentWidget(self.homeTab))
        self.btnEdit.clicked.connect(lambda: self.tabWidget.setCurrentWidget(self.editTab))

        self.btnSaveMatrix.clicked.connect(self.save_matrix_changes)

        self.current_file_path = None

        self.listWidget.itemClicked.connect(self.on_file_selected) #подключение сигнала выбора файла
        self.listWidget_2.itemClicked.connect(self.on_object_selected)

        self.tabWidget.currentChanged.connect(self.on_tab_changed)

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

    def on_file_selected(self, item):
        """Заполняет второй список объектами из выбранного XML-файла."""
        self.listWidget_2.clear()
        self.searchObject.clear()

        # Очищаем поля матрицы
        line_edits = [
                self.lineEditM1, self.lineEditM2, self.lineEditM3,
                self.lineEditM4, self.lineEditM5, self.lineEditM6,
                self.lineEditM7, self.lineEditM8, self.lineEditM9
        ]
        for le in line_edits:
                le.clear()

                file_path = item.data(Qt.UserRole)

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

                line_edits = [
                    self.lineEditM1, self.lineEditM2, self.lineEditM3,
                    self.lineEditM4, self.lineEditM5, self.lineEditM6,
                    self.lineEditM7, self.lineEditM8, self.lineEditM9
                ]

                for le, val in zip(line_edits, values):
                    le.setText(val)
                print("Matrix:", [le.text() for le in line_edits])

    def filter_files(self, text):
        """Скрывает файлы, не подходящие под поиск."""
        search_text = text.lower().strip()

        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            # Если текст элемента содержит введенный текст — показываем, иначе скрываем
            if search_text in item.text().lower():
                item.setHidden(False)
            else:
                item.setHidden(True)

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
            print("Не выбран объект — нечего сохранять")
            return
        if not self.current_file_path or not os.path.exists(self.current_file_path):
            print("File not found")
            return
        if self.current_tree is None:
            print("Дерево XML не загружено")
            return

        try:
            shutil.copy2(self.current_file_path, self.current_file_path + ".bak")
            print(f"Backed up in: {self.current_file_path}.bak")
        except Exception as e:
            print(f"Не удалось создать резервную копию: {e}")

        # 2. Собираем значения из 9 полей
        line_edits = [
            self.lineEditM1, self.lineEditM2, self.lineEditM3,
            self.lineEditM4, self.lineEditM5, self.lineEditM6,
            self.lineEditM7, self.lineEditM8, self.lineEditM9
        ]
        new_values = []
        for le in line_edits:
            text = le.text().strip()
            if not text:
                text = "0"           # пустое поле → 0
            new_values.append(text)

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
            print(f"Saved in {self.current_file_path}: r={new_r_str}")
        except Exception as e:
            print(f"Ошибка сохранения: {e}")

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

    def toggle_language(self):
        # Переключаем язык
        if self.current_lang == "en":
            self.current_lang = "ru"
            self.btnLanguage.setText("RU")
        else:
            self.current_lang = "en"
            self.btnLanguage.setText("EN")

        # Применяем новые тексты
        self.apply_language()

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

        # Заголовок окна
        self.setWindowTitle(texts["title"])

        current_count = self.listWidget.count()
        if current_count == 1 and self.listWidget.item(0).text() in [TEXTS["ru"]["no_files"], TEXTS["en"]["no_files"]]:
                current_count = 0
        self.fileCount.setText(texts["file_count"].format(current_count))

    def open_github(self):
        QDesktopServices.openUrl(QUrl("https://github.com/vortex845/stormworks-xml-editor"))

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

    def open_folder_and_load_xml(self):
        # 1. Открываем проводник для выбора папки
        folder_path = QFileDialog.getExistingDirectory(
            self,
            TEXTS[self.current_lang]["select_folder"],
            TEXTS[self.current_lang]["select_folder"],
            QFileDialog.ShowDirsOnly | QFileDialog.DontUseNativeDialog  # Чтобы окно было поверх
        )

        # Если пользователь закрыл окно, ничего не делаем
        if not folder_path:
            return

        # 2. Очищаем список от старых файлов
        self.listWidget.clear()
        self.listWidget_2.clear()
        self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(0))

        # 3. Ищем XML-файлы
        search_pattern = os.path.join(folder_path, "*.xml")
        xml_files = glob.glob(search_pattern)

        if not xml_files:
            self.listWidget.addItem(TEXTS[self.current_lang]["no_files"])
            return

        # 4. Заполняем список
        for file_path in xml_files:
                file_name = os.path.basename(file_path)
                item = QListWidgetItem(file_name)
                item.setData(Qt.UserRole, file_path)   # сохраняем путь
                self.listWidget.addItem(item)

        self.listWidget_2.clear()

        # 3. ОБНОВЛЯЕМ СЧЕТЧИК (количество найденных файлов)
        file_count = len(xml_files)
        self.fileCount.setText(TEXTS[self.current_lang]["file_count"].format(file_count))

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

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("vortex845.stormworks.xmleditor")

    app = QApplication(sys.argv)

    # === УСТАНОВКА ИКОНКИ ПРИЛОЖЕНИЯ ===
    icon_path = "assets/icons/app_icon.ico"
    app.setWindowIcon(QIcon(icon_path))

    widget = MainWindow()
    widget.show()
    sys.exit(app.exec())