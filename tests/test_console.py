"""Проверки отчётов без вывода пробных ошибок в консоль."""

from io import StringIO
import unittest

from run_tests import ProgressRunner, run_file


class ConsoleTest(unittest.TestCase):
    def report(self, case, verbose=False):
        stream = StringIO()
        suite = unittest.TestLoader().loadTestsFromTestCase(case)
        result = ProgressRunner(stream=stream, verbosity=2 if verbose else 1).run(suite)
        return result, stream.getvalue()

    def test_progress(self):
        """Отчёт показывает цель, число вариантов, измерение и остаток без анимации в файле"""
        class Sample(unittest.TestCase):
            def test_example(self):
                """Поиск работает на обоих языках (FR-19)"""
                for lang in ("ru", "en"):
                    with self.subTest(lang=lang):
                        self.assertTrue(lang)
                self.measurement = "Время поиска — 2 мс"

        result, text = self.report(Sample)
        self.assertTrue(result.wasSuccessful())
        for part in ("[1/1] Поиск работает", "ПРОЙДЕН", "вариантов — 2", "осталось 0",
                     "Время поиска — 2 мс", "Пройдено — 1"):
            self.assertIn(part, text)
        for part in ("\r", "test_example", "FR-19"):
            self.assertNotIn(part, text)
        _, verbose = self.report(Sample, verbose=True)
        self.assertIn("Sample.test_example", verbose)
        self.assertIn("FR-19", verbose)

    def test_failed_variants(self):
        """Для каждого сбоя видны параметры и строка кода, для теста дана команда повтора"""
        class Sample(unittest.TestCase):
            def test_example(self):
                for size in (1, 2, 3):
                    with self.subTest(size=size):
                        self.assertEqual(size, 1)

        result, text = self.report(Sample)
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(len(result.failures), 2)
        for part in ("НЕ ПРОЙДЕН", "(size=2)", "(size=3)", "Значения не совпали", "2 != 1",
                     "test_console.py:", "Не пройдено — 1", "Traceback",
                     "python tests/run_tests.py -p test_console.py -k Sample.test_example"):
            self.assertIn(part, text)

    def test_error_and_skip(self):
        """Исключение и пропуск получают разные статусы с указанием причин"""
        class Sample(unittest.TestCase):
            def test_error(self):
                raise ValueError("Нет имени файла")

            @unittest.skip("Нет данных")
            def test_skipped(self):
                pass

        result, text = self.report(Sample)
        self.assertFalse(result.wasSuccessful())
        for part in ("ОШИБКА", "ValueError — Нет имени файла", "ПРОПУЩЕН", "Нет данных",
                     "Пройдено — 0", "С ошибками — 1", "Пропущено — 1"):
            self.assertIn(part, text)

    def test_partial_skip(self):
        """Пропуск одного варианта не скрывает результат выполненной части теста"""
        class Sample(unittest.TestCase):
            def test_example(self):
                for size in (1, 2):
                    with self.subTest(size=size):
                        if size == 2:
                            self.skipTest("Нет второго образца")

        result, text = self.report(Sample)
        self.assertTrue(result.wasSuccessful())
        self.assertIn("ЧАСТИЧНО ПРОВЕРЕН", text)
        self.assertIn("вариантов — 2, пропущено — 1", text)
        self.assertIn("(size=2)", text)
        self.assertIn("Проверено частично — 1", text)

    def test_fixture_error(self):
        """Сбой подготовки группы виден в итогах, даже когда тесты не начались"""
        class Sample(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                raise RuntimeError("Не удалось открыть папку")

            def test_example(self):
                self.fail("Тест не должен запускаться")

        result, text = self.report(Sample)
        self.assertFalse(result.wasSuccessful())
        self.assertIn("Не удалось открыть папку", text)
        self.assertIn("Не выполнено — 1", text)
        self.assertIn("Подготовка и очистка групп тестов · ошибок — 1", text)

    def test_empty(self):
        """При пустой выборке отчёт предлагает проверить фильтры запуска"""
        _, text = self.report(unittest.TestCase)
        self.assertIn("Тесты не найдены", text)
        self.assertNotIn("Проверки завершены", text)


if __name__ == "__main__":
    run_file()
