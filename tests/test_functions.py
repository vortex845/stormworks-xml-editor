"""Функции без окон: запись файла, правка XML, числа, названия, журнал."""
import logging
import os
import random
import re
import time
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from common import RESOURCES, ROOT, VEHICLE, TempFolderTestCase, mainwindow
from core.vehicle_filter import base_vehicle_name, list_files
from mainwindow import (
    NUMBER_RE, patch_attributes, read_int_setting, replace_file,
    setup_logging,
)


class ProjectTest(unittest.TestCase):
    def test_resources_are_in_place(self):
        """Все стили, шрифты, изображения и значки, указанные в проекте, найдены"""
        code = "\n".join(path.read_text(encoding="utf-8") for folder in ("", "core", "ui", "rendering")
                         for path in (ROOT / folder).glob("*.py"))
        style = "\n".join(path.read_text(encoding="utf-8")
                          for path in (RESOURCES / "assets/styles").glob("*.qss"))
        paths = set(re.findall(r"assets/[\w./-]+\.(?:svg|png|ico|ttf|qss)", code + style))
        missing = sorted(path for path in paths if not (ROOT / path).exists())
        hint = ""
        if (ROOT / "assets/assets").exists():
            hint = "\nПапка assets вложена дважды: перенесите содержимое assets/assets в assets."
        self.assertEqual(missing, [], f"Не найдены файлы.{hint}")


class ReplaceFileTest(TempFolderTestCase):
    def setUp(self):
        super().setUp()
        self.path = self.temp / "ship.xml"
        self.path.write_bytes(b"old")

    def assert_old_file_is_whole(self):
        self.assertEqual(self.path.read_bytes(), b"old")
        self.assertFalse((self.temp / "ship.xml.tmp").exists())

    def test_replaces_content(self):
        """Запись заменяет содержимое файла и удаляет временный файл"""
        replace_file(str(self.path), b"new")
        self.assertEqual(self.path.read_bytes(), b"new")
        self.assertFalse((self.temp / "ship.xml.tmp").exists())

    def test_failed_write_keeps_old_file(self):
        """При нехватке места исходный XML остаётся целым, временный файл удаляется"""
        with mock.patch.object(os, "fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                replace_file(str(self.path), b"new")
        self.assert_old_file_is_whole()

    @unittest.skipUnless(os.name == "nt", "так ведёт себя только Windows")
    def test_file_opened_by_another_program(self):
        """Windows защищает занятый файл от перезаписи, временная копия удаляется"""
        with open(self.path, "rb"):
            with self.assertRaises(PermissionError):
                replace_file(str(self.path), b"new")
        self.assert_old_file_is_whole()


class PatchAttributesTest(unittest.TestCase):
    def test_no_changes(self):
        """Без изменений исходные байты XML полностью сохраняются"""
        self.assertEqual(patch_attributes(VEHICLE, {}), VEHICLE)

    def test_changes_only_given_attribute(self):
        """Изменение размера шины затрагивает только атрибут wheel_size"""
        result = patch_attributes(VEHICLE, {2: {"wheel_size": "5"}})
        self.assertEqual(result, VEHICLE.replace(b"wheel_size='2'", b'wheel_size="5"'))

    def test_adds_and_removes_attribute(self):
        """Редактор добавляет и удаляет атрибуты без изменения остальных значений"""
        data = b'<v><o a="1" b="2"/></v>'
        self.assertEqual(patch_attributes(data, {1: {"c": "3"}}), b'<v><o a="1" b="2" c="3"/></v>')
        self.assertEqual(patch_attributes(data, {1: {"a": None}}), b'<v><o b="2"/></v>')
        self.assertEqual(patch_attributes(data, {1: {"нет": None}}), data)

    def test_several_elements(self):
        """Одно сохранение обновляет атрибуты нескольких элементов XML"""
        data = b'<v r="1"><o r="1"/><o r="1"/></v>'
        result = patch_attributes(data, {0: {"r": "20"}, 2: {"r": "30"}})
        self.assertEqual(result, b'<v r="20"><o r="1"/><o r="30"/></v>')

    def test_mixed_patches_use_original_offsets(self):
        """Матрица добавляется одновременно с заменой и удалением атрибутов в других тегах"""
        xml = b'<v>\r\n<c wheel_size="2"><o a="42" b="7"/></c></v>'
        result = patch_attributes(xml, {2: {"r": "1,0,0", "b": None, "a": "4.5"},
                                        1: {"wheel_size": "1.25"}})
        self.assertEqual(result, b'<v>\r\n<c wheel_size="1.25"><o a="4.5" r="1,0,0"/></c></v>')

    def test_ignores_tags_in_comments_and_cdata(self):
        """При правке XML редактор пропускает комментарии и секции CDATA"""
        data = b'<v><!-- <o r="1"/> --><![CDATA[<o r="1">]]><o r="1"/></v>'
        self.assertTrue(patch_attributes(data, {1: {"r": "2"}}).endswith(b'<o r="2"/></v>'))

    def test_keeps_encoding(self):
        """Правка атрибутов сохраняет исходную кодировку XML"""
        text = '<?xml version="1.0" encoding="{}"?><o d="имя" r="1"/>'
        for encoding in ("utf-8", "utf-8-sig", "windows-1251"):
            with self.subTest(encoding=encoding):
                source = text.format(encoding.replace("-sig", ""))
                result = patch_attributes(source.encode(encoding), {0: {"r": "2"}})
                self.assertEqual(result, source.replace('r="1"', 'r="2"').encode(encoding))

    def test_unknown_element(self):
        """Обращение к несуществующему элементу XML отклоняется"""
        with self.assertRaises(ValueError):
            patch_attributes(b"<v/>", {5: {"r": "1"}})

    def test_random_files_match_parser(self):
        """Точечные правки XML дают те же значения, что и правки через ElementTree"""
        rnd = random.Random(1)
        values = ["1", "a b", "x&amp;y", "&lt;o r=&quot;", "строка\nдва", "5>3", ""]

        def element(depth=0):
            attributes = "".join(
                f'{rnd.choice([" ", chr(10) + "  "])}{name}="{rnd.choice(values)}"'
                for name in rnd.sample(["r", "rr", "d", "sc"], rnd.randint(0, 4))
            )
            if depth > 2 or rnd.random() < 0.3:
                return f"<o{attributes}/>"
            children = "".join(element(depth + 1) for _ in range(rnd.randint(0, 3)))
            return f"<c{attributes}><!-- <o/> -->{children}</c>"

        for _ in range(300):
            data = element().encode("utf-8")
            elements = list(ET.fromstring(data).iter())
            number = rnd.randrange(len(elements))
            name, value = rnd.choice(["r", "d", "new"]), rnd.choice(["7", None, 'a"<&'])

            result = patch_attributes(data, {number: {name: value}})

            if value is None:
                elements[number].attrib.pop(name, None)
            else:
                elements[number].set(name, value)
            self.assertEqual(
                [(e.tag, e.attrib, e.text, e.tail) for e in ET.fromstring(result).iter()],
                [(e.tag, e.attrib, e.text, e.tail) for e in elements],
            )


class NumberTest(unittest.TestCase):
    def test_accepted(self):
        """Числовые поля принимают допустимые форматы чисел"""
        for text in ("1", "-1", "+1", "0.5", "1,5", ".5", "1.", "1e-05", "-4.37E-08", "1,5e3"):
            with self.subTest(text=text):
                self.assertRegex(text, NUMBER_RE)

    def test_rejected(self):
        """Числовые поля отклоняют ошибочные записи"""
        for text in ("", "abc", "1e", "e5", "1,5,2", "1.5.2", "--1", "-", ".", "1 0", "0x10", "nan", "１"):
            with self.subTest(text=text):
                self.assertNotRegex(text, NUMBER_RE)


class BaseVehicleNameTest(unittest.TestCase):
    def test_versions_of_one_vehicle(self):
        """Фильтр объединяет версии одного транспорта по имени"""
        groups = (
            ("truck", "truck 2", "truck_v3", "Truck - Copy (2)", "truck final", "truck 1.2", "truck [WIP]"),
            ("катер", "катер — копия", "катер версия 3", "Катер 2"),
            ("戦車", "戦車 - コピー", "戦車2"),
            ("mi-8", "Mi 8", "mi-8 v2", "mi-8 - Copy"),
        )
        for names in groups:
            with self.subTest(names=names):
                self.assertEqual(len({base_vehicle_name(name + ".xml") for name in names}), 1)

    def test_localized_filter_words_follow_checkboxes(self):
        """Фильтр распознаёт переведённые пометки копий и версий"""
        for suffix in ("копия", "Kopie", "copia", "copie", "コピー", "副本", "複製", "複本"):
            with self.subTest(suffix=suffix):
                file_name = f"boat - {suffix}.xml"
                self.assertEqual(base_vehicle_name(file_name, marks={"copy"}), "boat")
                self.assertNotEqual(base_vehicle_name(file_name, marks={"test"}), "boat")
        for suffix, option in (("в2", "v"), ("версия 3", "version")):
            with self.subTest(suffix=suffix):
                file_name = f"катер {suffix}.xml"
                self.assertEqual(base_vehicle_name(file_name, version_words={option}), "катер")
                self.assertNotEqual(base_vehicle_name(file_name, version_words=set()), "катер")
        self.assertEqual(base_vehicle_name("копия катера.xml"), "копия катера")

    def test_different_vehicles(self):
        """Фильтр не объединяет разные модели транспорта"""
        names = (
            "fire truck", "dump truck", "truck", "tank", "tanker", "mi-8", "mi-24", "t-34", "t-72",
            "boeing 737", "boeing 747", "old boat", "boat", "copy", "2", "10", "!!!",
        )
        self.assertEqual(len({base_vehicle_name(name + ".xml") for name in names}), len(names))


class ListFilesTest(TempFolderTestCase):
    def names(self, folder, pattern=r"\.xml$"):
        return sorted(os.path.basename(path) for path in list_files(str(folder), pattern))

    def test_brackets_in_folder_name(self):
        """Квадратные скобки в пути не приводят к чтению соседней папки"""
        for name in ("[abc]", "a"):
            (self.temp / name).mkdir()
        (self.temp / "[abc]" / "mine.xml").touch()
        (self.temp / "a" / "other.xml").touch()
        self.assertEqual(self.names(self.temp / "[abc]"), ["mine.xml"])

    def test_takes_only_matching_files(self):
        """Поиск находит XML независимо от регистра и пропускает копии и подпапки"""
        folder = self.temp / "files"
        (folder / "folder.xml").mkdir(parents=True)
        (folder / "folder.xml" / "deep.xml").touch()
        for name in ("a.xml", "B.XML", ".dot.xml", "a.xml.bak1", "note.txt"):
            (folder / name).touch()
        self.assertEqual(self.names(folder), [".dot.xml", "B.XML", "a.xml"])

    def test_missing_folder(self):
        """Для отсутствующей папки возвращается пустой список, ошибка попадает в журнал"""
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.names(self.temp / "нет"), [])


class ReadIntSettingTest(unittest.TestCase):
    def test_values(self):
        """Значения настроек ограничены диапазоном, неверный ввод заменяется исходным значением"""
        for stored, expected in ((5, 5), ("7", 7), (99, 10), (-1, 3), ("abc", 3), (None, 3)):
            with self.subTest(stored=stored):
                # Достаточно объекта с методом value(), как у QSettings
                settings = mock.Mock(value=lambda _key, _default: stored)
                self.assertEqual(read_int_setting(settings, "key", 3, 3, 10), expected)


class LoggingTest(TempFolderTestCase):
    def old_log(self, name, days):
        self.logs.mkdir(exist_ok=True)
        path = self.logs / name
        path.write_text("x", encoding="utf-8")
        moment = time.time() - days * 86400
        os.utime(path, (moment, moment))

    def names(self):
        return {path.name for path in self.logs.iterdir()}

    def test_writes_to_file_of_the_day(self):
        """Новые записи попадают в журнал текущего дня"""
        setup_logging()
        logging.info("привет")
        text = (self.logs / time.strftime("app_%Y-%m-%d.log")).read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[INFO\] привет$")

    def test_removes_only_expired_logs(self):
        """Очистка журналов учитывает выбранный срок хранения"""
        for weeks in (1, 2, 3, 4):
            with self.subTest(weeks=weeks):
                self.old_log("app_2025-01-01.log", weeks * 7 + 1)
                self.old_log("app_2025-01-02.log.2025-01-02", weeks * 7 + 1)  # после полуночи
                self.old_log("app_2025-01-03.log", weeks * 7 - 1)
                self.old_log("notes.log", 400)
                setup_logging(weeks)
                self.assertEqual(
                    self.names(), {"app_2025-01-03.log", "notes.log", time.strftime("app_%Y-%m-%d.log")}
                )

    def test_log_renamed_at_midnight_is_recognized(self):
        """После полуночи новые записи попадают в журнал следующего дня"""
        setup_logging()
        handler = logging.getLogger().handlers[0]
        handler.rolloverAt = int(time.time()) - 1
        logging.info("после полуночи")
        self.assertEqual(len(self.names()), 2)
        for name in self.names():
            self.assertRegex(name, mainwindow.LOG_NAME_PATTERN)

    def test_installed_logs(self):
        """Сборка пишет и очищает журналы в LocalAppData, не затрагивая исходники."""
        self.old_log("app_2025-01-01.log", 1)
        profile = self.temp / "профиль пользователя"
        with mock.patch.object(mainwindow.sys, "frozen", True, create=True), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": str(profile)}):
            setup_logging()
            folder = profile / "SW XML Editor" / "logs"
            self.assertEqual(len(list(folder.glob("app_*.log"))), 1)
            self.assertEqual(mainwindow.MainWindow._delete_logs(1), (1, None))
            self.assertEqual(len(list(folder.glob("app_*.log"))), 1)
            self.assertEqual(self.names(), {"app_2025-01-01.log"})


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
