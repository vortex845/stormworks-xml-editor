"""Проверки редактора XML, точного шага в 3D и общих стилей."""

import codecs
from unittest.mock import patch

from common import TEXTS, VEHICLE, WindowTestCase, app, mainwindow
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QToolButton

from ui_design import FolderDialog


class CodeTabTest(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.w = self.window
        self.w.show()
        self.code = self.w.code_editor
        self.editor = self.code.editor
        app.processEvents()

    def open_code(self, data=VEHICLE):
        path = self.open_vehicle(data, target="wheel")
        self.w.btnCode.click()
        app.processEvents()
        return path

    def replace(self, before, after):
        self.editor.moveCursor(QTextCursor.Start)
        self.assertTrue(self.editor.find(before))
        self.editor.insertPlainText(after)

    def test_shortcuts_save_and_keep_original_format(self):
        source = codecs.BOM_UTF8 + VEHICLE
        path = self.open_code(source)
        self.assertEqual(self.code.filename.text(), path.name)
        self.assertFalse(self.code.save_button.isEnabled())
        self.editor.setFocus()
        QTest.keyClick(self.editor, Qt.Key_F, Qt.ControlModifier)
        self.assertTrue(self.code.search.hasFocus())
        self.code.search.setText("wheel")
        QTest.keyClick(self.code.search, Qt.Key_Return)
        first = self.editor.textCursor()
        self.assertEqual(first.selectedText(), "wheel")
        QTest.keyClick(self.code.search, Qt.Key_Return, Qt.ShiftModifier)
        self.assertGreater(self.editor.textCursor().position(), first.position())
        self.code.next.click()
        self.assertEqual(self.editor.textCursor().position(), first.position())
        QTest.keyClick(self.code.search, Qt.Key_Escape)
        self.replace('r="1,0', 'r="3,0')
        self.replace("wheel_size='2'", "wheel_size='8'")
        self.assertTrue(self.code.save_button.isEnabled())
        self.assertTrue(self.w.matrixRow1Col1Edit.isReadOnly())
        self.assertFalse(self.w.btnSaveMatrix.isEnabled())
        QTest.keyClick(self.editor, Qt.Key_S, Qt.ControlModifier)
        expected = source.replace(b'r="1,0', b'r="3,0', 1).replace(b"wheel_size='2'", b"wheel_size='8'")
        self.assertEqual(path.read_bytes(), expected)
        self.assertEqual((self.folder / "ship.xml.bak1").read_bytes(), source)
        self.assertFalse(self.code.modified)
        self.assertFalse(self.w.matrixRow1Col1Edit.isReadOnly())
        self.assertEqual(self.matrix()[0], "3")
        self.assertEqual(self.w.wheelSizeEdit.text(), "8")
        self.assertEqual(self.messages, [])
        self.w.btnEdit.click()
        self.save(matrix={0: "7"})
        self.w.btnCode.click()
        self.assertIn('r="7,0', self.editor.toPlainText())

    def test_xml_highlight_ignores_comments_and_quoted_text(self):
        self.open_code(('<v><!-- r="ignore" -->\n<c d="wheel"><o title="🛞" custom_prop="42"\n'
                        ' r=\'1,0,0,0,1,0,0,0,1\' script="--\nr=ignore"/></c></v>').encode())
        def color_at(token):
            cursor = self.editor.document().find(token)
            self.assertFalse(cursor.isNull())
            block = cursor.block()
            position = cursor.selectionStart() - block.position()
            for item in block.layout().formats():
                if item.start <= position < item.start + item.length:
                    return item.format.foreground().color().name()
            return None

        self.assertEqual(color_at("custom_prop"), "#ffd193")
        self.assertEqual(color_at("1,0,0"), "#87f3be")
        self.assertEqual(color_at('r="ignore'), "#97a3af")
        self.assertIsNone(color_at("r=ignore"))
        self.assertIsNone(color_at("42"))

    def test_invalid_xml_keeps_the_file_and_the_draft(self):
        path = self.open_code()
        self.replace("</vehicle>", "</other>")
        self.code.save_button.click()
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(self.backups(), [])
        self.assertTrue(self.code.modified)
        self.assertEqual(self.editor.textCursor().blockNumber(), 8)
        self.assertIn(self.texts["reason_bad_xml"].format(line=9, column=3), self.messages[-1])
        self.code.discard_button.click()
        self.assertTrue(self.code.modified)
        self.accept_question = True
        self.code.discard_button.click()
        self.assertFalse(self.code.modified)
        self.assertIn("</vehicle>", self.editor.toPlainText())

    def test_external_change_during_edit_and_live_reload(self):
        path = self.open_code()
        self.replace("door", "draft")
        data = VEHICLE.replace(b"door", b"new")
        path.write_bytes(data)
        self.code.save_button.click()
        self.assertEqual(self.messages, [self.texts["external_change"]])
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.backups(), [])
        self.assertIn("draft", self.editor.toPlainText())
        self.accept_question = True
        self.code.save_button.click()
        self.assertFalse(self.code.modified)
        self.assertIn("new", self.editor.toPlainText())
        self.assertIn("new", self.objects())
        path.write_bytes(VEHICLE)
        for _ in range(100):
            if self.w.current_data == VEHICLE:
                break
            QTest.qWait(20)
        self.assertIn("door", self.editor.toPlainText())
        self.assertIn("door", self.objects())

    def test_draft_survives_navigation_and_cancelling_file_change(self):
        self.write("second.xml", b"<v/>")
        path = self.open_code()
        self.replace("door", "draft")
        self.w.btnEdit.click()
        self.select(self.w.vehicleList, "second.xml")
        self.assertEqual(self.w.vehicleList.currentItem().text(), path.name)
        self.w.btnClearFolder.click()
        self.assertEqual(self.w.current_file_path, str(path))
        self.assertFalse(self.w.close())
        self.w.btnCode.click()
        self.assertIn("draft", self.editor.toPlainText())
        self.assertTrue(self.code.modified)
        self.accept_question = True
        self.w.btnEdit.click()
        self.select(self.w.vehicleList, "second.xml")
        self.w.btnCode.click()
        self.assertEqual(self.editor.toPlainText(), "<v/>")
        self.assertFalse(self.code.modified)
        self.assertEqual(path.read_bytes(), VEHICLE)

    def test_pending_field_edits_and_no_file(self):
        self.w.btnCode.click()
        self.assertTrue(self.editor.isReadOnly())
        self.open_vehicle(target="wheel")
        self.w.matrixRow1Col1Edit.setText("3")
        self.w.btnCode.click()
        self.assertTrue(self.editor.isReadOnly())
        self.assertEqual(self.code.message.text(), self.texts["code_read_only"])
        self.w.btnEdit.click()
        self.save()
        self.w.btnCode.click()
        self.assertFalse(self.editor.isReadOnly())
        self.assertIn('r="3,0', self.editor.toPlainText())
        self.w.clear_folder_selection()
        self.assertFalse(self.editor.toPlainText())
        self.assertTrue(self.editor.isReadOnly())

    def test_write_failure_and_restore(self):
        path = self.open_code()
        self.replace("door", "seat")
        with patch.object(mainwindow, "replace_file", side_effect=PermissionError(13, "locked")):
            self.code.save()
        self.assertIn(self.texts["reason_no_access"], self.messages[-1])
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertTrue(self.code.modified)
        self.assertIn("seat", self.editor.toPlainText())
        self.code.save()
        self.assertIn("seat", self.objects())
        self.w.btnEdit.click()
        self.w.btnRestoreBackup.click()
        self.w.btnCode.click()
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertIn("door", self.editor.toPlainText())
        self.assertFalse(self.code.modified)

    def test_declared_encoding_and_language_switch(self):
        source = '<?xml version="1.0" encoding="windows-1251"?>\r\n<v><c d="wheel" name="Кузов"/></v>'
        path = self.open_code(source.encode("cp1251"))
        self.replace("Кузов", "Кабина")
        for language, texts in TEXTS.items():
            self.w.current_lang = language
            self.w.apply_language()
            self.assertEqual(self.code.save_button.toolTip(), texts["tip_code_save"])
            self.assertEqual(self.code.previous.toolTip(), texts["tip_previous"])
            self.assertTrue(self.code.modified)
        self.code.save()
        self.assertEqual(path.read_bytes(), source.replace("Кузов", "Кабина").encode("cp1251"))


class ControlStyleTest(WindowTestCase):
    def test_arrow_steps_and_bounds(self):
        w = self.window
        path = self.open_vehicle(target="wheel")
        w.btnVis.click()
        w.visualization.mode_button.click()
        self.assertFalse(w.visualization.file_mode)
        for slider in w.visualization.sliders:
            minus, plus = w.visualization.steps[slider]
            slider.setValue(9)
            plus.click()
            self.assertEqual(slider.value(), 10)
            self.assertFalse(plus.isEnabled())
            minus.click()
            self.assertEqual(slider.value(), 9)
            slider.setValue(-9)
            minus.click()
            self.assertEqual(slider.value(), -10)
            self.assertFalse(minus.isEnabled())
            self.assertEqual(w.visualization.cells[slider].text(), "-10")
        w.btnVisRestore.click()
        for minus, plus in w.visualization.steps.values():
            self.assertTrue(minus.isEnabled() and plus.isEnabled())
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.matrix()[0], "1")

    def test_disabled_palette_and_black_version(self):
        w = self.window
        w.visSliderX.setValue(10)
        for theme in ("gradient", "white"):
            w.current_bg = theme
            w.apply_theme()
            w.show()
            app.processEvents()
            self.assertEqual(w.versionLabel.palette().color(QPalette.WindowText).name(), "#000000")
            folder = FolderDialog(w, TEXTS[w.current_lang], theme)
            for button in (w.btnClearFolder, w.btnVisSave, w.code_editor.save_button,
                           w.code_editor.next, w.visualization.steps[w.visSliderX][1],
                           folder.findChild(QToolButton, "forwardButton")):
                self.assertFalse(button.isEnabled())
                for role in (QPalette.Button, QPalette.ButtonText):
                    self.assertEqual(button.palette().color(QPalette.Disabled, role),
                                     w.btnSaveMatrix.palette().color(QPalette.Disabled, role))
            folder.deleteLater()

    def test_notification_arrives_from_above_and_restarts(self):
        w = self.window
        w.show()
        app.processEvents()
        w._show_success(self.texts["save_ok"])
        toast = w.statusToast
        start = toast.y()
        toast.animation.setCurrentTime(100)
        self.assertGreater(toast.y(), start)
        self.assertLess(toast.opacity, 1)
        toast.animation.setCurrentTime(450)
        self.assertEqual(toast.y(), (w.titleBar.height() - toast.height()) // 2)
        self.assertEqual(toast.opacity, 1)
        w._show_success(self.texts["restore_ok"])
        self.assertEqual(toast.opacity, 0)
        self.assertEqual(toast.text(), self.texts["restore_ok"])
        self.assertFalse(toast.backdrop.isNull())
