"""Проверки фоновых операций на временных файлах и настоящем пуле Qt."""

import threading
from unittest.mock import patch

from common import VEHICLE, WindowTestCase, app, mainwindow
from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QPlainTextEdit

from ui import code_editor
from rendering import visualization


class BackgroundTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.w = self.window
        self.w.show()
        app.processEvents()
        self.release = threading.Event()
        self.started = threading.Event()
        self.addCleanup(self.release.set)

    def pause(self):
        self.started.set()
        if not self.release.wait(5):
            raise TimeoutError("Не отпущена фоновая операция")

    def assert_loading_target(self, target):
        panel = self.w.loadingPanel
        self.assertTrue(panel.isVisible())
        self.assertEqual(panel.mapToGlobal(QPoint()), target.mapToGlobal(QPoint()))
        self.assertEqual(panel.size(), target.size())
        self.assertEqual(panel.track.geometry().center(), panel.rect().center())

    def test_worker_and_handler_run_in_different_threads(self):
        """Фоновая задача выполняется отдельно, а результат обрабатывается в потоке интерфейса"""
        w = self.w
        self.assertEqual(w.tasks.pool.maxThreadCount(), 2)
        received = []
        main = threading.get_ident()
        w.tasks.start("test", threading.get_ident,
                      success=lambda ident: received.append((ident, threading.get_ident())),
                      failure=self.fail)
        self.wait_tasks()
        self.assertNotEqual(received[0][0], main)
        self.assertEqual(received[0][1], main)

    def test_panel_only_on_tab_entry_during_file_load(self):
        """Индикатор загрузки появляется только при переходе в 3D или код XML"""
        w = self.w
        self.write("first.xml")
        self.write("second.xml", b'<v><c d="seat"/></v>')
        self.open_folder()
        read = w._read_vehicle

        def delayed(*args):
            self.pause()
            return read(*args)

        with patch.object(w, "_read_vehicle", delayed):
            w.vehicleList.setCurrentItem(w.vehicleList.findItems("first.xml", Qt.MatchExactly)[0])
        self.assertTrue(self.started.wait(2))
        self.assertFalse(w.loadingPanel.isVisible())
        QTest.mouseClick(w.btnVis, Qt.LeftButton)
        self.assert_loading_target(w.visViewport)
        self.assertEqual(w.loadingPanel.label.text(), self.texts["loading_vehicle"])
        vis = w.loadingPanel.backdrop.toImage()
        QTest.mouseClick(w.btnCode, Qt.LeftButton)
        self.assert_loading_target(w.codeContainer)
        self.assertEqual(w.loadingPanel.label.text(), self.texts["loading_vehicle"])
        code = w.loadingPanel.backdrop.toImage()
        self.assertNotEqual(vis, code)
        self.assertLess(code.pixelColor(code.rect().center()).lightnessF(), 0.5)
        self.assertGreater(w.loadingPanel.label.palette().windowText().color().lightnessF(), 0.5)
        QTest.mouseClick(w.btnHome, Qt.LeftButton)
        self.assertFalse(w.loadingPanel.isVisible())
        self.assertIs(w.mainTabs.currentWidget(), w.homeTab)
        QTest.mouseClick(w.btnCode, Qt.LeftButton)
        self.assertTrue(w.loadingPanel.isVisible())
        QTest.mouseClick(w.btnEdit, Qt.LeftButton)
        self.assertFalse(w.loadingPanel.isVisible())
        self.select(w.vehicleList, "second.xml")
        self.release.set()
        self.assertTrue(w.tasks.pool.waitForDone(3000))
        app.processEvents()
        self.assertEqual(self.objects(), ["seat"])
        self.assertFalse(w.loadingPanel.isVisible())

    def test_loading_glass_is_reused_and_follows_theme(self):
        """Размытый фон загрузки используется повторно и учитывает выбранную тему"""
        w = self.w
        self.open_vehicle()
        # Цветной виджет отличает снимок содержимого вкладки от фоновой картинки.
        marker = QFrame(w.visTab)
        marker.setGeometry(60, 60, 150, 150)
        marker.setStyleSheet("background: #FF00FF;")
        marker.show()
        w.btnVis.click()
        panel = w.loadingPanel
        self.assertTrue(panel.isVisible())
        self.assertFalse(panel.backdrop.isNull())
        self.assertLess(panel.backdrop.width(), panel.width())
        first = panel.backdrop.toImage()
        center = marker.mapTo(w.mainTabs, marker.rect().center()) - panel.pos()
        pixel = first.pixelColor(center.x() * first.width() // panel.width(),
                                 center.y() * first.height() // panel.height())
        self.assertEqual(pixel.name(), "#ff00ff")
        key = panel.backdrop.cacheKey()
        panel.animation.setCurrentTime(400)
        w._update_loading()
        panel.repaint()
        self.assertEqual(panel.backdrop.cacheKey(), key)
        w.current_bg = "white"
        w.apply_theme()
        self.assertNotEqual(panel.backdrop.toImage(), first)
        self.assert_loading_target(w.visViewport)
        self.wait_tasks()
        self.assertFalse(panel.isVisible())

    def test_background_refresh_does_not_cover_current_tab(self):
        """Фоновое обновление XML оставляет текущую вкладку видимой"""
        w = self.w
        self.open_vehicle()
        for button, key in ((w.btnVis, "scene"), (w.btnCode, "code")):
            with self.subTest(stage=key):
                button.click()
                self.assert_loading_target(w.visViewport if key == "scene" else w.codeContainer)
                self.assertEqual(w.loadingPanel.label.text(), self.texts["loading_" + key])
                self.wait_tasks()
                self.assertFalse(w.loadingPanel.isVisible())
                if key == "scene":
                    w.visualization.file_changed()
                else:
                    w.code_editor.refresh(force=True)
                self.assertTrue(w.tasks.busy(key))
                self.assertFalse(w.loadingPanel.isVisible())
                self.wait_tasks()
                w.btnEdit.click()

    def test_edit_shortcuts_paint_loader_before_building_preview(self):
        """При переходе со вкладки «Редактор» индикатор появляется до построения модели или загрузки кода"""
        w = self.w
        self.open_vehicle()
        w.btnEdit.click()
        panel = w.loadingPanel
        painted = threading.Event()

        class PaintLog(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Paint:
                    painted.set()
                return False

        log = PaintLog(w)
        panel.indicator.installEventFilter(log)
        for button, module, name in ((w.btnEditVis, visualization, "_prepare_scene"),
                                     (w.btnEditCode, code_editor, "_decode_xml")):
            with self.subTest(button=button.objectName()):
                painted.clear()
                before_work = threading.Event()
                original = getattr(module, name)

                def prepare(*args):
                    if painted.is_set():
                        before_work.set()
                    return original(*args)

                with patch.object(module, name, prepare):
                    QTest.mouseClick(button, Qt.LeftButton)
                    self.wait_tasks()
                self.assertTrue(before_work.is_set())
                self.assertFalse(panel.isVisible())
                w.btnEdit.click()
                painted.clear()
                button.click()
                self.wait_tasks()
                app.processEvents()
                self.assertFalse(painted.is_set(), "Готовый просмотр должен открываться без загрузки")
                w.btnEdit.click()

    def test_closing_folder_invalidates_inflight_code(self):
        """Закрытие папки отменяет показ кода, который ещё загружается"""
        w = self.w
        self.open_vehicle()
        decode = code_editor._decode_xml

        def delayed(data):
            self.pause()
            return decode(data)

        with patch.object(code_editor, "_decode_xml", delayed):
            w.btnCode.click()
        self.assertTrue(self.started.wait(2))
        w.btnEdit.click()
        w.btnClearFolder.click()
        self.release.set()
        self.assertTrue(w.tasks.pool.waitForDone(3000))
        w.btnCode.click()
        app.processEvents()
        self.assertFalse(w.loadingPanel.isVisible())
        self.assertIsNone(w.current_data)
        self.assertEqual(w.code_editor.editor.toPlainText(), "")

    def test_edit_before_initial_highlight_finishes_discards_old_result(self):
        """После правки редактор игнорирует устаревшую подсветку XML"""
        w = self.w
        self.open_vehicle()
        index = code_editor._update_index

        def delayed(text):
            self.pause()
            return index(text)

        with patch.object(code_editor, "LARGE_DOCUMENT", 1), patch.object(code_editor, "_update_index", delayed):
            w.btnCode.click()
            for _ in range(100):
                if self.started.is_set():
                    break
                QTest.qWait(10)
            self.assertTrue(self.started.is_set())
        ed = w.code_editor.editor
        self.assertTrue(w.tasks.busy("highlight"))
        self.assertFalse(w.loadingPanel.isVisible())
        self.assertFalse(ed.isReadOnly())
        self.assertTrue(ed.document().firstBlock().layout().formats())
        self.assertTrue(ed.find("wheel"))
        ed.insertPlainText("seat")
        self.release.set()
        QTest.qWait(240)
        self.wait_tasks()
        self.assertTrue(w.code_editor.modified)
        self.assertEqual(ed.colors, code_editor._color_index(ed.toPlainText()))

    def test_cache_survives_selection_change(self):
        """Смена выбранного объекта сохраняет кеш модели"""
        w = self.w
        self.open_vehicle(target="wheel")
        with patch.object(visualization, "_prepare_scene", wraps=visualization._prepare_scene) as build:
            w.btnVis.click()
            self.wait_tasks()
            first = w.visualization.viewer.blocks
            w.btnEdit.click()
            self.select(w.objectList, "door")
            w.btnVis.click()
            self.wait_tasks()
            self.assertEqual(build.call_count, 1)
            self.assertIs(first, w.visualization.viewer.blocks)
            self.assertEqual(first[w.visualization.viewer.selected].name, "door")

    def test_dirty_form_during_reload_is_protected(self):
        """Обновление файла не затирает значения, введённые на вкладке «Редактор»"""
        w = self.w
        path = self.open_vehicle(target="wheel")
        path.write_bytes(VEHICLE.replace(b"door", b"seat"))
        w._sync_selected_file()
        w.matrixRow1Col1Edit.setText("9")
        self.wait_tasks()
        self.assertEqual(w.matrixRow1Col1Edit.text(), "9")
        self.assertEqual(w.current_data, VEHICLE)
        self.assertEqual(self.messages, [self.texts["external_change"]])

    def test_change_during_backup_cancels_replace(self):
        """Изменение XML во время создания копии отменяет перезапись файла"""
        w = self.w
        path = self.open_vehicle(target="wheel")
        newer = VEHICLE.replace(b"door", b"seat")
        with patch.object(mainwindow.MainWindow, "_create_backup", side_effect=lambda *_: path.write_bytes(newer)):
            self.save(matrix={0: "6"})
        self.assertEqual(path.read_bytes(), newer)
        self.assertEqual(self.messages, [self.texts["external_change"]])
        self.assertEqual(w.matrixRow1Col1Edit.text(), "6")
        self.assertFalse((self.folder / "ship.xml.tmp").exists())

    def test_duplicate_save_and_close_while_writing(self):
        """Повторное сохранение не дублирует запись, а закрытие окна ждёт её завершения"""
        w = self.w
        path = self.open_vehicle(target="wheel")
        replace = mainwindow.replace_file

        def delayed(*args, **kwargs):
            self.pause()
            replace(*args, **kwargs)

        with patch.object(mainwindow, "replace_file", side_effect=delayed) as write:
            w.matrixRow1Col1Edit.setText("6")
            w.btnSaveMatrix.click()
            self.assertTrue(self.started.wait(2))
            w.save_matrix_changes()
            w.btnHome.click()
            self.assertIs(w.mainTabs.currentWidget(), w.homeTab)
            self.assertFalse(w.close())
            self.release.set()
            self.wait_tasks()
            app.processEvents()
            self.assertEqual(write.call_count, 1)
        self.assertTrue(w.isHidden())
        self.assertEqual(path.read_bytes(), VEHICLE.replace(b'r="1,0', b'r="6,0', 1))

    def test_long_line_highlights_without_changing_original_breaks(self):
        """Подсветка длинной строки сохраняет исходные переносы XML"""
        w = self.w
        data = (b'<?xml version="1.0"?>\r\n<v>' +
                b'<c d="wheel"><o r="1,0,0,0,1,0,0,0,1"/></c>' * 6500 + b'</v>\r\n')
        path = self.open_vehicle(data)
        w.btnCode.click()
        self.wait_tasks()
        ed = w.code_editor.editor
        self.assertEqual(ed.lineWrapMode(), QPlainTextEdit.WidgetWidth)
        # Отдельное выделение остаётся только у текущей строки.
        self.assertEqual(len(ed.extraSelections()), 1)
        line = ed.document().findBlockByNumber(1)
        spans = line.layout().formats()
        self.assertGreater(len(spans), 1)
        self.assertLess(len(spans), 2000)
        self.assertTrue(any(s.format.foreground().color().name() == "#87f3be" for s in spans))
        bar = ed.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        QTest.qWait(120)
        middle = line.layout().formats()
        self.assertTrue(middle)
        self.assertGreater(middle[0].start, spans[-1].start)
        self.assertLess(len(middle), 2000)
        bar.setValue(0)
        QTest.qWait(120)
        self.assertEqual(line.layout().formats(), spans)
        self.assertFalse(ed.document().isModified())
        self.assertFalse(ed.document().isUndoAvailable())
        self.assertTrue(ed.find("wheel"))
        ed.insertPlainText("seat")
        w.code_editor.save()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), data.replace(b"wheel", b"seat", 1))
        self.assertFalse(w.code_editor.modified)
        self.assertTrue(ed.document().isUndoAvailable())


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
