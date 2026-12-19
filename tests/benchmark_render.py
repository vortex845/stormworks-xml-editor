"""Повторяемый замер CPU и Vulkan на временных копиях XML."""

import argparse
import os
import sys
from statistics import median
from time import perf_counter

if "--vulkan" in sys.argv and os.name == "nt":
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from common import ROOT, WindowTestCase, app
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap

from rendering import depth_buffer
from rendering.scene import _prepare_scene


EXAMPLES = ("firetruck.xml", "Agusta Westland AW101.xml", "korable Coast Guard.xml", "korable.xml")


def measure(operation, count):
    elapsed = []
    for _ in range(count):
        start = perf_counter()
        operation()
        elapsed.append((perf_counter() - start) * 1000)
    return median(elapsed)


def benchmark(path, frames, vulkan):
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
        print(f"\n{copy.name} · {len(view.blocks)} объектов · {view.width()}×{view.height()} "
              f"· DPR {view.devicePixelRatioF():g} · подготовка сцены {scene:.1f} мс", flush=True)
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
            print(f"  ×{zoom}   движение {moving:.1f} мс   после остановки {detailed:.1f} мс"
                  f"   из кеша {cached:.1f} мс", flush=True)
    finally:
        case.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Медиана времени кадра на копиях XML из tests/vehicles")
    parser.add_argument("files", nargs="*", default=EXAMPLES, help="Имена файлов с расширением .xml")
    parser.add_argument("--frames", type=int, default=5, help="Число кадров в каждой серии")
    parser.add_argument("--vulkan", action="store_true", help="Вместо CPU измерять Vulkan")
    args = parser.parse_args()
    if args.frames < 1:
        parser.error("Число кадров должно быть положительным")
    engine = "Vulkan" if args.vulkan else "нативный" if depth_buffer._accelerator else "Python"
    print(f"Расчёт глубины · {engine} · по {args.frames} кадров в серии")
    for filename in args.files:
        benchmark(ROOT / "tests" / "vehicles" / filename, args.frames, args.vulkan)
