"""Общая проекция, материалы и видимость граней."""

from itertools import permutations
from math import cos, sin, sqrt
from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QGradient, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QTransform, QVector3D,
)
from rendering.block_geometry import GLASS, OUTER_RIM, PAINTED_MATERIALS, SIGN_FACE, Material


IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
# X, Y, Z. Насыщенные подписи и стрелки читаются на светлых гранях обеих тем.
AXIS_COLORS = ("#a83d30", "#156b48", "#235d98")
FACE_COLORS = ("#f18a76", "#99dfb0", "#7ab5f2")


def _convex_outline(points):
    """Контур сплющенного блока без внутренних рёбер, вплоть до точки."""
    coords = sorted({point.toTuple() for point in points})
    if len(coords) <= 2:
        return QPolygonF([QPointF(*p) for p in coords])

    def chain(sequence):
        result = []
        for x, y in sequence:
            while len(result) >= 2:
                ax, ay = result[-2]
                bx, by = result[-1]
                if (bx - ax) * (y - ay) > (by - ay) * (x - ax):
                    break
                result.pop()
            result.append((x, y))
        return result[:-1]

    return QPolygonF([QPointF(*p) for p in chain(coords) + chain(reversed(coords))])


def _glass_brush(incidence):
    """Полупрозрачное стекло с отражением, которое усиливается под острым углом."""
    reflection = (1 - min(1.0, abs(incidence))) ** 2
    shine = int(60 * reflection)
    gradient = QLinearGradient(0, 0, 0.86, 1)
    gradient.setCoordinateMode(QGradient.ObjectBoundingMode)
    gradient.setColorAt(0, QColor(124, 197, 231, 122 + shine))
    gradient.setColorAt(0.27, QColor(163, 221, 246, 82 + shine))
    band = 0.36 + 0.14 * reflection
    gradient.setColorAt(band, QColor(240, 252, 255, 152 + shine))
    gradient.setColorAt(band + 0.025, QColor(197, 235, 252, 92 + shine))
    gradient.setColorAt(band + 0.065, QColor(229, 249, 255, 124 + shine))
    gradient.setColorAt(band + 0.08, QColor(107, 183, 218, 70 + shine))
    gradient.setColorAt(1, QColor(49, 117, 160, 116 + shine))
    return QBrush(gradient)


def _draw_glass(painter, poly, brush):
    painter.save()
    painter.setPen(Qt.NoPen)
    painter.setBrush(brush)
    painter.drawPolygon(poly)
    painter.restore()


def _draw_sign(painter, face, image):
    """Проекция ячеек gc на параллелограмм без сглаживания и швов между клетками."""
    origin = face[0]
    u, v = (face[3] - origin) / image.width(), (face[1] - origin) / image.height()
    transform = QTransform(u.x(), u.y(), v.x(), v.y(), origin.x(), origin.y())
    painter.save()
    painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
    painter.setWorldTransform(transform, True)
    painter.drawImage(QPointF(), image)
    painter.restore()


def _silhouette(faces):
    """Общий контур для подсветки и сравнения сложных непрозрачных деталей."""
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)
    for poly, _, _ in faces:
        path.addPolygon(poly)
        path.closeSubpath()
    return path.simplified()


def _face_axis(axis):
    """Ось цвета для обода окна и лицевой стороны знака без рисунка."""
    if axis == SIGN_FACE:
        return 1
    return 0 if axis == OUTER_RIM else axis


def _projected_outline(points, depths, axis):
    # sin(π) и cos(π/2) оставляют субпиксельный отрезок при взгляде с торца.
    if all((p - points[0]).manhattanLength() < 1e-5 for p in points):
        poly = QPolygonF([points[0]])
        poly.depths = (max(depths),)
        return [(poly, 0.8, axis)]
    front = {}
    for p, z in zip(points, depths):
        front[p.toTuple()] = max(front.get(p.toTuple(), -float("inf")), z)
    poly = _convex_outline(points)
    poly.depths = tuple(front[p.toTuple()] for p in poly)
    return [(poly, 0.8, axis)]


def _mesh_faces(mesh, matrix, basis, camera):
    """Общие видимые грани для просмотра, выбора мышью и редактирования."""
    x, y, z = (QVector3D(*row) for row in matrix)
    vertices = [x * u + y * v + z * w for u, v, w in mesh.vertices]
    dx, dy, dz = basis
    points = [dx * p.x() + dy * p.y() + dz * p.z() for p in vertices]
    depths = [QVector3D.dotProduct(p, camera) for p in vertices]

    def polygon(indices):
        poly = QPolygonF([points[i] for i in indices])
        poly.depths = tuple(depths[i] for i in indices)
        return poly
    determinant = QVector3D.dotProduct(x, QVector3D.crossProduct(y, z))
    if determinant == 0 and mesh.convex:
        return _projected_outline(points, depths, 1)

    light = QVector3D(-0.25, 0.85, 0.42)
    faces = []
    colors = {}
    surfaces = mesh.faces
    if mesh.layer_axis is not None:
        # При взгляде со стороны крепления оно должно перекрывать диск.
        axes = x, y, z
        i = mesh.layer_axis
        normal = QVector3D.crossProduct(axes[i - 2], axes[i - 1])
        if QVector3D.dotProduct(normal, camera) * determinant < 0:
            surfaces = mesh.reverse_faces
    for axis, indices in surfaces:
        a, b, c = (vertices[i] for i in indices[:3])
        normal = QVector3D.crossProduct(b - a, c - a)
        if axis == GLASS:
            # Одна плоскость для обоих направлений взгляда. Прозрачность
            # влияет только на отрисовку, мышь проверяет весь полигон.
            incidence = QVector3D.dotProduct(normal.normalized(), camera)
            if abs(incidence) > 1e-7:
                brush = _glass_brush(incidence)
                faces.append((polygon(indices), brush, GLASS))
            continue
        if determinant < 0:
            normal = -normal
        if QVector3D.dotProduct(normal, camera) <= 0:
            continue
        shade = 0.82 + 0.32 * QVector3D.dotProduct(normal.normalized(), light)
        poly = polygon(mesh.texture_corners if axis == SIGN_FACE else indices)
        if axis in PAINTED_MATERIALS:
            # Одинаковая геометрия использует общую проекцию, цвет bc свой у каждого блока.
            poly.paint_shade = shade
        if isinstance(axis, Material):
            key = axis, round(shade, 2)
            if key not in colors:
                rgb = QColor(axis.value).getRgb()[:3]
                colors[key] = QColor(*(min(255, int(c * shade)) for c in rgb))
            shade = colors[key]
        faces.append((poly, shade, axis))
    # В очень тонких деталях координаты вершин могут совпасть после округления.
    return faces or _projected_outline(points, depths, 1)


def _visible_glass(pane, solids):
    """Закрываем стекло только той частью рамы, которая находится перед его плоскостью."""
    origin = pane[0]
    u, v = pane[1] - origin, pane[2] - origin
    det = u.x() * v.y() - u.y() * v.x()
    if abs(det) < 1e-12:
        return []
    z = pane.depths[0]
    du, dv = pane.depths[1] - z, pane.depths[2] - z
    gx = (du * v.y() - dv * u.y()) / det
    gy = (dv * u.x() - du * v.x()) / det
    visible = QPainterPath()
    visible.addPolygon(pane)
    visible.closeSubpath()
    for poly, _, _ in solids:
        # Ребро стенки может пересекать стекло между двумя вершинами.
        front = QPolygonF()
        distances = [depth - z - gx * (p.x() - origin.x()) - gy * (p.y() - origin.y())
                     for p, depth in zip(poly, poly.depths)]
        for i, point in enumerate(poly):
            a, b = distances[i - 1], distances[i]
            if (a > 0) != (b > 0):
                front.append(poly[i - 1] + (point - poly[i - 1]) * (a / (a - b)))
            if b > 0:
                front.append(point)
        if front.size() >= 3:
            mask = QPainterPath()
            mask.addPolygon(front)
            mask.closeSubpath()
            visible = visible.subtracted(mask)
    return visible.toSubpathPolygons()


def _visible_faces(faces):
    """Грани рамы и открытая часть стекла для отдельного просмотра и редактора."""
    pane = faces[0] if faces[0][2] == GLASS else None
    if pane:
        faces = faces[1:]
    covered = QPainterPath()
    covered.setFillRule(Qt.WindingFill)
    visible = []
    for poly, shade, axis in reversed(faces):
        path = QPainterPath()
        path.addPolygon(poly)
        path.closeSubpath()
        for part in path.subtracted(covered).toSubpathPolygons():
            if part.isClosed():
                part.removeLast()
            if part.size() >= 3:
                visible.append((part, shade, axis))
        covered.addPath(path)
    result = visible[::-1] or list(faces)
    if pane:
        result.extend((part, pane[1], GLASS) for part in _visible_glass(pane[0], faces))
    return result


def _projection_axes(azimuth, elevation):
    """Единый базис для модели, компаса и куба. Ось X игры направлена влево."""
    sa, ca = sin(azimuth), cos(azimuth)
    sb, cb = sin(elevation), cos(elevation)
    return ((QPointF(-ca, -sa * sb), QPointF(0, -cb), QPointF(-sa, ca * sb)),
            QVector3D(-sa * cb, sb, ca * cb))


def _slider_axes(matrix):
    """Сопоставляем мировым X, Y, Z три разных локальных ребра из строк r."""
    lengths = [sqrt(sum(v * v for v in edge)) or 1 for edge in matrix]

    def alignment(order):
        return sum(abs(matrix[i][axis]) / lengths[i] for axis, i in enumerate(order))

    # Выбираем один из шести вариантов на всё время редактирования. Даже
    # после прохода через ноль ползунок управляет той же ячейкой XML.
    return max(permutations(range(3)), key=alignment)


def _stretched_cell(mesh, matrix, basis):
    """Полурёбра ячейки окна при растяжении по глубине (локальная X)."""
    if mesh is None or not mesh.use_grid_bounds or sum(n * n for n in matrix[0]) <= 1 + 1e-6:
        return None
    # Сохраняем наклон рёбер при сдвиге. Габариты по мировым осям его потеряли бы.
    return tuple(sum((axis * n for axis, n in zip(basis, row)), QPointF()) * (size / 2)
                 for row, size in zip(matrix, mesh.grid_size))


def _draw_cell_guide(painter, center, axes):
    """Подложка выбора вокруг vp. В сцену и буфер выбора мышью она не попадает."""
    corners = [center + x + y + z for x in (-axes[0], axes[0])
               for y in (-axes[1], axes[1]) for z in (-axes[2], axes[2])]
    lines, marks = [], []
    for i, start in enumerate(corners):
        # Каждый бит меняет знак одной полуоси. Проводим каждое ребро один раз.
        for bit in (1, 2, 4):
            if i & bit:
                continue
            edge = QLineF(start, corners[i | bit])
            if edge.length() < 2:
                continue
            lines.append(edge)
            fraction = min(0.16, 11 / edge.length())
            marks.extend((QLineF(start, edge.pointAt(fraction)),
                          QLineF(edge.p2(), edge.pointAt(1 - fraction))))
    if not lines:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(199, 73, 62, 20))
    painter.drawPolygon(_convex_outline(corners))
    painter.setPen(QPen(QColor(174, 65, 54, 92), 1, Qt.DashLine))
    painter.drawLines(lines)
    painter.setPen(QPen(QColor(186, 61, 52, 185), 2.5, Qt.SolidLine, Qt.RoundCap))
    painter.drawLines(marks)
    painter.restore()
