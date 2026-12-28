"""Повторяемый замер CPU и Vulkan на временных копиях XML."""

import argparse
import os
import sys
from statistics import median
from time import perf_counter

if "--vulkan" in sys.argv and os.name == "nt":
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from common import ROOT, TEXTS, WindowTestCase, app
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap

from rendering import depth_buffer
from rendering.scene import _prepare_scene
from core.preferences import QUALITY_MODES


EXAMPLES = ("firetruck.xml", "Agusta Westland AW101.xml", "korable Coast Guard.xml", "korable.xml")


def measure(operation, count):
    elapsed = []
    for _ in range(count):
        start = perf_counter()
        operation()
        elapsed.append((perf_counter() - start) * 1000)
    return median(elapsed)


def compare_quality(view, frames, vulkan):
    """Измеряет полный цикл виджета, включая кеш кадра и расширенную статистику."""
    for stats in (False, True):
        view.diagnostics = stats
        for mode in (("high",) if vulkan else QUALITY_MODES):
            view.configure(mode, 100)
            view.reset_camera()
            view.grab()
            start = perf_counter()
            for _ in range(frames):
                view.azimuth += 0.012
                view._camera_moved()
                view.grab()
            elapsed = perf_counter() - start
            if vulkan != view._gpu_live:
                raise RuntimeError("Выбранный способ рендеринга недоступен")
            state = "вкл" if stats else "выкл"
            quality = TEXTS["ru"]["quality_" + mode]
            print(f"  Качество — {quality:18}   статистика {state:4}   среднее {elapsed*1000/frames:.2f} мс"
                  f"   {frames/elapsed:.1f} кадров/с", flush=True)


def benchmark(path, frames, vulkan, compare=False):
    case = WindowTestCase()
    try:
        case.setUp()
        window = case.window
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.visualization.viewer.renderer = "vulkan" if vulkan else "cpu"
        window.show()
        app.processEvents()
        copy = case.open_vehicle(path.read_bytes(), name=path.name)
        window.btnVis.click()
        case.wait_tasks()
        view = window.visualization.viewer
        if not view.blocks:
            raise ValueError(f"Нет компонентов в {path.name}")
        view.configure("auto", 100)
        view.reset_camera()
        app.processEvents()
        scene = measure(lambda: _prepare_scene(window.current_tree.getroot(), gpu=vulkan), 3)
        print(f"  Объектов — {len(view.blocks)} · область просмотра {view.width()}×{view.height()} "
              f"· масштаб экрана ×{view.devicePixelRatioF():g} · подготовка сцены {scene:.1f} мс", flush=True)
        if compare:
            compare_quality(view, frames, vulkan)
            return
        image = QPixmap(view.size() * view.devicePixelRatioF())
        image.setDevicePixelRatio(view.devicePixelRatioF())

        def paint(moving=True):
            view.azimuth += 0.03
            with QPainter(image) as painter:
                view._draw_model(painter, view._projection(), moving=moving)
            if vulkan != view._gpu_live:
                raise RuntimeError("Выбранный способ рендеринга недоступен")

        for zoom in (1, 4):
            view.reset_camera()
            view.zoom = zoom
            paint()
            moving = measure(paint, frames)
            detailed = measure(lambda: paint(False), frames)
            view._quality_timer.stop()
            view.grab()
            cached = measure(view.grab, frames)
            print(f"  Масштаб ×{zoom}   в движении {moving:.1f} мс   после остановки {detailed:.1f} мс"
                  f"   из кеша {cached:.1f} мс", flush=True)
    finally:
        case.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Медиана времени кадра на копиях XML из tests/vehicles")
    parser.add_argument("files", nargs="*", default=EXAMPLES, help="Имена файлов с расширением .xml")
    parser.add_argument("--frames", type=int, default=5, help="Число кадров в каждой серии")
    parser.add_argument("--vulkan", action="store_true", help="Вместо CPU измерять Vulkan")
    parser.add_argument("--compare-quality", action="store_true",
                        help="Измерить три режима CPU или фиксированное высокое качество Vulkan "
                             "с расширенной статистикой и без неё")
    args = parser.parse_args()
    if args.frames < 1:
        parser.error("Число кадров должно быть положительным")
    engine = "Vulkan" if args.vulkan else "CPU (C)" if depth_buffer._accelerator else "CPU (Python)"
    print(f"Отрисовка · {engine} · кадров в серии — {args.frames}")
    print("Сравнение режимов при вращении камеры. Чем выше число кадров в секунду, тем лучше."
          if args.compare_quality else "Медианное время кадра. Чем меньше время, тем быстрее отрисовка.")
    for number, filename in enumerate(args.files, 1):
        print(f"\n[{number}/{len(args.files)}] Замер — {filename}", flush=True)
        try:
            benchmark(ROOT / "tests" / "vehicles" / filename, args.frames, args.vulkan, args.compare_quality)
        except Exception as exc:
            print(f"ОШИБКА замера — {filename} · {type(exc).__name__} · {exc}", flush=True)
            raise
    print(f"\nЗамеры завершены. Обработано файлов — {len(args.files)}.")
