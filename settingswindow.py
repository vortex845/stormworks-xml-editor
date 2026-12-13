# settingswindow.py
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QCheckBox, QComboBox
from PySide6.QtCore import Qt

from locales import TEXTS

class SettingsWindow(QDialog):
    def __init__(self, parent=None, current_lang="en", autosave_enabled=True):
        super().__init__(parent)

        # Окно без стандартной рамки, прозрачное
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(824, 520)

        # Флаг для отслеживания нажатия кнопки очистки
        self.clear_backups_requested = False

        # Основной виджет
        self.main_widget = QLabel(self)
        self.main_widget.setGeometry(0, 0, self.width(), self.height())
        self.main_widget.setObjectName("settingsMainWidget")

        layout = QVBoxLayout(self.main_widget)
        layout.setContentsMargins(30, 20, 30, 30)

        # Шапка
        header_layout = QHBoxLayout()
        title = QLabel("Settings")
        title.setObjectName("settingsTitle")
        btn_close = QPushButton("✕")
        btn_close.setObjectName("btnCloseSettings")
        btn_close.clicked.connect(self.reject)
        btn_close.setFixedSize(30, 30)
        header_layout.addWidget(title)
        header_layout.addStretch()
        header_layout.addWidget(btn_close)
        layout.addLayout(header_layout)

        # Выбор языка
        lang_layout = QHBoxLayout()
        lang_label = QLabel("Language:")
        lang_label.setObjectName("settingsLabel")

        self.combo_lang = QComboBox()

        self.lang_codes = []
        for code, texts in TEXTS.items():
            lang_name = texts.get("_language_name", code.upper())
            self.combo_lang.addItem(lang_name)
            self.lang_codes.append(code)

        if current_lang in self.lang_codes:
            self.combo_lang.setCurrentIndex(self.lang_codes.index(current_lang))

        lang_layout.addWidget(lang_label)
        lang_layout.addStretch()
        lang_layout.addWidget(self.combo_lang)
        layout.addLayout(lang_layout)

        # Чекбокс
        self.chk_autosave = QCheckBox("Enable autosave backups")
        self.chk_autosave.setObjectName("settingsCheckBox")
        self.chk_autosave.setChecked(autosave_enabled)
        layout.addWidget(self.chk_autosave)

        # === КНОПКА ОЧИСТКИ БЭКАПОВ ===
        btn_clear_backups = QPushButton("Clear All Backups")
        # Задаем стиль прямо в коде, чтобы не менять main.qss
        btn_clear_backups.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 100, 100, 30);
                color: #ff6b6b;
                font-family: "Inter";
                font-size: 14px;
                font-weight: 600;
                border-radius: 8px;
                padding: 10px;
                margin-top: 10px;
                border: 1px solid rgba(255, 100, 100, 50);
            }
            QPushButton:hover {
                background-color: rgba(255, 100, 100, 60);
                border: 1px solid #ff6b6b;
            }
        """)
        btn_clear_backups.clicked.connect(self.on_clear_backups_clicked)
        layout.addWidget(btn_clear_backups)
        # ===============================

        layout.addStretch()

        # Кнопки Save/Cancel
        btn_layout = QHBoxLayout()
        btn_save = QPushButton("Save")
        btn_save.setObjectName("btnSaveSettings")
        btn_save.clicked.connect(self.accept)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.setObjectName("btnCancelSettings")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_save)
        layout.addLayout(btn_layout)

    def on_clear_backups_clicked(self):
        """Вызывается при нажатии кнопки очистки. Устанавливает флаг и закрывает окно."""
        self.clear_backups_requested = True
        self.accept() # Закрываем окно (возвращаем Accepted)

    def get_selected_lang_code(self):
        return self.lang_codes[self.combo_lang.currentIndex()]