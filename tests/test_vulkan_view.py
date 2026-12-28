"""Подготовка данных GPU, жизненный цикл QRhi и проверка устройства в отдельном процессе."""

import os
from struct import pack, unpack
import subprocess
import sys
from unittest import TestCase
from unittest.mock import Mock, call, patch
from xml.etree.ElementTree import fromstring

from common import ROOT, app
from PySide6.QtCore import QPointF, QSize, Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QColor, QImage, QRhi

from rendering import vulkan_view as vk
from rendering.projection import IDENTITY
from rendering.scene import _prepare_scene


class GpuSceneTest(TestCase):
    def test_instance_markers(self):
        """Блоки, сжатые до точки или линии, сохраняют координаты и отдельные маркеры выбора"""
        zero = (0, 0, 0)
        self.assertEqual(vk._instance_shape(vk._CUBE, (zero,) * 3), (vk._DOT, zero, (zero,) * 3))
        for vector in ((2, -4, 0), (0, 0, -1)):
            with self.subTest(axis=vector):
                matrix = (vector, tuple(-2 * a for a in vector), zero)
                mesh, start, axes = vk._instance_shape(vk._CUBE, matrix)
                self.assertIs(mesh, vk._LINE)
                ends = {start, tuple(a + b for a, b in zip(start, axes[0]))}
                self.assertEqual(ends, {tuple(k * a for a in vector) for k in (-1.5, 1.5)})
        self.assertIs(vk._instance_shape(vk._CUBE, IDENTITY)[0], vk._CUBE)

    def test_draw_groups(self):
        """Одинаковые кубы используют одну сетку, номера сохраняют порядок XML, стекло рисуется последним"""
        scene = _prepare_scene(fromstring(
            '<vehicle><c><o/></c><c d="window_1x1"><o/></c><c><o><vp x="3"/></o></c>'
            '<c d="sign_na"><o/></c><c d="wheel_advanced_3_sus"><o/></c>'
            '<c><o r="0,0,0,0,0,0,0,0,0"/></c><c><o r="1,0,0,0,0,0,0,0,0"/></c></vehicle>'))
        gpu = vk.GpuScene(scene.blocks, lambda matrix: matrix)
        self.assertEqual([item[0] for item in gpu.draws], [False] * 6 + [True])
        self.assertEqual(gpu.draws[0][-1], 2)
        self.assertEqual(gpu.draws[1][2], gpu.draws[-1][2])
        self.assertEqual(len(gpu.instances), 7 * vk._INSTANCE_BYTES)
        floats = memoryview(gpu.instances).cast("f")
        self.assertEqual(list(floats[3::19]), [1, 3, 2, 4, 5, 6, 7])
        self.assertEqual(list(floats[19:22]), [3, 0, 0])
        for _, start, offset, count, copies in gpu.draws:
            self.assertEqual(count % 3, 0)
            self.assertLessEqual(start + count * vk._VERTEX_BYTES, len(gpu.vertices))
            self.assertLessEqual(offset + copies * vk._INSTANCE_BYTES, len(gpu.instances))

    def test_atlas(self):
        """Три рисунка занимают разные плитки, свободная область и пустая текстура остаются белыми"""
        blank, positions = vk._sign_atlas({})
        self.assertEqual((blank.size(), positions, blank.pixelColor(0, 0)), (QSize(1, 1), {}, QColor(Qt.white)))
        images = {}
        for key in ("red", "blue", "green"):
            images[key] = QImage(9, 9, QImage.Format_RGBA8888)
            images[key].fill(QColor(key))
        atlas, positions = vk._sign_atlas(images)
        self.assertEqual(atlas.size(), QSize(18, 18))
        self.assertEqual(positions, {"red": (0, 0, 0), "blue": (9, 0, 0), "green": (0, 9, 0)})
        for key, (x, y, _) in positions.items():
            self.assertEqual(atlas.pixelColor(x + 8, y + 8), QColor(key))
        self.assertEqual(atlas.pixelColor(9, 9), QColor(Qt.white))
        with patch.object(vk, "QImage") as image:
            image.return_value.isNull.return_value = True
            with self.assertRaisesRegex(MemoryError, "sign texture"):
                vk._sign_atlas(images)

    def test_painted_material(self):
        """Утяжелитель получает цвет из XML, метки сохраняют собственный материал"""
        scene = _prepare_scene(fromstring('<vehicle><c d="01_block_weight"><o bc="ff0000"/></c></vehicle>'))
        gpu = vk.GpuScene(scene.blocks, lambda matrix: matrix)
        self.assertEqual(set(memoryview(gpu.vertices).cast("f")[9::13]), {-1, 1})
        self.assertEqual(list(memoryview(gpu.instances).cast("f")[13:16]), [1, 0, 0])


class VulkanViewTest(TestCase):
    def setUp(self):
        # Без экрана Qt предупреждает уже в конструкторе QRhiWidget. В этих
        # тестах команды устройства подменены, реальный кадр проверяется отдельно.
        messages = []
        previous = qInstallMessageHandler(lambda kind, _, text: messages.append((kind, text)))
        try:
            self.gpu = vk.VulkanView()
        finally:
            qInstallMessageHandler(previous)
        self.addCleanup(self.gpu.close)
        self.addCleanup(self.gpu.releaseResources)
        if app.platformName() in ("offscreen", "minimal"):
            expected = (QtMsgType.QtWarningMsg, "QRhiWidget: QRhi is not supported on this platform.")
            messages = [message for message in messages if message != expected]
        self.assertFalse(messages, f"Неожиданные сообщения при создании VulkanView — {messages}")

    def test_pick(self):
        """Карта выбора учитывает масштаб экрана, все три цветовых канала и пустой фон"""
        gpu = self.gpu
        gpu.resize(4, 3)
        gpu.ids = QImage(8, 6, QImage.Format_RGBA8888)
        gpu.ids.fill(Qt.transparent)
        gpu.ids.setPixelColor(6, 4, QColor(5, 3, 2))
        self.assertEqual(gpu.pick(QPointF(3, 2)), 0x020305 - 1)
        for x, y in ((0, 0), (-1, 2), (4, 2), (0, 3)):
            with self.subTest(x=x, y=y):
                self.assertIsNone(gpu.pick(QPointF(x, y)))

    def test_camera_restored(self):
        """При ошибке чтения карты выбора восстанавливаются параметры камеры и режим цвета"""
        gpu = self.gpu
        camera = gpu.camera = pack("16f", *range(16))
        def read():
            self.assertTrue(gpu._id_pass)
            self.assertEqual(unpack("16f", gpu.camera)[12:], (0, -1, 14, 15))
            raise RuntimeError("Не удалось прочитать кадр")

        with patch.object(gpu, "_read", side_effect=read):
            with self.assertRaisesRegex(RuntimeError, "прочитать кадр"):
                gpu.id_image()
        self.assertIs(gpu.camera, camera)
        self.assertIsNone(gpu.ids)
        self.assertFalse(gpu._id_pass)

    def test_read_failure(self):
        """Пустой кадр и отказ Vulkan передают причину вызывающему коду и блокируют команды рисования"""
        gpu = self.gpu
        with patch.object(gpu, "grabFramebuffer", return_value=QImage()):
            with self.assertRaisesRegex(RuntimeError, "Empty Vulkan frame"):
                gpu._read()
            gpu.renderFailed.emit()
            with self.assertRaisesRegex(RuntimeError, "initialization failed"):
                gpu._read()
        cb = Mock()
        gpu.render(cb)
        self.assertFalse(cb.mock_calls)

    def test_show_failure(self):
        """При отказе инициализации окна чтение видеопамяти не начинается"""
        gpu = self.gpu
        view = Mock(extent=(1, 1, 1), center=(0, 0, 0), selected=-1)
        view.size.return_value = QSize(100, 80)
        view.width.return_value, view.height.return_value = 100, 80
        projection = QPointF(50, 40), [QPointF()] * 3, vk.QVector3D(0, 0, 1), 10, None
        with patch.object(gpu, "show", side_effect=gpu._failed), patch.object(gpu, "_read") as read:
            with self.assertRaisesRegex(RuntimeError, "initialization failed"):
                gpu.draw(Mock(), view, projection)
        read.assert_not_called()

    def test_resources(self):
        """Отказ создания ресурса не загрязняет кеш, освобождение идёт в обратном порядке один раз"""
        gpu = self.gpu
        calls = Mock()
        calls.failed.create.return_value = False
        for obj in (None, calls.failed):
            with self.assertRaisesRegex(RuntimeError, "creation failed"):
                gpu._create(obj)
        self.assertFalse(gpu.resources)
        gpu._create(calls.first)
        gpu._create(calls.second)
        gpu._create(calls.color, multisample=True)
        gpu._create(calls.depth, multisample=True)
        calls.reset_mock()
        gpu.releaseResources()
        gpu.releaseResources()
        self.assertEqual(calls.mock_calls, [call.depth.destroy(), call.color.destroy(),
                                            call.second.destroy(), call.first.destroy()])

    def test_wrong_backend(self):
        """При инициализации с другим графическим API создание буферов останавливается"""
        with patch.object(self.gpu, "rhi") as rhi:
            rhi.return_value.backend.return_value = QRhi.Implementation.Null
            self.gpu.initialize(None)
            self.assertEqual(self.gpu.failure, "Vulkan backend unavailable")
            rhi.return_value.newBuffer.assert_not_called()

    def test_msaa_fallback(self):
        """При отказе сглаживания ×4 проверяется ×2, временные ресурсы освобождаются"""
        gpu = self.gpu
        device, texture = Mock(), Mock()
        device.supportedSampleCounts.return_value = [1, 2, 4]
        first, second = Mock(), Mock()
        device.newRenderBuffer.side_effect = [first, None, second, None]
        with patch.object(gpu, "rhi", return_value=device), patch.object(gpu, "colorTexture", return_value=texture):
            with self.assertLogs(level="WARNING") as logs:
                gpu._prepare_msaa()
            self.assertEqual([c.args[2] for c in device.newRenderBuffer.call_args_list], [4, 4, 2, 2])
            self.assertEqual(len(logs.records), 2)
            first.destroy.assert_called_once()
            second.destroy.assert_called_once()
            self.assertFalse(gpu._aa_resources)
            self.assertTrue(gpu._aa_attempted)
            self.assertIsNone(gpu._aa_target)
            device.supportedSampleCounts.return_value = [1]
            device.newRenderBuffer.reset_mock()
            gpu._prepare_msaa()
            device.newRenderBuffer.assert_not_called()

    def test_device_change(self):
        """При смене устройства кадр прерывается до записи команд в старые буферы"""
        gpu, cb = self.gpu, Mock()
        gpu.device = Mock()
        gpu.resources.append(Mock())
        with patch.object(gpu, "rhi", return_value=Mock()):
            gpu.render(cb)
        self.assertEqual(gpu.failure, "QRhi device changed")
        cb.beginPass.assert_not_called()
        cb.endPass.assert_not_called()

    def test_draw_error(self):
        """При ошибке команды рисования начатый проход завершается ровно один раз"""
        gpu, device, target, cb = self.gpu, Mock(), Mock(), Mock()
        gpu.device = device
        gpu.scene = Mock(draws=[(False, 0, 0, 6, 1)])
        gpu._aa_attempted = True
        gpu.vertices, gpu.instances, gpu.uniforms, gpu.bindings, gpu.pipeline = [Mock() for _ in range(5)]
        target.pixelSize.return_value = QSize(300, 100)
        cb.draw.side_effect = RuntimeError("Сбой команды")
        with (patch.object(gpu, "rhi", return_value=device), patch.object(gpu, "_build") as build,
              patch.object(gpu, "renderTarget", return_value=target)):
            gpu.render(cb)
            build.assert_called_once()
        self.assertEqual(gpu.failure, "Сбой команды")
        cb.draw.assert_called_once_with(6, 1)
        cb.endPass.assert_called_once()


class VulkanDeviceTest(TestCase):
    def test_real_device(self):
        """Vulkan рисует кадр, меняет сцену, выбирает стекло и сохраняет цвета 1296 ячеек знаков"""
        env = dict(os.environ, PYTHONUTF8="1")
        cmd = [sys.executable]
        if env.get("SWXML_MEASURE") == "1":
            cmd.extend(["-m", "coverage", "run", "--parallel-mode"])
        result = subprocess.run([*cmd, "tests/vulkan_device.py"], env=env, cwd=ROOT,
                                capture_output=True, encoding="utf-8", errors="replace", timeout=60)
        if result.returncode == 77:
            self.skipTest(result.stdout.strip())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.measurement = result.stdout.strip().replace("\n", "\n  ")


if __name__ == "__main__":
    from run_tests import run_file
    run_file()
