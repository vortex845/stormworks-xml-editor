"""Проверки редактора XML, точного шага в 3D и общих стилей."""

import codecs
import unittest
from dataclasses import replace
from unittest.mock import patch

from common import TEXTS, VEHICLE, WindowTestCase, app, mainwindow
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPlainTextEdit, QToolButton

from ui import code_editor
from ui.dialogs import FolderDialog


class IndexTest(unittest.TestCase):
    def test_partial_rescan_matches_full_including_lexical_changes(self):
        """После правки частичная и полная подсветка XML совпадают"""
        source = ('<v><c d="wheel"/><o name="🛞" r="1,0,0"/><!--mark-->'
                  '<![CDATA[<o r="0"/>]]><o size="2"/></v>')

        def units(text):
            return len(text.encode("utf-16-le")) // 2

        for before, after in (("1,0", "10,0"), ("🛞", "x"), ("<!--", ""),
                              ("-->", ""), ('1,0,0"', "1"), ("CDATA", "text"),
                              ("<c", "<!--<c"), ("<o size", '\n<a/><o r')):
            with self.subTest(edit=before):
                left, right = source.split(before, 1)
                text = left + after + right
                updated, _ = code_editor._update_index(text, code_editor._color_index(source),
                                                       units(left), units(right), units(source))
                self.assertEqual(updated, code_editor._color_index(text))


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
        self.wait_tasks()
        app.processEvents()
        return path

    def replace(self, before, after):
        self.editor.moveCursor(QTextCursor.Start)
        self.assertTrue(self.editor.find(before))
        self.editor.insertPlainText(after)

    def test_object_wrap_preserves_undo_and_column(self):
        """Отступы и размер шрифта сохраняют исходник и историю"""
        source = b'<vehicle><c d="wheel"><o/></c><c d="door"><o/></c></vehicle>'
        path = self.open_code(source)
        self.replace("door", "gate")
        app.processEvents()
        self.editor.configure_layout(12, False)
        app.processEvents()
        self.assertEqual(self.editor.document().firstBlock().layout().lineCount(), 1)
        self.editor.configure_layout(18, True)
        app.processEvents()
        self.assertGreater(self.editor.document().firstBlock().layout().lineCount(), 1)
        self.assertEqual(self.editor.toPlainText(), source.decode().replace("door", "gate"))
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), source.decode())
        self.assertEqual(path.read_bytes(), source)

    def test_compact_xml_indents_tags_without_touching_source(self):
        """В однострочном XML вложенные теги имеют отступ, а парные теги выровнены"""
        rows = [(0, '<?xml version="1.0"?>'), (0, '<vehicle>'), (1, '<components>'),
                (2, '<c d="wheel">'), (3, '<o name="🛞 > 1">'), (4, '<vp x="2"/>'),
                (4, '<!-- <unused/> -->'), (4, '<![CDATA[<o></o>]]>'),
                (4, '<name>Запасное</name>'), (3, '</o>'), (2, '</c>'),
                (2, '<c d="door"/>'), (1, '</components>'), (0, '</vehicle>')]
        source = ''.join(tag for _, tag in rows)
        path = self.open_code(source.encode())
        ed = self.editor
        layout = ed.document().firstBlock().layout()
        self.assertEqual(layout.lineCount(), len(rows))
        raw = source.encode('utf-16-le')
        for i, (level, tag) in enumerate(rows):
            line = layout.lineAt(i)
            start = line.textStart() * 2
            self.assertEqual(raw[start:start + line.textLength() * 2].decode('utf-16-le'), tag)
            self.assertAlmostEqual(line.x(), ed.document().documentMargin() + level * ed.tabStopDistance() / 2)
        self.assertFalse(ed.document().isUndoAvailable())
        self.assertEqual(ed.blockCount(), 1)
        self.replace('x="2"', 'x="3"')
        self.code.save()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), source.replace('x="2"', 'x="3"').encode())

    def test_multiline_indents_follow_edits_and_undo(self):
        """Готовые пробелы не удваиваются, отступы соседних строк следуют за вложенностью"""
        source = b'<v>\r\n  <c d="wheel">\r\n<o/>\r\n</c>\r\n</v>'
        path = self.open_code(source)
        ed = self.editor
        step = ed.tabStopDistance() / 2
        margin = ed.document().documentMargin()
        self.assertEqual(ed.document().findBlockByNumber(1).layout().lineAt(0).x(), margin)
        child = ed.document().findBlockByNumber(2)
        self.assertEqual(child.layout().lineAt(0).x(), margin + 2 * step)
        self.replace('<c d="wheel">', '<c d="wheel"><group>')
        app.processEvents()
        self.assertEqual(child.layout().lineAt(0).x(), margin + 3 * step)
        ed.undo()
        app.processEvents()
        self.assertEqual(child.layout().lineAt(0).x(), margin + 2 * step)
        self.replace('wheel', 'seat')
        app.processEvents()
        self.assertEqual(child.layout().lineAt(0).x(), margin + 2 * step)
        self.assertEqual(path.read_bytes(), source)

    def test_xml_layout_survives_scrollbar_and_highlight(self):
        """Разбивка на теги остаётся при появлении полосы прокрутки и смене подсветки"""
        source = b'<v><c d="wheel">' + b'<o/>' * 40 + b'</c></v>'
        with patch("ui.code_editor.LARGE_DOCUMENT", 1):
            self.open_code(source)
        ed = self.editor
        ed.moveCursor(QTextCursor.End)
        QTest.qWait(120)
        self.assertGreater(ed.verticalScrollBar().maximum(), 0)
        self.assertTrue(ed.viewport().rect().intersects(ed.cursorRect()))
        self.assertEqual(ed.document().firstBlock().layout().lineCount(), 44)
        self.assertFalse(ed._wrap_timer.isActive())
        self.assertEqual(ed.toPlainText(), source.decode())

    def test_scrolling_keeps_indents_between_highlight_pages(self):
        """Перекраска экрана сохраняет высоту и отступы соседних строк"""
        source = b'<v><c d="wheel"/>\n' + b'<c><o r="0"><vp/></o></c>\n' * 150 + b'</v>'
        with patch("ui.code_editor.LARGE_DOCUMENT", 1):
            self.open_code(source)
        ed = self.editor
        bar = ed.verticalScrollBar()
        end = bar.maximum()
        for value in (end // 2, end, 0):
            bar.setValue(value)
            QTest.qWait(120)
            self.assertEqual(bar.value(), value)
            self.assertEqual(bar.maximum(), end)
            for n in range(1, 151):
                layout = ed.document().findBlockByNumber(n).layout()
                self.assertEqual(layout.lineCount(), 5, n)
                self.assertGreater(layout.lineAt(2).x(), layout.lineAt(1).x())

    def test_visual_column_tracks_caret_after_wrap_and_wide_text(self):
        """Табуляция и широкие символы занимают реальную ширину на экране."""
        source = '<vehicle>\n\t<c d="wheel"><o name="漢字漢字漢字漢字漢字"/></c><c d="door"/></vehicle>'
        path = self.open_code(source.encode())
        ed = self.editor
        for size, wrap in ((16, False), (18, True), (12, False)):
            ed.configure_layout(size, wrap)
            app.processEvents()
            block = ed.document().findBlockByNumber(1)
            for pos in (1, block.text().index('"/>'), block.text().index('<c d="door"')):
                cursor = QTextCursor(block)
                cursor.setPosition(block.position() + pos)
                ed.setTextCursor(cursor)
                x = ed.cursorRect().x() - ed.document().documentMargin()
                column = 1 + round(x / (ed.tabStopDistance() / 4))
                self.assertEqual(self.code.position.text(), self.texts["code_position"].format(2, column))
                if pos == 1 or (wrap and block.text()[pos:].startswith("<c")):
                    self.assertEqual(column, 5)
        self.assertEqual(path.read_bytes(), source.encode())

    def test_shortcuts_save_and_keep_original_format(self):
        """Горячие клавиши поиска и сохранения работают без изменения формата файла"""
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
        self.wait_tasks()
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
        self.wait_tasks()
        self.assertIn('r="7,0', self.editor.toPlainText())

    def color_at(self, token):
        cursor = self.editor.document().find(token)
        self.assertFalse(cursor.isNull())
        block = cursor.block()
        position = cursor.selectionStart() - block.position()
        for item in block.layout().formats():
            if item.start <= position < item.start + item.length:
                return item.format.foreground().color().name()
        return None

    def test_indexed_highlight_handles_utf16_line_breaks_and_undo(self):
        """Подсветка учитывает эмодзи, переносы строк и отмену ввода"""
        source = ('<v><!-- comment\nr="ignore" -->\n<c d="wheel"><o title="🛞" custom_prop="42"\n'
                  ' r="1,0,0,\n0,1,0,0,0,1" script="--\nr=ignore"/></c></v>').encode()
        with patch("ui.code_editor.LARGE_DOCUMENT", 1):
            self.open_code(source)
        self.assertEqual(self.color_at('r="ignore'), "#97a3af")
        self.assertEqual(self.color_at("custom_prop"), "#ffd193")
        self.assertEqual(self.color_at("0,1,0,0,0,1"), "#87f3be")
        self.assertIsNone(self.color_at("r=ignore"))
        for block in range(self.editor.blockCount()):
            line = self.editor.document().findBlockByNumber(block)
            for span in line.layout().formats():
                self.assertGreaterEqual(span.start, 0)
                self.assertLess(span.start + span.length, line.length())
        self.replace('r="1,0,0,', 'size="1,0,0,')
        QTest.qWait(240)
        self.wait_tasks()
        self.assertEqual(self.color_at("size"), "#ffd193")
        self.assertIsNone(self.color_at("0,1,0,0,0,1"))
        self.editor.undo()
        QTest.qWait(240)
        self.wait_tasks()
        self.assertEqual(self.color_at("0,1,0,0,0,1"), "#87f3be")
        self.assertFalse(self.code.modified)
        self.assertEqual(self.editor.toPlainText().encode(), source)

    def test_combined_edits_scan_only_local_tags_and_reuse_cached_ranges(self):
        """При повторной подсветке редактор разбирает только изменённые теги и использует кеш"""
        source = b'<v><c d="wheel"/>\n' + b'<o r="1,0,0"/>\n' * 150 + b'</v>'
        with patch("ui.code_editor.LARGE_DOCUMENT", 1):
            self.open_code(source)
        ed = self.editor
        bar = ed.verticalScrollBar()
        bar.setValue(75)
        QTest.qWait(120)
        with patch.object(ed, "_format_ranges", wraps=ed._format_ranges) as build:
            bar.setValue(0)
            QTest.qWait(120)
            self.assertFalse(build.called)
        self.assertTrue(ed._format_cache)
        self.w.clear_cache()
        self.assertFalse(ed._format_cache)
        self.replace("wheel", "🛞")
        self.replace('r="1,0', 'size="2,0')
        with patch.object(code_editor, "_scan_colors", wraps=code_editor._scan_colors) as scan:
            QTest.qWait(240)
            self.wait_tasks()
            self.assertEqual(scan.call_count, 1)
            self.assertLess(len(scan.call_args.args[0]), 80)
        self.assertEqual(ed.colors, code_editor._color_index(ed.toPlainText()))
        self.assertEqual(self.color_at("size"), "#ffd193")
        # При изменении длины одной строки готовые диапазоны следующей
        # остаются пригодны, хотя начало блока в документе смещается.
        following = ed.document().findBlockByNumber(2)
        old_pos = following.position()
        cached = next(value for key, value in ed._format_cache.items() if key[0] == old_pos)
        self.replace('size="2', 'size="12')
        QTest.qWait(240)
        self.wait_tasks()
        self.assertEqual(following.position(), old_pos + 1)
        self.assertTrue(any(key[0] == following.position() and ranges is cached
                            for key, ranges in ed._format_cache.items()))
        self.assertEqual(ed.colors, code_editor._color_index(ed.toPlainText()))

    def test_small_xml_wraps_without_changing_source_lines(self):
        """Длинный атрибут переносится по ширине окна без добавления строк в файл"""
        source = (b'<?xml version="1.0"?>\r\n<v><c d="wheel"><o title="' + b'x' * 1000 +
                  b'" r="1,0,0,0,1,0,0,0,1"/></c></v>\r\n')
        path = self.open_code(source)
        ed = self.editor
        self.assertEqual(ed.lineWrapMode(), QPlainTextEdit.WidgetWidth)
        self.assertEqual(ed.horizontalScrollBar().maximum(), 0)
        self.assertEqual(ed.blockCount(), 3)
        block = ed.document().findBlockByNumber(1)
        layout = block.layout()
        self.assertGreater(layout.lineCount(), 1)
        for i in range(layout.lineCount()):
            line = layout.lineAt(i)
            self.assertLessEqual(line.x() + line.naturalTextWidth(), ed.viewport().width())
        self.assertFalse(self.code.modified)
        self.assertTrue(ed.find("1,0,0"))
        offset = block.text().index("1,0,0") + len("1,0,0")
        # Продолжение атрибута <o> начинается на один шаг глубже самого тега.
        column = 1 + 6 + offset - layout.lineForTextPosition(offset).textStart()
        self.assertLess(column, 120)
        self.assertEqual(self.code.position.text(), self.texts["code_position"].format(2, column))
        ed.insertPlainText("3,0,0")
        self.code.save()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), source.replace(b'r="1,0', b'r="3,0'))

    def test_indexed_highlight_tracks_wrapped_line_and_vertical_scroll(self):
        """При прокрутке длинного XML подсветка переходит на видимый участок"""
        source = (b'<v><c d="wheel"><o title="' + b'x' * 12000 +
                  b'" r="1,0,0,0,1,0,0,0,1"/></c>\n' + b'<c d="door"/>\n' * 100 + b'</v>')
        with patch("ui.code_editor.LARGE_DOCUMENT", 1):
            self.open_code(source)
        first = self.editor.document().firstBlock()
        self.assertEqual(self.color_at("title"), "#ffd193")
        self.assertIsNone(self.color_at("1,0,0"))
        self.assertEqual(self.editor.horizontalScrollBar().maximum(), 0)
        self.assertTrue(self.editor.find("1,0,0"))
        QTest.qWait(120)
        self.assertEqual(self.color_at("1,0,0"), "#87f3be")
        self.assertIsNone(self.color_at("title"))
        bar = self.editor.verticalScrollBar()
        bar.setValue(bar.maximum())
        QTest.qWait(120)
        self.assertFalse(first.layout().formats())
        self.assertTrue(self.editor.firstVisibleBlock().layout().formats())
        self.assertFalse(self.code.modified)

    def test_xml_highlight_ignores_comments_and_quoted_text(self):
        """Текст в комментариях и кавычках не принимается за атрибуты XML"""
        self.open_code(('<v><!-- r="ignore" -->\n<c d="wheel"><o title="🛞" custom_prop="42"\n'
                        ' r=\'1,0,0,0,1,0,0,0,1\' script="--\nr=ignore"/></c></v>').encode())
        self.assertEqual(self.color_at("custom_prop"), "#ffd193")
        self.assertEqual(self.color_at("1,0,0"), "#87f3be")
        self.assertEqual(self.color_at('r="ignore'), "#97a3af")
        self.assertIsNone(self.color_at("r=ignore"))
        self.assertIsNone(self.color_at("42"))

    def test_invalid_xml_keeps_the_file_and_the_draft(self):
        """Ошибка разметки сохраняет черновик и оставляет исходный файл без изменений"""
        path = self.open_code()
        self.replace("</vehicle>", "</other>")
        self.code.save_button.click()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(self.backups(), [])
        self.assertTrue(self.code.modified)
        self.assertEqual(self.editor.textCursor().blockNumber(), 8)
        self.assertIn(self.texts["reason_bad_xml"].format(line=9, column=3), self.messages[-1])
        self.assertIn("</vehicle>", self.messages[-1])
        self.code.discard_button.click()
        self.wait_tasks()
        self.assertTrue(self.code.modified)
        self.accept_question = True
        self.code.discard_button.click()
        self.wait_tasks()
        self.assertFalse(self.code.modified)
        self.assertIn("</vehicle>", self.editor.toPlainText())

    def test_check_draft_marks_wrong_tag_without_moving_caret(self):
        """После паузы редактор находит ошибку за эмодзи и сохраняет исправленный XML"""
        source = '<vehicle><c d="wheel"><o name="🛞"/></c></vehicle>'
        path = self.open_code(codecs.BOM_UTF8 + source.encode())
        self.replace("</c>", "</o>")
        self.editor.moveCursor(QTextCursor.End)
        end = self.editor.textCursor().position()
        QTest.qWait(self.code._check_timer.interval() + 100)
        self.wait_tasks()
        self.assertEqual(self.editor.textCursor().position(), end)
        self.assertIn("</c>", self.code.message.text())
        selections = self.editor.extraSelections()
        self.assertEqual(selections[-1].cursor.selectedText(), "o")
        self.assertEqual(self.messages, [])
        self.editor.setFocus()
        QTest.keyClick(self.editor, Qt.Key_S, Qt.ControlModifier)
        self.wait_tasks()
        self.assertEqual(self.editor.textCursor().position(), len(source.split("</c>")[0].encode("utf-16-le")) // 2 + 2)
        self.assertIn("</c>", self.messages[-1])
        self.assertTrue(self.code.modified)
        self.assertEqual(path.read_bytes(), codecs.BOM_UTF8 + source.encode())
        self.assertFalse(self.backups())
        self.replace("</o>", "</c>")
        self.assertEqual(len(self.editor.extraSelections()), 1)
        self.assertFalse(self.code.message.property("invalid"))
        addition = '<!-- </fake> --><![CDATA[<o><c>]]><node title="&lt;x&gt;"/>'
        self.replace("</vehicle>", addition + "</vehicle>")
        self.code.save()
        self.wait_tasks()
        self.assertFalse(self.code.modified)
        self.assertEqual(path.read_bytes(), codecs.BOM_UTF8 + source.replace(
            "</vehicle>", addition + "</vehicle>").encode())

    def test_unclosed_xml_rejected_before_save_confirmation(self):
        """Незакрытые теги, скобки и кавычки не доходят до подтверждения и резервирования."""
        path = self.open_code()
        self.w.preferences = replace(self.w.preferences, confirm_save=True)
        for text, expected in (('<vehicle><c><o/>', '</c>'), ('<vehicle><c></vehicle>', '</c>'),
                               ('<vehicle><c', None), ('<vehicle></vehicle', None),
                               ('<vehicle><c d="wheel></c></vehicle>', None),
                               ('<vehicle><!-- </vehicle>', None), ('<v/><v/>', None), ('', None)):
            with self.subTest(draft=text):
                self.editor.selectAll()
                self.editor.insertPlainText(text)
                self.messages.clear()
                self.code.save_button.click()
                self.wait_tasks()
                self.assertEqual(len(self.messages), 1)
                self.assertIn(self.texts["save_failed_text"].split("{}")[0], self.messages[0])
                if expected:
                    self.assertIn(expected, self.messages[0])
                self.assertEqual(self.editor.toPlainText(), text)
                self.assertTrue(self.code.modified)
                self.assertEqual(path.read_bytes(), VEHICLE)
                self.assertEqual(self.backups(), [])

    def test_undo_cancels_pending_xml_check(self):
        """Поздний ответ проверки не подсвечивает уже отменённую правку."""
        self.open_code()
        self.replace("</vehicle>", "</other>")
        self.code._check_draft()
        self.assertTrue(self.w.tasks.busy("xml_check"))
        self.editor.undo()
        self.wait_tasks()
        app.processEvents()
        self.assertFalse(self.code.modified)
        self.assertFalse(self.code.message.text())
        self.assertEqual(len(self.editor.extraSelections()), 1)

    def test_clear_cache_preserves_draft_and_history(self):
        """Очистка кеша сохраняет черновик и историю отмены"""
        path = self.open_code()
        self.w.clear_cache()
        self.assertEqual(self.code.source, VEHICLE)
        self.replace("door", "draft")
        self.w.btnEdit.click()
        self.w.clear_cache()
        self.assertTrue(self.code.modified)
        self.assertIn("draft", self.editor.toPlainText())
        self.editor.undo()
        self.w.clear_cache()
        self.assertTrue(self.editor.document().isRedoAvailable())
        self.editor.redo()
        self.assertIn("draft", self.editor.toPlainText())
        self.assertEqual(path.read_bytes(), VEHICLE)

    def test_external_change_during_edit_and_live_reload(self):
        """При внешнем изменении XML можно сохранить черновик на экране или загрузить новую версию"""
        path = self.open_code()
        self.replace("door", "draft")
        data = VEHICLE.replace(b"door", b"new")
        path.write_bytes(data)
        self.code.save_button.click()
        self.wait_tasks()
        self.assertEqual(self.messages, [self.texts["external_change"]])
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.backups(), [])
        self.assertIn("draft", self.editor.toPlainText())
        self.accept_question = True
        self.code.save_button.click()
        self.wait_tasks()
        self.assertFalse(self.code.modified)
        self.assertIn("new", self.editor.toPlainText())
        self.assertIn("new", self.objects())
        path.write_bytes(VEHICLE)
        for _ in range(100):
            if self.w.current_data == VEHICLE:
                break
            QTest.qWait(20)
        self.assertEqual(self.w.current_data, VEHICLE)
        self.assertFalse(self.w.loadingPanel.isVisible())
        self.wait_tasks()
        self.assertIn("door", self.editor.toPlainText())
        self.assertIn("door", self.objects())

    def test_draft_survives_navigation_and_cancelling_file_change(self):
        """Переход между вкладками сохраняет черновик, а смена файла требует подтверждения"""
        self.write("second.xml", b"<v/>")
        path = self.open_code()
        self.replace("door", "draft")
        QTest.mouseClick(self.w.btnCodeEdit, Qt.LeftButton)
        self.assertIs(self.w.mainTabs.currentWidget(), self.w.editTab)
        self.assertTrue(self.code.modified)
        self.select(self.w.vehicleList, "second.xml")
        self.assertEqual(self.w.vehicleList.currentItem().text(), path.name)
        self.w.btnClearFolder.click()
        self.assertEqual(self.w.current_file_path, str(path))
        self.assertFalse(self.w.close())
        self.w.btnCode.click()
        self.wait_tasks()
        self.assertIn("draft", self.editor.toPlainText())
        self.assertTrue(self.code.modified)
        self.accept_question = True
        self.w.btnEdit.click()
        self.select(self.w.vehicleList, "second.xml")
        self.w.btnCode.click()
        self.wait_tasks()
        self.assertEqual(self.editor.toPlainText(), "<v/>")
        self.assertFalse(self.code.modified)
        self.assertEqual(path.read_bytes(), VEHICLE)

    def test_pending_field_edits_and_no_file(self):
        """Ввод кода заблокирован без файла и при несохранённых правках на вкладке «Редактор»"""
        self.w.btnCode.click()
        self.wait_tasks()
        self.assertTrue(self.editor.isReadOnly())
        self.open_vehicle(target="wheel")
        self.w.matrixRow1Col1Edit.setText("3")
        self.w.btnCode.click()
        self.wait_tasks()
        self.assertTrue(self.editor.isReadOnly())
        self.assertEqual(self.code.message.text(), self.texts["code_read_only"])
        self.w.btnEdit.click()
        self.save()
        self.w.btnCode.click()
        self.wait_tasks()
        self.assertFalse(self.editor.isReadOnly())
        self.assertIn('r="3,0', self.editor.toPlainText())
        self.w.clear_folder_selection()
        self.assertFalse(self.editor.toPlainText())
        self.assertTrue(self.editor.isReadOnly())

    def test_write_failure_and_restore(self):
        """После сбоя записи можно повторить сохранение и восстановить XML из копии"""
        path = self.open_code()
        self.replace("door", "seat")
        with patch.object(mainwindow, "replace_file", side_effect=PermissionError(13, "locked")):
            self.code.save()
            self.wait_tasks()
        self.assertIn(self.texts["reason_no_access"], self.messages[-1])
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertTrue(self.code.modified)
        self.assertIn("seat", self.editor.toPlainText())
        self.code.save()
        self.wait_tasks()
        self.assertIn("seat", self.objects())
        self.w.btnEdit.click()
        self.w.btnRestoreBackup.click()
        self.wait_tasks()
        self.w.btnCode.click()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertIn("door", self.editor.toPlainText())
        self.assertFalse(self.code.modified)

    def test_declared_encoding_and_language_switch(self):
        """Смена языка сохраняет черновик, а запись сохраняет исходную кодировку Windows-1251"""
        source = '<?xml version="1.0" encoding="windows-1251"?>\r\n<v><c d="wheel" name="Кузов"/></v>'
        path = self.open_code(source.encode("cp1251"))
        self.replace("Кузов", "Кабина")
        for language, texts in TEXTS.items():
            self.w.current_lang = language
            self.w.apply_language()
            self.assertEqual(self.code.save_button.text(), texts["settings_save"])
            self.assertEqual(self.code.save_button.toolTip(), texts["tip_code_save"])
            self.assertNotIn("Ctrl+S", self.code.save_button.toolTip())
            self.assertEqual(self.code.previous.toolTip(), texts["tip_previous"])
            self.assertTrue(self.code.modified)
        self.code.save()
        self.wait_tasks()
        self.assertEqual(path.read_bytes(), source.replace("Кузов", "Кабина").encode("cp1251"))


class ControlStyleTest(WindowTestCase):
    def test_arrow_steps_and_bounds(self):
        """Стрелки меняют ползунок на один шаг и отключаются на границах диапазона"""
        w = self.window
        path = self.open_vehicle(target="wheel")
        w.btnVis.click()
        self.wait_tasks()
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
        """В обеих темах неактивные кнопки одного цвета, а номер версии чёрный"""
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
        """Уведомление плавно появляется сверху и перезапускается при новом сообщении"""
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

    def test_empty_glass_capture(self):
        """Уведомление и панель загрузки получают фон даже при пустом или очень маленьком снимке"""
        from PySide6.QtCore import QRect, qInstallMessageHandler
        from PySide6.QtGui import QPixmap
        from ui.effects import _glass_backdrop

        w = self.window
        messages = []
        previous = qInstallMessageHandler(lambda kind, ctx, text: messages.append(text))
        try:
            for image in (QPixmap(), QPixmap(1, 1)):
                with self.subTest(empty=image.isNull()), patch.object(w, "grab", return_value=image):
                    result = _glass_backdrop(w, QRect(0, 0, 1, 1), scales=(8, 14, 18, 14, 8))
                    self.assertEqual(result.size().toTuple(), (1, 1))
                    self.assertTrue(result.toImage().pixelColor(0, 0).isValid())
                    self.assertFalse(messages, messages)
        finally:
            qInstallMessageHandler(previous)


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
