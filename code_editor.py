"""Вкладка исходного XML. Редактируется текст файла без пересборки дерева."""

import codecs
import os
import re
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import (
    QColor, QFont, QPainter, QSyntaxHighlighter, QTextCharFormat,
    QTextCursor, QTextDocument, QTextFormat,
)
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy,
    QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from locales import TEXTS


_ENCODING = re.compile(r"""^<\?xml\s+[^>]*?\bencoding\s*=\s*['"]([\w.-]+)['"]""")
_EOL = re.compile(r"\r\n?|\n")


def _encoding(text):
    declaration = _ENCODING.match(text)
    return codecs.lookup(declaration[1] if declaration else "utf-8").name


def _restore_endings(original, edited, newline):
    """Qt отдаёт LF. В XML с CRLF внутри Lua-скрипта могут быть обычные LF."""
    if not _EOL.search(original.replace(newline, "")):
        return edited.replace("\n", newline)

    parts = _EOL.split(original)
    endings = _EOL.findall(original)
    lines = edited.split("\n")
    if len(parts) != len(lines):
        mapped = [newline] * (len(lines) - 1)
        for old, new, size in SequenceMatcher(None, parts, lines).get_matching_blocks():
            for i in range(min(size, len(endings) - old, len(mapped) - new)):
                mapped[new + i] = endings[old + i]
        endings = mapped
    return "".join(line + end for line, end in zip(lines, endings)) + lines[-1]


class XmlHighlighter(QSyntaxHighlighter):
    """Распознаёт имена любых атрибутов, включая многострочные значения."""

    TEXT, TAG, COMMENT, CDATA, SINGLE, DOUBLE, MATRIX, MATRIX_SINGLE, MATRIX_DOUBLE = range(9)
    opening = re.compile(r"<!--|<!\[CDATA\[|</?[^\s/>]*")
    token = re.compile(r"""[^\s=/>"']+|["'>]""")
    closing = {COMMENT: "-->", CDATA: "]]>", SINGLE: "'", DOUBLE: '"',
               MATRIX_SINGLE: "'", MATRIX_DOUBLE: '"'}

    def __init__(self, document):
        super().__init__(document)
        self.tag = QColor("#8CCDFB")
        self.attr = QColor("#FFD193")
        self.comment = QColor("#97A3AF")
        self.matrix = QTextCharFormat()
        self.matrix.setForeground(QColor("#87F3BE"))
        self.matrix.setBackground(QColor("#25463D"))
        self.matrix.setFontWeight(QFont.DemiBold)

    def highlightBlock(self, text):
        # Qt индексирует текст в UTF-16, Python — по символам.
        text = re.sub(r"[\U00010000-\U0010ffff]", "xx", text)
        state = max(self.TEXT, self.previousBlockState())
        pos = 0
        while pos < len(text):
            if state in self.closing:
                stop = self.closing[state]
                end = text.find(stop, pos)
                length = (len(text) if end < 0 else end + len(stop)) - pos
                if state == self.COMMENT:
                    self.setFormat(pos, length, self.comment)
                elif state in (self.MATRIX_SINGLE, self.MATRIX_DOUBLE):
                    self.setFormat(pos, length, self.matrix)
                if end < 0:
                    break
                state = self.TEXT if state in (self.COMMENT, self.CDATA) else self.TAG
                pos += length
                continue

            match = (self.opening if state == self.TEXT else self.token).search(text, pos)
            if not match:
                break
            word = match[0]
            start, pos = match.span()
            if word == "<!--":
                state = self.COMMENT
                self.setFormat(start, len(word), self.comment)
            elif word == "<![CDATA[":
                state = self.CDATA
            elif state == self.TEXT:
                self.setFormat(start, len(word), self.tag)
                state = self.TAG
            elif word == ">":
                self.setFormat(start, 1, self.tag)
                state = self.TEXT
            elif word in ("'", '"'):
                if state == self.MATRIX:
                    self.setFormat(start, 1, self.matrix)
                    state = self.MATRIX_SINGLE if word == "'" else self.MATRIX_DOUBLE
                else:
                    state = self.SINGLE if word == "'" else self.DOUBLE
            elif word == "r":
                self.setFormat(start, len(word), self.matrix)
                state = self.MATRIX
            else:
                self.setFormat(start, len(word), self.attr)
                state = self.TAG
        self.setCurrentBlockState(state)


class LineNumbers(QWidget):
    def paintEvent(self, event):
        editor = self.parentWidget()
        painter = QPainter(self)
        painter.setFont(editor.font())
        block = editor.firstVisibleBlock()
        current = editor.textCursor().blockNumber()
        while block.isValid():
            top = round(editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top())
            if top > event.rect().bottom():
                break
            active = block.blockNumber() == current
            painter.setPen(QColor("#F3F4F5" if active else "#87919E"))
            painter.drawText(QRect(0, top, self.width() - 13, editor.fontMetrics().height()),
                             Qt.AlignRight | Qt.AlignVCenter, str(block.blockNumber() + 1))
            block = block.next()
        painter.end()


class XmlEditor(QPlainTextEdit):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("xmlEditor")
        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        font.setPixelSize(16)
        self.setFont(font)
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.document().setDocumentMargin(8)
        self.numbers = LineNumbers(self)
        self.highlighter = XmlHighlighter(self.document())
        self.document().setModified(False)
        self.blockCountChanged.connect(self._layout_gutter)
        self.updateRequest.connect(lambda *_: self.numbers.update())
        self.cursorPositionChanged.connect(self._mark_line)
        self._layout_gutter()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_gutter()

    def _layout_gutter(self):
        digits = max(3, len(str(self.blockCount())))
        width = 24 + self.fontMetrics().horizontalAdvance("9") * digits
        self.setViewportMargins(width, 0, 0, 0)
        self.numbers.setGeometry(0, 0, width, self.viewport().height())

    def _mark_line(self):
        line = QTextEdit.ExtraSelection()
        line.cursor = self.textCursor()
        line.cursor.clearSelection()
        line.format.setBackground(QColor("#35393F"))
        line.format.setProperty(QTextFormat.FullWidthSelection, True)
        self.setExtraSelections([line] if self.document().characterCount() > 1 else [])
        self.numbers.update()


class CodeTab(QObject):
    def __init__(self, ui):
        super().__init__(ui.codeTab)
        self.ui = ui
        self.source = None
        self.path = None
        self.original = ""
        self.encoding = "utf-8"
        self.newline = "\n"
        self.texts = TEXTS[ui.current_lang]

        toolbar = self._row(ui.codeToolbar)
        badge = QLabel("XML")
        badge.setObjectName("codeBadge")
        toolbar.addWidget(badge)
        self.filename = QLabel()
        self.filename.setObjectName("codeFilename")
        self.filename.setTextFormat(Qt.PlainText)
        self.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        toolbar.addWidget(self.filename, 1)
        self.search = QLineEdit()
        self.search.setObjectName("codeSearch")
        self.search.setFixedWidth(268)
        self.search.setClearButtonEnabled(True)
        self.search.installEventFilter(self)
        toolbar.addWidget(self.search)
        self.previous = QToolButton()
        self.previous.setObjectName("codePrevious")
        self.previous.setText("↑")
        self.next = QToolButton()
        self.next.setObjectName("codeNext")
        self.next.setText("↓")
        toolbar.addWidget(self.previous)
        toolbar.addWidget(self.next)
        self.previous.clicked.connect(lambda: self.find(backwards=True))
        self.next.clicked.connect(lambda: self.find())
        self.search.textChanged.connect(self._search_changed)

        area = QVBoxLayout(ui.codeContainer)
        area.setContentsMargins(2, 8, 2, 1)
        area.setSpacing(0)
        self.editor = XmlEditor(ui.codeContainer)
        area.addWidget(self.editor, 1)
        status = QWidget()
        status.setObjectName("codeStatus")
        area.addWidget(status)
        strip = self._row(status)
        strip.setContentsMargins(14, 8, 14, 8)
        self.legend = QLabel()
        self.position = QLabel()
        self.format = QLabel()
        strip.addWidget(self.legend)
        strip.addStretch()
        strip.addWidget(self.position)
        strip.addSpacing(10)
        strip.addWidget(self.format)
        self.editor.cursorPositionChanged.connect(self._update_position)
        self.editor.modificationChanged.connect(self._modified_changed)

        footer = self._row(ui.codeFooter)
        footer.setContentsMargins(3, 3, 3, 5)
        self.back = QPushButton()
        self.back.setObjectName("btnCodeEdit")
        self.back.clicked.connect(ui.btnEdit.click)
        footer.addWidget(self.back)
        self.message = QLabel()
        self.message.setWordWrap(True)
        footer.addWidget(self.message, 1)
        self.discard_button = QPushButton()
        self.discard_button.setObjectName("btnCodeDiscard")
        self.discard_button.clicked.connect(self.discard)
        footer.addWidget(self.discard_button)
        self.save_button = QPushButton()
        self.save_button.setObjectName("btnCodeSave")
        self.save_button.clicked.connect(self.save)
        footer.addWidget(self.save_button)
        for button in (self.back, self.discard_button, self.save_button, self.previous, self.next):
            button.setCursor(Qt.PointingHandCursor)
        self._search_changed()

    @staticmethod
    def _row(parent):
        layout = QHBoxLayout(parent)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        return layout

    @property
    def modified(self):
        return self.source is not None and self.editor.document().isModified()

    def translate(self, texts):
        self.texts = texts
        self.ui.btnCode.setToolTip(texts["tip_code"])
        self.search.setPlaceholderText(texts["code_find"])
        self.previous.setToolTip(texts["tip_previous"])
        self.next.setToolTip(texts["tip_next"])
        self.back.setText("‹   " + texts["edit_nav"])
        self.back.setToolTip(texts["tip_edit"])
        self.discard_button.setText(texts["code_discard"])
        self.discard_button.setToolTip(texts["tip_code_discard"])
        self.save_button.setText(texts["settings_save"] + "   Ctrl+S")
        self.save_button.setToolTip(texts["tip_code_save"])
        matrix = re.sub("<[^>]+>", "", texts["matrix_text"])
        self.legend.setText(f'<font color="#87F3BE">●</font> &nbsp;{matrix} (r)'
                            f' &nbsp;&nbsp;&nbsp; <font color="#FFD193">●</font> &nbsp;{texts["code_attrs"]}')
        self._update_status()

    def _update_position(self):
        cursor = self.editor.textCursor()
        self.position.setText(self.texts["code_position"].format(
            cursor.blockNumber() + 1, cursor.columnNumber() + 1) if self.source is not None else "")

    def _modified_changed(self, modified):
        # Не допускаем две независимые версии одного файла в форме и в коде.
        for edit in self.ui.matrix_edits + self.ui.wheel_edits:
            edit.setReadOnly(modified or self.ui.preview_only)
        self.ui._set_save_enabled(self.ui.current_object_element is not None)
        self._update_status()
        if not modified:
            self.ui._resume_deferred_reload()

    def _update_status(self):
        loaded = self.source is not None
        locked = self.ui._has_field_edits() or self.ui.preview_only
        self.editor.setReadOnly(not loaded or locked)
        self.search.setEnabled(loaded)
        self.save_button.setEnabled(self.modified and not locked)
        self.discard_button.setEnabled(self.modified)
        self._update_position()
        self.filename.setText(os.path.basename(self.path) if self.path else self.texts["tip_code"])
        self.filename.setToolTip(self.path or "")
        if not loaded:
            key = "reason_bad_encoding" if self.path else "no_file_selected_text"
            self.editor.setPlaceholderText(self.texts[key])
            self.format.clear()
            self.message.clear()
        else:
            eol = {"\r\n": "CRLF", "\n": "LF", "\r": "CR"}[self.newline]
            self.format.setText(f"{self.encoding.upper()}    ·    {eol}")
            self.editor.setPlaceholderText("")
            self.message.setText(self.texts["vis_read_only"] if self.ui.preview_only else
                                 self.texts["code_read_only"] if locked else
                                 self.texts["code_dirty"] if self.modified else "")

    def refresh(self, *, force=False):
        """Большие файлы загружаем в текстовый редактор только при входе на вкладку."""
        data = self.ui.current_data
        path = self.ui.current_file_path if data is not None else None
        if not force and data is self.source and path == self.path:
            self._update_status()
            return
        if self.ui.mainTabs.currentWidget() is not self.ui.codeTab:
            if self.path is None:
                return
            data, path = None, None
        same_file = path and path == self.path
        cursor = self.editor.textCursor().position()
        scroll = self.editor.verticalScrollBar().value()
        horizontal = self.editor.horizontalScrollBar().value()
        self.source, self.path = data, path
        self.original = ""
        if data is not None:
            try:
                self.encoding = _encoding(data[:512].removeprefix(codecs.BOM_UTF8).decode("ascii", "ignore"))
                self.original = data.removeprefix(codecs.BOM_UTF8).decode(self.encoding)
            except (LookupError, UnicodeError):
                self.source = None
            first = _EOL.search(self.original)
            self.newline = first[0] if first else "\n"
        self.editor.setPlainText(self.original)
        self.editor.document().setModified(False)
        if same_file:
            position = self.editor.textCursor()
            position.setPosition(min(cursor, self.editor.document().characterCount() - 1))
            self.editor.setTextCursor(position)
            self.editor.verticalScrollBar().setValue(scroll)
            self.editor.horizontalScrollBar().setValue(horizontal)
        else:
            self.search.clear()
        self._update_status()

    def confirm_discard(self):
        return not self.modified or self.ui._ask(
            self.texts["code_confirm"], self.texts["code_discard"],
            self.texts["tip_code_discard"], destructive=True)

    def discard(self):
        if self.confirm_discard():
            self.refresh(force=True)
            self.ui._resume_deferred_reload()

    def save(self):
        if not self.modified or self.editor.isReadOnly() or self.source is None:
            return
        try:
            edited = self.editor.document().toRawText().replace("\u2029", "\n")
            text = _restore_endings(self.original, edited, self.newline)
            encoding = _encoding(text)
            data = text.encode(encoding)
            if encoding == "utf-8" and self.source.startswith(codecs.BOM_UTF8):
                data = codecs.BOM_UTF8 + data
            root = self.ui._parse_vehicle(data)
        except (ET.ParseError, LookupError, ValueError) as error:
            if isinstance(error, ET.ParseError):
                line, column = error.position
                block = self.editor.document().findBlockByNumber(line - 1)
                if block.isValid():
                    cursor = QTextCursor(block)
                    cursor.movePosition(QTextCursor.Right, QTextCursor.MoveAnchor, column)
                    self.editor.setTextCursor(cursor)
                    self.editor.centerCursor()
            reason = (self.texts["reason_bad_encoding"] if isinstance(error, (LookupError, UnicodeError))
                      else self.ui._error_reason(error))
            self.ui._show_message(self.texts["save_failed_text"].format(reason))
            self.editor.setFocus()
            return

        if data != self.source and not self.ui._write_selected_xml(data):
            return
        result = "save_no_changes" if data == self.source else "save_ok"
        self.source, self.original, self.encoding = data, text, encoding
        self.editor.document().setModified(False)
        self.ui._display_vehicle(data, root)
        self.ui._show_success(self.texts[result])

    def focus_search(self):
        selected = self.editor.textCursor().selectedText()
        if selected and "\u2029" not in selected:
            self.search.setText(selected)
        self.search.setFocus()
        self.search.selectAll()

    def _search_changed(self):
        for button in (self.previous, self.next):
            button.setEnabled(bool(self.search.text()))
        self.search.setProperty("missing", False)
        self.search.style().polish(self.search)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.find(backwards=bool(event.modifiers() & Qt.ShiftModifier))
                return True
            if event.key() == Qt.Key_Escape:
                self.editor.setFocus()
                return True
        return False

    def find(self, backwards=False):
        query = self.search.text()
        if not query:
            return
        doc = self.editor.document()
        flags = QTextDocument.FindBackward if backwards else QTextDocument.FindFlags()
        cursor = self.editor.textCursor()
        start = cursor.selectionStart() if backwards else cursor.selectionEnd()
        match = doc.find(query, start, flags)
        if match.isNull():
            match = doc.find(query, doc.characterCount() - 1 if backwards else 0, flags)
        self.search.setProperty("missing", match.isNull())
        self.search.style().polish(self.search)
        if not match.isNull():
            self.editor.setTextCursor(match)
            self.editor.centerCursor()
