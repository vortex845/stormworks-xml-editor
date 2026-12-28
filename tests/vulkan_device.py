"""Проверки с реальным устройством. Qt в основном процессе использует offscreen."""

import os
import sys
from unittest.mock import patch
from xml.etree.ElementTree import fromstring

# При запуске файла напрямую платформа тоже должна поддерживать QRhi.
if __name__ == "__main__":
    if sys.platform == "win32":
        os.environ["QT_QPA_PLATFORM"] = "windows"
    elif sys.platform.startswith("linux") and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        os.environ.pop("QT_QPA_PLATFORM", None)
    else:
        print("Нет поддерживаемой оконной системы для проверки Vulkan")
        sys.exit(77)

from audit_render import check_quality, check_signs
from rendering.scene import _prepare_scene
from rendering.vehicle_view import VehicleView
from rendering.vulkan_view import VulkanView
from PySide6.QtGui import QShader


def check_frames(gpu):
    """Проверяем чтение кадра, инвалидирование карты выбора и смену сцены на одном устройстве."""
    view = VehicleView(None)
    view.resize(360, 300)
    view.selected = -1
    view.renderer = "cpu"
    scene = _prepare_scene(fromstring('<vehicle><c><o bc="ff0000"/></c></vehicle>'), gpu=True)
    view.set_scene(scene)
    projection = view._projection()
    point = projection[0]
    image = gpu.draw(scene.gpu, view, projection)
    assert not image.isNull(), "Пустой кадр первого блока"
    before = gpu.cache_bytes()
    camera = gpu.camera
    assert gpu.pick(point) == 0, "Центр куба не выбран"
    ids = gpu.id_image()
    assert gpu.id_image() is ids and gpu.camera == camera, "Повторное чтение изменило карту или камеру"
    assert gpu.cache_bytes() == before + ids.sizeInBytes(), "Неверный размер кеша карты"
    assert gpu.count_visible() == 1, "На карте должен быть один куб"

    view.selected = 0
    highlighted = gpu.draw(scene.gpu, view, projection)
    assert highlighted != image, "Выбранный куб не подсвечен"
    assert gpu.ids is None and gpu.cache_bytes() == before, "Новый кадр сохранил устаревшую карту"
    assert gpu.pick(point) == 0, "Подсветка заменила номер объекта"
    assert gpu.id_image() is not ids, "После перерисовки осталась прежняя карта"

    window = _prepare_scene(fromstring('<vehicle><c d="window_1x1"><o/></c></vehicle>'), gpu=True)
    view.set_scene(window)
    view.selected = -1
    view.resize(433, 357)
    projection = view._projection()
    frame = gpu.draw(window.gpu, view, projection)
    assert frame.size() != image.size(), "Размер кадра не обновился"
    assert gpu.pick(projection[0]) == 0, "Щелчок по стеклу пропущен"
    assert gpu.scene is window.gpu and gpu.count_visible() == 1, "Не загружена новая сцена"
    gpu.releaseResources()
    assert not gpu.resources and not gpu._aa_resources and gpu.ids is None, "Ресурсы не освобождены"
    assert not gpu.draw(window.gpu, view, projection).isNull(), "Не удалось заново загрузить сцену"


def check_invalid_shader(gpu):
    """Повреждённый шейдер должен прервать сборку до создания конвейера."""
    with patch("rendering.vulkan_view.QShader") as shader:
        shader.fromSerialized.return_value = QShader()
        gpu.initialize(None)
    assert gpu.failure == "Invalid shader vert", gpu.failure
    assert gpu.resources, "Проверка должна дойти до чтения шейдера"


if __name__ == "__main__":
    gpu = VulkanView()
    try:
        try:
            check_quality(gpu)
        except RuntimeError as error:
            if str(error) != "Vulkan initialization failed" or gpu.resources:
                raise
            print("Qt не удалось инициализировать Vulkan на этом устройстве")
            sys.exit(77)
        check_frames(gpu)
        check_signs(gpu)
        check_invalid_shader(gpu)
    finally:
        gpu.releaseResources()
        gpu.close()
