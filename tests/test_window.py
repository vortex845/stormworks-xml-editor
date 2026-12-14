"""Главное окно: списки, ввод, сохранение, бэкапы, настройки, язык.

В скобках указаны требования из SRS.md, которые проверяет тест.
"""
import errno
import os
import shutil
import time
import unittest
from unittest import mock

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest

from common import IDENTITY, TEXTS, VEHICLE, WindowTestCase, app, mainwindow

NO_SPACE = OSError(errno.ENOSPC, "No space left on device")


def vehicle(*objects):
    return ("<v>" + "".join(objects) + "</v>").encode("utf-8")


class FolderTest(WindowTestCase):
    def test_lists_xml_files(self):
        """FR-07, FR-13"""
        for name in ("a.xml", "B.XML", "a.xml.bak1", "note.txt"):
            self.write(name)
        self.open_folder()
        self.assertEqual(sorted(self.rows(self.window.listWidget)), ["B.XML", "a.xml"])
        self.assertEqual(self.window.fileCount.text(), self.texts["file_count"].format(2))

    def test_empty_folder(self):
        """FR-08"""
        self.open_folder()
        self.assertEqual(self.rows(self.window.listWidget), [self.texts["no_files"]])
        self.assertEqual(self.window.fileCount.text(), self.texts["file_count"].format(0))

    def test_brackets_in_folder_name(self):
        """FR-07, TC-01"""
        for name, file_name in (("[abc]", "mine.xml"), ("a", "other.xml")):
            (self.folder / name).mkdir()
            (self.folder / name / file_name).write_bytes(VEHICLE)
        self.open_folder(self.folder / "[abc]")
        self.assertEqual(self.rows(self.window.listWidget), ["mine.xml"])

    def test_search(self):
        """FR-10"""
        for name in ("Boat.xml", "truck.xml"):
            self.write(name)
        self.open_folder()
        self.window.searchFile.setText("bOa")
        QTest.qWait(300)  # список обновляется через 200 мс после ввода
        self.assertEqual(self.rows(self.window.listWidget, only_shown=True), ["Boat.xml"])
        self.assertEqual(self.window.fileCount.text(), self.texts["file_count_filtered"].format(2, 1))

    def test_hide_similar(self):
        """FR-11, TC-02"""
        for name in ("dump truck.xml", "fire truck.xml", "truck.xml", "truck 2.xml", "truck v3.xml"):
            self.write(name)
        self.open_folder()
        self.window.chkRemoveSimilar.setChecked(True)
        shown = self.rows(self.window.listWidget, only_shown=True)
        self.assertEqual(len(shown), 3)
        self.assertTrue({"dump truck.xml", "fire truck.xml"} < set(shown))

        self.window.chkRemoveSimilar.setChecked(False)
        self.assertEqual(len(self.rows(self.window.listWidget, only_shown=True)), 5)
        self.assertEqual(len(list(self.folder.iterdir())), 5)

    def test_other_folder_resets_selection(self):
        """FR-09, FR-27, TC-09"""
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
        """FR-06"""
        self.open_vehicle(target="wheel")
        self.window.lineEditM1.setText("7")
        self.open_folder(self.temp, accepted=False)
        self.assertEqual(self.matrix()[0], "7")
        self.assertTrue(self.window.btnSaveMatrix.isEnabled())


class ObjectsTest(WindowTestCase):
    def test_list(self):
        """FR-15, FR-16, FR-17"""
        self.open_vehicle()
        self.assertEqual(self.objects(), [
            "wheel", "door", "lua",
            self.texts["unnamed_object"].format(x="3", y="0", z="-2"),
            self.texts["unnamed_object_no_coords"],
        ])

    def test_other_parts_of_object_stay_available(self):
        """FR-17: скрывается только тот <o>, который редактируется через имя"""
        self.open_vehicle(vehicle(
            f'<c d="two"><o r="{IDENTITY}"/><o r="{IDENTITY}"><vp x="8"/></o></c>',
            f'<c d="outer"><o d="own" r="{IDENTITY}"/></c>',
        ))
        self.assertEqual(self.objects(), [
            "two", "outer", self.texts["unnamed_object"].format(x="8", y="0", z="0"), "own",
        ])

    def test_no_objects(self):
        """FR-18"""
        self.open_vehicle(b"<v/>")
        self.assertEqual(self.objects(), [self.texts["no_objects"]])
        self.assertEqual(self.messages, [])

    def test_search(self):
        """FR-19"""
        self.open_vehicle()
        self.window.filter_objects("WHE")
        self.assertEqual(self.rows(self.window.listWidget_2, only_shown=True), ["wheel"])

    def test_values_of_wheel(self):
        """FR-24, FR-25, FR-26"""
        self.open_vehicle(target="wheel")
        # Длинное число видно не полностью: в поле помещается 3 символа
        self.assertEqual(self.matrix(), ["1", "0", "0", "0", "-4.", "1", "0", "-1", "0"])
        self.assertEqual([edit.text() for edit in self.window.add_edits], ["2", "0.5", ""])
        self.assertEqual([edit.isHidden() for edit in self.window.add_edits], [False, False, True])
        self.assertTrue(self.window.btnSaveMatrix.isEnabled())

    def test_object_without_matrix(self):
        """FR-24"""
        self.open_vehicle(target="door")
        self.assertEqual(self.matrix(), IDENTITY.split(","))

    def test_mouse_and_keyboard(self):
        """FR-14, FR-27"""
        self.write("a.xml")
        self.write("b.xml")
        self.open_folder()
        self.window.tabWidget.setCurrentWidget(self.window.editTab)
        self.window.show()
        files, objects = self.window.listWidget, self.window.listWidget_2

        def click(list_widget, row):
            center = list_widget.visualItemRect(list_widget.item(row)).center()
            QTest.mouseClick(list_widget.viewport(), Qt.LeftButton, Qt.NoModifier, center)

        click(files, 0)
        self.assertEqual(len(self.objects()), 5)
        self.assertFalse(self.window.btnSaveMatrix.isEnabled())
        click(objects, 0)
        self.assertEqual(self.window.lineEditAdd1.text(), "2")
        QTest.keyClick(objects, Qt.Key_Down)
        self.assertEqual(objects.currentItem().text(), "door")
        self.assertTrue(self.window.lineEditAdd1.isHidden())

        QTest.keyClick(files, Qt.Key_Down)
        self.assertEqual(self.window.current_file_path, files.item(1).data(Qt.UserRole))
        self.assertFalse(self.window.btnSaveMatrix.isEnabled())


class OpenErrorTest(WindowTestCase):
    def assert_reason(self, reason, name="bad.xml"):
        self.assertEqual(len(self.messages), 1)
        self.assertIn(name, self.messages[0])
        self.assertIn(reason, self.messages[0])
        self.assertEqual(self.objects(), [self.texts["file_not_opened"]])
        self.assertFalse(self.window.btnSaveMatrix.isEnabled())

    def test_unreadable_files(self):
        """FR-20, FR-22, TC-03"""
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
        """NFR-02"""
        self.write("good.xml")
        self.open_vehicle(b"", "bad.xml")
        self.select(self.window.listWidget, "good.xml")
        self.assertEqual(len(self.objects()), 5)

    def test_damaged_file_with_backup(self):
        """FR-21, FR-50"""
        self.write("bad.xml.bak1")
        path = self.open_vehicle(b"<v", "bad.xml")
        self.assertIn(self.texts["open_failed_hint"], self.messages[0])
        self.window.btnRestoreBackup.click()
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(len(self.objects()), 5)

    def test_deleted_file(self):
        """FR-20, FR-50"""
        self.write("bad.xml.bak1")
        path = self.write("bad.xml")
        self.open_folder()
        path.unlink()
        self.select(self.window.listWidget, "bad.xml")
        self.assert_reason(self.texts["reason_no_file"])
        self.window.btnRestoreBackup.click()
        self.assertEqual(path.read_bytes(), VEHICLE)


class SaveTest(WindowTestCase):
    def test_no_changes(self):
        """FR-35, TC-04"""
        for target in ("wheel", "door", "lua"):
            with self.subTest(target=target):
                path = self.open_vehicle(target=target)
                self.save()
                self.assertEqual(path.read_bytes(), VEHICLE)
                self.assertEqual(self.backups(), [])
                self.assertEqual(self.notice(), self.texts["save_no_changes"])

    def test_changes_only_edited_value(self):
        """FR-28, FR-30, FR-36, TC-05, TC-06: длинное число рядом тоже остаётся целым"""
        path = self.open_vehicle(target="wheel")
        self.save(matrix={0: "1,5"})
        self.assertEqual(path.read_bytes(), VEHICLE.replace(b'r="1,0,0,0,-4', b'r="1.5,0,0,0,-4'))
        self.assertEqual(self.notice(), self.texts["save_ok"])
        self.assertEqual(self.messages, [])

    def test_wheel_parameters(self):
        """FR-31, FR-37"""
        path = self.open_vehicle(target="wheel")
        self.save(wheel={0: "2,75", 1: ""})
        expected = VEHICLE.replace(b"wheel_size='2'", b'wheel_size="2.75"')
        self.assertEqual(path.read_bytes(), expected.replace(b' stiffness_factor="0.5"', b""))

    def test_object_without_matrix(self):
        """FR-23, FR-37, TC-08"""
        path = self.open_vehicle(target="door")
        self.save(matrix={0: "3", 8: "3"})
        self.assertEqual(
            path.read_bytes(), VEHICLE.replace(b'<o sc="1"/>', b'<o sc="1" r="3,0,0,0,1,0,0,0,3"/>')
        )
        before = self.objects()
        self.window.on_file_selected(self.window.listWidget.item(0))
        self.assertEqual(self.objects(), before, "после правки появился лишний объект")

    def test_empty_matrix_field_means_zero(self):
        """FR-31"""
        path = self.open_vehicle(target="door")
        self.save(matrix={0: ""})
        self.assertIn(b'r="0,0,0,0,1,0,0,0,1"', path.read_bytes())

    def test_invalid_values(self):
        """FR-32, FR-33, TC-07"""
        path = self.open_vehicle(target="wheel")
        with self.assertLogs(level="ERROR"):
            self.save(matrix={1: "abc"}, wheel={0: "x"})

        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertEqual(self.backups(), [])
        self.assertIn(self.texts["field_matrix"].format(2), self.messages[0])
        self.assertIn(self.texts["param_wheel_size"], self.messages[0])
        self.assertNotIn(self.texts["param_stiffness"], self.messages[0])
        self.assertIsNone(self.notice())

        field = self.window.lineEditM2
        self.assertEqual(field.property("invalid"), "true")
        field.setText("1")
        self.assertEqual(field.property("invalid"), "false")

    def test_second_save(self):
        """FR-35, FR-41"""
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
        """FR-39: файл цел, а неудачная правка не попадает в следующее сохранение"""
        path = self.open_vehicle(target="wheel")
        with mock.patch.object(os, "fsync", side_effect=NO_SPACE), self.assertLogs(level="ERROR"):
            self.save(matrix={0: "9"})
        self.assertEqual(path.read_bytes(), VEHICLE)
        self.assertFalse((self.folder / "ship.xml.tmp").exists())
        self.assertIn(self.texts["reason_no_space"], self.messages[0])
        self.assertIn(self.texts["save_failed_hint"], self.messages[0])
        self.assertEqual(self.matrix()[0], "9")

        self.select(self.window.listWidget_2, "door")
        self.save(matrix={0: "3"})
        self.assertIn(b'r="1,0,0,0,-4.37E-08', path.read_bytes())
        self.assertIn(b'r="3,0,0', path.read_bytes())

    def test_deleted_file(self):
        """FR-40"""
        path = self.open_vehicle(target="wheel")
        path.unlink()
        self.save(matrix={0: "2"})
        self.assertFalse(path.exists())
        self.assertIn(self.texts["reason_no_file"], self.messages[0])

    def test_notice_disappears(self):
        """FR-56"""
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
        """FR-42, FR-47, FR-48, TC-10"""
        for value in "23456":
            self.save(matrix={0: value})
        self.assertEqual(self.backups(), ["bak1", "bak2", "bak3"])
        self.assertEqual([self.version(self.folder / f"ship.xml.bak{i}") for i in (1, 2, 3)], ["5", "4", "3"])

        restored = []
        for _ in range(3):
            self.window.btnRestoreBackup.click()
            restored.append(self.version())
        self.assertEqual(restored, ["5", "4", "3"])
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.notice(), self.texts["restore_ok"])
        self.assertFalse(self.window.btnSaveMatrix.isEnabled())

        self.window.btnRestoreBackup.click()
        self.assertEqual(self.messages, [self.texts["no_backups_text"]])

    def test_lowered_limit(self):
        """FR-42: лишние бэкапы удаляются, чужие остаются"""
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
        """FR-46"""
        self.window.autosave_enabled = False
        self.save(matrix={0: "2"})
        self.assertEqual(self.version(), "2")
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.messages, [])

    def test_failed_backup(self):
        """FR-43, FR-45, TC-11"""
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
        """FR-44"""
        self.save(matrix={0: "2"})
        with mock.patch.object(os, "fsync", side_effect=NO_SPACE):
            for _ in range(5):
                self.save(matrix={0: "3"})
        self.assertEqual(self.backups(), ["bak1", "bak2"])
        self.assertEqual([self.version(self.folder / f"ship.xml.bak{i}") for i in (1, 2)], ["2", "1"])

    def test_restore_without_vehicle(self):
        """FR-51"""
        window = self.window = self.create_window()
        window.btnRestoreBackup.click()
        self.assertEqual(self.messages, [self.texts["no_file_selected_text"]])

    @unittest.skipUnless(os.name == "nt", "так ведёт себя только Windows")
    def test_restore_of_busy_file(self):
        """FR-51"""
        self.save(matrix={0: "2"})
        with open(self.path, "rb"):
            self.window.btnRestoreBackup.click()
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
        self.use_settings(lambda dialog: self.press(dialog, "settings_clear_backups"))

    def names(self):
        return {path.name for path in self.folder.iterdir()}

    def test_refusal(self):
        """FR-54, TC-13"""
        self.open_folder()
        before = self.names()
        self.clear()
        self.assertEqual(self.names(), before)
        question = self.texts["clear_backups_text"].format(folder=self.folder, count=2)
        self.assertEqual(self.messages, [question])

    def test_consent(self):
        """FR-52, FR-55, TC-13"""
        self.open_folder()
        self.accept_question = True
        self.clear()
        self.assertEqual(self.names(), {"ship.xml", "note.txt.bak1", "ship.xml.bak", "sub"})
        self.assertTrue((self.folder / "sub" / "deep.xml.bak1").exists())
        self.assertEqual(self.notice(), self.texts["backups_deleted"].format(2))

    def test_nothing_to_delete(self):
        """FR-53"""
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
        """FR-01"""
        empty = QSettings(str(self.temp / "empty.ini"), QSettings.IniFormat)
        self.assertEqual(self.state(self.create_window(empty)), ("en", "gradient", True, 3, 1))

    def test_survive_restart(self):
        """FR-03, TC-14"""
        for values in (("de", "white", False, 10, 4), ("zh_TW", "gradient", True, 3, 1)):
            with self.subTest(values=values):
                self.change(values, "settings_save")
                self.assertEqual(self.state(), values)
                self.assertEqual(self.after_restart(), values)

    def test_cancel(self):
        """FR-03"""
        before = self.state()
        self.change(("de", "white", False, 10, 4), "settings_cancel")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.after_restart(), before)

    def test_damaged_values(self):
        """FR-01"""
        for key, value in {"language": "xx", "background": "pink", "autosave_enabled": "maybe",
                           "backup_count": 99, "log_retention_weeks": "abc"}.items():
            self.settings.setValue(key, value)
        self.settings.sync()
        self.assertEqual(self.after_restart(), ("en", "gradient", True, 10, 1))

    def test_clear_logs(self):
        """FR-04, FR-68, FR-69: очищает журналы и сохраняет остальные настройки"""
        self.logs.mkdir()
        (self.logs / "app_2026-01-01.log").touch()
        (self.logs / "notes.txt").touch()
        values = ("fr", "white", False, 5, 2)
        self.change(values, "settings_clear_logs")
        today = time.strftime("app_%Y-%m-%d.log")
        self.assertEqual({path.name for path in self.logs.iterdir()}, {"notes.txt", today})
        self.assertEqual(self.after_restart(), values)


class LanguageTest(WindowTestCase):
    def test_switch_updates_everything_shown(self):
        """FR-60, TC-15"""
        self.open_vehicle(target="wheel")
        self.window.lineEditM1.setText("7")
        for code, texts in TEXTS.items():
            with self.subTest(language=code):
                self.window.current_lang = code
                self.window.apply_language()
                self.assertEqual(self.window.btnSaveMatrix.text(), texts["savematrix_btn"])
                self.assertEqual(self.window.labelAdd1.text(), texts["param_wheel_size"])
                self.assertEqual(self.objects()[-1], texts["unnamed_object_no_coords"])
                self.assertEqual(self.window.fileCount.text(), texts["file_count"].format(1))
        self.assertEqual(self.matrix()[0], "7")
        self.assertEqual(self.window.listWidget_2.currentItem().text(), "wheel")

    def test_service_rows(self):
        """FR-60"""
        self.open_vehicle(b"<v/>")
        self.window.current_lang = "ja"
        self.window.apply_language()
        self.assertEqual(self.objects(), [TEXTS["ja"]["no_objects"]])


class SpeedTest(WindowTestCase):
    def test_open_big_vehicle(self):
        """NFR-03: 6 МБ не дольше 3 секунд"""
        wheel = f'<c d="wheel"><o sc="1" r="{IDENTITY}"><vp x="-1"/><logic_slots><slot/><slot/></logic_slots></o></c>'
        data = vehicle(*[wheel] * (6_000_000 // len(wheel)))
        self.write("big.xml", data)
        self.open_folder()
        self.window.tabWidget.setCurrentWidget(self.window.editTab)
        self.window.show()
        start = time.perf_counter()
        self.select(self.window.listWidget, "big.xml")
        app.processEvents()
        self.assertLess(time.perf_counter() - start, 3)

    def test_filter_many_files(self):
        """NFR-05: 3000 построек не дольше 0,5 секунды"""
        for number in range(3000):
            self.window.listWidget.addItem(f"vehicle {number % 700} v{number}.xml")
        start = time.perf_counter()
        self.window.chkRemoveSimilar.setChecked(True)
        self.assertLess(time.perf_counter() - start, 0.5)


if __name__ == "__main__":
    unittest.main()
