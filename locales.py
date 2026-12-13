# This Python file uses the following encoding: utf-8

TEXTS = {
    "ru": {
        "_language_name": "Русский",
        "title": "Stormworks XML Editor",
        "info_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Руководство</span></p></body></html>""",
        "info_text": """<html><head/><body><p align="justify"><span style=" font-size:12pt;">Используйте <b>Открыть Папку</b> чтобы выбрать XML папку с сохранёнными постройками</span></p>
        <p align="justify"><span style=" font-size:12pt;">Выберите постройку из <b>Списка Построек</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Выберите объект из <b>Списка Объектов</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Измените <b>Матрицу</b> или <b>Дополнительные Значения</b></span></p>
        </body></html>""",
        "vehiclelist_text": """<html><head/><body><p>Список Построек</p></body></html>""",
        "objectlist_text": """<html><head/><body><p>Список Объектов</p></body></html>""",
        "search_files_placeholder": "Поиск построек...",
        "search_objects_placeholder": "Поиск объектов...",
        "matrix_text": """<html><head/><body><p>Матрица</p></body></html>""",
        "addsettings_text": """<html><head/><body><p>Дополнительные Значения</p></body></html>""",
        "file_count": "Загружено файлов: {}",
        "file_count_filtered": "Загружено файлов: {} (скрыто: {})",
        "filter_remove_similar": "Убрать похожие файлы",
        "open_btn": "Открыть Папку",
        "open_btn_size": "14px",
        "savematrix_btn": "Сохранить Значения",
        "savematrix_btn_size": "14px",
        "restore_backup_btn": "Восстановить",
        "select_folder": "Выберите папку...",
        "no_files": "В этой папке нет XML-файлов.",
        "settings_title": "Настройки",
        "settings_language_label": "Язык:",
        "settings_bg_label": "Стиль фона:",
        "settings_bg_gradient": "Градиент",
        "settings_bg_white": "Белый",
        "settings_autosave": "Включить автосохранение (бэкапы)",
        "settings_clear_backups": "Очистить все бэкапы",
        "settings_clear_logs": "Очистить все логи",
        "settings_save": "Сохранить",
        "settings_cancel": "Отмена",
        "param_wheel_size": "Размер колеса",
        "param_stiffness": "Жёсткость",
        "param_damping": "Демпфирование",
        "home_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Десктопное приложение для редактирования XML файлов</span></p></body></html>""",
        "home_links": """<html><head/><body><p align="justify">
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Папка сохранений: <span style="font-size:14pt; color:#FF6B6B; font-weight:600;">%appdata%\\Stormworks\\data\\vehicles</span></span><br/><br/>
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Полезные ссылки:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">GitHub</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Полезные ссылки:</span>
<a href="https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">Stormworks Wiki</a><br/><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Полезные ссылки:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/SRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">SRS</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Полезные ссылки:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/StRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">StRS</a>
</p></body></html>"""
    },
    "en": {
        "_language_name": "English",
        "title": "Stormworks XML Editor",
        "info_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Guide</span></p></body></html>""",
        "info_text": """<html><head/><body><p align="justify"><span style=" font-size:12pt;">Use <b>Open Folder</b> to select XML folder with vehicle saves</span></p>
        <p align="justify"><span style=" font-size:12pt;">Select vehicle from <b>Vehicle List</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Select object from <b>Object List</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Edit  <b>Matrix</b> or <b>Additional Values</b></span></p>
        </body></html>""",
        "vehiclelist_text": """<html><head/><body><p>Vehicle List</p></body></html>""",
        "objectlist_text": """<html><head/><body><p>Object List</p></body></html>""",
        "search_files_placeholder": "Search vehicles...",
        "search_objects_placeholder": "Search objects...",
        "matrix_text": """<html><head/><body><p>Matrix</p></body></html>""",
        "addsettings_text": """<html><head/><body><p>Additional Values</p></body></html>""",
        "file_count": "Files loaded: {}",
        "file_count_filtered": "Files loaded: {} (hidden: {})",
        "filter_remove_similar": "Remove similar files",
        "open_btn": "Open Folder",
        "open_btn_size": "14px",
        "savematrix_btn": "Save Values",
        "savematrix_btn_size": "14px",
        "restore_backup_btn": "Restore",
        "select_folder": "Select folder...",
        "no_files": "No XML files in this folder.",
        "settings_title": "Settings",
        "settings_language_label": "Language:",
        "settings_bg_label": "Background style:",
        "settings_bg_gradient": "Gradient",
        "settings_bg_white": "White",
        "settings_autosave": "Enable autosave backups",
        "settings_clear_backups": "Clear all backups",
        "settings_clear_logs": "Clear all logs",
        "settings_save": "Save",
        "settings_cancel": "Cancel",
        "param_wheel_size": "Wheel size",
        "param_stiffness": "Stiffness",
        "param_damping": "Damping",
        "home_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Desktop app for modifying XML files</span></p></body></html>""",
        "home_links": """<html><head/><body><p align="justify">
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Save folder: <span style="font-size:14pt; color:#FF6B6B; font-weight:600;">%appdata%\\Stormworks\\data\\vehicles</span></span><br/><br/>
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Useful links:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">GitHub</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Useful links:</span>
<a href="https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">Stormworks Wiki</a><br/><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Useful links:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/SRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">SRS</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Useful links:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/StRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">StRS</a>
</p></body></html>"""
    },
    "de": {
        "_language_name": "Deutsch",
        "title": "Stormworks XML Editor",
        "info_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Anleitung</span></p></body></html>""",
        "info_text": """<html><head/><body><p align="justify"><span style=" font-size:12pt;">Verwenden Sie <b>Ordner öffnen</b>, um einen XML-Ordner mit Fahrzeugspielständen auszuwählen</span></p>
        <p align="justify"><span style=" font-size:12pt;">Wählen Sie ein Fahrzeug aus der <b>Fahrzeugliste</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Wählen Sie ein Objekt aus der <b>Objektliste</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Bearbeiten Sie die <b>Matrix</b> oder <b>Zusätzliche Werte</b></span></p>
        </body></html>""",
        "vehiclelist_text": """<html><head/><body><p>Fahrzeugliste</p></body></html>""",
        "objectlist_text": """<html><head/><body><p>Objektliste</p></body></html>""",
        "search_files_placeholder": "Fahrzeuge suchen...",
        "search_objects_placeholder": "Objekte suchen...",
        "matrix_text": """<html><head/><body><p>Matrix</p></body></html>""",
        "addsettings_text": """<html><head/><body><p>Zusätzliche Werte</p></body></html>""",
        "file_count": "Geladene Dateien: {}",
        "file_count_filtered": "Geladene Dateien: {} (versteckt: {})",
        "filter_remove_similar": "Ähnliche Dateien entfernen",
        "open_btn": "Ordner öffnen",
        "open_btn_size": "14px",
        "savematrix_btn": "Werte speichern",
        "savematrix_btn_size": "14px",
        "restore_backup_btn": "Wiederherstellen",
        "select_folder": "Ordner auswählen...",
        "no_files": "Keine XML-Dateien in diesem Ordner.",
        "settings_title": "Einstellungen",
        "settings_language_label": "Sprache:",
        "settings_bg_label": "Hintergrundstil:",
        "settings_bg_gradient": "Verlauf",
        "settings_bg_white": "Weiß",
        "settings_autosave": "Automatische Backups aktivieren",
        "settings_clear_backups": "Alle Backups löschen",
        "settings_clear_logs": "Alle Protokolle löschen",
        "settings_save": "Speichern",
        "settings_cancel": "Abbrechen",
        "param_wheel_size": "Radgröße",
        "param_stiffness": "Steifigkeit",
        "param_damping": "Dämpfung",
        "home_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Desktop-App zum Bearbeiten von XML-Dateien</span></p></body></html>""",
        "home_links": """<html><head/><body><p align="justify">
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Speicherordner: <span style="font-size:14pt; color:#FF6B6B; font-weight:600;">%appdata%\\Stormworks\\data\\vehicles</span></span><br/><br/>
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Nützliche Links:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">GitHub</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Nützliche Links:</span>
<a href="https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">Stormworks Wiki</a><br/><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Nützliche Links:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/SRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">SRS</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Nützliche Links:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/StRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">StRS</a>
</p></body></html>"""
    },
    "es": {
        "_language_name": "Español",
        "title": "Stormworks XML Editor",
        "info_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Guía</span></p></body></html>""",
        "info_text": """<html><head/><body><p align="justify"><span style=" font-size:12pt;">Use <b>Abrir Carpeta</b> para seleccionar la carpeta XML con las partidas guardadas de vehículos</span></p>
        <p align="justify"><span style=" font-size:12pt;">Seleccione un vehículo de la <b>Lista de Vehículos</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Seleccione un objeto de la <b>Lista de Objetos</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Edite la <b>Matriz</b> o los <b>Valores Adicionales</b></span></p>
        </body></html>""",
        "vehiclelist_text": """<html><head/><body><p>Lista de Vehículos</p></body></html>""",
        "objectlist_text": """<html><head/><body><p>Lista de Objetos</p></body></html>""",
        "search_files_placeholder": "Buscar vehículos...",
        "search_objects_placeholder": "Buscar objetos...",
        "matrix_text": """<html><head/><body><p>Matriz</p></body></html>""",
        "addsettings_text": """<html><head/><body><p>Valores Adicionales</p></body></html>""",
        "file_count": "Archivos cargados: {}",
        "file_count_filtered": "Archivos cargados: {} (ocultos: {})",
        "filter_remove_similar": "Eliminar archivos similares",
        "open_btn": "Abrir Carpeta",
        "open_btn_size": "14px",
        "savematrix_btn": "Guardar Valores",
        "savematrix_btn_size": "14px",
        "restore_backup_btn": "Restaurar",
        "select_folder": "Seleccionar carpeta...",
        "no_files": "No hay archivos XML en esta carpeta.",
        "settings_title": "Ajustes",
        "settings_language_label": "Idioma:",
        "settings_bg_label": "Estilo de fondo:",
        "settings_bg_gradient": "Degradado",
        "settings_bg_white": "Blanco",
        "settings_autosave": "Habilitar copias de seguridad automáticas",
        "settings_clear_backups": "Borrar todas las copias",
        "settings_clear_logs": "Borrar todos los registros",
        "settings_save": "Guardar",
        "settings_cancel": "Cancelar",
        "param_wheel_size": "Tamaño de rueda",
        "param_stiffness": "Rigidez",
        "param_damping": "Amortiguación",
        "home_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Aplicación de escritorio para modificar archivos XML</span></p></body></html>""",
        "home_links": """<html><head/><body><p align="justify">
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Carpeta de guardado: <span style="font-size:14pt; color:#FF6B6B; font-weight:600;">%appdata%\\Stormworks\\data\\vehicles</span></span><br/><br/>
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Enlaces útiles:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">GitHub</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Enlaces útiles:</span>
<a href="https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">Stormworks Wiki</a><br/><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Enlaces útiles:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/SRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">SRS</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Enlaces útiles:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/StRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">StRS</a>
</p></body></html>"""
    },
    "fr": {
        "_language_name": "Français",
        "title": "Stormworks XML Editor",
        "info_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Guide</span></p></body></html>""",
        "info_text": """<html><head/><body><p align="justify"><span style=" font-size:12pt;">Utilisez <b>Ouvrir le dossier</b> pour sélectionner le dossier XML contenant les sauvegardes de véhicules</span></p>
        <p align="justify"><span style=" font-size:12pt;">Sélectionnez un véhicule dans la <b>Liste des véhicules</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Sélectionnez un objet dans la <b>Liste des objets</b></span></p>
        <p align="justify"><span style=" font-size:12pt;">Modifiez la <b>Matrice</b> ou les <b>Valeurs supplémentaires</b></span></p>
        </body></html>""",
        "vehiclelist_text": """<html><head/><body><p>Liste des véhicules</p></body></html>""",
        "objectlist_text": """<html><head/><body><p>Liste des objets</p></body></html>""",
        "search_files_placeholder": "Rechercher des véhicules...",
        "search_objects_placeholder": "Rechercher des objets...",
        "matrix_text": """<html><head/><body><p>Matrice</p></body></html>""",
        "addsettings_text": """<html><head/><body><p>Valeurs supplémentaires</p></body></html>""",
        "file_count": "Fichiers chargés : {}",
        "file_count_filtered": "Fichiers chargés : {} (masqués : {})",
        "filter_remove_similar": "Supprimer les fichiers similaires",
        "open_btn": "Ouvrir le dossier",
        "open_btn_size": "14px",
        "savematrix_btn": "Sauvegarder les valeurs",
        "savematrix_btn_size": "14px",
        "restore_backup_btn": "Restaurer",
        "select_folder": "Sélectionner un dossier...",
        "no_files": "Aucun fichier XML dans ce dossier.",
        "settings_title": "Paramètres",
        "settings_language_label": "Langue :",
        "settings_bg_label": "Style d'arrière-plan :",
        "settings_bg_gradient": "Dégradé",
        "settings_bg_white": "Blanc",
        "settings_autosave": "Activer les sauvegardes automatiques",
        "settings_clear_backups": "Effacer toutes les sauvegardes",
        "settings_clear_logs": "Effacer tous les journaux",
        "settings_save": "Enregistrer",
        "settings_cancel": "Annuler",
        "param_wheel_size": "Taille de roue",
        "param_stiffness": "Rigidité",
        "param_damping": "Amortissement",
        "home_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">Application de bureau pour modifier des fichiers XML</span></p></body></html>""",
        "home_links": """<html><head/><body><p align="justify">
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Dossier de sauvegarde : <span style="font-size:14pt; color:#FF6B6B; font-weight:600;">%appdata%\\Stormworks\\data\\vehicles</span></span><br/><br/>
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">Liens utiles :</span>
<a href="https://github.com/vortex845/stormworks-xml-editor" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">GitHub</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Liens utiles :</span>
<a href="https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">Stormworks Wiki</a><br/><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Liens utiles :</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/SRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">SRS</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">Liens utiles :</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/StRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">StRS</a>
</p></body></html>"""
    },
    "ja": {
        "_language_name": "日本語",
        "title": "Stormworks XML Editor",
        "info_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">ガイド</span></p></body></html>""",
        "info_text": """<html><head/><body><p align="justify"><span style=" font-size:12pt;"><b>フォルダを開く</b>を使用して、車両の保存データがあるXMLフォルダを選択します</span></p>
        <p align="justify"><span style=" font-size:12pt;"><b>車両リスト</b>から車両を選択します</span></p>
        <p align="justify"><span style=" font-size:12pt;"><b>オブジェクトリスト</b>からオブジェクトを選択します</span></p>
        <p align="justify"><span style=" font-size:12pt;"><b>マトリクス</b>または<b>追加の値</b>を編集します</span></p>
        </body></html>""",
        "vehiclelist_text": """<html><head/><body><p>車両リスト</p></body></html>""",
        "objectlist_text": """<html><head/><body><p>オブジェクトリスト</p></body></html>""",
        "search_files_placeholder": "車両を検索...",
        "search_objects_placeholder": "オブジェクトを検索...",
        "matrix_text": """<html><head/><body><p>マトリクス</p></body></html>""",
        "addsettings_text": """<html><head/><body><p>追加の値</p></body></html>""",
        "file_count": "読み込まれたファイル: {}",
        "file_count_filtered": "読み込まれたファイル: {} (非表示: {})",
        "filter_remove_similar": "類似ファイルを削除",
        "open_btn": "フォルダを開く",
        "open_btn_size": "14px",
        "savematrix_btn": "値を保存",
        "savematrix_btn_size": "14px",
        "restore_backup_btn": "復元",
        "select_folder": "フォルダを選択...",
        "no_files": "このフォルダにはXMLファイルがありません。",
        "settings_title": "設定",
        "settings_language_label": "言語:",
        "settings_bg_label": "背景スタイル:",
        "settings_bg_gradient": "グラデーション",
        "settings_bg_white": "ホワイト",
        "settings_autosave": "自動バックアップを有効にする",
        "settings_clear_backups": "すべてのバックアップを削除",
        "settings_clear_logs": "すべてのログを削除",
        "settings_save": "保存",
        "settings_cancel": "キャンセル",
        "param_wheel_size": "ホイールサイズ",
        "param_stiffness": "剛性",
        "param_damping": "減衰",
        "home_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">XMLファイルを編集するためのデスクトップアプリ</span></p></body></html>""",
        "home_links": """<html><head/><body><p align="justify">
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">保存フォルダ: <span style="font-size:14pt; color:#FF6B6B; font-weight:600;">%appdata%\\Stormworks\\data\\vehicles</span></span><br/><br/>
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">役立つリンク:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">GitHub</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">役立つリンク:</span>
<a href="https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">Stormworks Wiki</a><br/><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">役立つリンク:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/SRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">SRS</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">役立つリンク:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/StRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">StRS</a>
</p></body></html>"""
    },
    "zh_CN": {
        "_language_name": "简体中文",
        "title": "Stormworks XML Editor",
        "info_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">指南</span></p></body></html>""",
        "info_text": """<html><head/><body><p align="justify"><span style=" font-size:12pt;">使用 <b>打开文件夹</b> 选择包含载具存档的 XML 文件夹</span></p>
        <p align="justify"><span style=" font-size:12pt;">从 <b>载具列表</b> 中选择载具</span></p>
        <p align="justify"><span style=" font-size:12pt;">从 <b>对象列表</b> 中选择对象</span></p>
        <p align="justify"><span style=" font-size:12pt;">编辑 <b>矩阵</b> 或 <b>附加数值</b></span></p>
        </body></html>""",
        "vehiclelist_text": """<html><head/><body><p>载具列表</p></body></html>""",
        "objectlist_text": """<html><head/><body><p>对象列表</p></body></html>""",
        "search_files_placeholder": "搜索载具...",
        "search_objects_placeholder": "搜索对象...",
        "matrix_text": """<html><head/><body><p>矩阵</p></body></html>""",
        "addsettings_text": """<html><head/><body><p>附加数值</p></body></html>""",
        "file_count": "已加载文件: {}",
        "file_count_filtered": "已加载文件: {} (隐藏: {})",
        "filter_remove_similar": "移除相似文件",
        "open_btn": "打开文件夹",
        "open_btn_size": "14px",
        "savematrix_btn": "保存数值",
        "savematrix_btn_size": "14px",
        "restore_backup_btn": "恢复",
        "select_folder": "选择文件夹...",
        "no_files": "此文件夹中没有 XML 文件。",
        "settings_title": "设置",
        "settings_language_label": "语言:",
        "settings_bg_label": "背景样式:",
        "settings_bg_gradient": "渐变",
        "settings_bg_white": "白色",
        "settings_autosave": "启用自动备份",
        "settings_clear_backups": "清除所有备份",
        "settings_clear_logs": "清除所有日志",
        "settings_save": "保存",
        "settings_cancel": "取消",
        "param_wheel_size": "车轮尺寸",
        "param_stiffness": "刚度",
        "param_damping": "阻尼",
        "home_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">用于修改 XML 文件的桌面应用程序</span></p></body></html>""",
        "home_links": """<html><head/><body><p align="justify">
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">保存文件夹: <span style="font-size:14pt; color:#FF6B6B; font-weight:600;">%appdata%\\Stormworks\\data\\vehicles</span></span><br/><br/>
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">有用链接:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">GitHub</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">有用链接:</span>
<a href="https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">Stormworks Wiki</a><br/><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">有用链接:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/SRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">SRS</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">有用链接:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/StRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">StRS</a>
</p></body></html>"""
    },
    "zh_TW": {
        "_language_name": "繁體中文",
        "title": "Stormworks XML Editor",
        "info_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">指南</span></p></body></html>""",
        "info_text": """<html><head/><body><p align="justify"><span style=" font-size:12pt;">使用 <b>開啟資料夾</b> 選擇包含載具存檔的 XML 資料夾</span></p>
        <p align="justify"><span style=" font-size:12pt;">從 <b>載具清單</b> 中選擇載具</span></p>
        <p align="justify"><span style=" font-size:12pt;">從 <b>物件清單</b> 中選擇物件</span></p>
        <p align="justify"><span style=" font-size:12pt;">編輯 <b>矩陣</b> 或 <b>附加數值</b></span></p>
        </body></html>""",
        "vehiclelist_text": """<html><head/><body><p>載具清單</p></body></html>""",
        "objectlist_text": """<html><head/><body><p>物件清單</p></body></html>""",
        "search_files_placeholder": "搜尋載具...",
        "search_objects_placeholder": "搜尋物件...",
        "matrix_text": """<html><head/><body><p>矩陣</p></body></html>""",
        "addsettings_text": """<html><head/><body><p>附加數值</p></body></html>""",
        "file_count": "已載入檔案: {}",
        "file_count_filtered": "已載入檔案: {} (隱藏: {})",
        "filter_remove_similar": "移除相似檔案",
        "open_btn": "開啟資料夾",
        "open_btn_size": "14px",
        "savematrix_btn": "儲存數值",
        "savematrix_btn_size": "14px",
        "restore_backup_btn": "恢復",
        "select_folder": "選擇資料夾...",
        "no_files": "此資料夾中沒有 XML 檔案。",
        "settings_title": "設定",
        "settings_language_label": "語言:",
        "settings_bg_label": "背景樣式:",
        "settings_bg_gradient": "漸層",
        "settings_bg_white": "白色",
        "settings_autosave": "啟用自動備份",
        "settings_clear_backups": "清除所有備份",
        "settings_clear_logs": "清除所有日誌",
        "settings_save": "儲存",
        "settings_cancel": "取消",
        "param_wheel_size": "車輪尺寸",
        "param_stiffness": "剛度",
        "param_damping": "阻尼",
        "home_title": """<html><head/><body><p align="center"><span style=" font-size:16pt;">用於修改 XML 檔案的桌面應用程式</span></p></body></html>""",
        "home_links": """<html><head/><body><p align="justify">
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">儲存資料夾: <span style="font-size:14pt; color:#FF6B6B; font-weight:600;">%appdata%\\Stormworks\\data\\vehicles</span></span><br/><br/>
<span style="font-size:14pt; color:#F0F0F0; font-weight:600;">實用連結:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">GitHub</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">實用連結:</span>
<a href="https://stormworks.fandom.com/wiki/Stormworks_Build_and_Rescue_Wiki" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">Stormworks Wiki</a><br/><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">實用連結:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/SRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">SRS</a><br/>
<span style="font-size:14pt; color: transparent; font-weight:600;">實用連結:</span>
<a href="https://github.com/vortex845/stormworks-xml-editor/blob/main/StRS.md" style="font-size:14pt; color:#2ecc71; text-decoration:none; font-weight:600;">StRS</a>
</p></body></html>"""
    }
}