"""Вкладка исходного XML. Редактируется текст файла без пересборки дерева."""

import codecs
from array import array
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from functools import partial
import os
import re
import time
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from xml.parsers import expat

from PySide6.QtCore import QObject, QPointF, QRect, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetricsF, QPainter, QSyntaxHighlighter, QTextCharFormat,
    QTextCursor, QTextDocument, QTextFormat, QTextLayout, QTextOption,
)
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy,
    QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from core.locales import TEXTS
from core.preferences import SYNTAX_COLORS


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


# В XML из игры одна строка может занимать несколько мегабайт.
LARGE_DOCUMENT = 256 * 1024
COLOR_PAGE = 2048
MAX_CACHED_RANGES = 16384
_NON_BMP = re.compile(r"[\U00010000-\U0010ffff]")
_INDENT = 2
# Не разбиваем содержимое комментариев, литералов и внутренних объявлений DTD.
_MARKUP = re.compile(
    r"<!--.*?(?:-->|\Z)|<!\[CDATA\[.*?(?:\]\]>|\Z)|<\?.*?(?:\?>|\Z)|"
    r"""<!DOCTYPE(?:[^>"'\[]|"[^"]*"|'[^']*'|\[.*?\]\s*(?=>))*>|"""
    r"""<[^<>"']*(?:(?:"[^"]*"|'[^']*')[^<>"']*)*>""", re.S)


def _xml_lines(text):
    """По номеру строки XML храним позиции тегов в UTF-16, отступы и ширину исходного поля слева."""
    text = _NON_BMP.sub("xx", text).replace("\u2029", "\n")
    lines = {}
    number = base = 0
    newline = text.find("\n")
    levels = [0]
    opening = None
    for match in _MARKUP.finditer(text):
        start, end = match.span()
        kind = text[start + 1]
        if kind == "/":
            if len(levels) > 1:
                levels.pop()
            # Короткие значения вида <name>Текст</name> читаются целиком.
            if opening is not None and text.find("\n", opening, start) < 0:
                opening = None
                continue
        if 0 <= newline < start:
            # Между тегами могут быть сотни строк скрипта. Храним только строки с тегами.
            number += text.count("\n", newline, start)
            base = text.rfind("\n", newline, start) + 1
            newline = text.find("\n", start)
        pos = start
        while pos > base and text[pos - 1] in " \t":
            pos -= 1
        if pos != base:
            pos = start
        # Пробелы и табуляция в уже отформатированном XML занимают часть отступа.
        existing = len(text[pos:start].expandtabs(4)) if pos < start else 0
        if number not in lines:
            lines[number] = array("I"), array("I"), existing
        breaks, indents, _ = lines[number]
        levels[-1] = max(levels[-1], existing)
        breaks.append(pos - base)
        indents.append(levels[-1])
        opening = None
        if kind not in "/!?" and text[end - 2] != "/":
            opening = end
            levels.append(levels[-1] + _INDENT)
    return lines


def _decode_xml(data):
    raw = data.removeprefix(codecs.BOM_UTF8)
    encoding = _encoding(raw[:512].decode("ascii", "ignore"))
    original = raw.decode(encoding)
    first = _EOL.search(original)
    newline = first[0] if first else "\n"
    text = original.replace("\r\n", "\n").replace("\r", "\n")
    return encoding, newline, original, text, _xml_lines(text)


def _expected_tag(text, code):
    """Ищем незакрытый элемент только после ошибки вложенности или обрыва XML."""
    errors = expat.errors
    if code not in (errors.codes[errors.XML_ERROR_TAG_MISMATCH], errors.codes[errors.XML_ERROR_NO_ELEMENTS]):
        return None
    # Expat сам пропускает комментарии и CDATA, для <tag/> вызывает оба обработчика.
    stack = []
    parser = expat.ParserCreate()
    parser.StartElementHandler = lambda name, attrs: stack.append(name)
    parser.EndElementHandler = lambda name: stack.pop()
    try:
        parser.Parse(text, True)
    except expat.ExpatError:
        return stack[-1] if stack else None
    return None


def _check_xml(text):
    """Фоновая проверка черновика без построения второго дерева транспорта."""
    parser = ET.XMLParser(target=object())
    try:
        for start in range(0, len(text), LARGE_DOCUMENT):
            parser.feed(text[start:start + LARGE_DOCUMENT])
        parser.close()
    except ET.ParseError as error:
        return error.position, error.code, _expected_tag(text, error.code)
    return None


def _prepare_code(prepare, source, original, edited, newline):
    text = _restore_endings(original, edited, newline)
    encoding = _encoding(text)
    data = text.encode(encoding)
    keep_bom = encoding == "utf-8" and source.startswith(codecs.BOM_UTF8)
    if keep_bom:
        data = codecs.BOM_UTF8 + data
    # Независимо от проверки черновика разбираем именно байты будущего файла.
    try:
        vehicle = prepare(data, validate=True)
    except ET.ParseError as error:
        # В редакторе нет BOM, который Expat считает первым символом строки.
        line, column = error.position
        if keep_bom and line == 1:
            error.position = (1, max(0, column - 1))
        error.expected_tag = _expected_tag(edited, error.code)
        raise
    return vehicle, (encoding, text)


def _scan_colors(text, offset=0):
    """Индекс диапазонов в координатах UTF-16. Не обращается к QTextDocument."""
    starts, ends, kinds = array("I"), array("I"), bytearray()
    codes = {kind: i for i, kind in enumerate(XmlHighlighter.COLORS)}

    def add(start, size, kind):
        if size:
            starts.append(offset + start)
            ends.append(offset + start + size)
            kinds.append(codes[kind])
            if len(kinds) % 8192 == 0:
                # Уступаем GIL обработчикам интерфейса при длинном разборе.
                time.sleep(0.001)

    state = XmlHighlighter.scan(text, XmlHighlighter.TEXT, add)
    return (starts, ends, kinds), state


def _color_index(text):
    return _scan_colors(text)[0]


def _update_index(text, previous=None, prefix=0, suffix=0, old_length=0):
    """Повторно разбираем только область между неизменёнными началами тегов."""
    if previous is None:
        return _color_index(text), None
    starts, ends, kinds = previous
    text = _NON_BMP.sub("xx", text)
    delta = len(text) - old_length
    tag = tuple(XmlHighlighter.COLORS).index("tag")

    def opening(i):
        # У закрывающего символа «>» тот же цвет, но длина всего один символ.
        return kinds[i] == tag and ends[i] - starts[i] > 1

    first = bisect_left(starts, prefix) - 1
    while first >= 0 and not opening(first):
        first -= 1
    left = starts[first] if first >= 0 else 0
    first = max(0, first)
    last = bisect_left(starts, old_length - suffix)
    while last < len(starts) and not opening(last):
        last += 1
    right = starts[last] + delta if last < len(starts) else len(text)
    middle, state = _scan_colors(text[left:right], left)
    if state != XmlHighlighter.TEXT and right < len(text):
        # Например, незакрытая кавычка меняет смысл всех следующих тегов.
        right = len(text)
        middle, _ = _scan_colors(text[left:], left)
        last = len(starts)

    def merge(values, middle):
        result = values[:first] + middle
        if delta:
            result.extend(value + delta for value in values[last:])
        else:
            result.extend(values[last:])
        return result

    colors = (merge(starts, middle[0]), merge(ends, middle[1]),
              kinds[:first] + middle[2] + kinds[last:])
    return colors, (left, right - delta, delta)


class XmlHighlighter(QSyntaxHighlighter):
    """Распознаёт имена любых атрибутов, включая многострочные значения."""

    TEXT, TAG, COMMENT, CDATA, SINGLE, DOUBLE, MATRIX, MATRIX_SINGLE, MATRIX_DOUBLE = range(9)
    NAME, NAME_SINGLE, NAME_DOUBLE = range(9, 12)
    OBJECT_TAG = 16
    opening = re.compile(r"<!--|<!\[CDATA\[|</?[^\s/>]*")
    token = re.compile(r"""[^\s=/>"']+|["'>]""")
    closing = {COMMENT: "-->", CDATA: "]]>", SINGLE: "'", DOUBLE: '"',
               MATRIX_SINGLE: "'", MATRIX_DOUBLE: '"', NAME_SINGLE: "'", NAME_DOUBLE: '"'}

    COLORS = SYNTAX_COLORS

    def __init__(self, document):
        super().__init__(document)
        self.set_colors(self.COLORS)

    def set_colors(self, colors):
        self.colors = colors.copy()
        self.formats = {}
        # Индекс больших файлов хранит номера токенов в порядке COLORS.
        for kind in self.COLORS:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(colors[kind]))
            self.formats[kind] = fmt
        self.formats["matrix"].setBackground(QColor("#25463D"))
        self.formats["matrix"].setFontWeight(QFont.DemiBold)

    def highlightBlock(self, text):
        def apply(pos, length, kind):
            self.setFormat(pos, length, self.formats[kind])

        self.setCurrentBlockState(self.scan(text, max(self.TEXT, self.previousBlockState()), apply))

    @classmethod
    def scan(cls, text, state, mark):
        # Qt индексирует текст в UTF-16, Python — по символам.
        text = _NON_BMP.sub("xx", text)
        object_tag = state & cls.OBJECT_TAG
        state &= ~cls.OBJECT_TAG
        pos = 0
        while pos < len(text):
            if state in cls.closing:
                stop = cls.closing[state]
                end = text.find(stop, pos)
                length = (len(text) if end < 0 else end + len(stop)) - pos
                if state == cls.COMMENT:
                    mark(pos, length, "comment")
                elif state in (cls.MATRIX_SINGLE, cls.MATRIX_DOUBLE):
                    mark(pos, length, "matrix")
                elif state in (cls.NAME_SINGLE, cls.NAME_DOUBLE):
                    mark(pos, length, "name")
                if end < 0:
                    break
                state = cls.TEXT if state in (cls.COMMENT, cls.CDATA) else cls.TAG
                pos += length
                continue

            match = (cls.opening if state == cls.TEXT else cls.token).search(text, pos)
            if not match:
                break
            word = match[0]
            start, pos = match.span()
            if word == "<!--":
                state = cls.COMMENT
                mark(start, len(word), "comment")
            elif word == "<![CDATA[":
                state = cls.CDATA
            elif state == cls.TEXT:
                mark(start, len(word), "tag")
                object_tag = cls.OBJECT_TAG if word in ("<c", "<o") else 0
                state = cls.TAG
            elif word == ">":
                mark(start, 1, "tag")
                state = cls.TEXT
                object_tag = 0
            elif word in ("'", '"'):
                if state == cls.MATRIX:
                    mark(start, 1, "matrix")
                    state = cls.MATRIX_SINGLE if word == "'" else cls.MATRIX_DOUBLE
                elif state == cls.NAME:
                    mark(start, 1, "name")
                    state = cls.NAME_SINGLE if word == "'" else cls.NAME_DOUBLE
                else:
                    state = cls.SINGLE if word == "'" else cls.DOUBLE
            elif word == "r":
                mark(start, len(word), "matrix")
                state = cls.MATRIX
            else:
                mark(start, len(word), "attr")
                state = cls.NAME if object_tag and word == "d" else cls.TAG
        return state | object_tag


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
    linesChanged = Signal()
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("xmlEditor")
        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        # Ускоряем перенос длинных строк XML. Для письменностей, которым
        # нужна контекстная форма символов, Qt сохраняет обработку глифов.
        font.setStyleStrategy(QFont.PreferNoShaping)
        font.setPixelSize(16)
        self.setFont(font)
        self.setTabStopDistance(4 * QFontMetricsF(self.font()).horizontalAdvance(" "))
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Постоянная ширина поля нужна и при коротком исходнике. Иначе при
        # появлении полосы Qt сбрасывает разбивку, а затем снова скрывает её.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.document().setDocumentMargin(8)
        self._manager = self.document().documentLayout()
        self.colors = None
        self._colored_blocks = []
        self._format_cache = OrderedDict()
        self._incoming_lines = None
        self._error_mark = None
        self.numbers = LineNumbers(self)
        self.highlighter = XmlHighlighter(self.document())
        self.document().setModified(False)
        self.blockCountChanged.connect(self._layout_gutter)
        self.updateRequest.connect(lambda *_: self.numbers.update())
        self.cursorPositionChanged.connect(self._mark_line)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(60)
        self._scroll_timer.timeout.connect(self._refresh_colors)
        self.verticalScrollBar().valueChanged.connect(self._schedule_colors)
        self._lines = {}
        self._edited_blocks = set()
        self.wrap_objects = True
        self._wrap_timer = QTimer(self)
        self._wrap_timer.setSingleShot(True)
        self._wrap_timer.timeout.connect(self._rewrap)
        self.document().contentsChange.connect(self._source_changed)
        self._layout_gutter()

    def configure_layout(self, pixels, wrap_objects):
        if self.font().pixelSize() == pixels and self.wrap_objects == wrap_objects:
            return
        self.wrap_objects = wrap_objects
        font = self.font()
        font.setPixelSize(pixels)
        self.setFont(font)
        self.setTabStopDistance(4 * QFontMetricsF(self.font()).horizontalAdvance(" "))
        self._layout_gutter()
        # Снять пользовательскую разбивку строк, не меняя текст и историю undo.
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self._lines = None
        self._wrap_timer.start(0)

    def _source_changed(self, position, removed, added):
        if removed or added:
            block = self.document().findBlock(position)
            if position + added >= block.position() + block.length():
                self._lines = None
            # При обновлении форматов Qt сбрасывает и начало следующей строки.
            number = block.blockNumber()
            self._edited_blocks.update((number, number + 1))
            self._wrap_timer.start(0)

    def _rewrap(self):
        edited = bool(self._edited_blocks)
        changed = None
        if self.wrap_objects and (edited or self._lines is None):
            previous = self._lines
            self._lines = _xml_lines(self.document().toRawText())
            if previous is not None:
                # Правка значения не требует перевёрстки соседних мегабайтных строк.
                # Смена вложенности, напротив, затрагивает и следующие строки XML.
                changed = self._edited_blocks | {
                    n for n in self._lines.keys() | previous.keys()
                    if previous.get(n) != self._lines.get(n)
                }
        self._edited_blocks.clear()
        self._wrap_objects(changed)
        self.linesChanged.emit()
        if edited:
            self.ensureCursorVisible()

    def _wrap_objects(self, changed=None):
        """Меняем только строки QTextLayout, сохраняя текст, поиск, undo и номера XML."""
        doc = self.document()
        if not self.wrap_objects or self._lines is None:
            return
        margin = doc.documentMargin()
        width = max(1, self.viewport().width() - 2 * margin)
        cell = self.tabStopDistance() / 4
        max_indent = int(width * 0.4 / cell)
        option = doc.defaultTextOption()
        option.setWrapMode(self.wordWrapMode())
        for number in self._lines if changed is None else changed:
            block = doc.findBlockByNumber(number)
            if not block.isValid():
                continue
            breaks, indents, existing = self._lines.get(number, ((), (), 0))
            i, stop = 0, len(breaks)
            layout = block.layout()
            # У ещё не показанных блоков Qt по умолчанию запрещает разрыв слова.
            layout.setTextOption(option)
            layout.beginLayout()
            y = 0
            indent = continuation = 0
            while (line := layout.createLine()).isValid():
                start = line.textStart()
                while i < stop and breaks[i] <= start:
                    indent = indents[i]
                    i += 1
                    continuation = indent + _INDENT
                offset = max(0, min(indent, max_indent) - existing) * cell
                existing = 0
                available = width - offset
                length = breaks[i] - start if i < stop else 0
                if length and length * cell <= available:
                    self._break_before_tag(line, length, available)
                    if line.naturalTextWidth() > available:
                        line.setLineWidth(available)
                else:
                    line.setLineWidth(available)
                    if length and length < line.textLength():
                        self._break_before_tag(line, length, available)
                line.setPosition(QPointF(margin + offset, y))
                y += line.height()
                indent = continuation
            layout.endLayout()
            block.setLineCount(layout.lineCount())
        self._manager.documentSizeChanged.emit(self._manager.documentSize())
        self.viewport().update()
        self.numbers.update()

    @staticmethod
    def _break_before_tag(line, length, width):
        """Qt считает колонки по графемам и табуляции, позиции тегов заданы в UTF-16."""
        columns = length
        low, high = 1, 4 * length
        while low <= high:
            line.setNumColumns(columns, width)
            delta = length - line.textLength()
            if not delta:
                return
            if delta < 0:
                high = columns - 1
            else:
                low = columns + 1
            columns = min(high, max(low, columns + delta))

    def set_source(self, text, *, large, lines):
        self._scroll_timer.stop()
        self.colors = None
        self._colored_blocks.clear()
        self.clear_format_cache()
        self.highlighter.setDocument(None)
        if large:
            # Резервируем ширину номеров до разбивки
            # длинных строк, иначе Qt меняет ширину уже готового документа.
            self._incoming_lines = text.count("\n") + 1
            self._layout_gutter()
            # Перед первой разбивкой на экранные строки у Qt уже должны быть
            # шрифты первого экрана. Иначе длинный блок верстается дважды.
            prime = partial(self._prime_colors, _color_index(text[:COLOR_PAGE]))
            self.document().contentsChange.connect(prime)
            try:
                self.setPlainText(text)
            finally:
                self.document().contentsChange.disconnect(prime)
                self._incoming_lines = None
        else:
            self.setPlainText(text)
            self.highlighter.setDocument(self.document())
            self.highlighter.rehighlight()
        self.document().setModified(False)
        self._wrap_timer.stop()
        self._edited_blocks.clear()
        self._lines = lines
        self._wrap_objects()
        self._mark_line()

    def _schedule_colors(self):
        if self.colors is not None:
            self._scroll_timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_gutter()
        if hasattr(self, "_wrap_timer"):
            self._wrap_timer.start(0)
        self._schedule_colors()

    def _layout_gutter(self):
        digits = max(3, len(str(self._incoming_lines or self.blockCount())))
        width = 24 + self.fontMetrics().horizontalAdvance("9") * digits
        self.setViewportMargins(width, 0, 0, 0)
        self.numbers.setGeometry(0, 0, width, self.viewport().height())

    def _mark_line(self):
        line = QTextEdit.ExtraSelection()
        line.cursor = self.textCursor()
        line.cursor.clearSelection()
        line.format.setBackground(QColor("#35393F"))
        line.format.setProperty(QTextFormat.FullWidthSelection, True)
        selections = [line] if self.document().characterCount() > 1 else []
        if self._error_mark is not None:
            selections.append(self._error_mark)
        self.setExtraSelections(selections)
        self.numbers.update()

    def mark_xml_error(self, position):
        """Отмечаем место ошибки без изменения текста, выделения и истории отмены."""
        self._error_mark = None
        cursor = None
        if position is not None:
            line, column = position
            block = self.document().findBlockByNumber(line - 1)
            if block.isValid():
                # Expat считает символы XML, Qt адресует текст в единицах UTF-16.
                prefix = block.text()[:column]
                cursor = QTextCursor(block)
                cursor.setPosition(block.position() + len(prefix.encode("utf-16-le")) // 2)
                mark = QTextEdit.ExtraSelection()
                mark.cursor = QTextCursor(cursor)
                if cursor.atBlockEnd():
                    if cursor.atBlockStart():
                        mark.format.setProperty(QTextFormat.FullWidthSelection, True)
                    else:
                        mark.cursor.movePosition(QTextCursor.PreviousCharacter, QTextCursor.KeepAnchor)
                else:
                    mark.cursor.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
                mark.format.setBackground(QColor("#973D40"))
                mark.format.setForeground(QColor("#FFFFFF"))
                self._error_mark = mark
        self._mark_line()
        return cursor

    def _visible_intervals(self):
        rect = self.viewport().rect()
        block = self.firstVisibleBlock()
        while block.isValid():
            geometry = self.blockBoundingGeometry(block).translated(self.contentOffset())
            if geometry.top() > rect.bottom():
                break
            layout = block.layout()
            if layout.lineCount() == 0:
                block = block.next()
                continue
            # У игрового XML в одном блоке могут быть десятки тысяч
            # экранных строк. Учитываем только видимые строки с запасом.
            height = max(1, layout.lineAt(0).height())
            first = min(layout.lineCount() - 1, max(0, int(-geometry.top() / height) - 2))
            last = min(layout.lineCount() - 1, first + int(rect.height() / height) + 6)
            left = block.position() + layout.lineAt(first).textStart()
            end = layout.lineAt(last)
            right = block.position() + end.textStart() + end.textLength()
            yield block, left, right
            block = block.next()

    def _prime_colors(self, colors, position, removed, added):
        if not added:
            return
        block = self.document().begin()
        for _ in range(self.viewport().height() // max(1, self.fontMetrics().height()) + 2):
            if not block.isValid() or block.position() >= COLOR_PAGE:
                break
            pos = block.position()
            right = min(COLOR_PAGE, pos + block.length() - 1)
            ranges = self._format_ranges(colors, pos, pos, right)
            if ranges:
                block.layout().setFormats(ranges)
                self._colored_blocks.append(block)
            block = block.next()

    def clear_format_cache(self):
        self._format_cache.clear()

    def apply_colors(self, colors, change):
        if change is None:
            self.clear_format_cache()
        else:
            # В кэше позиции абсолютные, а диапазоны внутри блока относительные.
            # Целиком уцелевшие блоки после вставки достаточно сдвинуть.
            start, end, delta = change
            kept = OrderedDict()
            for (pos, left, right), ranges in self._format_cache.items():
                if right <= start or (not delta and left >= end):
                    kept[pos, left, right] = ranges
                elif pos >= end:
                    kept[pos + delta, left + delta, right + delta] = ranges
            self._format_cache = kept
        self.colors = colors
        self._refresh_colors()

    def _format_ranges(self, colors, pos, left, right):
        starts, ends, kinds = colors
        formats = tuple(self.highlighter.formats.values())
        ranges = []
        index = bisect_right(ends, left)
        while index < len(starts) and starts[index] < right:
            # Индекс общий для файла, а QTextLayout считает от начала блока.
            start = max(starts[index], left)
            end = min(ends[index], right)
            if start < end:
                span = QTextLayout.FormatRange()
                span.start = start - pos
                span.length = end - start
                span.format = formats[kinds[index]]
                ranges.append(span)
            index += 1
        return ranges

    def _cached_ranges(self, block, left, right):
        pos = block.position()
        # Соседние экранные строки используют одни и те же диапазоны.
        left = left // COLOR_PAGE * COLOR_PAGE
        right = ((right + COLOR_PAGE - 1) // COLOR_PAGE) * COLOR_PAGE
        key = pos, max(pos, left), min(pos + block.length() - 1, right)
        cache = self._format_cache
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        ranges = self._format_ranges(self.colors, *key)
        if len(ranges) <= MAX_CACHED_RANGES:
            cache[key] = ranges
            count = sum(map(len, cache.values()))
            while len(cache) > 128 or count > MAX_CACHED_RANGES:
                count -= len(cache.popitem(last=False)[1])
        return ranges

    def _refresh_colors(self):
        if self.colors is None:
            return

        # Сначала определяем видимую область. setFormats сбрасывает разбивку
        # блока на экранные строки, поэтому меняем её только после обхода.
        updates = {block.position(): (block, []) for block in self._colored_blocks if block.isValid()}
        self._colored_blocks.clear()
        for block, left, right in self._visible_intervals():
            ranges = self._cached_ranges(block, left, right)
            updates[block.position()] = block, ranges
            if ranges:
                self._colored_blocks.append(block)

        changed = set()
        for pos, (block, ranges) in updates.items():
            layout = block.layout()
            if layout.formats() != ranges:
                layout.setFormats(ranges)
                # Сбрасываем накопленную область форматирования в пределах блока.
                # Иначе Qt добавит её целиком к следующей правке текста.
                number = block.blockNumber()
                if self.wrap_objects and self._lines:
                    # До восстановления отступов Qt видит укороченный документ.
                    # Передаём полосе прокрутки только окончательную высоту.
                    with QSignalBlocker(self._manager):
                        self.document().markContentsDirty(pos, block.length() - 1)
                    changed.add(number)
                else:
                    self.document().markContentsDirty(pos, block.length() - 1)
        if changed:
            # В одном обновлении Qt может сбросить и промежуточные блоки,
            # например при переходе от начала файла сразу в конец.
            doc = self.document()
            changed.update(n for n in self._lines if not doc.findBlockByNumber(n).layout().lineCount())
            self._wrap_objects(changed)
            self.linesChanged.emit()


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
        self.editor.linesChanged.connect(self._update_position)
        self.editor.modificationChanged.connect(self._modified_changed)
        self._highlight_timer = QTimer(self)
        self._highlight_timer.setSingleShot(True)
        self._highlight_timer.setInterval(180)
        self._highlight_timer.timeout.connect(self._reindex)
        self._large = False
        self._changes = None
        self.editor.document().contentsChange.connect(self._text_changed)

        footer = ui.codeFooter
        self.message = QLabel()
        self.message.setObjectName("codeMessage")
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        self._issue = None
        self._check_timer = QTimer(self, singleShot=True, interval=500)
        self._check_timer.timeout.connect(self._check_draft)
        footer.addWidget(self.message, 1)
        self.discard_button = QPushButton()
        self.discard_button.setObjectName("btnCodeDiscard")
        self.discard_button.clicked.connect(self.discard)
        footer.addWidget(self.discard_button)
        self.save_button = QPushButton()
        self.save_button.setObjectName("btnCodeSave")
        self.save_button.clicked.connect(self.save)
        footer.addWidget(self.save_button)
        for button in (self.discard_button, self.save_button, self.previous, self.next):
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
        self.discard_button.setText(texts["code_discard"])
        self.discard_button.setToolTip(texts["tip_code_discard"])
        self.save_button.setText(texts["settings_save"])
        self.save_button.setToolTip(texts["tip_code_save"])
        self._update_legend()
        self._update_status()

    def _update_legend(self):
        matrix = re.sub("<[^>]+>", "", self.texts["matrix_text"])
        colors = self.editor.highlighter.colors
        entries = (("matrix", matrix + " (r)"), ("name", self.texts["code_name"] + " (d)"),
                   ("attr", self.texts["code_attrs"]))
        self.legend.setText(" &nbsp;&nbsp;&nbsp; ".join(
            f'<font color="{colors[key]}">●</font> &nbsp;{text}' for key, text in entries))

    def set_syntax_colors(self, colors):
        editor = self.editor
        if colors == editor.highlighter.colors:
            return
        editor.highlighter.set_colors(colors)
        self._update_legend()
        editor.clear_format_cache()
        if self._large:
            editor._refresh_colors()
        else:
            editor.highlighter.rehighlight()
            editor._wrap_objects()

    def _update_position(self):
        cursor = self.editor.textCursor()
        if self.source is None:
            self.position.clear()
            return
        block = cursor.block()
        layout = block.layout()
        if layout is None:
            self.position.clear()
            return
        offset = cursor.positionInBlock()
        line = layout.lineForTextPosition(offset)
        # Строка относится к XML, столбец — к сетке на экране. Qt уже учёл
        # переносы, табуляцию, составные символы и ширину подставленных шрифтов.
        if line.isValid():
            x = line.cursorToX(offset)[0] - self.editor.document().documentMargin()
        else:
            x = self.editor.cursorRect(cursor).x() - self.editor.document().documentMargin()
        cell = self.editor.tabStopDistance() / 4
        column = 1 + max(0, round(x / cell))
        self.position.setText(self.texts["code_position"].format(block.blockNumber() + 1, column))

    def _modified_changed(self, modified):
        # Не допускаем две независимые версии одного файла в форме и в коде.
        if not modified:
            self._cancel_check()
        self.ui.update_edit_locks()
        self._update_status()
        if not modified:
            self.ui._resume_deferred_reload()

    def _update_status(self):
        loaded = self.source is not None
        locked = self.ui._has_field_edits() or self.ui.preview_only or self.ui.visualization.modified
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
            if self._issue:
                reason = self._issue_text()
                self.message.setText(reason[:1].upper() + reason[1:])
                return
            self.message.setText(self.texts["vis_read_only"] if self.ui.preview_only else
                                 self.texts["tip_vis_pending"] if self.ui.visualization.modified else
                                 self.texts["code_read_only"] if locked else
                                 self.texts["code_dirty"] if self.modified else "")

    def _text_changed(self, position, removed, added):
        if not (removed or added):
            return
        self._cancel_check()
        self._check_timer.start()
        if self._large:
            length = self.editor.document().characterCount() - 1
            tail = max(0, length - position - added)
            if self._changes is None:
                self._changes = self.editor.colors, position, tail, length - added + removed
            else:
                # Несколько правок подряд объединяем относительно последнего
                # готового индекса, в том числе во время работы фонового потока.
                colors, prefix, suffix, old_length = self._changes
                self._changes = colors, min(position, prefix), min(tail, suffix), old_length
            self.editor.colors = None
            self.ui.tasks.cancel("highlight")
            self._highlight_timer.start()

    def _cancel_check(self):
        self._check_timer.stop()
        self.ui.tasks.cancel("xml_check")
        if self._issue:
            self._set_issue(None)

    def _check_draft(self):
        if self.modified and not self.ui._writing:
            text = self.editor.document().toRawText().replace("\u2029", "\n")
            self.ui.tasks.start("xml_check", _check_xml, text,
                                success=self._set_issue, failure=self.ui._task_error)

    def _set_issue(self, issue):
        if issue is None and self._issue is None:
            return
        self._issue = issue
        cursor = self.editor.mark_xml_error(issue[0] if issue else None)
        self.message.setProperty("invalid", bool(issue))
        self.message.style().polish(self.message)
        self._update_status()
        return cursor

    def _issue_text(self):
        (line, column), code, expected = self._issue
        reason = self.texts["reason_bad_xml"].format(line=line, column=column + 1)
        if expected:
            return reason + ". " + self.texts["code_expected_tag"].format(tag=expected)
        errors = expat.errors
        if code in (errors.codes[errors.XML_ERROR_UNCLOSED_TOKEN], errors.codes[errors.XML_ERROR_INVALID_TOKEN],
                    errors.codes[errors.XML_ERROR_UNCLOSED_CDATA_SECTION]):
            return reason + ". " + self.texts["code_check_markup"]
        return reason

    def _reindex(self):
        if self._large:
            text = self.editor.document().toRawText().replace("\u2029", "\n")
            self._start_index(text)

    def _start_index(self, text, *, initial=False):
        # Даём Qt показать первый кадр до запуска полного разбора в Python.
        self.ui.tasks.start("highlight", _update_index, text, *(self._changes or ()),
                            success=self._highlighted, failure=self.ui._task_error,
                            delay_ms=16 if initial else 0)

    def _highlighted(self, result):
        self._changes = None
        self.editor.apply_colors(*result)

    def refresh(self, *, force=False):
        """Сохраняем открытый черновик. Новый текст готовим только по запросу вкладки."""
        data = self.ui.current_data
        path = self.ui.current_file_path if data is not None else None
        if not force and data is self.source and path == self.path:
            self._update_status()
            return
        if not force and self.ui.tasks.busy("code"):
            return

        self._cancel_check()
        self.ui.tasks.cancel("code", "highlight")
        self._highlight_timer.stop()
        if self.ui.mainTabs.currentWidget() is not self.ui.codeTab:
            data, path = None, None
        if data is None:
            if self.path is not None or self.source is not None:
                self._install(None, None, None)
            return
        self.editor.setReadOnly(True)
        self.ui.tasks.start("code", _decode_xml, data, success=partial(self._install, data, path),
                            failure=lambda error: self._decode_failed(path, error))

    def _decode_failed(self, path, error):
        self._install(None, path, None)
        if not isinstance(error, (UnicodeError, LookupError)):
            self.ui._task_error(error)

    def _install(self, data, path, decoded):
        same_file = path and path == self.path
        cursor = self.editor.textCursor().position()
        scroll = self.editor.verticalScrollBar().value()
        self.source, self.path = data, path
        self.encoding, self.newline, self.original, text, lines = (
            decoded or ("utf-8", "\n", "", "", {}))
        large = len(text) >= LARGE_DOCUMENT
        self._large = False
        self._changes = None
        self.editor.set_source(text, large=large, lines=lines)
        if same_file:
            position = self.editor.textCursor()
            position.setPosition(min(cursor, self.editor.document().characterCount() - 1))
            self.editor.setTextCursor(position)
            self.editor.verticalScrollBar().setValue(scroll)
        else:
            self.search.clear()
        self._large = large
        self._update_status()
        if large:
            self._start_index(text, initial=True)

    def confirm_discard(self):
        return not self.modified or self.ui._ask(
            self.texts["code_confirm"], self.texts["code_discard"],
            self.texts["tip_code_discard"], destructive=True)

    def discard(self):
        if self.confirm_discard():
            self.refresh(force=True)
            self.ui._resume_deferred_reload()

    def save(self):
        if not self.modified or self.editor.isReadOnly() or self.ui.tasks.busy("code"):
            return
        self._cancel_check()
        edited = self.editor.document().toRawText().replace("\u2029", "\n")
        prepare = partial(_prepare_code, self.ui._prepare_vehicle, self.source,
                          self.original, edited, self.newline)
        self.ui._write_selected_xml(prepare, invalid=self._invalid_xml)

    def saved(self, data, encoding, text):
        """Сохраняем позицию и историю отмены. Текст в редакторе уже актуален."""
        self.source = data
        self.original = text
        self.encoding = encoding
        self.editor.document().setModified(False)
        if self._large and self.editor.colors is None:
            self._highlight_timer.start()

    def _invalid_xml(self, error):
        if isinstance(error, ET.ParseError):
            cursor = self._set_issue((error.position, error.code, getattr(error, "expected_tag", None)))
            if cursor is not None:
                self.editor.setTextCursor(cursor)
                self.editor.centerCursor()
            reason = self._issue_text()
        else:
            reason = (self.texts["reason_bad_encoding"] if isinstance(error, (LookupError, UnicodeError))
                      else self.ui._error_reason(error))
        self.ui._show_message(self.texts["save_failed_text"].format(reason))
        self.editor.setFocus()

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
