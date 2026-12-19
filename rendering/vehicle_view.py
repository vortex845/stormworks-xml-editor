"""Камера, выбор объекта и отрисовка транспорта."""

from dataclasses import dataclass
from collections import deque
from math import ceil, radians, sqrt
import time
import logging
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap,
    QPolygonF, QTransform, QVector3D,
)
from PySide6.QtWidgets import QWidget
from rendering.block_geometry import GLASS, OUTER_RIM, SIGN_FACE
from rendering.depth_buffer import CLIPPED, SAMPLED, VISIBLE, DepthBuffer, draw_materials
from rendering.projection import (
    AXIS_COLORS, FACE_COLORS, _draw_glass, _draw_sign, _face_axis, _mesh_faces,
    _draw_cell_guide, _projection_axes, _silhouette, _stretched_cell, _visible_faces,
    _projected_outline, _slider_axes,
)
from rendering.cube_view import CubeView
from rendering.scene import _display_matrix, _gpu_scene


@dataclass(slots=True)
class _VehicleFrame:
    key: tuple
    image: QPixmap
    projection: tuple


class VehicleView(QWidget):
    """Ортографическая блочная модель из координат vp и преобразований r."""

    picked = Signal(int)
    ARROW_SPACE = 60
    ARROW_COLOR = "#404B50"
    FAST_VIEW_THRESHOLD = 1000
    QUALITY_DELAY_MS = 125

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("visVehicle")
        self.blocks = []
        self._sign_bytes = 0
        self.selected = -1
        self.isolated = False
        self._frame = None
        self._projected = []
        self._depth = None
        self.renderer = "auto"
        self._gpu = self._gpu_scene = None
        self._gpu_live = self._gpu_failed = False
        self.show_fps, self.diagnostics = True, False
        self.stats_format = "{} ms · {} · {} · {} MiB"
        self.caption = None
        self._times = deque(maxlen=240)
        self._idle = QTimer(self, singleShot=True, interval=1000)
        self._idle.timeout.connect(self._idle_fps)
        self.fps = self.frame_ms = self.visible_blocks = 0
        self._stats_time = 0
        self._press = None
        self._controls = set()
        self._motion = QTimer(self)
        self._motion.setTimerType(Qt.PreciseTimer)
        self._motion.setInterval(16)
        self._motion.timeout.connect(self._advance_camera)
        self.setFocusPolicy(Qt.ClickFocus)
        self._quality_timer = QTimer(self)
        self._quality_timer.setSingleShot(True)
        self._quality_timer.setTimerType(Qt.PreciseTimer)
        self._quality_timer.setInterval(self.QUALITY_DELAY_MS)
        self._quality_timer.timeout.connect(self.update)
        self.quality = "auto"
        self.sensitivity = 1.0
        self.wasd_speed = 1.0
        self.setCursor(Qt.OpenHandCursor)
        self.reset_camera()

    def use_vulkan(self):
        return (self.renderer != "cpu" and not self._gpu_failed
                and QGuiApplication.platformName() in ("windows", "xcb", "wayland"))

    def release_gpu(self):
        if self._gpu is not None:
            self._gpu.releaseResources()
            self._gpu.close()
            self._gpu.deleteLater()
        self._gpu = self._gpu_scene = None
        self._gpu_live = False

    def set_options(self, preferences):
        if self.renderer != preferences.renderer:
            self.release_gpu()
            self.renderer = preferences.renderer
            self._gpu_failed = False
            self.clear_frame_cache()
        self.show_fps = preferences.show_fps
        self.diagnostics = preferences.diagnostics
        self._stats_time = 0
        self.update()

    def configure(self, quality, sensitivity):
        self.sensitivity = sensitivity / 100
        if quality != self.quality:
            self.quality = quality
            self._quality_timer.stop()
            self.clear_frame_cache()
            self.update()

    def _camera_moved(self):
        if self.quality == "auto" and not self.isolated and len(self.blocks) >= self.FAST_VIEW_THRESHOLD:
            self._quality_timer.start()
        self.update()

    def hideEvent(self, event):
        self.stop_controls()
        self._quality_timer.stop()
        self._press = None
        self.setCursor(Qt.OpenHandCursor)
        super().hideEvent(event)

    def reset_camera(self):
        self._times.clear()
        self.fps = 0
        self.stop_controls()
        self.pivot = None
        self._quality_timer.stop()
        self.azimuth, self.elevation = radians(56), radians(24)
        self.zoom = 1.0
        self.pan = QPointF()
        self.update()

    def press_control(self, action):
        if not self.blocks:
            return
        if action == "reset":
            self.reset_camera()
            return
        if action == "focus":
            i = self._hit_test(QPointF(self.mapFromGlobal(QCursor.pos()))) if not self.isolated else None
            block = self.blocks[i if i is not None else self.selected]
            self.pivot = block.depth_position if not self.isolated else None
            self.pan = QPointF()
            self._camera_moved()
            return
        self._controls.add(action)
        if not self._motion.isActive() and action != "boost":
            self._last_tick = time.monotonic() - 0.016
            self._advance_camera()
            self._motion.start()

    def release_control(self, action):
        self._controls.discard(action)
        if not self._controls.difference({"boost"}):
            self._motion.stop()

    def stop_controls(self):
        self._controls.clear()
        self._motion.stop()

    def _advance_camera(self):
        now = time.monotonic()
        dt = min(now - self._last_tick, 0.1)
        self._last_tick = now
        held = self._controls
        dx = ("left" in held) - ("right" in held)
        dy = ("up" in held) - ("down" in held)
        forward = ("forward" in held) - ("back" in held)
        speed = dt * self.wasd_speed * (3 if "boost" in held else 1)
        # В ортографической проекции приближение вдоль луча меняет масштаб.
        zoom = min(32.0, max(0.1, self.zoom * 3 ** (speed * forward)))
        self.pan = self.pan * (zoom / self.zoom) + QPointF(dx, dy) * (
            speed * self.height() * 0.75 / max(1, sqrt(dx * dx + dy * dy)))
        self.zoom = zoom
        self._camera_moved()

    def clear_frame_cache(self):
        self._frame = None
        self._depth = None
        if self._gpu is not None:
            self._gpu.ids = None

    def set_scene(self, scene):
        self._quality_timer.stop()
        self.clear_frame_cache()
        self.blocks = scene.blocks if scene else []
        self._sign_bytes = scene.sign_bytes if scene else 0
        self.instances = scene.instances if scene else None
        self._gpu_live = False
        self._gpu_scene = scene.gpu if scene and self.use_vulkan() else None
        if not scene:
            self.release_gpu()
        self._times.clear()
        self.fps = 0
        self._stats_time = self.visible_blocks = 0
        self._projected.clear()
        if scene:
            self.center, self.extent = scene.center, scene.extent
        self.update()

    def mousePressEvent(self, event):
        if event.button() in (Qt.LeftButton, Qt.RightButton, Qt.MiddleButton):
            self.setFocus()
            self._press = self._last = event.position()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._press is None:
            return
        delta = (event.position() - self._last) * self.sensitivity
        if delta.isNull():
            return
        self._last = event.position()
        if event.buttons() & Qt.MiddleButton or (event.buttons() & Qt.LeftButton
                                                  and event.modifiers() & Qt.AltModifier):
            self.pan += delta
        else:
            azimuth = self.azimuth - delta.x() * 0.01
            elevation = max(-1.54, min(1.54, self.elevation + delta.y() * 0.01))
            if event.buttons() & Qt.RightButton:
                # Свободный обзор с места камеры. Вращение ЛКМ сохраняет центр орбиты.
                _, basis, before, unit, _ = self._projection()
                _, after = _projection_axes(azimuth, elevation)
                center, size = self._view_bounds()
                distance = max(1, *size) / self.zoom
                shift = ((before - after) * distance).toTuple()
                self.pivot = tuple(c + offset - QPointF.dotProduct(self.pan, axis) / unit**2
                                   for c, offset, axis in zip(self.pivot or center, shift, basis))
                self.pan = QPointF()
            self.azimuth, self.elevation = azimuth, elevation
        self._camera_moved()

    def mouseReleaseEvent(self, event):
        self.setCursor(Qt.OpenHandCursor)
        if (self._press is not None and event.button() == Qt.LeftButton and not self.isolated
                and (event.position() - self._press).manhattanLength() < 4):
            index = self._hit_test(event.position())
            if index is not None:
                self.picked.emit(index)
        self._press = None

    def _hit_test(self, pos):
        if self._gpu_live:
            try:
                return self._gpu.pick(pos)
            except Exception:
                self._fallback()
                self.update()
                return None
        if self._depth is not None:
            hit = self._depth.pick(pos)
            if hit is not None:
                return hit
        for index, x, y, faces in reversed(self._projected):
            if self._depth is not None and self._depth.flags[index] & SAMPLED:
                continue
            point = pos - QPointF(x, y)
            if (any(face.containsPoint(point, Qt.OddEvenFill) for face, _, _ in faces)
                    or (len(faces) == 1 and point.manhattanLength() <= 4
                        and (self.blocks[index].mesh is None or faces[0][0].size() <= 2))):
                return index
        return None

    def mouseDoubleClickEvent(self, event):
        self._press = None
        self.reset_camera()

    def _scene_center(self):
        height = self.height() if self.isolated else self.height() - self.ARROW_SPACE
        return QPointF(self.width() / 2, height / 2)

    def wheelEvent(self, event):
        turns = event.angleDelta().y() / 120 * self.sensitivity
        zoom = min(32.0, max(0.1, self.zoom * 1.16 ** turns))
        event.accept()
        if zoom == self.zoom:
            return
        target = event.position() - self._scene_center()
        self.pan = target - (target - self.pan) * (zoom / self.zoom)
        self.zoom = zoom
        self._camera_moved()

    @staticmethod
    def _shape(matrix, basis, camera, mesh=None):
        if mesh is not None:
            return _mesh_faces(mesh, matrix, basis, camera)
        # В XML каждая тройка r — вектор ребра в мировых координатах.
        edges = [QVector3D(*edge) for edge in matrix]
        axes = [sum((direction * n for direction, n in zip(basis, edge)), QPointF()) / 2
                for edge in matrix]
        normals = [QVector3D.crossProduct(edges[i - 2], edges[i - 1]) for i in range(3)]
        determinant = QVector3D.dotProduct(edges[0], normals[0])
        depths = [QVector3D.dotProduct(edge, camera) / 2 for edge in edges]
        if determinant == 0:
            points, values = [], []
            for bits in range(8):
                signs = [1 if bits & (1 << i) else -1 for i in range(3)]
                points.append(sum((p * s for p, s in zip(axes, signs)), QPointF()))
                values.append(sum(d * s for d, s in zip(depths, signs)))
            return _projected_outline(points, values, 0)
        signs = [-1 if QVector3D.dotProduct(n, camera) * determinant < 0 else 1 for n in normals]
        light = QVector3D(-0.25, 0.85, 0.42)
        faces = CubeView._faces(*(v * sign for v, sign in zip(axes, signs)))
        a, b, c = (d * sign for d, sign in zip(depths, signs))
        # Тот же порядок вершин, что и в CubeView._faces.
        faces[0].depths = (a+b+c, a+b-c, a-b-c, a-b+c)
        faces[1].depths = (b-a-c, b+a-c, b+a+c, b-a+c)
        faces[2].depths = (c-a+b, c+a+b, c+a-b, c-a-b)
        result = []
        for axis, (face, normal, sign) in enumerate(zip(faces, normals, signs)):
            normal.normalize()
            facing = sign if determinant > 0 else -sign
            brightness = 0.82 + 0.32 * facing * QVector3D.dotProduct(normal, light)
            result.append((face, brightness, axis))
        return result

    def _view_bounds(self):
        if not self.isolated:
            return self.center, self.extent
        block = self.blocks[self.selected]
        if block.mesh is None:
            return block.position, tuple(sum(map(abs, axis)) for axis in zip(*block.matrix))
        bounds = block.mesh.bounds(block.matrix)
        center = tuple(p + (lo + hi) / 2 for p, (lo, hi) in zip(block.position, bounds))
        return center, tuple(hi - lo for lo, hi in bounds)

    def _projection(self):
        directions, camera = _projection_axes(self.azimuth, self.elevation)
        center, dimensions = self._view_bounds()
        extent = self._zone_extent(dimensions)
        arrow = QPainterPath() if self.isolated else self._floor_arrow(directions, extent)
        bounds = arrow.boundingRect()
        width = max(sum(abs(v.x()) * s for v, s in zip(directions, extent)),
                    2 * max(abs(bounds.left()), abs(bounds.right())))
        height = sum(abs(v.y()) * s for v, s in zip(directions, extent))
        below = self.height() - self._scene_center().y() - 16
        unit = self.zoom * min(max(1, self.width() - 52) / max(width, 1),
                               max(1, 2 * self._scene_center().y() - 52) / max(height, 1),
                               max(1, below) / max(bounds.bottom(), 0.5))
        basis = [v * unit for v in directions]
        screen_center = self._model_center(basis)
        origin = screen_center - sum((p * n for p, n in zip(basis, center)), QPointF())
        arrow = QTransform.fromScale(unit, unit).map(arrow).translated(screen_center)
        return origin, basis, camera, unit, arrow

    def _model_center(self, basis):
        center = self._scene_center() + self.pan
        if self.pivot is not None:
            for axis, world, pivot in zip(basis, self._view_bounds()[0], self.pivot):
                center += axis * (world - pivot)
        return center

    def _zone_extent(self, dimensions=None):
        # Постоянный в координатах модели куб с небольшим запасом по краям.
        if dimensions is None:
            _, dimensions = self._view_bounds()
        return (1.08 * max(1, *dimensions),) * 3

    def _draw_zone(self, painter, basis, camera):
        half = self._zone_extent()[0] / 2
        center = self._model_center(basis)
        # Три ребра у дальней вершины светлее. Зона не участвует в выборе мышью.
        axes = [v * (half if n >= 0 else -half) for v, n in zip(basis, camera.toTuple())]
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        for back, alpha in ((True, 72), (False, 150)):
            pen = QPen(QColor(66, 82, 88, alpha), 1.2, Qt.DashLine, Qt.FlatCap)
            pen.setDashPattern([5, 4])
            painter.setPen(pen)
            for i, axis in enumerate(axes):
                for a, b in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                    if (a == b == -1) == back:
                        middle = center + axes[i - 1] * a + axes[i - 2] * b
                        painter.drawLine(middle - axis, middle + axis)
        painter.restore()

    def _stationary_frame(self):
        # У всей модели выбор меняет только подсветку, в изоляции — саму геометрию.
        scale = self.devicePixelRatioF()
        key = (self.width(), self.height(), scale, self.azimuth, self.elevation,
               self.zoom, self.pan.x(), self.pan.y(), self.pivot, self.isolated,
               self.selected if self.isolated or self.use_vulkan() else None)
        if self._frame is None or self._frame.key != key:
            image = QPixmap(ceil(self.width() * scale), ceil(self.height() * scale))
            image.setDevicePixelRatio(scale)
            image.fill(Qt.transparent)
            projection = self._projection()
            with QPainter(image) as layer:
                self._draw_model(layer, projection, moving=self.quality == "fast" and not self.isolated)
            self._frame = _VehicleFrame(key, image, projection)
        return self._frame

    def paintEvent(self, event):
        if not self.blocks or self.selected < 0:
            return
        started = time.perf_counter()
        old_frame = self._frame
        with QPainter(self) as painter:
            if self._quality_timer.isActive() and not self.isolated:
                # Быстрый кадр рисуем напрямую. Он заменяет и геометрию для выбора мышью.
                self.clear_frame_cache()
                frame = None
                projection = self._projection()
            else:
                frame = self._stationary_frame()
                projection = frame.projection

            # Подложка зависит от выбора и не должна сохраняться в общем кадре.
            origin, basis, camera, unit, arrow = projection
            block = self.blocks[self.selected]
            matrix = block.matrix if self.isolated else _display_matrix(block.matrix)
            guide = _stretched_cell(block.mesh, matrix, basis)
            if guide:
                center = origin + sum((v * n for v, n in zip(basis, block.position)), QPointF())
                _draw_cell_guide(painter, center, guide)
            if frame is None:
                self._draw_model(painter, projection, moving=True)
            else:
                painter.drawPixmap(0, 0, frame.image)
            painter.setRenderHint(QPainter.Antialiasing)
            if not self.isolated and not self._gpu_live:
                self._draw_selection(painter)
            if not self.isolated and camera.y() < 0:
                self._draw_forward(painter, arrow)
            self._draw_compass(painter, basis, unit)
            fresh = self._frame is None or old_frame is not self._frame
            self._draw_stats(painter, started, fresh)

    def _fallback(self):
        logging.exception("Vulkan renderer unavailable, using CPU")
        self._gpu_failed = True
        self.release_gpu()
        self.clear_frame_cache()

    def cache_bytes(self):
        """Размер хранимого кадра, карт выбора и копий буферов в памяти приложения."""
        total = self._sign_bytes
        if self._frame:
            pix = self._frame.image
            total += pix.width() * pix.height() * pix.depth() // 8
        if self._depth:
            total += sum(a.itemsize * len(a) for a in (
                self._depth.ids, self._depth.flags, self._depth.glass, self._depth.glass_flags) if a is not None)
        if self._gpu is not None and self._gpu.scene:
            total += self._gpu.cache_bytes()
        return total

    def _idle_fps(self):
        self._times.clear()
        self.fps = 0
        if self.show_fps or self.diagnostics:
            self.update()

    def _draw_stats(self, painter, started, fresh):
        now = time.perf_counter()
        if fresh:
            self.frame_ms = (now - started) * 1000
            self._times.append(now)
            self._idle.start()
            while len(self._times) > 1 and now - self._times[0] > 1:
                self._times.popleft()
            elapsed = now - self._times[0]
            if elapsed >= 0.2:
                self.fps = round((len(self._times)-1) / elapsed)
        lines = [f"{self.fps} FPS"] if self.show_fps else []
        if self.diagnostics:
            method = "GPU (Vulkan)" if self._gpu_live else (
                ("CPU (C)" if self._depth.native else "CPU (Python)") if self._depth else "CPU")
            if self._gpu_live and (now - self._stats_time >= 0.4 or not self._quality_timer.isActive()):
                try:
                    self.visible_blocks = self._gpu.count_visible()
                    self._stats_time = now
                except Exception:
                    self._fallback()
                    self.update()
                    return
            lines.append(self.stats_format.format(f"{self.frame_ms:.1f}", self.visible_blocks, method,
                                                  f"{self.cache_bytes()/1048576:.2f}"))
        if not lines:
            return
        painter.save()
        if self.caption:
            painter.setFont(self.caption.font())
            painter.setPen(self.caption.palette().windowText().color())
        metrics = painter.fontMetrics()
        width = min(self.width()-20, max(metrics.horizontalAdvance(s) for s in lines)+16)
        painter.setBrush(QColor(255, 255, 255, 215))
        ink = painter.pen()
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(8, 7, width, metrics.height()*len(lines)+8), 6, 6)
        painter.setPen(ink)
        for i, line in enumerate(lines):
            painter.drawText(16, 11 + metrics.ascent() + metrics.height()*i, line)
        painter.restore()

    def _draw_model(self, painter, projection, *, moving):
        origin, basis, camera, unit, arrow = projection
        shapes = [None] * len(self.instances.shapes)
        colors = {}
        sprites = {}
        large_model = not self.isolated and len(self.blocks) > 3500
        width, height = self.width(), self.height()
        self._draw_zone(painter, basis, camera)
        # Стрелка лежит ниже всех блоков. Сверху её может закрывать сама модель.
        if not self.isolated and camera.y() >= 0:
            self._draw_forward(painter, arrow)
        self._gpu_live = False
        if not self.isolated and self.use_vulkan():
            try:
                from rendering.vulkan_view import VulkanView
                if self._gpu is None:
                    self._gpu = VulkanView()
                if self._gpu_scene is None:
                    self._gpu_scene = _gpu_scene(self.blocks)
                if self._gpu_scene is None:
                    raise RuntimeError("Missing GPU scene")
                frame = self._gpu.draw(self._gpu_scene, self, projection, moving)
                painter.drawImage(self.rect(), frame)
                self._gpu_live = True
                self._depth = None
                return
            except Exception:
                self._fallback()
        # В быстром режиме убираем обводку и сглаживание граней.
        # Геометрия для выбора мышью и подсветка объекта остаются точными.
        detailed = self.quality == "high" or self.isolated
        painter.setRenderHint(QPainter.Antialiasing, detailed or (not moving and unit >= 6))
        # Толстые линии замедляют отрисовку тысяч граней. Учитываем масштаб экрана.
        outline = min(1.0 / self.devicePixelRatioF(), unit / 16)
        painter.setPen(QPen(QColor(35, 44, 49, 100), outline,
                            Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                       if detailed or (not moving and unit > 4) else Qt.NoPen)
        groups = self.instances.groups
        indices = (groups[self.selected],) if self.isolated else range(len(shapes))
        for group in indices:
            mesh, matrix = self.instances.shapes[group]
            display = matrix if self.isolated else _display_matrix(matrix)
            if moving and mesh is not None and mesh.preview is not None:
                span = max(sum(abs(v) * s for v, s in zip(axis, mesh.grid_size))
                           for axis in zip(*display))
                if span * unit * self.devicePixelRatioF() < 16:
                    mesh = mesh.preview
            faces = self._shape(display, basis, camera, mesh)
            if self.isolated and self.blocks[self.selected].sign_image is None:
                # Переставляем цвета согласно ползункам, сохраняя ориентацию скоса.
                axes = _slider_axes(matrix)
                faces = [(poly, shade, axis if isinstance(shade, (QColor, QBrush))
                          else axes.index(_face_axis(axis)))
                         for poly, shade, axis in faces]
            bounds = [poly.boundingRect() for poly, _, _ in faces]
            # Для длинного скоса vp находится у края. Ни одна грань
            # по отдельности не охватывает весь блок при отсечении и кешировании.
            margin = max(max(abs(r.left()), abs(r.right()), abs(r.top()), abs(r.bottom()))
                         for r in bounds)
            shapes[group] = faces, margin

        self._projected, records = self.instances.project(
            (width, height), projection, shapes, self.selected if self.isolated else None)
        self._depth = (DepthBuffer(width, height, self.blocks, self._projected, camera, shapes, records)
                       if not self.isolated and len(self._projected) > 1 else None)
        self.visible_blocks = self._depth.visible if self._depth else len(self._projected)
        panes = []
        for i, px, py, faces in self._projected:
            block = self.blocks[i]
            shape_key = groups[i]
            margin = shapes[shape_key][1]
            clip = None
            if self._depth is not None:
                if faces[0][2] == GLASS:
                    panes.append((i, px, py, margin, faces[0]))
                    faces = faces[1:]
                    if not faces:
                        continue
                flags = self._depth.flags[i]
                if flags & SAMPLED and not flags & VISIBLE:
                    continue
                if flags & CLIPPED:
                    clip = self._depth.region(i, px, py, margin)
                    painter.save()
                    painter.setClipRegion(clip, Qt.IntersectClip)
            if len(faces) == 1 and faces[0][0].size() <= 2:
                # Та же толщина и положение, что у маркеров в карте глубины.
                poly = faces[0][0]
                painter.save()
                painter.translate(px, py)
                if poly.size() == 1:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(self.ARROW_COLOR))
                    painter.drawEllipse(poly[0], 3, 3)
                else:
                    painter.setPen(QPen(QColor(self.ARROW_COLOR), 1, Qt.SolidLine, Qt.FlatCap))
                    painter.drawLine(poly[0], poly[1])
                painter.restore()
            # Для детализированных колёс кеш выгоден и на небольшом транспорте.
            # Рисуем повторяющуюся форму один раз за кадр, геометрия выбора остаётся.
            elif moving and margin < 24 and block.sign_image is None and (large_model or len(faces) > 16):
                key = shape_key, block.color, block.rim_color
                if key not in sprites:
                    radius = int(margin) + 2
                    image = QPixmap(radius * 2, radius * 2)
                    image.fill(Qt.transparent)
                    with QPainter(image) as tile:
                        tile.setRenderHints(painter.renderHints())
                        tile.setPen(painter.pen())
                        tile.translate(radius, radius)
                        self._paint_block(tile, block, faces, colors)
                    sprites[key] = image, radius
                image, radius = sprites[key]
                painter.drawPixmap(round(px) - radius, round(py) - radius, image)
            else:
                painter.translate(px, py)
                self._paint_block(painter, block, faces, colors)
                painter.translate(-px, -py)
            if clip is not None:
                painter.restore()
        for i, px, py, margin, (poly, brush, _) in panes:
            painter.save()
            painter.setClipRegion(self._depth.region(i, px, py, margin, glass=True), Qt.IntersectClip)
            painter.translate(px, py)
            _draw_glass(painter, poly, brush)
            painter.restore()

    @staticmethod
    def _floor_arrow(directions, extent):
        """Плоская стрелка направления транспорта (+Z) под общей моделью."""
        dx, dy, dz = directions
        span = max(1, *extent)
        across = min(extent[0], extent[2])
        # Размер и отступ задаются в единицах модели, независимо от камеры.
        length = 0.28 * span + 0.12 * across
        gap = 0.12 * span + 0.38 * across
        anchor = -dy * (extent[1] / 2 + gap)
        path = QPainterPath()
        path.addPolygon(QPolygonF([
            QPointF(-0.10, -0.5), QPointF(0.10, -0.5), QPointF(0.10, 0.10),
            QPointF(0.29, 0.10), QPointF(0, 0.5), QPointF(-0.29, 0.10),
            QPointF(-0.10, 0.10),
        ]))
        path.closeSubpath()
        plane = QTransform(dx.x(), dx.y(), dz.x(), dz.y(), anchor.x(), anchor.y())
        return plane.map(QTransform.fromScale(length, length).map(path))

    def _draw_forward(self, painter, arrow):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(self.ARROW_COLOR), 1))
        painter.setBrush(QColor(self.ARROW_COLOR))
        painter.drawPath(arrow)
        painter.restore()

    def _paint_block(self, painter, block, faces, colors):
        if isinstance(faces[0][1], QColor):
            draw_materials(painter, faces, paint=block.color)
            return
        if faces[0][2] == GLASS:
            # В общей сцене стекло уже выделено в отдельный проход DepthBuffer.
            faces = _visible_faces(faces)
        for poly, shade, axis in faces:
            if axis == SIGN_FACE and block.sign_image is not None:
                _draw_sign(painter, poly, block.sign_image)
                continue
            if axis == GLASS:
                _draw_glass(painter, poly, shade)
                continue
            if self.isolated and block.sign_image is None:
                brush = QColor(FACE_COLORS[axis])
            else:
                color = block.rim_color if axis == OUTER_RIM and block.rim_color else block.color
                key = color, shade
                if key not in colors:
                    rgb = QColor(color).getRgb()[:3]
                    colors[key] = QColor(*(min(255, int(c * shade)) for c in rgb))
                brush = colors[key]
            painter.setBrush(brush)
            painter.drawPolygon(poly)

    def _draw_selection(self, painter):
        for i, x, y, faces in self._projected:
            if i != self.selected:
                continue
            painter.save()
            if self._depth is not None and self._depth.flags[i] & SAMPLED:
                margin = max(max(abs(p.x()), abs(p.y())) for poly, _, _ in faces for p in poly)
                painter.setClipRegion(self._depth.region(i, x, y, margin), Qt.IntersectClip)
            painter.translate(x, y)
            painter.setBrush(QColor(42, 217, 143, 125))
            painter.setPen(QPen(QColor("#115439"), 1.7))
            mesh = self.blocks[i].mesh
            if isinstance(faces[0][1], QColor):
                painter.drawPath(_silhouette(faces))
                painter.restore()
                break
            if mesh is not None and not mesh.convex:
                faces = _visible_faces(faces)
            for poly, _, axis in faces:
                if axis != GLASS:
                    painter.drawPolygon(poly)
            if mesh is None or mesh.convex:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#F9FFFC"), 3.6))
                painter.drawEllipse(QPointF(), 9, 9)
                painter.setPen(QPen(QColor("#148553"), 2))
                painter.drawEllipse(QPointF(), 9, 9)
            painter.restore()
            break

    def _draw_compass(self, painter, basis, unit):
        painter.save()
        painter.translate(47, self.height() - 44)
        font = QFont(["Inter 18pt", "Inter", "Segoe UI"])
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        for label, direction, color in zip("XYZ", basis, AXIS_COLORS):
            painter.setPen(QPen(QColor(color), 2.4, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(), direction * (25 / unit))
            point = direction * (35 / unit)
            painter.drawText(QRectF(point.x() - 11, point.y() - 12, 22, 24), Qt.AlignCenter, label)
        painter.restore()
