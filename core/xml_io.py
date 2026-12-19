"""Проверка версии, точечная правка и атомарная запись XML."""

import os
import re
from xml.parsers import expat
from xml.sax.saxutils import escape


class FileChanged(Exception):
    """Игра успела записать новую версию во время сохранения."""


class BackupError(Exception):
    def __init__(self, cause, prepared):
        super().__init__(str(cause))
        self.cause = cause
        self.prepared = prepared


def _check_version(path, expected):
    with open(path, "rb") as source:
        if source.read() != expected:
            raise FileChanged()


def replace_file(path, data, expected=None):
    """Заменяет содержимое файла целиком. При любом сбое прежний файл не меняется.

    Данные сначала полностью записываются рядом, во временный файл, и только
    потом он одним действием занимает место прежнего. Если писать прямо в файл,
    сбой посреди записи оставит обрывок.
    """
    temp_path = path + ".tmp"
    try:
        with open(temp_path, "wb") as f:
            f.write(data)
            # Без этого при отключении питания замена может попасть на диск
            # раньше самих данных
            f.flush()
            os.fsync(f.fileno())
        if expected is not None:
            _check_version(path, expected)
        os.replace(temp_path, path)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise


# Начало открывающего тега и один атрибут в нём
TAG_RE = re.compile(rb"<[^\s/>]+")
ATTR_RE = re.compile(rb"""\s+([^\s=/>"']+)\s*=\s*("[^"]*"|'[^']*')""")


def patch_attributes(data, changes):
    """Меняет в тексте XML только указанные атрибуты, остальное остаётся байт в байт.

    data - содержимое файла, changes - {номер элемента: {атрибут: значение}}.
    Элементы нумеруются с нуля в порядке документа, значение None удаляет атрибут.

    ElementTree.write() здесь не подходит: он собирает файл заново, теряет
    комментарии и заменяет переносы строк внутри атрибутов (Lua-скрипты) пробелами.
    """
    offsets = {}
    element_count = 0
    parser = expat.ParserCreate()

    def on_start(_name, _attributes):
        nonlocal element_count
        if element_count in changes:
            offsets[element_count] = parser.CurrentByteIndex
        element_count += 1

    parser.StartElementHandler = on_start
    parser.Parse(data, True)

    edits = []
    for index, attributes in changes.items():
        tag = TAG_RE.match(data, offsets[index]) if index in offsets else None
        if tag is None:
            raise ValueError("XML element not found")

        # Положение каждого атрибута: весь атрибут и его значение в кавычках
        spans = {}
        position = tag.end()
        attribute = ATTR_RE.match(data, position)
        while attribute:
            spans[attribute.group(1).decode("utf-8", "replace")] = (
                attribute.span(), attribute.span(2)
            )
            position = attribute.end()
            attribute = ATTR_RE.match(data, position)

        for name, value in attributes.items():
            if value is None:
                if name in spans:
                    edits.append((*spans[name][0], b""))
                continue
            quoted = '"' + escape(value, {'"': "&quot;"}) + '"'
            if name in spans:
                edits.append(
                    (*spans[name][1], quoted.encode("ascii", "xmlcharrefreplace")))
            else:
                new_attribute = f" {name}={quoted}"
                edits.append(
                    (position, position, new_attribute.encode(
                        "ascii", "xmlcharrefreplace"))
                )

    if not edits:
        return data
    # Матрица и параметры колеса могут находиться в разных тегах. Собираем
    # результат один раз, без полной копии XML на каждое изменённое поле.
    source = memoryview(data)
    parts = []
    cursor = 0
    for start, end, text in sorted(edits, key=lambda edit: edit[0]):
        parts.extend((source[cursor:start], text))
        cursor = end
    parts.append(source[cursor:])
    return b"".join(parts)
