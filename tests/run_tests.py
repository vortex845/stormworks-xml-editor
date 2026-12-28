"""Запуск из корня проекта: python tests/run_tests.py [-k часть_имени] [-v]."""

import argparse
from collections import Counter
import itertools
from pathlib import Path
import shutil
import sys
import threading
import time
import traceback
import unittest
import warnings


SECTIONS = {
    "test_background_tasks": "Фоновая загрузка и защита правок",
    "test_code_editor": "Код XML и элементы управления",
    "test_functions": "Файлы, данные XML и журналы",
    "test_locales": "Переводы и языки установщика",
    "test_render_controls": "Отрисовка, настройки и управление",
    "test_vehicle_view": "Геометрия и выбор объектов в 3D",
    "test_window": "Главное окно, настройки и сохранение",
    "test_console": "Отчёт о проверках",
    "test_native_depth": "Нативный буфер глубины на C",
    "test_vulkan_view": "Vulkan, сглаживание и выбор объектов",
}


def describe_error(err):
    """Сохраняем первую строку причины, даже если ниже unittest напечатал длинный diff."""
    kind, error, tb = err
    frames = traceback.extract_tb(tb)
    frame = next((f for f in reversed(frames) if "unittest" not in Path(f.filename).parts), None)
    where = f"{Path(frame.filename).name}:{frame.lineno}" if frame else ""
    reason = str(error).strip().splitlines()
    message = next((line for line in reason if line.strip()), "")
    if isinstance(error, AssertionError):
        if " != " in message:
            message = "Значения не совпали. " + message
        elif message.startswith("False is not true"):
            message = message.replace("False is not true", "Ожидалось True, получено False", 1)
        elif message.startswith("True is not false"):
            message = message.replace("True is not false", "Ожидалось False, получено True", 1)
        elif not message:
            message = "Условие проверки не выполнено"
        if frame and frame.line and len(message) < 120:
            message += f"  ({frame.line})"
    else:
        message = f"{kind.__name__} — {message}" if message else kind.__name__
    if len(message) > 240:
        message = message[:237] + "..."
    return f"{where}  {message}".strip()


class ProgressResult(unittest.TextTestResult):
    def startTestRun(self):
        super().startTestRun()
        self.verbose = self.showAll
        self.dots = self.showAll = False
        self.completed = 0
        self.counts = Counter()
        self.fixture_counts = Counter()
        self.current = None
        self.section = None
        self.stop_animation = threading.Event()
        self.lock = threading.Lock()
        self.thread = None
        self.stream.writeln(f"SW XML Editor   |   Запланировано проверок — {self.total}")
        if self.total and getattr(self.stream, "isatty", lambda: False)():
            self.thread = threading.Thread(target=self.animate, daemon=True)
            self.thread.start()

    def animate(self):
        for frame in itertools.cycle("|/-\\"):
            if self.stop_animation.wait(0.12):
                break
            with self.lock:
                if self.current is not None:
                    elapsed = time.perf_counter() - self.started
                    width = max(1, shutil.get_terminal_size().columns - 1)
                    line = f"  {frame} {self.progress()}   выполняется {elapsed:.1f} с"
                    self.stream.write("\r" + line[:width])
                    self.stream.flush()

    def progress(self):
        width = 16
        done = width * self.completed // max(1, self.total)
        return (f"[{'#' * done}{'-' * (width - done)}] "
                f"{self.completed}/{self.total}   осталось {self.total - self.completed}")

    def startTest(self, test):
        super().startTest(test)
        module = test.__class__.__module__.split(".")[-1]
        if module == "__main__":
            module = Path(sys.argv[0]).stem
        with self.lock:
            if self.section != module:
                self.section = module
                self.stream.writeln(f"\n--- {SECTIONS.get(module, module)} ---")
            self.current = test
            self.started = time.perf_counter()
            self.details = []
            self.variants = 0
            self.skipped_variants = 0
            title = test.shortDescription() or test.id()
            if not self.verbose:
                title = title.partition(" (FR-")[0].partition(" (NFR-")[0]
            self.stream.writeln(f"\n[{self.testsRun}/{self.total}] {title}")
            if self.verbose:
                self.stream.writeln(f"  {test.id()}")
            self.stream.flush()

    def _record(self, test, status, reason):
        if self.current is None:
            # Подготовка и очистка класса или модуля выполняются вне startTest/stopTest.
            self.fixture_counts[status] += 1
            self.stream.writeln(f"\n  {status}  {test}\n  {reason}")
            self.stream.flush()
            return
        if test is not self.current:
            reason = f"{str(test).removeprefix(str(self.current)).strip()}  {reason}"
        self.details.append((status, reason))

    def addError(self, test, err):
        super().addError(test, err)
        self._record(test, "ОШИБКА", describe_error(err))

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._record(test, "НЕ ПРОЙДЕН", describe_error(err))

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        self.variants += 1
        if err is not None:
            status = "НЕ ПРОЙДЕН" if issubclass(err[0], test.failureException) else "ОШИБКА"
            self._record(subtest, status, describe_error(err))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        if self.current is not None and test is not self.current:
            self.variants += 1
            self.skipped_variants += 1
        self._record(test, "ПРОПУЩЕН", reason or "Причина не указана")

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._record(test, "ОЖИДАЕМЫЙ СБОЙ", describe_error(err))

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._record(test, "НЕОЖИДАННЫЙ УСПЕХ", "Проверка прошла, хотя помечена как ожидаемый сбой.")

    def stopTest(self, test):
        seconds = time.perf_counter() - self.started
        with self.lock:
            self.current = None
            self.completed += 1
            if self.thread:
                self.stream.write("\r" + " " * max(1, min(76, shutil.get_terminal_size().columns - 1)) + "\r")
            priorities = ("ОШИБКА", "НЕ ПРОЙДЕН", "НЕОЖИДАННЫЙ УСПЕХ", "ОЖИДАЕМЫЙ СБОЙ", "ПРОПУЩЕН")
            statuses = {status for status, _ in self.details}
            status = next((s for s in priorities if s in statuses), "ПРОЙДЕН")
            if status == "ПРОПУЩЕН" and 0 < self.skipped_variants < self.variants:
                status = "ЧАСТИЧНО ПРОВЕРЕН"
            self.counts[status] += 1
            variants = f"   вариантов — {self.variants}" if self.variants else ""
            if self.skipped_variants:
                variants += f", пропущено — {self.skipped_variants}"
            duration = "< 1 мс" if seconds < 0.001 else f"{seconds:.3f} с"
            self.stream.writeln(f"  {status}   {duration}{variants}   {self.progress()}")
            if getattr(test, "measurement", None):
                self.stream.writeln(f"  {test.measurement}")
            for outcome, reason in self.details:
                label = outcome if len(statuses) > 1 else "Причина"
                self.stream.writeln(f"  {label} — {reason}")
            if status in priorities[:3]:
                name = ".".join(test.id().split(".")[-2:])
                self.stream.writeln(f"  Повторить — python tests/run_tests.py -p {self.section}.py -k {name}")
            self.stream.flush()
        super().stopTest(test)

    def stopTestRun(self):
        self.stop_animation.set()
        if self.thread:
            self.thread.join()
        super().stopTestRun()

    def summary(self, elapsed):
        if not self.total:
            self.stream.writeln("\nТесты не найдены. Проверьте маску файла (-p) и часть имени (-k).")
        else:
            title = "Проверки завершены" if self.wasSuccessful() else "Обнаружены проблемы"
            self.stream.writeln(f"\n{title} за {elapsed:.2f} с. Выполнено {self.completed} из {self.total}.")
            self.stream.writeln(f"Пройдено — {self.counts['ПРОЙДЕН']}   "
                                f"Не пройдено — {self.counts['НЕ ПРОЙДЕН']}   С ошибками — {self.counts['ОШИБКА']}   "
                                f"Пропущено — {self.counts['ПРОПУЩЕН']}")
            if self.completed < self.total:
                self.stream.writeln(f"Не выполнено — {self.total - self.completed}")
            if self.counts["ЧАСТИЧНО ПРОВЕРЕН"]:
                self.stream.writeln(f"Проверено частично — {self.counts['ЧАСТИЧНО ПРОВЕРЕН']}")
            if self.fixture_counts:
                self.stream.writeln(f"Подготовка и очистка групп тестов · ошибок — {self.fixture_counts['ОШИБКА']} "
                                    f"· пропусков — {self.fixture_counts['ПРОПУЩЕН']}")
            if self.expectedFailures or self.unexpectedSuccesses:
                self.stream.writeln(f"Ожидаемых сбоев — {len(self.expectedFailures)}   "
                                    f"Неожиданных успехов — {len(self.unexpectedSuccesses)}")
        self.stream.flush()


class ProgressRunner(unittest.TextTestRunner):
    resultclass = ProgressResult

    def __init__(self, stream=None, **options):
        super().__init__(stream=sys.stdout if stream is None else stream, **options)

    def run(self, test):
        result = self._makeResult()
        unittest.registerResult(result)
        result.total = test.countTestCases()
        result.failfast, result.buffer, result.tb_locals = self.failfast, self.buffer, self.tb_locals
        started = time.perf_counter()
        with warnings.catch_warnings():
            if self.warnings:
                warnings.simplefilter(self.warnings)
            result.startTestRun()
            try:
                test(result)
            finally:
                result.stopTestRun()
        if result.errors or result.failures:
            self.stream.writeln("\nПодробности для отладки")
            result.printErrorList("ОШИБКА", result.errors)
            result.printErrorList("НЕ ПРОЙДЕН", result.failures)
        if getattr(self, "durations", None) is not None:
            self._printDurations(result)
        result.summary(time.perf_counter() - started)
        return result


def run_file():
    unittest.main(testRunner=ProgressRunner)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Тесты SW XML Editor")
    parser.add_argument("-k", action="append", default=[], help="часть имени теста")
    parser.add_argument("-p", default="test_*.py", help="маска имени файла")
    parser.add_argument("-v", "--verbose", action="store_true", help="выводить также имена тестов в коде")
    args = parser.parse_args()
    loader = unittest.TestLoader()
    if args.k:
        loader.testNamePatterns = [f"*{part}*" for part in args.k]
    suite = loader.discover(str(Path(__file__).resolve().parent), pattern=args.p)
    result = ProgressRunner(verbosity=2 if args.verbose else 1).run(suite)
    sys.exit(not result.wasSuccessful() or not result.total)
