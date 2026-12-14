# settingswindow.py
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QCheckBox, QComboBox
from PySide6.QtCore import Qt

from locales import TEXTS

class SettingsWindow(QDialog):
    def __init__(self, parent=None, current_lang="en", autosave_enabled=True, current_bg="gradient", current_backup_count=3, current_log_retention_weeks=1, *, confirm_clear_backups):
        super().__init__(parent)

        # Функция, которая спрашивает согласие на удаление бэкапов
        self.confirm_clear_backups = confirm_clear_backups

        # Окно без стандартной рамки и с прозрачным фоном
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(824, 610)

        # Флаги-запросы для главного окна
        self.clear_backups_requested = False
        self.clear_logs_requested = False

        # Получаем переводы для текущего языка
        texts = TEXTS[current_lang]

        # Главный контейнер
        self.main_widget = QLabel(self)
        self.main_widget.setGeometry(0, 0, self.width(), self.height())
        self.main_widget.setObjectName("settingsMainWidget")

        layout = QVBoxLayout(self.main_widget)
        layout.setContentsMargins(30, 20, 30, 30)

        # Шапка
        header_layout = QHBoxLayout()
        title = QLabel(texts["settings_title"])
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
        lang_label = QLabel(texts["settings_language_label"])
        lang_label.setObjectName("settingsLabel")

        self.combo_lang = QComboBox()

        # Заполняем комбобокс
        self.lang_codes = []
        for code, lang_texts in TEXTS.items():
            lang_name = lang_texts.get("_language_name", code.upper())
            self.combo_lang.addItem(lang_name)
            self.lang_codes.append(code)

        if current_lang in self.lang_codes:
            self.combo_lang.setCurrentIndex(self.lang_codes.index(current_lang))

        lang_layout.addWidget(lang_label)
        lang_layout.addStretch()
        lang_layout.addWidget(self.combo_lang)
        layout.addLayout(lang_layout)

        # Выбор стиля фона
        bg_layout = QHBoxLayout()
        bg_label = QLabel(texts["settings_bg_label"])
        bg_label.setObjectName("settingsLabel")

        self.combo_bg = QComboBox()
        # Добавляем варианты переведенные
        self.combo_bg.addItems([texts["settings_bg_gradient"], texts["settings_bg_white"]])

        if current_bg == "white":
            self.combo_bg.setCurrentIndex(1)
        else:
            self.combo_bg.setCurrentIndex(0)

        bg_layout.addWidget(bg_label)
        bg_layout.addStretch()
        bg_layout.addWidget(self.combo_bg)
        layout.addLayout(bg_layout)

        # Количество хранимых резервных копий
        backup_layout = QHBoxLayout()
        backup_label_text = texts.get(
            "settings_backup_count_label",
            "Backup copies:" if current_lang == "en" else "Количество бэкапов:"
        )
        backup_label = QLabel(backup_label_text)
        backup_label.setObjectName("settingsLabel")

        self.combo_backup_count = QComboBox()
        self.combo_backup_count.addItems([str(count) for count in range(3, 11)])
        backup_index = max(3, min(10, int(current_backup_count))) - 3
        self.combo_backup_count.setCurrentIndex(backup_index)

        backup_layout.addWidget(backup_label)
        backup_layout.addStretch()
        backup_layout.addWidget(self.combo_backup_count)
        layout.addLayout(backup_layout)

        # Срок хранения логов
        log_retention_layout = QHBoxLayout()
        log_retention_label = QLabel(texts.get(
            "settings_log_retention_label",
            "Log retention period:" if current_lang == "en" else "Срок хранения логов:"
        ))
        log_retention_label.setObjectName("settingsLabel")

        self.combo_log_retention = QComboBox()
        self.combo_log_retention.addItems([
            texts.get("settings_log_retention_1_week", "1 week"),
            texts.get("settings_log_retention_2_weeks", "2 weeks"),
            texts.get("settings_log_retention_3_weeks", "3 weeks"),
            texts.get("settings_log_retention_4_weeks", "4 weeks"),
        ])
        self.combo_log_retention.setCurrentIndex(
            max(1, min(4, int(current_log_retention_weeks))) - 1
        )

        log_retention_layout.addWidget(log_retention_label)
        log_retention_layout.addStretch()
        log_retention_layout.addWidget(self.combo_log_retention)
        layout.addLayout(log_retention_layout)

        # Чекбокс
        self.chk_autosave = QCheckBox(texts["settings_autosave"])
        self.chk_autosave.setObjectName("settingsCheckBox")
        self.chk_autosave.setChecked(autosave_enabled)
        layout.addWidget(self.chk_autosave)

        # Кнопка очистки бэкапов
        btn_clear_backups = QPushButton(texts["settings_clear_backups"])
        btn_clear_backups.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 100, 100, 30);
                color: #514638;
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
            QPushButton:pressed {
                background-color: rgba(230, 80, 80, 90);
                border: 1px solid #e05555;
            }
        """)
        btn_clear_backups.clicked.connect(self.on_clear_backups_clicked)
        layout.addWidget(btn_clear_backups)

        # Кнопка очистки логов
        btn_clear_logs = QPushButton(texts["settings_clear_logs"])
        btn_clear_logs.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 150, 100, 30);
                color: #514638;
                font-family: "Inter";
                font-size: 14px;
                font-weight: 600;
                border-radius: 8px;
                padding: 10px;
                margin-top: 5px;
                border: 1px solid rgba(255, 150, 100, 50);
            }
            QPushButton:hover {
                background-color: rgba(255, 150, 100, 60);
                border: 1px solid #ffaa6b;
            }
            QPushButton:pressed {
                background-color: rgba(235, 130, 80, 90);
                border: 1px solid #e8925a;
            }
        """)
        btn_clear_logs.clicked.connect(self.on_clear_logs_clicked)
        layout.addWidget(btn_clear_logs)

        layout.addStretch()

        # Кнопки
        btn_layout = QHBoxLayout()
        btn_save = QPushButton(texts["settings_save"])
        btn_save.setObjectName("btnSaveSettings")
        btn_save.clicked.connect(self.accept)
        btn_cancel = QPushButton(texts["settings_cancel"])
        btn_cancel.setObjectName("btnCancelSettings")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_save)
        layout.addLayout(btn_layout)

    def on_clear_backups_clicked(self):
        # Без согласия остаёмся в настройках, ничего не удаляя
        if not self.confirm_clear_backups(self):
            return
        self.clear_backups_requested = True
        self.accept()

    def on_clear_logs_clicked(self):
        self.clear_logs_requested = True
        self.accept()

    def get_selected_lang_code(self):
        return self.lang_codes[self.combo_lang.currentIndex()]

    def get_backup_count(self):
        """Возвращает выбранное количество резервных копий (от 3 до 10)."""
        return int(self.combo_backup_count.currentText())

    def get_log_retention_weeks(self):
        """Возвращает срок хранения логов в неделях (от 1 до 4)."""
        return self.combo_log_retention.currentIndex() + 1
