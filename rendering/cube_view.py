"""Предпросмотр преобразований с фиксированной камерой."""

from math import atan2, radians
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient, QTransform,
    QVector3D, qGray,
)
from PySide6.QtWidgets import QWidget
from rendering.block_geometry import GLASS, SIGN_FACE
from rendering.depth_buffer import draw_materials
from rendering.projection import (
    IDENTITY, AXIS_COLORS, FACE_COLORS, _draw_glass, _draw_sign, _face_axis, _mesh_faces,
    _draw_cell_guide, _projection_axes, _silhouette, _stretched_cell, _visible_faces,
)


# Ортографическая проекция. Камера находится на 26° выше плоскости XZ,
# ровно между осями X и Z. Все три оси используют один масштаб.
_ELEVATION = radians(26)
(_X, _Y, _Z), _CAMERA = _projection_axes(radians(45), _ELEVATION)


class CubeView(QWidget):
    """Пробный куб или геометрия выбранного блока с текущей матрицей."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.monochrome = False
        self.set_matrix(IDENTITY)

    def set_matrix(self, matrix, block=None, local_axes=(0, 1, 2), preview=None):
        self.matrix = matrix
        # Столбцы M — новые направления единичных рёбер при v' = M v.
        columns = [QVector3D(*column) for column in zip(*matrix)]
        self.edges = tuple(_X * v.x() + _Y * v.y() + _Z * v.z() for v in columns)
        self.mesh_faces = None
        self.mesh_reference = None
        self.mesh_offset = QPointF()
        self.cell_guide = None
        self.shadow_offset = QPointF()
        mesh = (preview or block.mesh) if block is not None else None
        if mesh is None:
            self.dimensions = tuple(sum(map(abs, row)) for row in matrix)
        else:
            # Ползунки переставлены по мировым осям. Для несимметричных
            # деталей восстанавливаем исходный порядок локальных осей r.
            rows = tuple(zip(*matrix))
            raw = tuple(rows[i] for i in local_axes)
            bounds = mesh.bounds(raw)
            # Центр камеры может не совпадать с vp. Координаты вершин и
            # исходного контура остаются привязаны к одной и той же ячейке.
            self.mesh_offset = -sum((direction * ((lo + hi) / 2)
                                     for direction, (lo, hi) in zip((_X, _Y, _Z), bounds)), QPointF())
            spans = mesh.grid_size
            self.edges = tuple(edge * spans[local_axes.index(i)] for i, edge in enumerate(self.edges))
            self.dimensions = tuple(hi - lo for lo, hi in bounds)
            faces = _mesh_faces(mesh, raw, (_X, _Y, _Z), _CAMERA)
            self.mesh_paint = block.color
            if not mesh.convex and not isinstance(faces[0][1], QColor):
                faces = _visible_faces(faces)
            self.mesh_faces = []
            for poly, shade, axis in faces:
                if axis == SIGN_FACE and block.sign_image is not None:
                    shade = block.sign_image
                elif not isinstance(shade, (QColor, QBrush)):
                    shade = FACE_COLORS[local_axes[_face_axis(axis)]]
                self.mesh_faces.append((poly, shade))
            if raw != block.matrix or mesh is not block.mesh:
                self.mesh_reference = self._mesh_outline(block.mesh, block.matrix)

        self.floor_y = -self.dimensions[1] / 2
        self.shadow_size = self.dimensions[0], self.dimensions[2]
        if mesh is not None and mesh.use_grid_bounds:
            self.cell_guide = _stretched_cell(mesh, raw, (_X, _Y, _Z))
            # Тень лежит под самой рамой, в том числе когда окно повёрнуто на бок.
            (x0, x1), (bottom, _), (z0, z1) = mesh.bounds(raw, grid=False)
            self.shadow_offset = (_X * ((x0 + x1) / 2) + _Y * (bottom - self.floor_y)
                                  + _Z * ((z0 + z1) / 2))
            self.shadow_size = x1 - x0, z1 - z0

        # Определяем видимую сторону каждой пары граней. При отражении
        # ориентация векторного произведения меняется вместе со знаком определителя.
        normals = [QVector3D.crossProduct(columns[i - 2], columns[i - 1]) for i in range(3)]
        determinant = QVector3D.dotProduct(columns[0], normals[0])
        self.flat = determinant == 0
        if self.flat:
            # У сплющенного куба оставляем цвет грани с наибольшей площадью.
            self.flat_axis = max(range(3), key=lambda i: normals[i].lengthSquared())
        self.visible_sides = tuple(
            -1 if QVector3D.dotProduct(normal, _CAMERA) * determinant < 0 else 1
            for normal in normals
        )
        self.update()

    @property
    def scale(self):
        return tuple(self.matrix[i][i] for i in range(3))

    def _color(self, hex_color, alpha=255):
        color = QColor(hex_color)
        if self.monochrome:
            gray = qGray(color.rgb())
            color.setRgb(gray, gray, gray)
        color.setAlpha(alpha)
        return color

    def _unit_size(self):
        # Границы всех восьми вершин после проекции и исходного контура.
        width = max(2 * abs(_X.x()), sum(abs(p.x()) for p in self.edges))
        height = max(2 * abs(_X.y()) - _Y.y(), sum(abs(p.y()) for p in self.edges))
        if self.mesh_reference is not None:
            bounds = self.mesh_reference.boundingRect().translated(self.mesh_offset)
            width = max(width, 2 * abs(bounds.left()), 2 * abs(bounds.right()))
            height = max(height, 2 * abs(bounds.top()), 2 * abs(bounds.bottom()))
        return min(max(1, self.height() * 0.32), max(1, self.width() - 132) / width,
                   max(1, self.height() - 112) / height)

    def paintEvent(self, event):
        unit = self._unit_size()
        axes = [edge * (unit / 2) for edge in self.edges]
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(self.width() / 2, self.height() / 2)
            self._draw_floor(painter, unit)
            painter.save()
            painter.translate(self.mesh_offset * unit)
            if self.cell_guide:
                _draw_cell_guide(painter, QPointF(), [v * unit for v in self.cell_guide])
            self._draw_block(painter, axes, unit)
            if self.mesh_reference is not None:
                self._draw_dashes(painter, QTransform.fromScale(unit, unit).map(self.mesh_reference), unit)
            elif self.mesh_faces is None and (self.dimensions != (1, 1, 1) or self.flat):
                self._draw_reference(painter, unit)
            painter.restore()
            self._draw_axes(painter, axes)

    def _draw_floor(self, painter, unit):
        painter.save()
        painter.translate(_Y * (self.floor_y * unit))
        # Сетка привязана к единице модели. При отдалении убираем мелкие деления.
        step = unit / 4 if unit >= 120 else unit / 2 if unit >= 60 else max(8, unit)
        step_x, step_z = _X * step, _Z * step
        radius = self.width() * 0.55
        grid = QRadialGradient(QPointF(), radius)
        grid.setColorAt(0, self._color("#95866c", 85))
        grid.setColorAt(0.65, self._color("#95866c", 50))
        grid.setColorAt(1, self._color("#95866c", 0))
        painter.setPen(QPen(grid, 0.9))
        n = int(radius / step_z.y()) + 1
        lines = []
        for i in range(-n, n + 1):
            for a, b in ((step_x, step_z), (step_z, step_x)):
                lines.append(QLineF(a * i - b * n, a * i + b * n))
        painter.drawLines(lines)

        shadow = QRadialGradient(QPointF(), 1)
        shadow.setColorAt(0, self._color("#294431", 90))
        shadow.setColorAt(1, self._color("#294431", 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(shadow)
        # Эллипс тени лежит в той же плоскости XZ, что и основание.
        painter.translate(self.shadow_offset * unit)
        a = _X * (self.shadow_size[0] * unit * 0.59 + 28)
        b = _Z * (self.shadow_size[1] * unit * 0.59 + 28)
        painter.setTransform(QTransform(a.x(), a.y(), b.x(), b.y(), 0, 0), True)
        painter.drawEllipse(QPointF(), 1, 1)
        painter.restore()

    @staticmethod
    def _faces(x, y, z):
        # Грани в порядке осей X, Y, Z.
        return (
            QPolygonF([x + z + y, x - z + y, x - z - y, x + z - y]),
            QPolygonF([y - x - z, y + x - z, y + x + z, y - x + z]),
            QPolygonF([z - x + y, z + x + y, z + x - y, z - x - y]),
        )

    @staticmethod
    def _flat_outline(axes):
        # При нулевом определителе проекция может быть шестиугольником,
        # отрезком или точкой. Обходим рёбра по углу, без внутренних швов.
        edges = [-p if p.y() < 0 or (p.y() == 0 and p.x() < 0) else p for p in axes]
        edges.sort(key=lambda p: atan2(p.y(), p.x()))
        start = -sum(edges, QPointF())
        points = [start]
        for edge in edges + [-p for p in edges]:
            points.append(points[-1] + edge * 2)
        return QPolygonF(points)

    def _draw_block(self, painter, axes, unit):
        if self.mesh_faces is not None:
            if isinstance(self.mesh_faces[0][1], QColor):
                draw_materials(painter, self.mesh_faces, unit, self.mesh_paint)
                return
            scale = QTransform.fromScale(unit, unit)
            faces = [scale.map(poly) for poly, _ in self.mesh_faces]
            colors = [color for _, color in self.mesh_faces]
        elif self.flat:
            faces = (self._flat_outline(axes),)
            colors = (FACE_COLORS[self.flat_axis],)
        else:
            faces = self._faces(*(v * sign for v, sign in zip(axes, self.visible_sides)))
            colors = FACE_COLORS
        outline = self._color("#29343b")
        painter.setPen(QPen(outline, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        vertices = {}
        for face, color in zip(faces, colors):
            if isinstance(color, QBrush):
                _draw_glass(painter, face, color)
                continue
            if isinstance(color, QImage):
                _draw_sign(painter, face, color)
                painter.setBrush(Qt.NoBrush)
            else:
                painter.setBrush(QColor(color))
            painter.drawPolygon(face)
            for point in face:
                vertices[point.toTuple()] = point
        painter.setBrush(Qt.white)
        for point in vertices.values():
            painter.drawEllipse(point, 4, 4)

    @staticmethod
    def _mesh_outline(mesh, matrix):
        """Видимые рёбра блока до правок. Общие рёбра штрихуем один раз."""
        path = QPainterPath()
        seen = set()
        faces = _mesh_faces(mesh, matrix, (_X, _Y, _Z), _CAMERA)
        if isinstance(faces[0][1], QColor):
            return _silhouette(faces)
        if not mesh.convex:
            faces = _visible_faces(faces)
        for poly, _, axis in faces:
            if axis == GLASS:
                continue
            for i, point in enumerate(poly):
                previous = poly[(i - 1) % poly.size()]
                key = frozenset((previous.toTuple(), point.toTuple()))
                if key not in seen:
                    path.moveTo(previous)
                    path.lineTo(point)
                    seen.add(key)
        return path

    def _draw_reference(self, painter, unit):
        right, top, front = self._faces(*(v * (unit / 2) for v in (-_X, _Y, _Z)))
        # Обходим каждое видимое ребро один раз, чтобы штрихи не накладывались.
        path = QPainterPath()
        path.addPolygon(QPolygonF([top[0], top[1], right[2], front[2], front[3], top[3], top[0]]))
        path.addPolygon(QPolygonF([top[3], top[2], top[1]]))
        path.moveTo(top[2])
        path.lineTo(front[2])
        self._draw_dashes(painter, path, unit)

    def _draw_dashes(self, painter, path, unit):
        painter.setBrush(Qt.NoBrush)
        # Светлая подложка сохраняет контраст штрихов на тёмных гранях.
        dash = max(1, min(5.5, unit * 0.16))
        for color, width in ((QColor(255, 255, 255, 145), 3), (self._color("#42574a"), 1.6)):
            pen = QPen(color, width, Qt.DashLine, Qt.FlatCap, Qt.RoundJoin)
            pen.setDashPattern([dash / width, dash / width])
            painter.setPen(pen)
            painter.drawPath(path)

    def _draw_axes(self, painter, axes):
        font = QFont(["Inter 18pt", "Inter", "Segoe UI"])
        font.setPixelSize(18)
        font.setBold(True)
        painter.setFont(font)
        labels = []
        for name, axis, fallback, color in zip("XYZ", axes, (_X, _Y, _Z), AXIS_COLORS):
            direction = QLineF(QPointF(), fallback if axis.isNull() else axis).unitVector().p2()
            length = min((self.width() / 2 - 38) / max(abs(direction.x()), 0.001),
                         (self.height() / 2 - 33) / max(abs(direction.y()), 0.001))
            tip = direction * length
            base = tip - direction * 12
            side = QPointF(-direction.y(), direction.x()) * 7
            # Светлый контур отделяет стрелку от грани того же цвета.
            arrow = QPainterPath(axis)
            arrow.lineTo(tip)
            arrow.moveTo(base + side)
            arrow.lineTo(tip)
            arrow.lineTo(base - side)
            painter.setBrush(Qt.white)
            for ink, width in ((QColor(255, 255, 255, 230), 5.2), (QColor(color), 2.8)):
                painter.setPen(QPen(ink, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.strokePath(arrow, painter.pen())
                painter.drawEllipse(axis, 5, 5)
            # При совпадении проекций оставляем стрелки вдоль истинного
            # направления, а буквы разводим вдоль ближайшего края виджета.
            origin = tip + direction * 20
            step = QPointF(0, 24) if abs(tip.x()) > self.width() / 2 - 40 else QPointF(24, 0)
            for offset in (0, -1, 1, -2, 2):
                label = origin + step * offset
                if (abs(label.x()) < self.width() / 2 - 10 and abs(label.y()) < self.height() / 2 - 10
                        and all(QLineF(label, previous).length() >= 22 for previous in labels)):
                    break
            labels.append(label)
            painter.drawText(QRectF(label.x() - 12, label.y() - 12, 24, 24), Qt.AlignCenter, name)
