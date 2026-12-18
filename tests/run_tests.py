"""Запуск из корня проекта: python tests/run_tests.py [-k часть_имени]."""

import argparse
import itertools
from pathlib import Path
import sys
import threading
import time
import unittest


class ProgressResult(unittest.TextTestResult):
    def startTestRun(self):
        super().startTestRun()
        self.completed = 0
        self.current = ""
        self.stop_animation = threading.Event()
        self.lock = threading.Lock()
        self.thread = None
        if self.stream.isatty():
            self.thread = threading.Thread(target=self.animate, daemon=True)
            self.thread.start()

    def animate(self):
        for frame in itertools.cycle("|/-\\"):
            if self.stop_animation.wait(0.12):
                break
            with self.lock:
                if self.current:
                    self.stream.write("\r" + self.progress(frame) + " " + self.current[:35])
                    self.stream.flush()

    def progress(self, frame):
        width = 18
        done = width * self.completed // max(1, self.total)
        return (f"{frame} [{'#' * done}{'-' * (width - done)}] "
                f"{self.completed}/{self.total}  осталось {self.total - self.completed}")

    def startTest(self, test):
        super().startTest(test)
        self.started = time.perf_counter()
        self.before = tuple(map(len, (self.failures, self.errors, self.skipped,
                                      self.expectedFailures, self.unexpectedSuccesses)))
        with self.lock:
            self.current = test.id()
            self.stream.writeln(f"\n> {test.id()}")
            if test.shortDescription():
                self.stream.writeln("  " + test.shortDescription())
            self.stream.flush()

    def stopTest(self, test):
        with self.lock:
            self.current = ""
            if self.thread:
                self.stream.write("\r" + " " * 96 + "\r")
            self.completed += 1
            status = "ПРОЙДЕН"
            reasons = []
            for name, records, count in zip(
                    ("СБОЙ", "ОШИБКА", "ПРОПУЩЕН", "ОЖИДАЕМЫЙ СБОЙ", "НЕОЖИДАННЫЙ УСПЕХ"),
                    (self.failures, self.errors, self.skipped, self.expectedFailures,
                     self.unexpectedSuccesses), self.before):
                for entry in records[count:]:
                    if status == "ПРОЙДЕН":
                        status = name
                    if isinstance(entry, tuple):
                        part, message = entry
                        reasons.append(f"{part} — {message.strip().splitlines()[-1] if message.strip() else name}")
            seconds = time.perf_counter() - self.started
            self.stream.writeln(f"{self.progress(' ')}  {status}  {seconds:.2f} с")
            for reason in reasons:
                self.stream.writeln("  " + reason)
            self.stream.flush()
        super().stopTest(test)

    def stopTestRun(self):
        self.stop_animation.set()
        if self.thread:
            self.thread.join()
        self.stream.writeln(f"\nЗавершено {self.completed}/{self.total}. Сбоев {len(self.failures)}, "
                            f"ошибок {len(self.errors)}, пропущено {len(self.skipped)}.")
        super().stopTestRun()


class ProgressRunner(unittest.TextTestRunner):
    resultclass = ProgressResult

    def run(self, test):
        self.total = test.countTestCases()
        return super().run(test)

    def _makeResult(self):
        result = super()._makeResult()
        result.total = self.total
        result.dots = result.showAll = False
        return result


def run_file():
    unittest.main(testRunner=ProgressRunner)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Тесты SW XML Editor")
    parser.add_argument("-k", action="append", default=[], help="часть имени теста")
    parser.add_argument("-p", default="test_*.py", help="маска имени файла")
    args = parser.parse_args()
    loader = unittest.TestLoader()
    if args.k:
        loader.testNamePatterns = [f"*{part}*" for part in args.k]
    suite = loader.discover(str(Path(__file__).resolve().parent), pattern=args.p)
    result = ProgressRunner(stream=sys.stdout).run(suite)
    sys.exit(not result.wasSuccessful())
