"""Поиск транспорта и фильтр похожих версий."""

import logging
import os
import re


# Слова перед номером версии: "boat v2", "tank mk3"
VERSION_WORDS = frozenset((
    "v", "ver", "version", "mk", "mark", "rev"
))

# Пометки в конце названия, которые можно выбрать в окне фильтра.
VERSION_MARKS = frozenset((
    "copy", "old", "new", "final", "backup", "test", "wip", "fixed", "alpha", "beta", "save"
))


# Переводы учитываем только при проверке пометки или слова перед номером.
# Один флажок управляет всеми написаниями, независимо от языка интерфейса.
FILTER_WORD_ALIASES = {
    "копия": "copy", "kopie": "copy", "copia": "copy", "copie": "copy",
    "コピー": "copy", "副本": "copy", "複製": "copy", "複本": "copy",
    "в": "v", "версия": "version",
}


def is_filter_word(word, selected):
    return word in selected or FILTER_WORD_ALIASES.get(word) in selected


def base_vehicle_name(file_name, marks=VERSION_MARKS, version_words=VERSION_WORDS):
    """Возвращает название транспорта без версии, номера и пометок вроде "copy".

    marks и version_words - пометки и слова версии, которые выбраны в фильтре.

    Два файла транспорта похожи, если эти названия совпали. Сходство строк (difflib)
    не подходит: у "fire truck" и "dump truck" оно выше, чем у файла и его копии.

    Номер отбрасываем, только если он похож на номер версии. Короткие имена
    (Mi-8, T-34) и трёхзначные номера (Boeing 737) считаем названиями моделей:
    лучше показать лишний файл, чем скрыть другой файл транспорта.
    """
    name = os.path.splitext(file_name)[0].lower()
    words = re.findall(r"[^\W\d_]+|\d+", name)

    while len(words) > 1:
        if is_filter_word(words[-1], marks):
            words.pop()
            continue

        # Номера в конце: одно число или несколько, как в "1.2"
        start = len(words)
        while start > 0 and words[start - 1].isdigit():
            start -= 1
        numbers = words[start:]
        if not numbers:
            break

        if start > 1 and is_filter_word(words[start - 1], version_words):
            words = words[:start - 1]
            continue

        # Иероглиф считаем за две буквы: "戦車" - полноценное название
        letter_count = sum(
            2 if ord(letter) > 0x2E80 else 1
            for word in words[:start] if not word.isdigit() for letter in word
        )
        if letter_count < 4 or any(len(number) > 2 for number in numbers):
            break
        words = words[:start]

    return " ".join(words) or name


def list_files(folder_path, name_pattern):
    """Возвращает файлы папки, имена которых подходят под регулярное выражение.

    glob здесь не подходит: скобки в пути вроде "[abc]" он считает шаблоном и
    находит файлы соседних папок, а имена, которые начинаются с точки, пропускает.
    """
    matches = re.compile(name_pattern, re.IGNORECASE).search
    paths = []
    try:
        with os.scandir(folder_path) as entries:
            for entry in entries:
                if not matches(entry.name):
                    continue
                try:
                    if entry.is_file():
                        paths.append(entry.path)
                except OSError:
                    # Например, недоступная ссылка не должна скрыть остальные файлы.
                    continue
    except OSError as e:
        logging.error(f"Failed to read folder {folder_path}: {e}")
        return []

    return paths


def _hidden_rows(names, query, hide_similar=False, marks=(), versions=()):
    """Сравнение строк не требует доступа к QListWidget."""
    seen, hidden = set(), set()
    for i, name in enumerate(names):
        if query and query not in name.lower():
            hidden.add(i)
        elif hide_similar:
            base = base_vehicle_name(name, marks, versions)
            if base in seen:
                hidden.add(i)
            seen.add(base)
    return hidden


def read_words_setting(app_settings, key, allowed):
    """Читает выбранные слова фильтра. Если их ещё не сохраняли, выбраны все."""
    value = app_settings.value(key)
    if value is None:
        return frozenset(allowed)
    if isinstance(value, (list, tuple)):
        value = "|".join(value)
    return frozenset(word for word in str(value).split("|") if word in allowed)
