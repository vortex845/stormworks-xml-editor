"""Главное окно: списки, ввод, сохранение, бэкапы, настройки, язык.

В скобках указаны требования из SRS.md, которые проверяет тест.
"""
import errno
import os
import shutil
import time
import unittest
from unittest import mock

from PySide6.QtCore import QEvent, QFileInfo, QMargins, QPoint, QSettings, Qt, QUrl
from PySide6.QtGui import QHelpEvent, QIcon, QKeySequence, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGraphicsDropShadowEffect, QLabel, QLineEdit,
    QListView, QPushButton, QSlider, QStyle, QStyleOptionFrame, QStyleOptionSlider, QToolButton, QToolTip,
)

from common import IDENTITY, TEXTS, VEHICLE, WindowTestCase, app, mainwindow
from ui.dialogs import SyntaxColorDialog, WarningDialog

NO_SPACE = OSError(errno.ENOSPC, "No space left on device")


def vehicle(*objects):
    return ("<v>" + "".join(objects) + "</v>").encode("utf-8")


class HomeTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.window.show()
        self.window.activateWindow()
        app.processEvents()

    def test_original_width_with_and_without_guide(self):
        """Открытие справки сохраняет ширину окна"""
        w = self.window
        self.assertEqual(w.contentsRect().width(), 1024)
        w.btnInfo.click()
        w.anim.setCurrentTime(w.anim.duration())
        app.processEvents()
        self.assertEqual(w.windowRoot.width(), 1024)
        self.assertEqual(w.infoPanel.width(), 380)

    def test_active_navigation_follows_tab_and_theme(self):
        """Активная кнопка бокового меню соответствует открытой вкладке"""
        w = self.window
        buttons = (w.btnHome, w.btnEdit, w.btnVis, w.btnCode)
        self.assertTrue(w.btnHome.isChecked())
        for theme, color in (("gradient", "#b8e6ca"), ("white", "#c7c7c7")):
            w.current_bg = theme
            w.apply_theme()
            for tab, button in zip((w.homeTab, w.editTab, w.visTab, w.codeTab), buttons):
                w.mainTabs.setCurrentWidget(tab)
                button.click()
                app.processEvents()
                self.assertEqual([b for b in buttons if b.isChecked()], [button])
                self.assertEqual(button.grab().toImage().pixelColor(7, 7).name(), color)

    def test_info_highlight_tracks_guide_without_changing_tab(self):
        """Кнопка справки выделена, пока открыта панель"""
        w = self.window
        w.btnVis.click()
        for theme in ("gradient", "white"):
            w.current_bg = theme
            w.apply_theme()
            w.btnInfo.click()
            w.anim.setCurrentTime(w.anim.duration())
            app.processEvents()
            self.assertTrue(w.btnInfo.isChecked())
            self.assertTrue(w.btnVis.isChecked())
            self.assertEqual(w.btnInfo.grab().toImage().pixelColor(7, 7),
                             w.btnVis.grab().toImage().pixelColor(7, 7))
            # Между панелью и краем родителя помещается вся тень слева.
            panel = w.infoPanel
            self.assertGreaterEqual(panel.x(), panel.graphicsEffect().blurRadius())
            QTest.mouseClick(w.overlay, Qt.LeftButton, pos=QPoint(250, 120))
            self.assertFalse(w.btnInfo.isChecked())
            QTest.keyClick(w, Qt.Key_F1)
            self.assertTrue(w.btnInfo.isChecked())
            QTest.keyClick(w, Qt.Key_Escape)
            self.assertFalse(w.btnInfo.isChecked())
            self.assertTrue(w.btnVis.isChecked())

    def test_guide_and_navigation_share_visible_top_and_bottom(self):
        """Панель справки и боковое меню выровнены по верхнему и нижнему краям"""
        w = self.window
        w.btnInfo.click()
        w.anim.setCurrentTime(w.anim.duration())

        def limits(panel):
            # Учитываем отступы QSS, которые не входят в QWidget.geometry().
            option = QStyleOptionFrame()
            option.initFrom(panel)
            rect = panel.style().subElementRect(QStyle.SE_FrameContents, option, panel)
            return (panel.mapTo(w.windowRoot, rect.topLeft()).y(),
                    panel.mapTo(w.windowRoot, rect.bottomLeft()).y())

        for theme in ("gradient", "white"):
            w.current_bg = theme
            w.apply_theme()
            app.processEvents()
            self.assertEqual(limits(w.infoPanel), limits(w.navigationBar))

    def test_title_bar_controls(self):
        """Кнопки сворачивания и закрытия помещаются в строку заголовка"""
        w = self.window
        self.assertEqual(w.titleBar.height(), 48)
        for widget in (w.appLogo, w.versionLabel, w.btnMinimize, w.btnClose):
            self.assertTrue(w.titleBar.rect().contains(widget.geometry()))
            self.assertEqual(widget.geometry().center().y(), w.btnClose.geometry().center().y())
        self.assertEqual(w.btnClose.size().toTuple(), (32, 32))
        self.assertEqual(w.btnMinimize.size(), w.btnClose.size())
        QTest.mouseClick(w.btnMinimize, Qt.LeftButton)
        self.assertTrue(w.isMinimized())
        w.showNormal()
        QTest.mouseClick(w.btnClose, Qt.LeftButton)
        self.assertTrue(w.isHidden())

    def test_workspace_margins_match_across_tabs(self):
        """На всех вкладках одинаковые отступы от краёв рабочей области"""
        w = self.window
        self.open_vehicle(target="wheel")
        for theme in ("gradient", "white"):
            w.current_bg = theme
            w.apply_theme()
            for tab in (w.homeTab, w.editTab, w.visTab, w.codeTab):
                with self.subTest(tab=tab.objectName(), theme=theme):
                    w.mainTabs.setCurrentWidget(tab)
                    self.wait_tasks()
                    app.processEvents()
                    self.assertEqual(tab.childrenRect(), tab.rect().adjusted(10, 10, -10, -10))
            self.assertEqual(w.objectSummaryLabel.y(), w.vehicleCountLabel.y())
            self.assertEqual(w.btnRestoreBackup.y(), w.code_editor.save_button.y())

    def test_window_shadow_is_cached_outside_the_content(self):
        """Окно повторно использует готовую тень"""
        w = self.window
        self.assertIsNone(w.windowRoot.graphicsEffect())
        shadow = w.windowShadow
        self.assertIs(shadow.parentWidget(), w)
        self.assertTrue(shadow.testAttribute(Qt.WA_TransparentForMouseEvents))
        image = shadow.pixmap()
        self.assertFalse(image.isNull())
        self.assertTrue(shadow.geometry().contains(w.windowRoot.geometry()))
        edge = round((w.windowRoot.x() - shadow.x() - 2) * image.devicePixelRatio())
        self.assertGreater(image.toImage().pixelColor(edge, image.height() // 2).alpha(), 0)
        QTest.mouseMove(w.btnEdit)
        w.btnEdit.repaint()
        app.processEvents()
        self.assertEqual(shadow.pixmap().cacheKey(), image.cacheKey())

    def test_button_and_toast_shadows_follow_theme(self):
        """Кнопки и уведомления сохраняют тени в обеих темах"""
        w = self.window
        for theme in ("white", "gradient"):
            w.current_bg = theme
            w.apply_theme()
            app.processEvents()
            self.assertIsNone(w.btnFilter.graphicsEffect())
            for widget in (*w.findChildren(QPushButton), w.statusToast):
                if widget is w.btnFilter:
                    continue
                self.assertIsInstance(widget.graphicsEffect(), QGraphicsDropShadowEffect,
                                      widget.objectName())
            for texts in TEXTS.values():
                for key in ("save_ok", "restore_ok"):
                    w._show_success(texts[key])
                    rect = w.statusToast.geometry()
                    self.assertGreater(rect.left(), w.versionLabel.geometry().right())
                    self.assertLess(rect.right(), w.btnMinimize.geometry().left())
                    self.assertTrue(w.statusToast.testAttribute(Qt.WA_TransparentForMouseEvents))

    def test_home_and_guide(self):
        """Полезные ссылки размещены в справке"""
        w = self.window
        self.assertIs(w.mainTabs.currentWidget(), w.homeTab)
        self.assertEqual(w.savePath.text(), r"%APPDATA%\Stormworks\data\vehicles")
        self.assertTrue(w.infoPanel.isAncestorOf(w.infoLinks))
        self.assertTrue(w.infoLinks.openExternalLinks())
        self.assertEqual(w.infoLinks.text().count('href="https://'), 4)
        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                w.current_lang = code
                w.apply_language()
                self.assertEqual(w.homeTitle.text(), texts["home_title"])
                self.assertEqual(w.linksTitle.text(), texts["links_title"])
                self.assertIn(texts["restore_backup_btn"], w.guideText.text())

    def test_home_actions(self):
        """Кнопки на главной странице открывают соответствующие разделы"""
        w = self.window
        with mock.patch.object(QFileDialog, "exec", return_value=QFileDialog.Rejected):
            w.btnHomeOpen.click()
            self.wait_tasks()
        self.assertIs(w.mainTabs.currentWidget(), w.homeTab)
        self.write("boat.xml")
        with mock.patch.object(QFileDialog, "exec", return_value=QFileDialog.Accepted), \
                mock.patch.object(QFileDialog, "selectedFiles", return_value=[str(self.folder)]):
            w.btnHomeOpen.click()
            self.wait_tasks()
        self.assertIs(w.mainTabs.currentWidget(), w.editTab)
        self.assertEqual(self.rows(w.vehicleList), ["boat.xml"])
        w.btnHome.click()
        w.btnHomeEdit.click()
        self.assertIs(w.mainTabs.currentWidget(), w.editTab)

    def test_home_folder_matches_editor_after_language_change_and_clear(self):
        """Обе вкладки показывают текущую папку, полный путь в подсказке и сброс выбора."""
        w = self.window
        labels = (w.homeFolderPathLabel, w.folderPathLabel)
        default = w.savePath.text()
        for label in labels:
            self.assertTrue(label.property("empty"))
            self.assertEqual(label.text(), self.texts["folder_none"])
        folder = self.folder / ("folder-" * 10 + "vehicles")
        folder.mkdir()
        self.open_folder(folder)
        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                w.btnEdit.click()
                w.current_lang = code
                w.apply_language()
                w.btnHome.click()
                app.processEvents()
                for label in labels:
                    self.assertFalse(label.property("empty"))
                    self.assertEqual(label.toolTip(), str(folder))
                    self.assertIn(texts["folder_current"].format(""), label.text())
                    self.assertIn("…", label.text())
                    self.assertIn("vehicles", label.text())
                    self.assertLessEqual(label.fontMetrics().horizontalAdvance(label.text()), label.width())
        self.assertEqual(w.savePath.text(), default)
        w.btnEdit.click()
        w.btnClearFolder.click()
        for label in labels:
            self.assertTrue(label.property("empty"))
            self.assertEqual(label.text(), TEXTS[w.current_lang]["folder_none"])
            self.assertFalse(label.toolTip())

    def test_edit_navigation_and_matching_layout(self):
        """Из редактора доступны переходы к модели и коду XML"""
        w = self.window
        path = self.open_vehicle(target="door")
        for theme in ("gradient", "white"):
            w.current_bg = theme
            w.apply_theme()
            app.processEvents()
            w.btnEditVis.click()
            self.wait_tasks()
            app.processEvents()
            vis = w.visualization
            self.assertIs(w.mainTabs.currentWidget(), w.visTab)
            self.assertTrue(vis.file_mode)
            self.assertEqual(vis.summary.text(), w.objectSummaryLabel.text())
            self.assertEqual(w.coordinateXLabel.text(), w.visCoordinateX.text())
            self.assertEqual(w.propertiesDivider.geometry(), w.visDivider.geometry())
            self.assertEqual(w.editMatrixDivider.geometry(), w.visMatrixDivider.geometry())
            self.assertEqual(w.objectSearchEdit.size(), vis.search.size())
            for i, field in enumerate(w.matrix_edits):
                cell = w.visMatrixGrid.itemAtPosition(*divmod(i, 3)).widget()
                self.assertEqual(field.geometry(), cell.geometry())
                self.assertEqual(field.palette().color(QPalette.Base), cell.palette().color(QPalette.Window))
            vis._pick(0)
            vis.mode_button.click()
            QTest.mouseClick(w.btnVisEdit, Qt.LeftButton)
            self.assertIs(w.mainTabs.currentWidget(), w.editTab)
            self.assertEqual(w.objectList.currentItem().text(), "door")
            w.btnEditVis.click()
            self.assertTrue(vis.file_mode)
            self.assertEqual(vis.summary.text(), w.objectSummaryLabel.text())
            QTest.mouseClick(w.btnVisEdit, Qt.LeftButton)
            self.assertIs(w.mainTabs.currentWidget(), w.editTab)
            w.btnEditCode.click()
            self.wait_tasks()
            self.assertIs(w.mainTabs.currentWidget(), w.codeTab)
            self.assertEqual(w.code_editor.path, str(path))
            self.assertEqual(w.btnVisEdit.size(), w.btnCodeEdit.size())
            QTest.mouseClick(w.btnCodeEdit, Qt.LeftButton)
            self.assertIs(w.mainTabs.currentWidget(), w.editTab)
            self.assertEqual(w.objectList.currentItem().text(), "door")
        self.assertEqual(path.read_bytes(), VEHICLE)

    def test_return_buttons_without_file_in_all_languages(self):
        """Возврат в редактор без открытого файла работает на всех языках"""
        w = self.window
        for language, texts in TEXTS.items():
            w.current_lang = language
            w.apply_language()
            for entry, back in ((w.btnVis, w.btnVisEdit), (w.btnCode, w.btnCodeEdit)):
                entry.click()
                app.processEvents()
                self.assertTrue(back.isVisible() and back.isEnabled())
                self.assertEqual(back.text(), texts["edit_nav"])
                self.assertEqual(back.toolTip(), texts["tip_back_to_edit"])
                self.assertFalse(back.icon().isNull())
                QTest.mouseClick(back, Qt.LeftButton)
                self.assertIs(w.mainTabs.currentWidget(), w.editTab)

    def test_guide_scroll_and_shortcuts_in_all_languages(self):
        """Справка прокручивается, подсказки указывают сочетания клавиш"""
        w = self.window
        w.btnInfo.click()
        w.anim.setCurrentTime(w.anim.duration())
        for lang in TEXTS:
            with self.subTest(lang=lang):
                w.current_lang = lang
                w.apply_language()
                app.processEvents()
                self.assertEqual(w.guideLayout.contentsMargins(), QMargins(20, 20, 20, 20))
                self.assertEqual(w.guideScroll.horizontalScrollBar().maximum(), 0)
                self.assertLessEqual(w.guideText.heightForWidth(w.guideText.width()), w.guideText.height())
                bar = w.guideScroll.verticalScrollBar()
                self.assertGreater(bar.maximum(), 0)
                links = w.infoLinks.pos()
                bar.setValue(bar.maximum())
                self.assertEqual(w.infoLinks.pos(), links)
                for label in w.shortcutsPanel.findChildren(QLabel):
                    self.assertLessEqual(label.fontMetrics().horizontalAdvance(label.text()),
                                         label.contentsRect().width())
                    self.assertTrue(w.shortcutsPanel.rect().contains(label.geometry()))

    def test_cache_cleanup_keeps_file_and_rebuilds_inactive_tabs(self):
        """Очистка кеша освобождает данные вкладок"""
        w = self.window
        path = self.open_vehicle(target="wheel")
        QTest.keySequence(w, QKeySequence("Ctrl+3"))
        self.wait_tasks()
        self.assertTrue(w.visualization.viewer.blocks)
        QTest.keySequence(w, QKeySequence("Ctrl+4"))
        self.wait_tasks()
        self.assertEqual(w.code_editor.source, VEHICLE)
        w.btnEdit.click()
        w.matrixRow1Col1Edit.setText("4")

        def clean(dialog):
            dialog.show()
            dialog.btn_clear_cache.click()
            self.assertTrue(dialog.isVisible())
            self.assertEqual(self.notice(), self.texts["cache_cleared"])
            dialog.reject()
            return dialog.result()

        with mock.patch.object(mainwindow.SettingsWindow, "exec", clean):
            w.btnSettings.click()
        self.assertFalse(w.visualization.viewer.blocks)
        self.assertIsNone(w.code_editor.source)
        self.assertEqual(w.matrixRow1Col1Edit.text(), "4")
        self.assertEqual(w.current_file_path, str(path))
        w.btnEditVis.click()
        self.wait_tasks()
        self.assertTrue(w.visualization.viewer.blocks)
        w.btnCode.click()
        self.wait_tasks()
        self.assertEqual(w.code_editor.source, VEHICLE)
        self.assertTrue(w.code_editor.editor.isReadOnly())
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(self.backups(), [])

    def test_visualization_is_independent_of_editor(self):
        """Вкладка 3D работает независимо от вкладки «Редактор»"""
        w = self.window
        self.assertTrue(w.folderPathLabel.property("empty"))
        path = self.open_vehicle(target="wheel")
        self.assertFalse(w.folderPathLabel.property("empty"))
        w.matrixRow1Col1Edit.setText("9")
        for theme in ("white", "gradient"):
            w.current_bg = theme
            w.apply_theme()
            w.btnVis.click()
            self.wait_tasks()
            app.processEvents()
            self.assertIs(w.mainTabs.currentWidget(), w.visTab)
            if w.visualization.file_mode:
                w.visualization.mode_button.click()
            self.assertFalse(w.visualization.file_mode)
            cells = [w.visMatrixGrid.itemAt(i).widget() for i in range(w.visMatrixGrid.count())]
            self.assertEqual(len(cells), 9)
            self.assertEqual({field.width() for field in w.matrix_edits + cells}, {90})
            buttons = (w.btnHome, w.btnEdit, w.btnVis, w.btnInfo, w.btnSettings)
            self.assertEqual({b.size().toTuple() for b in buttons}, {(48, 48)})
            self.assertEqual(len({b.x() for b in buttons}), 1)
            self.assertFalse(w.btnVisSave.isEnabled())
            self.assertEqual(w.visCube.scale, (1, 1, 1))
            w.visSliderX.setValue(3)
            w.visSliderY.setValue(-2)
            w.visSliderZ.setValue(0)
            self.assertEqual(w.visCube.scale, (3, -2, 0))
            self.assertEqual([w.visMatrixGrid.itemAtPosition(i, j).widget().text()
                              for i in range(3) for j in range(3)], "3 0 0 0 -2 0 0 0 0".split())
            self.assertEqual(w.visScaleY.text(), "-2×")
            self.assertEqual(w.visCoordinateY.text(), "Y  ·  2")
            editor = self.matrix()
            w.visSliderYX.setValue(-4)
            w.visSliderZY.setValue(6)
            QTest.keySequence(w, QKeySequence("Ctrl+S"))
            self.wait_tasks()
            w.btnEdit.click()
            self.assertEqual(self.matrix(), editor)
            w.btnVis.click()
            self.wait_tasks()
            self.assertEqual(w.visCube.matrix, ((3, 0, 0), (-4, -2, 0), (0, 6, 0)))
            w.btnVisRestore.click()
            self.assertEqual(w.visCube.matrix, ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
            self.assertEqual(self.matrix(), editor)
            self.assertEqual(path.read_bytes(), VEHICLE)
            self.assertEqual(self.backups(), [])

    def test_visualization_drag_and_reset_without_opening_a_file(self):
        """Все девять ползунков изменяют соответствующие ячейки матрицы и сбрасываются по кнопке"""
        w = self.window
        w.btnVis.click()
        self.wait_tasks()
        app.processEvents()
        initial = w.visCube.grab().toImage()
        self.assertEqual(len(w.visSliderScroll.findChildren(QSlider)), 9)
        positions = ((0, 0), (1, 1), (2, 2), (0, 1), (0, 2), (1, 0), (1, 2), (2, 0), (2, 1))
        names = ("X", "Y", "Z", "XY", "XZ", "YX", "YZ", "ZX", "ZY")
        for name, (row, col) in zip(names, positions):
            slider = getattr(w, "visSlider" + name)
            w.visSliderScroll.ensureWidgetVisible(slider)
            self.assertEqual((slider.minimum(), slider.maximum(), slider.singleStep()), (-10, 10, 1))
            option = QStyleOptionSlider()
            slider.initStyleOption(option)
            handle = slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider)
            QTest.mousePress(slider, Qt.LeftButton, pos=handle.center())
            expected = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
            cell = w.visMatrixGrid.itemAtPosition(row, col).widget()
            self.assertTrue(cell.property("activeCell"))
            self.assertEqual(cell.size().toTuple(), (90, 46))
            for x, value in ((1, -10), (slider.width() // 2, 0), (slider.width() - 1, 10)):
                pos = QPoint(x, handle.center().y())
                QTest.mouseMove(slider, pos)
                expected[row][col] = value
                self.assertEqual(w.visCube.matrix, tuple(map(tuple, expected)))
                self.assertEqual(cell.text(), str(value))
                if value != int(row == col):
                    self.assertNotEqual(w.visCube.grab().toImage(), initial)
            QTest.mouseRelease(slider, Qt.LeftButton, pos=pos)
            w.btnVisRestore.click()
            self.assertEqual(w.visCube.grab().toImage(), initial)
            self.assertEqual(w.visSliderScroll.verticalScrollBar().value(), 0)

    def test_slider_hover_highlights_track_and_cell_without_changing_values(self):
        """Наведение на ползунок подсвечивает соответствующую ячейку матрицы"""
        w = self.window
        w.btnVis.click()
        self.wait_tasks()
        matrix = w.visCube.matrix
        for theme in ("gradient", "white"):
            w.current_bg = theme
            w.apply_theme()
            app.processEvents()
            QTest.mouseMove(w.visTitle)
            for slider in w.visualization.sliders:
                w.visSliderScroll.ensureWidgetVisible(slider)
                app.processEvents()
                before = slider.grab().toImage()
                geometry = slider.geometry()
                QTest.mouseMove(slider, QPoint(12, slider.height() // 2))
                self.assertTrue(slider.property("activeSlider"), slider.objectName())
                self.assertTrue(w.visualization.cells[slider].property("activeCell"))
                self.assertNotEqual(slider.grab().toImage(), before)
                self.assertEqual(slider.geometry(), geometry)
                QTest.mouseMove(w.visTitle)
                self.assertEqual(slider.grab().toImage(), before)
            self.assertEqual(w.visCube.matrix, matrix)

    def test_visualization_wheel_moves_only_the_slider_list(self):
        """Колесо мыши прокручивает список без изменения значений ползунков"""
        w = self.window
        w.btnVis.click()
        self.wait_tasks()
        app.processEvents()
        bar = w.visSliderScroll.verticalScrollBar()
        self.assertTrue(bar.isVisible())
        matrix = w.visCube.matrix
        position = w.visSliderX.mapTo(w, w.visSliderX.rect().center())
        for _ in range(6):
            QTest.wheelEvent(w.windowHandle(), position, QPoint(0, -120))
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertFalse(w.visSliderZY.visibleRegion().isEmpty())
        self.assertEqual(w.visCube.matrix, matrix)

    def test_visualization_shear_and_singular_matrix(self):
        """Сдвиг граней корректно отображается даже при вырожденной матрице"""
        w = self.window
        w.btnVis.click()
        self.wait_tasks()
        app.processEvents()
        x, y, z = w.visCube.edges
        w.visSliderXY.setValue(1)
        self.assertEqual(w.visCube.edges, (x, y + x, z))
        self.assertEqual(w.visCube.dimensions, (2, 1, 1))
        self.assertFalse(w.visCube.flat)
        w.visSliderYX.setValue(1)
        self.assertTrue(w.visCube.flat)
        for slider in w.visTab.findChildren(QSlider):
            slider.setValue(10)
        self.assertTrue(w.visCube.flat)
        self.assertEqual(w.visCube.dimensions, (30, 30, 30))
        self.assertFalse(w.visCube.grab().isNull())

    def test_visualization_signed_scaling(self):
        """Отрицательный масштаб отражает модель"""
        w = self.window
        w.btnVis.click()
        self.wait_tasks()
        app.processEvents()
        unit = w.visCube._unit_size()
        w.visSliderX.setValue(3)
        self.assertEqual(w.visCube.scale, (3, 1, 1))
        self.assertEqual(w.visCube._unit_size(), unit)
        stretched = w.visCube.grab().toImage()
        w.visSliderX.setValue(-3)
        self.assertNotEqual(w.visCube.grab().toImage(), stretched)
        for slider in (w.visSliderX, w.visSliderY, w.visSliderZ):
            slider.setValue(0)
        self.assertEqual(w.visCube.scale, (0, 0, 0))
        self.assertFalse(w.visCube.grab().isNull())

    def test_shortcuts(self):
        """Сочетания клавиш вызывают соответствующие действия"""
        w = self.window
        with mock.patch.object(QFileDialog, "exec", return_value=QFileDialog.Rejected) as choose:
            QTest.keySequence(w, QKeySequence("Ctrl+O"))
            choose.assert_called_once()
        with mock.patch.object(mainwindow.SettingsWindow, "exec", return_value=QDialog.Rejected) as settings:
            QTest.keySequence(w, QKeySequence("Ctrl+,"))
            settings.assert_called_once()
        QTest.keySequence(w, QKeySequence("Ctrl+F"))
        self.assertTrue(w.vehicleSearchEdit.hasFocus())
        path = self.open_vehicle(target="door")
        w.matrixRow1Col1Edit.setText("4")
        QTest.keySequence(w, QKeySequence("Ctrl+1"))
        self.assertIs(w.mainTabs.currentWidget(), w.homeTab)
        QTest.keySequence(w, QKeySequence("Ctrl+S"))
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), VEHICLE)
        QTest.keySequence(w, QKeySequence("Ctrl+2"))
        self.assertIs(w.mainTabs.currentWidget(), w.editTab)
        QTest.keyClick(w, Qt.Key_F1)
        self.assertTrue(w.overlay.isVisible())
        QTest.keyClick(w, Qt.Key_Escape)
        self.assertFalse(w.overlay.isVisible())
        QTest.keySequence(w, QKeySequence("Ctrl+S"))
        self.wait_tasks()
        self.assertIn(b'r="4,0,0', path.read_bytes())


class FolderTest(WindowTestCase):
    def test_folder_dialog_follows_theme(self):
        """Диалог выбора папки использует текущую тему"""
        w = self.window

        def check(dialog):
            dialog.show()
            app.processEvents()
            self.assertTrue(dialog.testOption(QFileDialog.DontUseNativeDialog))
            self.assertEqual(dialog.fileMode(), QFileDialog.Directory)
            self.assertTrue(dialog.testOption(QFileDialog.ShowDirsOnly))
            self.assertTrue(dialog.findChild(QComboBox, "fileTypeCombo").isHidden())
            if os.name == "nt":
                icon = dialog.iconProvider().icon
                drive = icon(QFileInfo("C:/")).cacheKey()
                self.assertEqual(icon(QFileInfo("C:")).cacheKey(), drive)
                self.assertNotEqual(icon(QFileInfo(str(self.folder))).cacheKey(), drive)
            panel = dialog.findChild(QFrame, "folderDialogPanel")
            self.assertEqual(panel.geometry(), dialog.rect())
            self.assertEqual(panel.palette().color(QPalette.Window).name(), background)
            choose = dialog.findChild(QPushButton, "btnChooseFolder")
            self.assertEqual(choose.palette().color(QPalette.Button).name(), accent)
            for button, mode in (("listModeButton", QFileDialog.List), ("detailModeButton", QFileDialog.Detail)):
                dialog.findChild(QToolButton, button).click()
                self.assertEqual(dialog.viewMode(), mode)
            dialog.findChild(QPushButton, "btnCloseFolderDialog").click()
            self.assertTrue(dialog.isHidden())
            return dialog.result()

        for theme, background, accent in (("gradient", "#f3ebdd", "#49d07f"), ("white", "#ffffff", "#111111")):
            with self.subTest(theme=theme), mock.patch.object(QFileDialog, "exec", check):
                w.current_bg = theme
                w.apply_theme()
                w.open_folder_and_load_xml()
                self.wait_tasks()
                self.assertIsNone(w.current_folder_path)
                self.assertTrue(w.settingsOverlay.isHidden())

    def test_selected_computer_icon(self):
        """Цвет выделенного значка компьютера соответствует теме"""
        def check(dialog):
            dialog.setDirectory(str(self.folder))
            dialog.show()
            app.processEvents()
            sidebar = dialog.findChild(QListView, "sidebar")
            row = dialog.sidebarUrls().index(QUrl("file:"))
            computer = sidebar.model().index(row, 0)
            QTest.mouseClick(sidebar.viewport(), Qt.LeftButton, Qt.NoModifier,
                             sidebar.visualRect(computer).center())
            self.assertTrue(sidebar.selectionModel().isSelected(computer))

            icon = computer.data(Qt.DecorationRole)
            normal = icon.pixmap(32, 32, QIcon.Normal).toImage()
            selected = icon.pixmap(32, 32, QIcon.Selected).toImage()
            self.assertFalse(selected.isNull())
            if theme == "white":
                # Берём непрозрачный пиксель, чтобы сглаживание не влияло на цвет.
                pixels = (selected.pixelColor(x, y) for x in range(selected.width())
                          for y in range(selected.height()))
                ink = max(pixels, key=lambda color: color.alpha())
                self.assertEqual(ink.name(), "#ffffff")
                self.assertNotEqual(normal, selected)
            else:
                self.assertEqual(normal, selected)

            # Режим меню в Qt рисует даже выделенный значок обычным цветом.
            location = dialog.findChild(QComboBox, "lookInCombo")
            self.assertEqual(location.currentText(), computer.data())
            self.assertFalse(location.style().styleHint(QStyle.SH_ComboBox_Popup, None, location))
            dialog.reject()
            return dialog.result()

        for theme in ("white", "gradient"):
            with self.subTest(theme=theme), mock.patch.object(QFileDialog, "exec", check):
                self.window.current_bg = theme
                self.window.apply_theme()
                self.window.open_folder_and_load_xml()
                self.wait_tasks()

    def test_folder_dialog_accepts_typed_path(self):
        """В проводнике можно перейти по пути, введённому вручную"""
        folder = self.folder / "Мой транспорт"
        folder.mkdir()
        (folder / "boat.xml").write_bytes(VEHICLE)

        def enter_path(dialog):
            dialog.show()
            app.processEvents()
            edit = dialog.findChild(QLineEdit, "fileNameEdit")
            edit.setText(str(folder))
            QTest.keyClick(edit, Qt.Key_Return)
            return dialog.result()

        with mock.patch.object(QFileDialog, "exec", enter_path):
            self.window.open_folder_and_load_xml()
            self.wait_tasks()
        self.assertEqual(self.rows(self.window.vehicleList), ["boat.xml"])

    def test_lists_xml_files(self):
        """Список и счётчик учитывают только XML независимо от регистра расширения (FR-07, FR-13)"""
        for name in ("a.xml", "B.XML", "a.xml.bak1", "note.txt"):
            self.write(name)
        self.open_folder()
        self.assertEqual(sorted(self.rows(self.window.vehicleList)), ["B.XML", "a.xml"])
        self.assertEqual(self.window.vehicleCountLabel.text(), self.texts["file_count"].format(2))

    def test_empty_folder(self):
        """Для пустой папки отображаются сообщение и нулевой счётчик (FR-08)"""
        self.open_folder()
        self.assertEqual(self.rows(self.window.vehicleList), [self.texts["no_files"]])
        self.assertEqual(self.window.vehicleCountLabel.text(), self.texts["file_count"].format(0))
        self.assertTrue(self.window.btnClearFolder.isEnabled())
        self.window.btnClearFolder.click()
        self.assertEqual(self.window.vehicleList.count(), 0)
        self.assertFalse(self.window.btnClearFolder.isEnabled())

    def test_clear_folder_resets_editor_and_stops_watching(self):
        """Закрытие папки сбрасывает поля и останавливает отслеживание файлов"""
        w = self.window
        self.assertFalse(w.btnClearFolder.isEnabled())
        path = self.open_vehicle(target="wheel")
        backup = self.write("ship.xml.bak1", b"backup")
        w.vehicleSearchEdit.setText("ship")
        w.objectSearchEdit.setText("wheel")
        w._schedule_reload()
        w.btnClearFolder.click()
        self.assertEqual(self.messages, [])
        self.assertIsNone(w.current_folder_path)
        self.assertIsNone(w.current_file_path)
        self.assertIsNone(w.current_object_element)
        self.assertEqual(w.folderPathLabel.text(), self.texts["folder_none"])
        self.assertEqual(w.folderPathLabel.toolTip(), "")
        self.assertEqual(w.vehicleCountLabel.text(), self.texts["file_count"].format(0))
        self.assertEqual(w.vehicleList.count() + w.objectList.count(), 0)
        self.assertFalse(w.vehicleSearchEdit.text() or w.objectSearchEdit.text())
        self.assertEqual(self.matrix(), [""] * 9)
        self.assertTrue(all(not field.text() and not field.isEnabled() for field in w.wheel_edits))
        self.assertFalse(w.btnSaveMatrix.isEnabled())
        self.assertFalse(w.btnClearFolder.isEnabled())
        self.assertFalse(w._reload_timer.isActive())
        self.assertFalse(w._file_watcher.files() or w._file_watcher.directories())
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(backup.read_bytes(), b"backup")
        self.open_folder()
        self.assertEqual(self.rows(w.vehicleList), ["ship.xml"])

    def test_clear_folder_asks_before_discarding_edits(self):
        """Перед сбросом несохранённых правок редактор запрашивает подтверждение"""
        w = self.window
        path = self.open_vehicle(target="wheel")
        w.matrixRow1Col1Edit.setText("7")
        w.btnClearFolder.click()
        self.assertEqual(self.messages, [self.texts["clear_folder_warning"]])
        self.assertEqual(w.current_file_path, str(path))
        self.assertEqual(self.matrix()[0], "7")
        self.assertTrue(w._file_watcher.files())
        self.accept_question = True
        w.btnClearFolder.click()
        self.assertIsNone(w.current_folder_path)
        self.assertEqual(self.matrix(), [""] * 9)
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(self.backups(), [])

    def test_brackets_in_folder_name(self):
        """Скобки в пути не мешают загрузке списка файлов (FR-07, TC-01)"""
        for name, file_name in (("[abc]", "mine.xml"), ("a", "other.xml")):
            (self.folder / name).mkdir()
            (self.folder / name / file_name).write_bytes(VEHICLE)
        self.open_folder(self.folder / "[abc]")
        self.assertEqual(self.rows(self.window.vehicleList), ["mine.xml"])

    def test_search(self):
        """Поиск фильтрует транспорт и обновляет счётчик совпадений (FR-10)"""
        for name in ("Boat.xml", "truck.xml"):
            self.write(name)
        self.open_folder()
        self.window.vehicleSearchEdit.setText("bOa")
        QTest.qWait(300)  # список обновляется через 200 мс после ввода
        self.assertEqual(self.rows(self.window.vehicleList, only_shown=True), ["Boat.xml"])
        self.assertEqual(self.window.vehicleCountLabel.text(), self.texts["file_count_filtered"].format(2, 1))

    def test_hide_similar(self):
        """Фильтр скрывает похожие имена, сохраняя все файлы на диске (FR-11, TC-02)"""
        for name in ("dump truck.xml", "fire truck.xml", "truck.xml", "truck 2.xml", "truck v3.xml"):
            self.write(name)
        self.open_folder()
        self.set_hide_similar(True)
        shown = self.rows(self.window.vehicleList, only_shown=True)
        self.assertEqual(len(shown), 3)
        self.assertTrue({"dump truck.xml", "fire truck.xml"} < set(shown))

        self.set_hide_similar(False)
        self.assertEqual(len(self.rows(self.window.vehicleList, only_shown=True)), 5)
        self.assertEqual(len(list(self.folder.iterdir())), 5)

    def test_other_folder_resets_selection(self):
        """Смена папки сбрасывает выбор и отключает сохранение (FR-09, FR-27, TC-09)"""
        path = self.open_vehicle(target="wheel")
        other = self.temp / "other"
        other.mkdir()
        self.open_folder(other)

        self.assertFalse(self.window.btnSaveMatrix.isEnabled())
        self.assertEqual(self.matrix(), [""] * 9)
        self.window.save_matrix_changes()
        self.window.restore_backup()
        self.assertEqual(path.read_bytes(), VEHICLE)

    def test_cancelled_choice_keeps_everything(self):
        """Отмена выбора папки сохраняет открытый файл и текущие данные (FR-06)"""
        self.open_vehicle(target="wheel")
        self.window.matrixRow1Col1Edit.setText("7")
        self.open_folder(self.temp, accepted=False)
        self.assertEqual(self.matrix()[0], "7")
        self.assertTrue(self.window.btnSaveMatrix.isEnabled())


class ObjectsTest(WindowTestCase):
    def assert_coordinates(self, x="—", y="—", z="—"):
        w = self.window
        self.assertEqual(
            (w.coordinateXLabel.text(), w.coordinateYLabel.text(), w.coordinateZLabel.text()),
            (f"X  ·  {x}", f"Y  ·  {y}", f"Z  ·  {z}"),
        )

    def test_coordinates_follow_selection(self):
        """Координаты обновляются при смене выбранного объекта"""
        w = self.window
        self.assert_coordinates()
        path = self.open_vehicle(target="wheel")
        self.assert_coordinates(-1, 0, 0)
        self.select(w.objectList, "door")
        self.assert_coordinates(0, 0, 0)
        w.objectList.setCurrentRow(3)
        self.assert_coordinates(3, 0, -2)
        w.current_lang = "ja"
        w.apply_language()
        self.assert_coordinates(3, 0, -2)
        w.objectList.clearSelection()
        self.assert_coordinates()
        self.select(w.objectList, "wheel")
        self.open_folder()
        self.assert_coordinates()
        self.assertEqual(path.read_bytes(), VEHICLE)

    def test_coordinates_belong_to_the_selected_object(self):
        """В полях координат отображаются значения выбранного объекта"""
        data = vehicle(
            '<c d="plain"><o><vp y="-7"/></o></c>',
            '<o d="origin"><vp/></o>',
            '<o d="named"><vp x="1" y="2" z="3"/></o>',
            f'<c d="pair"><o r="{IDENTITY}"/><o r="{IDENTITY}"><vp x="8"/></o></c>',
        )
        path = self.open_vehicle(data, target="plain")
        self.assert_coordinates(0, -7, 0)
        self.save(matrix={0: "2"})
        self.assertIn(b'<vp y="-7"/>', path.read_bytes())
        self.assert_coordinates(0, -7, 0)
        self.select(self.window.objectList, "origin")
        self.assert_coordinates(0, 0, 0)
        self.select(self.window.objectList, "named")
        self.assert_coordinates(1, 2, 3)
        self.select(self.window.objectList, "pair")
        self.assert_coordinates(0, 0, 0)
        self.select(self.window.objectList, "object")
        self.assert_coordinates(8, 0, 0)

    def test_long_coordinate_and_placeholder(self):
        """Длинная координата видна в подсказке, при сбросе выбора подсказка очищается"""
        value = "-1234567890123456789"
        self.open_vehicle(vehicle(f'<c d="first"><vp x="{value}"/></c>'), target="first")
        self.assertEqual(self.window.coordinateXLabel.toolTip(), f"X  ·  {value}")
        self.open_vehicle(b"<v/>")
        self.window.objectList.setCurrentRow(0)
        self.assert_coordinates()
        self.assertEqual(self.window.coordinateXLabel.toolTip(), "")

    def test_list(self):
        """В списке видны именованные объекты и отдельные строки для объектов без имени (FR-15, FR-16, FR-17)"""
        self.open_vehicle()
        self.assertEqual(self.objects(), ["wheel", "door", "lua", "object", "object"])

    def test_unnamed_objects_keep_separate_selections(self):
        """Безымянные объекты можно выбирать и изменять по отдельности"""
        first = f'<o r="{IDENTITY}"><vp x="12"/></o>'
        second = f'<o d="  " r="{IDENTITY}"><vp y="-5"/></o>'
        path = self.open_vehicle(vehicle(first, second))
        w = self.window
        self.assertEqual(self.objects(), ["object", "object"])
        w.filter_objects("12")
        self.assertEqual(self.rows(w.objectList, only_shown=True), [])
        w.filter_objects("object")
        w.objectList.setCurrentRow(0)
        self.assert_coordinates(12, 0, 0)
        w.objectList.setCurrentRow(1)
        self.assert_coordinates(0, -5, 0)
        self.save(matrix={0: "2"})
        self.assertEqual(path.read_bytes(), vehicle(first, second.replace('r="1,', 'r="2,')))
        w.objectList.setCurrentRow(0)
        self.assertEqual(self.matrix(), IDENTITY.split(","))

    def test_other_parts_of_object_stay_available(self):
        """В списке скрывается только элемент <o>, уже доступный по имени родителя (FR-17)"""
        self.open_vehicle(vehicle(
            f'<c d="two"><o r="{IDENTITY}"/><o r="{IDENTITY}"><vp x="8"/></o></c>',
            f'<c d="outer"><o d="own" r="{IDENTITY}"/></c>',
        ))
        self.assertEqual(self.objects(), [
            "two", "outer", "object", "own",
        ])

    def test_no_objects(self):
        """При отсутствии объектов в списке появляется пояснение без диалога ошибки (FR-18)"""
        self.open_vehicle(b"<v/>")
        self.assertEqual(self.objects(), [self.texts["no_objects"]])
        self.assertEqual(self.messages, [])

    def test_search(self):
        """Поиск объектов работает без учёта регистра (FR-19)"""
        self.open_vehicle()
        self.window.filter_objects("WHE")
        self.assertEqual(self.rows(self.window.objectList, only_shown=True), ["wheel"])

    def test_values_of_wheel(self):
        """У колеса доступны для ввода только параметры, присутствующие в XML (FR-24, FR-25, FR-26)"""
        self.open_vehicle(target="wheel")
        # Длинное число видно не полностью: в поле помещается 3 символа
        self.assertEqual(self.matrix(), ["1", "0", "0", "0", "-4.", "1", "0", "-1", "0"])
        self.assertEqual([edit.text() for edit in self.window.wheel_edits], ["2", "0.5", ""])
        self.assertFalse(any(field.isHidden() for field in self.window.wheel_labels + self.window.wheel_edits))
        self.assertEqual([edit.isEnabled() for edit in self.window.wheel_edits], [True, True, False])
        self.assertTrue(self.window.btnSaveMatrix.isEnabled())

    def test_object_without_matrix(self):
        """При отсутствии матрицы редактор показывает единичную матрицу (FR-24)"""
        self.open_vehicle(target="door")
        self.assertEqual(self.matrix(), IDENTITY.split(","))

    def test_mouse_and_keyboard(self):
        """Объект можно выбрать мышью и клавиатурой (FR-14, FR-27)"""
        self.write("a.xml")
        self.write("b.xml")
        self.open_folder()
        self.window.mainTabs.setCurrentWidget(self.window.editTab)
        self.window.show()
        files, objects = self.window.vehicleList, self.window.objectList

        def click(list_widget, row):
            center = list_widget.visualItemRect(list_widget.item(row)).center()
            QTest.mouseClick(list_widget.viewport(), Qt.LeftButton, Qt.NoModifier, center)

        click(files, 0)
        self.wait_tasks()
        self.assertEqual(len(self.objects()), 5)
        self.assertFalse(self.window.btnSaveMatrix.isEnabled())
        click(objects, 0)
        self.assert_coordinates(-1, 0, 0)
        self.assertEqual(self.window.wheelSizeEdit.text(), "2")
        QTest.keyClick(objects, Qt.Key_Down)
        self.assert_coordinates(0, 0, 0)
        self.assertEqual(objects.currentItem().text(), "door")
        self.assertTrue(all(edit.isVisible() and not edit.isEnabled() and not edit.text()
                            for edit in self.window.wheel_edits))

        QTest.keyClick(files, Qt.Key_Down)
        self.assertEqual(self.window.current_file_path, files.item(1).data(Qt.UserRole))
        self.assertFalse(self.window.btnSaveMatrix.isEnabled())


class LiveReloadTest(WindowTestCase):
    def wait_for(self, condition):
        until = time.monotonic() + 3
        while not condition() and time.monotonic() < until:
            QTest.qWait(20)
        self.assertTrue(condition(), "Редактор не получил изменение файла")

    def test_external_write_updates_objects_and_preserves_search(self):
        """Внешние изменения XML обновляют список объектов и сохраняют поисковый запрос"""
        w = self.window
        path = self.open_vehicle(target="wheel")
        w.objectSearchEdit.setText("whe")
        data = vehicle('<c d="seat"/>', '<c d="wheel"><o r="3,0,0,0,1,0,0,0,1" '
                       'wheel_size="7"><vp y="4"/></o></c>')
        path.write_bytes(data)
        self.wait_for(lambda: w.current_data == data)
        self.assertEqual(self.objects(), ["seat", "wheel"])
        self.assertEqual(w.objectSearchEdit.text(), "whe")
        self.assertEqual(self.rows(w.objectList, only_shown=True), ["wheel"])
        self.assertEqual(w.objectList.currentRow(), 1)
        self.assertEqual(self.matrix()[0], "3")
        self.assertEqual(w.coordinateYLabel.text(), "Y  ·  4")
        self.assertEqual(w.wheelSizeEdit.text(), "7")
        self.assertFalse(w.wheelStiffnessEdit.isEnabled())
        self.save(matrix={0: "6"})
        self.assertEqual(path.read_bytes(), data.replace(b'r="3', b'r="6'))
        self.assertEqual((self.folder / "ship.xml.bak1").read_bytes(), data)
        w.matrixRow1Col1Edit.setText("8")
        QTest.qWait(350)
        self.assertEqual(self.matrix()[0], "8")
        self.assertEqual(self.messages, [])

    def test_replacement_and_recreation(self):
        """После замены или повторного создания XML отслеживание продолжается"""
        w = self.window
        path = self.open_vehicle(target="wheel")
        path.write_bytes(b"<v><c")
        QTest.qWait(350)
        self.wait_tasks()
        self.assertEqual(w.current_data, VEHICLE)
        self.assertEqual(self.messages, [])
        other = self.write("game.tmp", vehicle('<c d="wheel"/>'))
        os.replace(other, path)
        self.wait_for(lambda: self.objects() == ["wheel"])
        self.assertEqual(w.coordinateXLabel.text(), "X  ·  0")
        self.assertEqual(self.matrix(), IDENTITY.split(","))
        path.unlink()
        QTest.qWait(350)
        path.write_bytes(VEHICLE)
        self.wait_for(lambda: w.current_data == VEHICLE)
        self.assertEqual(w.coordinateXLabel.text(), "X  ·  -1")
        path.write_bytes(vehicle('<c d="seat"/>'))
        self.wait_for(lambda: self.objects() == ["seat"])
        self.assertFalse(w.btnSaveMatrix.isEnabled())
        self.assertEqual(self.matrix(), [""] * 9)
        self.assertEqual(w.coordinateXLabel.text(), "X  ·  —")
        self.assertEqual(self.messages, [])

    def test_reordered_duplicates_use_coordinates(self):
        """При обновлении файла объекты с одинаковым именем различаются по координатам"""
        w = self.window
        a = '<c d="wheel"><vp x="1"/></c>'
        b = '<c d="wheel"><vp x="2"/></c>'
        path = self.open_vehicle(vehicle(a, b), target="wheel")
        path.write_bytes(vehicle(b, a))
        self.wait_for(lambda: w.objectList.currentRow() == 1)
        self.assertEqual(w.coordinateXLabel.text(), "X  ·  1")
        path.write_bytes(vehicle(b))
        self.wait_for(lambda: w.objectList.count() == 1)
        self.assertFalse(w.btnSaveMatrix.isEnabled())

    def test_unsaved_edits_are_never_overwritten_silently(self):
        """Внешнее обновление файла сохраняет несохранённые правки"""
        w = self.window
        path = self.open_vehicle(target="wheel")
        w.matrixRow1Col1Edit.setText("9")
        data = VEHICLE.replace(b'r="1,0', b'r="5,0')
        path.write_bytes(data)
        self.wait_for(lambda: bool(self.messages))
        self.assertEqual(self.messages, [self.texts["external_change"]])
        self.assertEqual(self.matrix()[0], "9")
        self.save()
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.backups(), [])
        self.accept_question = True
        self.save()
        self.assertEqual(self.matrix()[0], "5")
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.backups(), [])

    def test_save_before_notification_does_not_overwrite_newer_file(self):
        """Редактор предотвращает перезапись более новой версии файла"""
        path = self.open_vehicle(target="wheel")
        data = vehicle('<c d="door"/>')
        path.write_bytes(data)
        self.save(matrix={0: "9"})
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.messages, [self.texts["external_change"]])

    def test_switching_files_stops_old_watch(self):
        """После выбора другого XML редактор перестаёт следить за предыдущим файлом"""
        self.write("second.xml")
        old = self.open_vehicle(target="wheel")
        old.write_bytes(vehicle('<c d="first"/>'))
        self.select(self.window.vehicleList, "second.xml")
        self.select(self.window.objectList, "door")
        QTest.qWait(350)
        self.assertEqual(self.window.current_data, VEHICLE)
        self.assertEqual(self.window.objectList.currentItem().text(), "door")
        self.open_folder()
        self.assertFalse(self.window._file_watcher.files())
        self.assertFalse(self.window._file_watcher.directories())


class OpenErrorTest(WindowTestCase):
    def assert_reason(self, reason, name="bad.xml"):
        self.assertEqual(len(self.messages), 1)
        self.assertIn(name, self.messages[0])
        self.assertIn(reason, self.messages[0])
        self.assertEqual(self.objects(), [self.texts["file_not_opened"]])
        self.assertFalse(self.window.btnSaveMatrix.isEnabled())

    def test_unreadable_files(self):
        """При ошибке чтения редактор сообщает причину и сохраняет исходный файл (FR-20, FR-22, TC-03)"""
        bad_xml = self.texts["reason_bad_xml"].format
        cases = {
            "пустой": (b"", self.texts["reason_incomplete_file"]),
            "оборванный": (b"<v><o/>", self.texts["reason_incomplete_file"]),
            "не XML": (b"hello", bad_xml(line=1, column=1)),
            "имя атрибута с цифры": (b'<v>\n<o 30="1"/></v>', bad_xml(line=2, column=4)),
            "UTF-16": (VEHICLE.decode().replace("UTF-8", "UTF-16").encode("utf-16"),
                       self.texts["reason_bad_encoding"]),
            "неизвестная кодировка": (b'<?xml version="1.0" encoding="foo-1"?><v/>',
                                      self.texts["reason_bad_encoding"]),
        }
        for title, (data, reason) in cases.items():
            with self.subTest(title):
                self.messages.clear()
                with self.assertLogs(level="ERROR"):
                    path = self.open_vehicle(data, "bad.xml")
                self.assert_reason(reason)
                self.assertNotIn(self.texts["open_failed_hint"], self.messages[0])
                self.assertEqual(path.read_bytes(), data)

    def test_other_files_still_open(self):
        """После ошибки чтения можно открыть другой транспорт (NFR-02)"""
        self.write("good.xml")
        self.open_vehicle(b"", "bad.xml")
        self.select(self.window.vehicleList, "good.xml")
        self.assertEqual(len(self.objects()), 5)

    def test_damaged_file_with_backup(self):
        """Повреждённый XML можно восстановить из резервной копии (FR-21, FR-50)"""
        self.write("bad.xml.bak1")
        path = self.open_vehicle(b"<v", "bad.xml")
        self.assertIn(self.texts["open_failed_hint"], self.messages[0])
        self.window.btnRestoreBackup.click()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(len(self.objects()), 5)

    def test_deleted_file(self):
        """Удалённый файл можно вернуть из резервной копии (FR-20, FR-50)"""
        self.write("bad.xml.bak1")
        path = self.write("bad.xml")
        self.open_folder()
        path.unlink()
        self.select(self.window.vehicleList, "bad.xml")
        self.assert_reason(self.texts["reason_no_file"])
        self.window.btnRestoreBackup.click()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), VEHICLE)


class SaveTest(WindowTestCase):
    def test_no_changes(self):
        """Сохранение без правок оставляет файл неизменным и не создаёт копию (FR-35, TC-04)"""
        for target in ("wheel", "door", "lua"):
            with self.subTest(target=target):
                path = self.open_vehicle(target=target)
                self.save()
                self.assertEqual(path.read_bytes(), VEHICLE)
                self.assertEqual(self.backups(), [])
                self.assertEqual(self.notice(), self.texts["save_no_changes"])

    def test_changes_only_edited_value(self):
        """Сохранение меняет только одно число и сохраняет точность соседних значений (FR-28, FR-30, FR-36, TC-05, TC-06)"""
        path = self.open_vehicle(target="wheel")
        self.save(matrix={0: "1,5"})
        self.assertEqual(path.read_bytes(), VEHICLE.replace(b'r="1,0,0,0,-4', b'r="1.5,0,0,0,-4'))
        self.assertEqual(self.notice(), self.texts["save_ok"])
        self.assertEqual(self.messages, [])

    def test_wheel_parameters(self):
        """Сохранение изменяет размер колеса и удаляет очищенный параметр жёсткости (FR-31, FR-37)"""
        path = self.open_vehicle(target="wheel")
        self.save(wheel={0: "2,75", 1: ""})
        expected = VEHICLE.replace(b"wheel_size='2'", b'wheel_size="2.75"')
        self.assertEqual(path.read_bytes(), expected.replace(b' stiffness_factor="0.5"', b""))
        self.assertFalse(self.window.wheelStiffnessEdit.isEnabled())
        self.assertFalse(self.window.wheelStiffnessEdit.isHidden())

    def test_object_without_matrix(self):
        """Добавление матрицы не создаёт дубликат объекта (FR-23, FR-37, TC-08)"""
        path = self.open_vehicle(target="door")
        self.save(matrix={0: "3", 8: "3"})
        self.assertEqual(
            path.read_bytes(), VEHICLE.replace(b'<o sc="1"/>', b'<o sc="1" r="3,0,0,0,1,0,0,0,3"/>')
        )
        before = self.objects()
        self.window.on_file_selected(self.window.vehicleList.item(0))
        self.wait_tasks()
        self.assertEqual(self.objects(), before, "после правки появился лишний объект")

    def test_empty_matrix_field_means_zero(self):
        """Пустое поле матрицы записывается как ноль (FR-31)"""
        path = self.open_vehicle(target="door")
        self.save(matrix={0: ""})
        self.assertIn(b'r="0,0,0,0,1,0,0,0,1"', path.read_bytes())

    def test_invalid_values(self):
        """Неверные значения подсвечиваются и блокируют запись файла и создание копии (FR-32, FR-33, TC-07)"""
        path = self.open_vehicle(target="wheel")
        with self.assertLogs(level="ERROR"):
            self.save(matrix={1: "abc"}, wheel={0: "x"})

        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(self.backups(), [])
        self.assertIn(self.texts["field_matrix"].format(2), self.messages[0])
        self.assertIn(self.texts["param_wheel_size"], self.messages[0])
        self.assertNotIn(self.texts["param_stiffness"], self.messages[0])
        self.assertIsNone(self.notice())

        field = self.window.matrixRow1Col2Edit
        self.assertEqual(field.property("invalid"), "true")
        field.setText("1")
        self.assertEqual(field.property("invalid"), "false")

    def test_second_save(self):
        """Повторное сохранение без новых правок не создаёт лишнюю копию (FR-35, FR-41)"""
        path = self.open_vehicle(target="wheel")
        self.save(matrix={0: "2"})
        self.save()
        self.assertEqual(self.backups(), ["bak1"])
        self.save(wheel={0: "7"})
        self.assertEqual(
            path.read_bytes(),
            VEHICLE.replace(b'r="1,0,0,0,-4', b'r="2,0,0,0,-4').replace(b"wheel_size='2'", b'wheel_size="7"'),
        )

    def test_failed_write(self):
        """При нехватке места исходный XML остаётся целым, временный файл удаляется (FR-39)"""
        path = self.open_vehicle(target="wheel")
        with mock.patch.object(os, "fsync", side_effect=NO_SPACE), self.assertLogs(level="ERROR"):
            self.save(matrix={0: "9"})
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertFalse((self.folder / "ship.xml.tmp").exists())
        self.assertIn(self.texts["reason_no_space"], self.messages[0])
        self.assertIn(self.texts["save_failed_hint"], self.messages[0])
        self.assertEqual(self.matrix()[0], "9")

        self.select(self.window.objectList, "door")
        self.save(matrix={0: "3"})
        self.assertIn(b'r="1,0,0,0,-4.37E-08', path.read_bytes())
        self.assertIn(b'r="3,0,0', path.read_bytes())

    def test_deleted_file(self):
        """Попытка сохранить удалённый файл вызывает предупреждение (FR-40)"""
        path = self.open_vehicle(target="wheel")
        path.unlink()
        self.save(matrix={0: "2"})
        self.assertFalse(path.exists())
        self.assertIn(self.texts["reason_no_file"], self.messages[0])

    def test_notice_disappears(self):
        """Уведомление о сохранении скрывается по таймеру через четыре секунды (FR-56)"""
        self.open_vehicle(target="wheel")
        self.save()
        self.assertEqual(self.window._toast_timer.interval(), 4000)
        self.window._toast_timer.timeout.emit()
        self.assertIsNone(self.notice())


class BackupTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.path = self.open_vehicle(target="door")

    def version(self, path=None):
        """Первое число матрицы двери: по нему видно, какая это версия."""
        data = (path or self.path).read_bytes()
        return data.split(b'sc="1" r="')[1][:1].decode() if b'sc="1" r="' in data else "1"

    def test_keeps_given_number_of_backups(self):
        """В пределах лимита копии восстанавливаются от новой к старой (FR-42, FR-47, FR-48, TC-10)"""
        for value in "23456":
            self.save(matrix={0: value})
        self.assertEqual(self.backups(), ["bak1", "bak2", "bak3"])
        self.assertEqual([self.version(self.folder / f"ship.xml.bak{i}") for i in (1, 2, 3)], ["5", "4", "3"])

        restored = []
        for _ in range(3):
            self.window.btnRestoreBackup.click()
            self.wait_tasks()
            restored.append(self.version())
        self.assertEqual(restored, ["5", "4", "3"])
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.notice(), self.texts["restore_ok"])
        self.assertEqual(self.window.objectList.currentItem().text(), "door")
        self.assertEqual(self.matrix()[0], "3")

        self.window.btnRestoreBackup.click()
        self.wait_tasks()
        self.assertEqual(self.messages, [self.texts["no_backups_text"]])

    def test_lowered_limit(self):
        """Снижение лимита копий не затрагивает другие файлы (FR-42)"""
        self.write("other.xml.bak5")
        self.window.backup_count = 5
        for value in "234567":
            self.save(matrix={0: value})
        self.assertEqual(len(self.backups()), 5)
        self.window.backup_count = 3
        self.save(matrix={0: "8"})
        self.assertEqual(self.backups(), ["bak1", "bak2", "bak3"])
        self.assertEqual(self.backups("other.xml"), ["bak5"])

    def test_disabled(self):
        """При отключённом резервировании изменения записываются без копии (FR-46)"""
        self.window.autosave_enabled = False
        self.save(matrix={0: "2"})
        self.assertEqual(self.version(), "2")
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.messages, [])

    def test_failed_backup(self):
        """При сбое резервирования запись зависит от решения пользователя (FR-43, FR-45, TC-11)"""
        self.save(matrix={0: "2"})
        for accept, expected in ((False, "2"), (True, "3")):
            with self.subTest(accept=accept):
                self.messages.clear()
                self.accept_question = accept
                with mock.patch.object(shutil, "copy2", side_effect=NO_SPACE):
                    self.save(matrix={0: "3"})
                self.assertIn(self.texts["reason_no_space"], self.messages[0])
                self.assertEqual(self.version(), expected)
                self.assertEqual(self.backups(), ["bak1"])
                self.assertEqual(self.version(self.folder / "ship.xml.bak1"), "1")

    def test_failed_saves_do_not_push_out_backups(self):
        """Неудачное сохранение не вытесняет прежние копии (FR-44)"""
        self.save(matrix={0: "2"})
        with mock.patch.object(os, "fsync", side_effect=NO_SPACE):
            for _ in range(5):
                self.save(matrix={0: "3"})
        self.assertEqual(self.backups(), ["bak1", "bak2"])
        self.assertEqual([self.version(self.folder / f"ship.xml.bak{i}") for i in (1, 2)], ["2", "1"])

    def test_restore_without_vehicle(self):
        """Перед восстановлением без выбранного файла редактор предлагает выбрать транспорт (FR-51)"""
        window = self.window = self.create_window()
        window.btnRestoreBackup.click()
        self.wait_tasks()
        self.assertEqual(self.messages, [self.texts["no_file_selected_text"]])

    def test_damaged_backup_does_not_replace_vehicle(self):
        """Повреждённая копия не заменяет исправный XML"""
        backup = self.write("ship.xml.bak1", b"<v")
        self.window.btnRestoreBackup.click()
        self.wait_tasks()
        self.assertEqual(backup.read_bytes(), b"<v")
        self.assertEqual(self.path.read_bytes(), VEHICLE)
        self.assertEqual(self.window.current_data, VEHICLE)
        self.assertTrue(self.messages)

    @unittest.skipUnless(os.name == "nt", "так ведёт себя только Windows")
    def test_restore_of_busy_file(self):
        """При отказе в доступе восстановление сохраняет текущий файл и копию (FR-51)"""
        self.save(matrix={0: "2"})
        with open(self.path, "rb"):
            self.window.btnRestoreBackup.click()
            self.wait_tasks()
        self.assertIn(self.texts["reason_no_access"], self.messages[0])
        self.assertEqual(self.version(), "2")
        self.assertEqual(self.backups(), ["bak1"])


class ClearBackupsTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        for name in ("ship.xml", "ship.xml.bak1", "ship.xml.bak12", "note.txt.bak1", "ship.xml.bak"):
            self.write(name)
        (self.folder / "sub").mkdir()
        (self.folder / "sub" / "deep.xml.bak1").touch()

    def clear(self):
        def clean(dialog):
            dialog.show()
            self.press(dialog, "settings_clear_backups")
            self.assertTrue(dialog.isVisible())
            self.assertFalse(self.window.settingsOverlay.isHidden())
            self.assertEqual(dialog.result(), QDialog.Rejected)
            dialog.reject()
        self.use_settings(clean)
        self.assertTrue(self.window.settingsOverlay.isHidden())

    def names(self):
        return {path.name for path in self.folder.iterdir()}

    def test_refusal(self):
        """При отказе от удаления резервные копии остаются на диске (FR-54, TC-13)"""
        self.open_folder()
        before = self.names()
        self.clear()
        self.assertEqual(self.names(), before)
        question = self.texts["clear_backups_text"].format(folder=self.folder, count=2)
        self.assertEqual(self.messages, [question])

    def test_consent(self):
        """Подтверждение очистки удаляет резервные копии (FR-52, FR-55, TC-13)"""
        self.open_folder()
        self.accept_question = True
        self.clear()
        self.assertEqual(self.names(), {"ship.xml", "note.txt.bak1", "ship.xml.bak", "sub"})
        self.assertTrue((self.folder / "sub" / "deep.xml.bak1").exists())
        self.assertEqual(self.notice(), self.texts["backups_deleted"].format(2))

    def test_cleanup_keeps_pending_settings(self):
        """При очистке сохраняются ещё не применённые настройки"""
        self.open_folder()
        self.accept_question = True
        w = self.window
        before = w.backup_count

        def clean(dialog):
            dialog.show()
            dialog.combo_backup_count.setCurrentText("9")
            dialog.btn_clear_backups.click()
            self.wait_tasks()
            self.assertEqual(self.backups(), ["bak"])
            self.assertEqual(w.backup_count, before)
            self.assertEqual(dialog.get_backup_count(), 9)
            dialog.btn_clear_backups.click()
            self.wait_tasks()
            self.assertEqual(self.messages[-1], self.texts["no_backups_in_folder_text"])
            self.assertTrue(dialog.isVisible())
            self.press(dialog, "settings_cancel")

        self.use_settings(clean)
        self.assertEqual(w.backup_count, before)
        self.assertEqual(self.backups(), ["bak"])

    def test_cleanup_errors_keep_settings_open(self):
        """После ошибки очистки окно настроек остаётся открытым"""
        self.open_folder()
        self.accept_question = True
        self.logs.mkdir()
        today = self.logs / time.strftime("app_%Y-%m-%d.log")
        today.touch()
        denied = PermissionError(errno.EACCES, "Access denied")

        def clean(dialog):
            dialog.show()
            for button in (dialog.btn_clear_backups, dialog.btn_clear_logs):
                with mock.patch.object(os, "remove", side_effect=denied):
                    button.click()
                    self.wait_tasks()
                self.assertIn(self.texts["reason_no_access"], self.messages[-1])
                self.assertTrue(dialog.isVisible())
                self.assertTrue(dialog.settingsOverlay.isHidden())
                self.assertIsNone(self.notice())
            dialog.reject()

        self.use_settings(clean)
        self.assertEqual(len(self.messages), 3)  # подтверждение и две ошибки
        self.assertTrue((self.folder / "ship.xml.bak1").exists())
        self.assertTrue(today.exists())

    def test_nothing_to_delete(self):
        """При отсутствии резервных копий редактор сообщает, что удалять нечего (FR-53)"""
        self.accept_question = True
        self.clear()
        empty = self.temp / "empty"
        empty.mkdir()
        self.open_folder(empty)
        self.clear()
        self.assertEqual(
            self.messages, [self.texts["no_folder_text"], self.texts["no_backups_in_folder_text"]]
        )


class SettingsTest(WindowTestCase):
    language = "en"

    def test_settings_preview_palette_and_slider_fields(self):
        """Предпросмотр настроек учитывает палитру и параметры ползунков"""
        for theme in ("gradient", "white"):
            dialog = mainwindow.SettingsWindow(self.window, current_bg=theme)
            self.addCleanup(self.delete_window, dialog)
            dialog.show()
            dialog.tabs.setCurrentIndex(2)
            app.processEvents()
            self.assertEqual(dialog.slider_min.height(), dialog.combo_step.height())
            self.assertEqual(dialog.slider_max.height(), dialog.combo_step.height())
            dialog.tabs.setCurrentIndex(1)
            self.assertEqual(dialog.syntax_preview.palette().color(QPalette.Base).name(), "#292c31")
            kind = next(iter(dialog.color_buttons))
            before = dialog.colors[kind]

            def choose(palette):
                palette.show()
                app.processEvents()
                self.assertFalse(palette.picker.isWindow())
                self.assertTrue(palette.picker.parentWidget().rect().contains(palette.picker.geometry()))
                self.assertEqual(palette.property("theme"), theme)
                palette.picker.setCurrentColor(Qt.red)
                palette.findChild(QPushButton, action).click()
                return palette.result()

            with mock.patch.object(SyntaxColorDialog, "exec", choose):
                for action, expected in (("btnCancelColor", before), ("btnApplyColor", "#FF0000")):
                    dialog.color_buttons[kind].click()
                    self.assertEqual(dialog.colors[kind], expected)
                    self.assertTrue(dialog.settingsOverlay.isHidden())
            dialog.close()

    def state(self, window=None):
        window = window or self.window
        return (window.current_lang, window.current_bg, window.autosave_enabled,
                window.backup_count, window.log_retention_weeks)

    def after_restart(self):
        return self.state(self.create_window(QSettings(self.settings_path, QSettings.IniFormat)))

    @staticmethod
    def fill(dialog, language, background, backups_on, count, weeks):
        dialog.combo_lang.setCurrentIndex(dialog.lang_codes.index(language))
        dialog.combo_bg.setCurrentIndex(["gradient", "white"].index(background))
        dialog.chk_autosave.setChecked(backups_on)
        dialog.combo_backup_count.setCurrentText(str(count))
        dialog.combo_log_retention.setCurrentIndex(weeks - 1)

    def change(self, values, button):
        def action(dialog):
            self.fill(dialog, *values)
            self.press(dialog, button)
        self.use_settings(action)

    def test_defaults(self):
        """При первом запуске используются настройки по умолчанию (FR-01)"""
        empty = QSettings(str(self.temp / "empty.ini"), QSettings.IniFormat)
        self.assertEqual(self.state(self.create_window(empty)), ("en", "gradient", True, 3, 1))

    def test_survive_restart(self):
        """Сохранённые настройки применяются после перезапуска (FR-03, TC-14)"""
        for values in (("de", "white", False, 10, 4), ("zh_TW", "gradient", True, 3, 1)):
            with self.subTest(values=values):
                self.change(values, "settings_save")
                self.assertEqual(self.state(), values)
                self.assertEqual(self.after_restart(), values)

    def test_theme_updates_editor_and_dialogs(self):
        """Смена темы обновляет редактор и диалоговые окна"""
        w = self.window
        self.open_vehicle(target="wheel")
        w.matrixRow1Col1Edit.setText("7")
        w.show()
        for bg, color in (("white", "#111111"), ("gradient", "#514638")):
            self.change(("ru", bg, True, 3, 1), "settings_save")
            app.processEvents()
            self.assertEqual(w.matrixRow1Col1Edit.text(), "7")
            self.assertEqual(w.matrixRow1Col2Edit.palette().color(QPalette.Text).name(), color)
            diagonal = "#20583e" if bg == "gradient" else "#111111"
            self.assertEqual(w.matrixRow1Col1Edit.palette().color(QPalette.Text).name(), diagonal)
            self.assertEqual(w.visMatrixR1C1.palette().color(QPalette.WindowText).name(), diagonal)
            self.assertEqual(w.homeTitle.palette().color(QPalette.WindowText).name(), color)

            def check(dialog):
                dialog.ensurePolished()
                self.assertEqual(dialog.combo_bg.currentData(), bg)
                self.assertEqual(dialog.combo_bg.palette().color(QPalette.ButtonText).name(), color)
                dialog.reject()
            self.use_settings(check)

    def test_settings_and_filter_follow_folder_dialog_theme(self):
        """Настройки, фильтр и проводник используют одну тему"""
        w = self.window

        def check(dialog):
            dialog.show()
            app.processEvents()
            self.assertEqual(dialog.main_widget.geometry(), dialog.rect())
            self.assertEqual(dialog.main_widget.palette().color(QPalette.Window).name(), background)
            buttons = {b.property("role"): b for b in dialog.findChildren(QPushButton)}
            self.assertEqual(buttons["accept"].palette().color(QPalette.Button).name(), accent)
            buttons["close"].click()
            self.assertTrue(dialog.isHidden())
            return dialog.result()

        for theme, background, accent in (("gradient", "#f3ebdd", "#49d07f"), ("white", "#ffffff", "#111111")):
            w.current_bg = theme
            w.apply_theme()
            for cls, open_dialog in ((mainwindow.SettingsWindow, w.open_settings),
                                     (mainwindow.FilterWindow, w.open_filter_settings)):
                with self.subTest(theme=theme, dialog=cls.__name__), mock.patch.object(cls, "exec", check):
                    open_dialog()
                    self.assertTrue(w.settingsOverlay.isHidden())

    def test_dropdown_corners(self):
        """За скруглёнными углами выпадающего списка нет прямоугольной подложки"""
        # Даже при включённых эффектах Qt должен сразу показать само окно списка.
        for effect in (Qt.UI_General, Qt.UI_AnimateCombo):
            self.addCleanup(app.setEffectEnabled, effect, app.isEffectEnabled(effect))
            app.setEffectEnabled(effect, True)

        def check_corners(popup):
            image = popup.grab().toImage()
            for x in (0, image.width() - 1):
                for y in (0, image.height() - 1):
                    self.assertEqual(image.pixelColor(x, y).alpha(), 0)
            self.assertEqual(image.pixelColor(image.width() // 2, 2).alpha(), 255)

        def check_dialog(dialog):
            dialog.show()
            app.processEvents()
            for combo in dialog.findChildren(QComboBox):
                if combo.isVisible():
                    with self.subTest(combo=combo.objectName()):
                        combo.showPopup()
                        popup = combo.view().window()
                        self.assertTrue(popup.isVisible())
                        check_corners(popup)
                        app.processEvents()
                        check_corners(popup)
                        QTest.keyClick(combo.view(), Qt.Key_Escape)
                        self.assertTrue(dialog.isVisible())
            if isinstance(dialog, QFileDialog):
                check_corners(dialog.findChild(QLineEdit, "fileNameEdit").completer().popup())
            dialog.reject()
            return dialog.result()

        for theme in ("gradient", "white"):
            self.window.current_bg = theme
            self.window.apply_theme()
            with self.subTest(theme=theme), mock.patch.object(mainwindow.SettingsWindow, "exec", check_dialog), \
                    mock.patch.object(QFileDialog, "exec", check_dialog):
                self.window.open_settings()
                self.window.open_folder_and_load_xml()
                self.wait_tasks()

    def test_cancel(self):
        """Отмена закрывает настройки без применения изменений (FR-03)"""
        before = self.state()
        self.change(("de", "white", False, 10, 4), "settings_cancel")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.after_restart(), before)

    def test_damaged_values(self):
        """При повреждении настроек используются значения по умолчанию (FR-01)"""
        for key, value in {"language": "xx", "background": "pink", "autosave_enabled": "maybe",
                           "backup_count": 99, "log_retention_weeks": "abc"}.items():
            self.settings.setValue(key, value)
        self.settings.sync()
        self.assertEqual(self.after_restart(), ("en", "gradient", True, 10, 1))

    def test_clear_logs(self):
        """Журналы очищаются сразу, изменения настроек применяются после сохранения (FR-04, FR-68, FR-69)"""
        self.logs.mkdir()
        (self.logs / "app_2026-01-01.log").touch()
        (self.logs / "notes.txt").touch()
        values = ("fr", "white", False, 5, 2)
        before = self.state()

        def clean(dialog):
            dialog.show()
            self.fill(dialog, *values)
            self.press(dialog, "settings_clear_logs")
            self.assertTrue(dialog.isVisible())
            self.assertEqual(self.state(), before)
            self.assertFalse((self.logs / "app_2026-01-01.log").exists())
            self.assertEqual(self.notice(), self.texts["logs_deleted"].format(1))
            self.assertEqual(self.messages, [])
            self.press(dialog, "settings_save")

        self.use_settings(clean)
        today = time.strftime("app_%Y-%m-%d.log")
        self.assertEqual({path.name for path in self.logs.iterdir()}, {"notes.txt", today})
        self.assertEqual(self.after_restart(), values)


class WarningTest(WindowTestCase):
    def test_confirmation_requires_explicit_consent(self):
        """Enter, Esc и закрытие окна не подтверждают удаление (FR-57)"""
        for theme in ("gradient", "white"):
            for action in ("return", "escape", "close", "confirm"):
                with self.subTest(theme=theme, action=action):
                    box = WarningDialog(
                        self.window, self.texts, theme, "A <b>file</b> " + "x" * 3000,
                        self.texts["clear_backups_accept"], self.texts["tip_delete_backups"],
                        destructive=True,
                    )
                    box.show()
                    app.processEvents()
                    self.assertTrue(box.windowFlags() & Qt.FramelessWindowHint)
                    self.assertEqual(box.main_widget.geometry(), box.rect())
                    self.assertTrue(box.message.toPlainText().startswith("A <b>file</b>"))
                    self.assertGreater(box.message.verticalScrollBar().maximum(), 0)
                    self.assertTrue(box.findChild(QPushButton, "btnCancelWarning").isDefault())
                    confirm = box.findChild(QPushButton, "btnConfirmWarning")
                    if action == "return":
                        confirm.setFocus()
                        QTest.keyClick(confirm, Qt.Key_Return)
                    elif action == "escape":
                        QTest.keyClick(box, Qt.Key_Escape)
                    elif action == "close":
                        box.findChild(QPushButton, "btnCloseWarning").click()
                    else:
                        confirm.click()
                    self.assertTrue(box.isHidden())
                    self.assertEqual(box.result(), QDialog.Accepted if action == "confirm" else QDialog.Rejected)


class LanguageTest(WindowTestCase):
    def test_button_tooltips(self):
        """При смене языка подсказки всех кнопок берутся из текущего перевода."""
        def check_buttons(window):
            if isinstance(window, QFileDialog):
                self.assertEqual(window.findChild(QLabel, "folderDialogTitle").text(), texts["select_folder"])
                edit = window.findChild(QLineEdit, "fileNameEdit")
                self.assertEqual(edit.placeholderText(), texts["folder_path_placeholder"])
            elif isinstance(window, WarningDialog):
                self.assertEqual(window.windowTitle(), texts["warning_title"])
            elif isinstance(window, mainwindow.SettingsWindow):
                self.assertEqual(window.findChild(QLabel, "interfaceTitle").text(), texts["settings_interface"])
                self.assertEqual(window.findChild(QLabel, "storageTitle").text(), texts["settings_storage"])
            buttons = window.findChildren(QPushButton) + window.findChildren(QCheckBox)
            for button in buttons:
                if button.window() != window:
                    continue
                if isinstance(window, mainwindow.FilterWindow) and isinstance(button, QCheckBox):
                    self.assertEqual(button.toolTip(), "", button.text())
                else:
                    self.assertIn(button.toolTip(), tips, button.objectName() or button.text())
            return QDialog.Rejected

        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                tips = {value for key, value in texts.items() if key.startswith("tip_")}
                self.window.current_lang = code
                self.window.apply_language()
                check_buttons(self.window)
                with mock.patch.object(mainwindow.SettingsWindow, "exec", check_buttons):
                    self.window.open_settings()
                with mock.patch.object(mainwindow.FilterWindow, "exec", check_buttons):
                    self.window.open_filter_settings()
                with mock.patch.object(QFileDialog, "exec", check_buttons):
                    self.window.open_folder_and_load_xml()
                    self.wait_tasks()
                with mock.patch.object(WarningDialog, "exec", check_buttons):
                    self.window.restore_backup()
                    self.window._confirm_save_without_backup(NO_SPACE)

    def test_tooltip_alignment_on_quick_switch(self):
        """При быстром переходе между кнопками подсказка сохраняет размеры отступов"""
        self.window.show()
        self.addCleanup(QToolTip.hideText)
        for button in (self.window.btnClose, self.window.btnSaveMatrix,
                       self.window.btnFilter, self.window.btnClose):
            pos = button.rect().center()
            app.sendEvent(button, QHelpEvent(QEvent.ToolTip, pos, button.mapToGlobal(pos)))
            tip = next(widget for widget in app.topLevelWidgets()
                       if widget.windowType() == Qt.ToolTip and widget.isVisible())
            self.assertEqual(tip.text(), button.toolTip())
            self.assertEqual(tip.size(), tip.sizeHint())
            self.assertEqual(tip.alignment(), Qt.AlignCenter)
            self.assertEqual(tip.contentsRect().center(), tip.rect().center())
            self.assertEqual(tip.indent(), 0)
            self.assertEqual(tip.contentsMargins(), QMargins(1, 1, 1, 1))
            text_width = tip.fontMetrics().horizontalAdvance(tip.text())
            self.assertAlmostEqual(tip.contentsRect().width(), text_width, delta=1)
            # После длинной строки не должно оставаться лишнего места.
            original_size = tip.size()
            tip.resize(tip.width() + 100, tip.height() + 20)
            self.assertEqual(tip.size(), original_size)

    def test_tooltips_follow_selection_and_guide(self):
        """Подсказки обновляются при выборе объекта и открытии справки"""
        save = self.window.btnSaveMatrix
        guide = self.window.btnInfo
        self.assertEqual(save.toolTip(), self.texts["tip_select_object"])
        self.open_vehicle(target="wheel")
        self.assertEqual(save.toolTip(), self.texts["tip_save"])
        self.window.objectList.clearSelection()
        self.assertEqual(save.toolTip(), self.texts["tip_select_object"])

        self.assertEqual(guide.toolTip(), self.texts["tip_show_guide"])
        guide.click()
        self.assertEqual(guide.toolTip(), self.texts["tip_hide_guide"])
        guide.click()
        self.assertEqual(guide.toolTip(), self.texts["tip_show_guide"])

    def test_switch_updates_everything_shown(self):
        """После смены языка надписи интерфейса обновляются (FR-60, TC-15)"""
        self.open_vehicle(target="wheel")
        self.window.matrixRow1Col1Edit.setText("7")
        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                self.window.current_lang = code
                self.window.apply_language()
                self.assertEqual(self.window.btnSaveMatrix.text(), texts["savematrix_btn"])
                self.assertEqual(self.window.wheelSizeLabel.text(), texts["param_wheel_size"])
                self.assertEqual(self.objects()[-2:], ["object", "object"])
                self.assertEqual(self.window.vehicleCountLabel.text(), texts["file_count"].format(1))
        self.assertEqual(self.matrix()[0], "7")
        self.assertEqual(self.window.objectList.currentItem().text(), "wheel")

    def test_service_rows(self):
        """Сообщение об отсутствии объектов отображается на выбранном языке (FR-60)"""
        self.open_vehicle(b"<v/>")
        self.window.current_lang = "ja"
        self.window.apply_language()
        self.assertEqual(self.objects(), [TEXTS["ja"]["no_objects"]])


class SpeedTest(WindowTestCase):
    def test_open_big_vehicle(self):
        """Открытие XML объёмом 6 МБ занимает менее 3 секунд (NFR-03)"""
        wheel = f'<c d="wheel"><o sc="1" r="{IDENTITY}"><vp x="-1"/><logic_slots><slot/><slot/></logic_slots></o></c>'
        data = vehicle(*[wheel] * (6_000_000 // len(wheel)))
        self.write("big.xml", data)
        self.open_folder()
        self.window.mainTabs.setCurrentWidget(self.window.editTab)
        self.window.show()
        start = time.perf_counter()
        self.select(self.window.vehicleList, "big.xml")
        app.processEvents()
        elapsed = time.perf_counter() - start
        self.measurement = f"Открытие файла — {elapsed:.3f} с при лимите 3 с"
        self.assertLess(elapsed, 3)

    def test_filter_many_files(self):
        """Фильтрация 3000 файлов занимает менее 0,5 секунды (NFR-05)"""
        for number in range(3000):
            self.window.vehicleList.addItem(f"vehicle {number % 700} v{number}.xml")
        start = time.perf_counter()
        self.set_hide_similar(True)
        elapsed = time.perf_counter() - start
        self.measurement = f"Фильтрация — {elapsed:.3f} с при лимите 0,5 с"
        self.assertLess(elapsed, 0.5)


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
