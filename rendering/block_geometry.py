"""Геометрия блоков Stormworks. Соответствия именам XML задаются в BLOCK_MESHES."""

from dataclasses import dataclass, replace
from enum import Enum
from functools import lru_cache, partial
from math import cos, hypot, sin, tau


GLASS = "glass"
OUTER_RIM = "outer_rim"
SIGN_FACE = "sign_face"
SIGN_SIZE = 9
SIGNS = ("sign_na", "sign")
BASIC_BLOCKS = ("object", "01_block", "block")


class Material(Enum):
    """Собственный цвет поверхности в общем виде и при редактировании."""

    BLOCK_PAINT = "#FFFFFF"
    WEIGHT_MARK = "#858590"
    DOOR_SEAL = "#272933"
    RUBBER = "#25272D"
    TREAD = "#32343A"
    GROOVE = "#111216"
    RIM = "#B6C0C9"
    STEEL = "#818E99"
    ALLOY = "#E2E7EB"
    HUB = "#373D44"
    BOLT = "#171A1F"
    ARM = "#393F48"
    PIVOT = "#626B78"
    DAMPER = "#9FAEBE"
    COIL = "#CCD3DE"
    PIPE = "#DADDE5"
    PIPE_RIM = "#F08916"
    PIPE_OPENING = "#272128"
    UPHOLSTERY = "#E2E4EC"
    SEAT_FRAME = "#414149"
    HARNESS = "#30313B"
    GRIP = "#1D2027"


PAINTED_MATERIALS = (Material.BLOCK_PAINT, Material.PIPE, Material.UPHOLSTERY)


@dataclass(frozen=True, slots=True, eq=False)
class BlockMesh:
    """Вершины относительно vp в единицах сетки. У граней наружный обход."""

    vertices: tuple
    faces: tuple
    convex: bool = True
    grid_size: tuple = (1, 1, 1)
    use_grid_bounds: bool = False
    sort_center: tuple | None = None
    layer_axis: int | None = None
    reverse_faces: tuple = ()
    preview: "BlockMesh | None" = None
    texture_corners: tuple = ()

    @classmethod
    def from_polygons(cls, polygons, *, convex=True, grid_size=(1, 1, 1), use_grid_bounds=False,
                      sort_center=None):
        """Грань задаётся осью цвета, материалом, GLASS, OUTER_RIM или SIGN_FACE.
        Обход против часовой стрелки снаружи. Общие вершины нумеруются автоматически.
        """
        vertices = {}
        faces = []
        texture_corners = ()
        for axis, polygon in polygons:
            points = tuple(dict.fromkeys(polygon))
            indices = tuple(vertices.setdefault(p, len(vertices)) for p in points)
            if len(indices) < 3:
                raise ValueError("Для грани нужны хотя бы три разные вершины")
            if axis == GLASS:
                sort_center = tuple(sum(coords) / len(points) for coords in zip(*points))
            if axis == SIGN_FACE:
                # После отражения обход грани может измениться. UV привязаны к исходным вершинам.
                texture_corners = indices
            faces.append((axis, indices))
        return cls(tuple(vertices), tuple(faces), convex, grid_size, use_grid_bounds, sort_center,
                   texture_corners=texture_corners)

    @classmethod
    def from_layers(cls, layers, *, axis, grid_size, sort_center):
        """Слои по возрастанию координаты. Внутри слоя порядок отрисовки постоянный."""
        mesh = cls.from_polygons((face for layer in layers for face in layer), convex=False,
                                 grid_size=grid_size, sort_center=sort_center)
        groups = []
        start = 0
        for layer in layers:
            groups.append(mesh.faces[start:start + len(layer)])
            start += len(layer)
        return replace(mesh, layer_axis=axis,
                       reverse_faces=tuple(face for group in reversed(groups) for face in group))

    def bounds(self, matrix, *, grid=True):
        """Границы относительно vp после применения r. Для тени берём только вершины."""
        if grid and self.use_grid_bounds:
            # Тонкая рама всё равно занимает целую ячейку в глубину.
            halves = (sum(abs(n) * size for n, size in zip(axis, self.grid_size)) / 2
                      for axis in zip(*matrix))
            return tuple((-half, half) for half in halves)
        result = []
        for x, y, z in zip(*matrix):
            values = [u * x + v * y + w * z for u, v, w in self.vertices]
            result.append((min(values), max(values)))
        return tuple(result)


def cube(*, painted=False):
    """Единичный куб. У знака строки gc идут по +Z, столбцы по +X на грани +Y."""
    faces = []
    for axis in range(3):
        for sign in (1, -1):
            corners = []
            for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                point = [0, 0, 0]
                point[axis] = sign / 2
                point[(axis+1)%3] = u / 2
                point[(axis+2)%3] = v * sign / 2
                corners.append(tuple(point))
            kind = SIGN_FACE if painted and axis == 1 and sign == 1 else axis
            faces.append((kind, corners))
    return BlockMesh.from_polygons(faces)


def weight_block():
    """Ромб на каждой грани лежит в плоскости корпуса и не меняет габариты."""
    body = cube()
    polygons = []
    for axis, indices in body.faces:
        corners = [body.vertices[i] for i in indices]
        midpoints = [tuple((a + b) / 2 for a, b in zip(corners[i-1], p))
                     for i, p in enumerate(corners)]
        # Между ромбом и углами четыре выпуклых пятиугольника.
        # Грани не перекрываются, поэтому метки не мерцают при вращении.
        mark = [tuple(v if i == axis else v * 0.34 for i, v in enumerate(p))
                for p in midpoints]
        polygons.append((Material.WEIGHT_MARK, mark))
        for i, point in enumerate(corners):
            j = (i + 1) % 4
            polygons.append((Material.BLOCK_PAINT, (midpoints[i], point, midpoints[j], mark[j], mark[i])))
    return replace(BlockMesh.from_polygons(polygons), preview=body)


def straight_door_panel():
    """Панель вдоль X. Уплотнитель на уступе со стороны −Y, выступ со стороны +Z."""
    # Контур в плоскости YZ. После r = diag(1, −1, −1) уступ смотрит вверх.
    profile = ((-0.5, 0), (-0.25, 0), (-0.25, -0.5), (0.5, -0.5),
               (0.5, 0.5), (-0.25, 0.5), (-0.5, 0.5))
    left, right = (tuple((x, y, z) for y, z in profile) for x in (-0.5, 0.5))
    polygons = []
    for i in range(len(profile)):
        material = Material.DOOR_SEAL if i == 2 else Material.BLOCK_PAINT
        polygons.append((material, (left[i-1], left[i], right[i], right[i-1])))
    # Вогнутый торец делится по границе уплотнителя, без внутренней стенки.
    for end, order in ((left, -1), (right, 1)):
        polygons.append((Material.BLOCK_PAINT, (end[4], end[5], end[1], end[2], end[3])[::order]))
        polygons.append((Material.DOOR_SEAL, (end[0], end[1], end[5], end[6])[::order]))
    return BlockMesh.from_polygons(polygons, convex=False)


def wedge(length):
    """Скос шириной и высотой в один блок. vp — центр высокой крайней ячейки."""
    if not isinstance(length, int) or length < 1:
        raise ValueError("Длина скоса должна быть целым положительным числом")

    def section(i):
        z = 0.5 - length + i
        top = -0.5 + i / length
        return ((-0.5, -0.5, z), (0.5, -0.5, z), (-0.5, top, z), (0.5, top, z))

    polygons = []
    left, right, upper_left, upper_right = section(0)
    for i in range(1, length + 1):
        a, b, c, d = section(i)
        # Стыки ячеек остаются видны, внутренних перегородок нет.
        polygons.extend((
            (0, (left, a, c, upper_left)),
            (0, (right, upper_right, d, b)),
            (1, (left, right, b, a)),
            (1, (upper_left, c, d, upper_right)),
        ))
        left, right, upper_left, upper_right = a, b, c, d
    polygons.append((2, (left, right, upper_right, upper_left)))
    return BlockMesh.from_polygons(polygons, grid_size=(1, 1, length))


def pyramid(length):
    """Угловой скос с треугольным торцом в ячейке vp и остриём вдоль −Z."""
    if not isinstance(length, int) or length < 1:
        raise ValueError("Длина пирамиды должна быть целым положительным числом")

    def section(i):
        z = 0.5 - length + i
        span = i / length
        return ((0.5, -0.5, z), (0.5, -0.5 + span, z), (0.5 - span, -0.5, z))

    polygons = []
    a, b, c = section(0)
    for i in range(1, length + 1):
        d, e, f = section(i)
        # В острие три начальные вершины совпадают. Внутренних торцов нет.
        polygons.extend(((0, (a, b, e, d)), (2, (b, c, f, e)), (1, (c, a, d, f))))
        a, b, c = d, e, f
    polygons.append((2, (a, b, c)))
    return BlockMesh.from_polygons(polygons, grid_size=(1, 1, length))


def inverse_pyramid(length):
    """Ячейки со срезанным углом −X, +Y, −Z. Полный торец находится у vp."""
    if not isinstance(length, int) or length < 1:
        raise ValueError("Длина обратной пирамиды должна быть целым положительным числом")

    def section(i):
        z = 0.5 - length + i
        span = i / length
        return ((0.5, -0.5, z), (0.5, 0.5, z), (0.5 - span, 0.5, z),
                (-0.5, -0.5 + span, z), (-0.5, -0.5, z))

    # На одном конце сечение треугольное, на другом квадратное. Между
    # ними пять сторон. Совпавшие вершины убирает BlockMesh.from_polygons.
    start = section(0)
    polygons = [(2, start[::-1])]
    for i in range(1, length + 1):
        end = section(i)
        for j, axis in enumerate((1, 0, 1, 2, 0)):
            polygons.append((axis, (start[j-1], start[j], end[j], end[j-1])))
        start = end
    polygons.append((2, start))
    return BlockMesh.from_polygons(polygons, grid_size=(1, 1, length))


def window_frame(width=1, height=1, *, depth=0.24, rim=0.08):
    """Наружная плоскость рамы совпадает с гранью −X ячейки, vp остаётся в центре."""
    if depth <= 0 or not 0 < 2 * rim < min(width, height):
        raise ValueError("Проверьте толщину и размеры рамы")

    def ring(x, inset):
        y, z = height / 2 - inset, width / 2 - inset
        return ((x, -y, -z), (x, y, -z), (x, y, z), (x, -y, z))

    # До применения r рама занимает только край ячейки от −0,50 до −0,26.
    # При растяжении вместе с глубиной растёт и расстояние от vp до стекла.
    outside = -0.5
    inside = outside + depth
    outer, inner = ring(outside, 0), ring(inside, 0)
    outer_lip, inner_lip = ring(outside, rim), ring(inside, rim)
    walls, sides, rims = [], [], []
    for i, axis in enumerate((2, 1, 2, 1)):
        j = (i + 1) % 4
        walls.append((axis, (outer_lip[i], inner_lip[i], inner_lip[j], outer_lip[j])))
        sides.append((axis, (outer[i], outer[j], inner[j], inner[i])))
        rims.append((0, (inner[i], inner[j], inner_lip[j], inner_lip[i])))
        rims.append((OUTER_RIM, (outer[i], outer_lip[i], outer_lip[j], outer[j])))
    # Стекло входит в геометрию выбора. Рама перекрывает его края под углом.
    pane = (GLASS, ring((outside + inside) / 2, rim))
    return BlockMesh.from_polygons([pane] + walls + sides + rims, convex=False,
                                   grid_size=(1, height, width), use_grid_bounds=True)


def _wheel_scale(size):
    """По пяти видам сбоку при wheel_size от 1 до 2 диаметр растёт с 240 до 330 пикселей."""
    return 1 + (size - 1) * 0.375


def _join_rings(layer, a, b, material):
    """Боковые грани между сечениями с одинаковым обходом."""
    for i in range(len(a)):
        layer.append((material, (a[i - 1], a[i], b[i], b[i - 1])))


def _strut(parts, start, end, radius, material=Material.ARM, *, thickness=None, sides=8):
    """Замкнутая перекладина между двумя точками с прямоугольным или круглым сечением."""
    dx, dy, dz = (b - a for a, b in zip(start, end))
    length, yz = hypot(dx, dy, dz), hypot(dy, dz)
    if yz:
        u = (yz / length, -dx * dy / (length * yz), -dx * dz / (length * yz))
        v = (0, dz / yz, -dy / yz)
    else:
        u, v = (0, 1, 0), (0, 0, dx / length)
    if thickness is not None:
        section = ((radius, thickness), (-radius, thickness),
                   (-radius, -thickness), (radius, -thickness))
    else:
        section = [(radius * cos(tau * i / sides), radius * sin(tau * i / sides))
                   for i in range(sides)]
    offsets = [tuple(x * a + y * b for a, b in zip(u, v)) for x, y in section]
    a, b = (tuple(tuple(p + q for p, q in zip(origin, delta)) for delta in offsets)
            for origin in (start, end))
    parts.extend(((material, a[::-1]), (material, b)))
    _join_rings(parts, a, b, material)


def pipe(name):
    """Восьмигранная труба. Выходы в центрах граней ячейки, vp в её центре."""
    parts = []
    # В тройнике делим две плоские грани пополам для стыка без внутренних стенок.
    k = 2 ** 0.5 - 1
    section = [(1, k), (k, 1), (-k, 1), (-1, k), (-1, -k), (-k, -1), (k, -1), (1, -k)]
    if name == "trans_t":
        section.insert(6, (0, -1))
        section.insert(2, (0, 1))

    def ring(point, radius=0.207):
        return tuple(point(radius * u, radius * z) for u, z in section)

    def outlet(axis, sign):
        def end(distance, radius):
            if axis == 0:
                return ring(lambda u, z: (distance * sign, u, z), radius)
            return ring(lambda u, z: (-u, distance * sign, z), radius)

        neck = end(0.40, 0.207)
        rings = (neck, end(0.40, 0.25), end(0.50, 0.25), end(0.50, 0.205))
        for a, b, material in zip(rings, rings[1:], (Material.PIPE, Material.PIPE, Material.PIPE_RIM)):
            _join_rings(parts, a[::sign], b[::sign], material)
        parts.append((Material.PIPE_OPENING, rings[-1][::sign]))
        return neck

    start = outlet(0, -1)
    if name == "trans_straight":
        _join_rings(parts, start, outlet(0, 1), Material.PIPE)
    elif name == "trans_angle":
        # Фаска на повороте шире снаружи, чем у внутреннего угла.
        entry = ring(lambda u, z: (-u - 0.25 * (0.25 - u), u, z))
        exit_ring = ring(lambda u, z: (-u, u + 0.25 * (0.25 - u), z))
        _join_rings(parts, start, entry, Material.PIPE)
        _join_rings(parts, entry, exit_ring, Material.PIPE)
        _join_rings(parts, exit_ring, outlet(1, 1), Material.PIPE)
    elif name == "trans_t":
        _join_rings(parts, start, ring(lambda u, z: (-abs(u), u, z)), Material.PIPE)
        for side in (-1, 1):
            joint = ring(lambda u, z: (-u, side * max(u, 0), z))
            _join_rings(parts, joint[::side], outlet(1, side)[::side], Material.PIPE)
    else:
        raise ValueError(name)
    return BlockMesh.from_polygons(parts, convex=False)


def _seat_box(parts, material, base, size, *, bevel=0, lean=0):
    """Панель с центром нижней грани в base. Наклон сдвигает верх вдоль Z."""
    x, y, z = base
    width, height, depth = size

    def section(h, inset):
        a, b = width / 2 - inset, depth / 2 - inset
        k = bevel
        corners = ((-a+k, b), (a-k, b), (a, b-k), (a, -b+k),
                   (a-k, -b), (-a+k, -b), (-a, -b+k), (-a, b-k))
        if not k:
            corners = corners[::2]
        return tuple((x + u, y + h, z + v + h * lean) for u, v in corners)

    bottom, top = section(0, bevel), section(height, bevel)
    parts.extend(((material, bottom[::-1]), (material, top)))
    if bevel:
        a, b = section(bevel, 0), section(height - bevel, 0)
        _join_rings(parts, bottom, a, material)
        _join_rings(parts, a, b, material)
        _join_rings(parts, b, top, material)
    else:
        _join_rings(parts, bottom, top, material)


def _seat_body(parts, racing, preview):
    """Опора, подушка, наклонная спинка, подголовник и два плечевых ремня."""
    box = partial(_seat_box, parts)
    pad, frame = Material.UPHOLSTERY, Material.SEAT_FRAME
    # Нижняя плита продолжается по +Z до рычага либо рулевой колонки.
    box(frame, (0, -0.5, 0.5 if racing else 0), (1, 0.09, 4 if racing else 3))
    for side in (-1, 1):
        box(frame, (side * 1.425, -0.5, -0.5), (0.15, 0.09, 2))
        for z in (-1.425, 0.425):
            box(frame, (side * 0.925, -0.5, z), (0.85, 0.09, 0.15))
        if not preview:
            _strut(parts, (side * 0.5, -0.455, -0.64), (side * 1.36, -0.455, 0.37),
                   0.073, frame, thickness=0.044)
        box(Material.HUB, (side * 0.67, -0.43, -0.53), (0.14, 0.73, 1.09))
    box(frame, (0, 0.16, -0.22), (1.65, 0.26, 1.97))
    box(pad, (0, 0.39, -0.06), (1.91, 0.6, 2.06), bevel=0 if preview else 0.13)
    lean = -0.105
    box(pad, (0, 0.85, -0.90), (1.76, 2.61, 0.60), bevel=0 if preview else 0.125, lean=lean)
    box(frame, (0, 3.38, -1.16), (0.68, 0.31, 0.23))
    box(pad, (0, 3.59, -1.19), (1.12, 0.91, 0.52), bevel=0 if preview else 0.115)
    for side in (-1, 1):
        if racing:
            # Выступающие боковины спортивной спинки.
            box(pad, (side * 0.86, 0.89, -0.73), (0.35, 2.39, 0.86),
                bevel=0 if preview else 0.085, lean=-0.14)
        x = side * 0.39
        box(Material.HARNESS, (x, 0.97, -0.595), (0.235, 2.45, 0.079), lean=lean)
        if not preview:
            box(Material.HARNESS, (x, 0.964, -0.46), (0.235, 0.063, 0.335))
            box(Material.HARNESS, (x, 3.35, -1.03), (0.235, 0.12, 0.42), lean=lean)
            box(Material.RIM, (x, 2.04, -0.685), (0.304, 0.345, 0.087), lean=lean)
            box(Material.HARNESS, (x, 2.09, -0.642), (0.208, 0.245, 0.026), lean=lean)


def _joystick(parts, preview):
    """Шарнир, изогнутая стойка и рукоятка компактного сиденья."""
    rod = partial(_strut, parts)
    _seat_box(parts, Material.HUB, (0, -0.42, 1.095), (0.48, 0.095, 0.57))
    rod((-0.18, -0.29, 1.12), (0.18, -0.29, 1.12), 0.165, Material.GRIP)
    path = ((0, -0.27, 1.12), (0, -0.08, 1.44), (0, 0.44, 1.44),
            (0, 0.71, 1.103), (0, 1.12, 1.103), (0, 1.25, 1.186))
    for a, b in zip(path, path[1:]):
        rod(a, b, 0.055, Material.STEEL, sides=5 if preview else 8)
    if not preview:
        rod((0, 0.69, 1.103), (0, 0.83, 1.103), 0.086, Material.GRIP)
    rod((0, 1.19, 1.18), (0, 1.74, 1.145), 0.092, Material.GRIP)
    rod((0, 1.69, 1.146), (0, 1.81, 1.119), 0.119, Material.GRIP)


def _steering_wheel(parts, preview):
    """Отдельная колонка с наклонным рулём. Между ободом и спицами остаются просветы."""
    box = partial(_seat_box, parts)
    box(Material.SEAT_FRAME, (0, -0.5, 2), (1, 1.97, 1), bevel=0 if preview else 0.075)
    box(Material.HUB, (0, 1.43, 2.01), (0.64, 0.35, 0.62), bevel=0 if preview else 0.065)

    def point(x, y, h=0):
        # Ось колонки направлена вверх и к водителю.
        return (x, 2.03 + 0.96*y + 0.28*h, 1.125 + 0.28*y - 0.96*h)

    rod = partial(_strut, parts)
    rod(point(0, 0, -1.03), point(0, 0), 0.127, Material.HUB)
    rod(point(0, 0, -0.14), point(0, 0, 0.105), 0.203, Material.GRIP)
    polygon = ((-0.42, 0.72), (0.42, 0.72), (0.76, 0.41), (0.83, 0.19),
               (0.81, -0.28), (0.47, -0.65), (-0.47, -0.65), (-0.81, -0.28),
               (-0.83, 0.19), (-0.76, 0.41))
    for i, (x, y) in enumerate(polygon):
        rod(point(*polygon[i-1]), point(x, y), 0.078, Material.GRIP, sides=6)
    for x, y in ((-0.82, 0.09), (0.82, 0.09), (0, -0.65)):
        rod(point(0, 0), point(x, y), 0.067, Material.GRIP, thickness=0.055)


def seat(*, racing=False):
    """Сиденье смотрит по +Z. vp находится в центре нижнего ряда под подушкой."""
    def assemble(preview):
        parts = []
        _seat_body(parts, racing, preview)
        controls = _steering_wheel if racing else _joystick
        controls(parts, preview)
        return BlockMesh.from_polygons(parts, convex=False, grid_size=(3, 5, 4 if racing else 3),
                                       sort_center=(0, 2, 0.5 if racing else 0))

    return replace(assemble(False), preview=assemble(True))


_SHOCK_AXIS = ((0, 1.02, -1.37), (0, 1.40, 0.41))


@lru_cache(maxsize=2)
def _suspension(preview):
    """Неподвижная подвеска 3×3. Локальная Y идёт к ступице, −Z к верху пружины."""
    parts = []

    strut = partial(_strut, parts)

    # Открытая опора и два нижних рычага, сходящиеся у ступицы.
    for side in (-1, 1):
        x = side * 0.42
        strut((x, -0.42, -0.43), (x, -0.42, 0.43), 0.075, thickness=0.08)
        strut((x, -0.49, -0.42), (x, 0.50, -0.42), 0.075, thickness=0.075)
        strut((x, -0.46, 0.41), (side * 0.10, 1.45, 0.41), 0.07, thickness=0.075)
        # Наклонная щека от верхней перекладины к оси амортизатора.
        outline = ((0.41, -0.42), (0.94, -1.39), (1.11, -1.35), (0.73, 0.01))
        a, b = (tuple((side * (0.42 - 0.34 * (y - 0.41)) + offset, y, z)
                      for y, z in outline) for offset in (-0.07, 0.07))
        parts.extend(((Material.ARM, a[::-1]), (Material.ARM, b)))
        _join_rings(parts, a, b, Material.ARM)
        if not preview:
            strut((x, -0.22, 0.40), (side * 0.31, 0.72, -0.07), 0.060, thickness=0.072)
    for y, z in ((-0.42, -0.42), (-0.42, 0.41), (0.42, -0.42)):
        strut((-0.49, y, z), (0.49, y, z), 0.075, thickness=0.075)
    strut((0, 1.40, 0.44), (0, 1.40, -0.12), 0.15, thickness=0.105)
    strut((-0.27, 1.02, -1.37), (0.27, 1.02, -1.37), 0.095, Material.PIVOT)
    strut((-0.22, 1.40, 0.41), (0.22, 1.40, 0.41), 0.09, Material.PIVOT)
    top, bottom = _SHOCK_AXIS
    if preview:
        strut(top, bottom, 0.20, Material.DAMPER, sides=6)
        return parts

    # Витки идут по спирали вокруг наклонного амортизатора.
    dy, dz = bottom[1] - top[1], bottom[2] - top[2]
    length = hypot(dy, dz)
    ny, nz = dy / length, dz / length

    def axis(t):
        return (0, top[1] + dy * t, top[2] + dz * t)

    strut(top, bottom, 0.079, Material.DAMPER)
    strut(axis(0.12), axis(0.66), 0.137, Material.DAMPER)
    for t in (0.12, 0.86):
        strut(axis(t - 0.025), axis(t + 0.025), 0.235, Material.PIVOT, sides=10)
    previous = None
    for i in range(51):
        _, y, z = axis(0.15 + 0.68 * i / 50)
        angle = tau * i / 10
        ring = []
        for j in range(5):
            r = 0.205 + 0.046 * cos(tau * j / 5)
            h = -0.046 * sin(tau * j / 5)
            v = r * sin(angle)
            ring.append((r * cos(angle), y + v * nz + h * ny, z - v * ny + h * nz))
        if previous is not None:
            # Сечение поворачивается вдоль спирали. Четыре точки не лежат
            # в одной плоскости, поэтому явно задаём общую диагональ CPU и Vulkan.
            for j in range(len(ring)):
                a, b, c, d = previous[j-1], previous[j], ring[j], ring[j-1]
                parts.extend(((Material.COIL, (a, b, c)), (Material.COIL, (a, c, d))))
        previous = ring
    return parts


@lru_cache(maxsize=32)
def wheel_3x3(*, mirrored=False, size=1.0, suspension=False, inverted=False, flip_x=False):
    """Колесо с неподвижным креплением в vp. Центр шины находится на Y = ±1 или ±2."""
    scale = _wheel_scale(size)
    center = 2 if suspension else 1
    mount, shaft, wheel = [], [], []

    def ring(y, radius, count=16, cx=0, cz=0):
        # Обход против часовой стрелки при взгляде со стороны +Y.
        return tuple((cx + radius * cos(tau * i / count), y, cz - radius * sin(tau * i / count))
                     for i in range(count))

    def band(a, b, material, layer=wheel):
        _join_rings(layer, a, b, material)

    # Квадратное основание с сужением и металлическая полуось.
    def square(y, r):
        return ((r, y, r), (r, y, -r), (-r, y, -r), (-r, y, r))

    if suspension:
        flange = ring(1.29, 0.19, 12)
        shaft.append((Material.PIVOT, flange[::-1]))
        band(flange, ring(1.54, 0.19, 12), Material.RIM, shaft)
    else:
        base, neck = square(-0.5, 0.5), square(0.18, 0.36)
        mount.append((Material.HUB, base[::-1]))
        band(base, neck, Material.HUB, mount)
        mount.append((Material.HUB, neck))
        band(ring(0.18, 0.22, 12), ring(0.54, 0.22, 12), Material.RIM, shaft)

    # Диск и восемь болтов скрываются за ободом и шиной при взгляде с ребра.
    wheel.append((Material.STEEL, ring(0.54, 0.64)[::-1]))
    wheel.append((Material.RIM, ring(1.42, 0.54)))
    for x, _, z in ring(1.42, 0.47, 8):
        # Головки выступают над диском. Совпадающие плоскости мерцают при повороте.
        head = ring(1.44, 0.056, 6, x, z)
        band(ring(1.42, 0.056, 6, x, z), head, Material.BOLT)
        wheel.append((Material.BOLT, head))
    band(ring(1.42, 0.33), ring(1.49, 0.28), Material.ALLOY)
    band(ring(1.49, 0.28), ring(1.49, 0.23), Material.STEEL)
    wheel.append((Material.BOLT, ring(1.49, 0.23)))
    band(ring(1.49, 0.59), ring(1.42, 0.54), Material.STEEL)
    band(ring(1.46, 0.64), ring(1.49, 0.59), Material.ALLOY)

    # Профиль шины от внутреннего борта к наружному.
    band(ring(0.54, 0.64), ring(0.50, 1.06), Material.RUBBER)
    band(ring(0.50, 1.06), ring(0.55, 1.34), Material.RUBBER)
    band(ring(0.55, 1.34), ring(0.65, 1.50), Material.RUBBER)

    # Координаты канавки по ширине шины и вдоль сектора протектора.
    groove = ((0.65, 0.16), (1, 0.73), (1.35, 0.16))
    if suspension:
        groove = ((0.65, 0.20), (0.78, 0.40), (0.88, 0.16), (1.17, 0.78), (1.35, 0.42))
    tread = ring(1, 1.50)
    for i, (x, _, z) in enumerate(tread):
        x0, _, z0 = tread[i - 1]

        def point(y, t):
            return (x0 + (x - x0) * t, y, z0 + (z - z0) * t)

        for (a, start), (b, end) in zip(groove, groove[1:]):
            left = [point(a, t) for t in (0, start, start + 0.10, 1)]
            right = [point(b, t) for t in (0, end, end + 0.10, 1)]
            for j, material in enumerate((Material.TREAD, Material.GROOVE, Material.TREAD)):
                wheel.append((material, (left[j], left[j + 1], right[j + 1], right[j])))

    band(ring(1.35, 1.50), ring(1.45, 1.34), Material.RUBBER)
    band(ring(1.45, 1.34), ring(1.50, 1.06), Material.RUBBER)
    band(ring(1.50, 1.06), ring(1.46, 0.64), Material.RUBBER)

    def assemble(body, preview=False):
        # Масштабируем по трём осям вокруг ступицы, сохраняя точки крепления.
        if scale != 1 or suspension:
            body = [(m, [(x * scale, center + (y - 1) * scale, z * scale) for x, y, z in poly])
                    for m, poly in body]
        if scale < 1:
            # Втулка диска соединяет узкое колесо с концом штатной полуоси.
            band(ring(center - 0.46, 0.19), ring(center - 0.46 * scale, 0.19), Material.STEEL, body)
        layers = [_suspension(preview) if suspension else mount, shaft, body]
        sx, sy, sz = (-1 if flag else 1 for flag in (flip_x, mirrored, inverted))
        if flip_x or mirrored or inverted:
            order = sx * sy * sz
            layers = [[(m, [(sx * x, sy * y, sz * z) for x, y, z in poly[::order]]) for m, poly in layer]
                      for layer in layers[::sy]]
        width = max(scale, center + 0.5 + scale / 2)
        height = max(3 * scale, 1.465 + 1.5 * scale) if suspension else 3 * scale
        return BlockMesh.from_layers(layers, axis=1, grid_size=(3 * scale, width, height),
                                     sort_center=(0, center * sy, 0))

    # На дальнем плане болты и канавки меньше пикселя. Сохраняем контур и полуось.
    small = [(Material.RUBBER, ring(0.50, 1.34)[::-1]), (Material.STEEL, ring(0.50, 0.64)[::-1]),
             (Material.RUBBER, ring(1.50, 1.34)), (Material.RIM, ring(1.50, 0.64)),
             (Material.BOLT, ring(1.50, 0.23))]
    band(ring(0.50, 1.34), ring(0.65, 1.50), Material.RUBBER, small)
    band(ring(0.65, 1.50), ring(1.35, 1.50), Material.TREAD, small)
    band(ring(1.35, 1.50), ring(1.50, 1.34), Material.RUBBER, small)
    return replace(assemble(wheel), preview=assemble(small, preview=True))


# Для нового размера достаточно одной строки с точным значением <c d="...">.
# Неизвестные имена рендерятся стандартным кубом.
WHEELS_3X3 = ("wheel_advanced_3", "wheel_advanced_3_sus")
PIPES = ("trans_straight", "trans_angle", "trans_t")
SEATS = ("seat_compact", "seat_racing")
_PYRAMIDS = {"03_pyramid": 1, "06_pyramid_2": 2, "09_pyramid_4": 4}
_INVERSE_PYRAMIDS = {"04_invpyramid": 1, "07_invpyramid_2": 2, "10_invpyramid_4": 4}
BLOCK_MESHES = {
    "01_block_weight": weight_block(),
    "door_panel_straight": straight_door_panel(),
    **dict.fromkeys(SIGNS, cube(painted=True)),
    "02_wedge": wedge(1),
    "05_wedge_2": wedge(2),
    "08_wedge_4": wedge(4),
    "window_1x1": window_frame(),
    **{name: pyramid(length) for name, length in _PYRAMIDS.items()},
    **{name: inverse_pyramid(length) for name, length in _INVERSE_PYRAMIDS.items()},
    **{name: pipe(name) for name in PIPES},
    "seat_compact": seat(),
    "seat_racing": seat(racing=True),
    "wheel_advanced_3": wheel_3x3(),
    "wheel_advanced_3_sus": wheel_3x3(suspension=True),
}

_WEDGES = frozenset(("02_wedge", "05_wedge_2", "08_wedge_4"))


def default_rotation(name):
    """Ориентация без r. У малого скоса высокая стенка смотрит по +X."""
    return DEFAULT_ROTATIONS.get(name, "1,0,0,0,1,0,0,0,1")


DEFAULT_ROTATIONS = {
    "door_panel_straight": "0,0,1,-1,0,0,0,-1,0",
    **dict.fromkeys(SIGNS, "0,0,1,-1,0,0,0,-1,0"),
    "wheel_advanced_3": "0,0,-1,-1,0,0,0,1,0",
    "wheel_advanced_3_sus": "0,0,1,-1,0,0,0,-1,0",
    **dict.fromkeys((*_PYRAMIDS, *_INVERSE_PYRAMIDS), "0,0,1,-1,0,0,0,-1,0"),
    **dict.fromkeys(PIPES, "0,0,1,-1,0,0,0,-1,0"),
    "02_wedge": "0,0,-1,0,1,0,1,0,0",
}


@lru_cache(maxsize=128)
def _mirrored_mesh(mesh, mask):
    """Отражаем вершины вместе с нормалями и точкой фокуса."""
    sx, sy, sz = (-1 if mask & bit else 1 for bit in (1, 2, 4))
    vertices = tuple((sx * x, sy * y, sz * z) for x, y, z in mesh.vertices)
    faces = mesh.faces
    if sx * sy * sz < 0:
        faces = tuple((axis, ids[::-1]) for axis, ids in faces)
    center = mesh.sort_center
    if center is not None:
        center = (sx * center[0], sy * center[1], sz * center[2])
    preview = _mirrored_mesh(mesh.preview, mask) if mesh.preview else None
    return replace(mesh, vertices=vertices, faces=faces, sort_center=center, preview=preview)


def block_mesh(name, flags=None, wheel_size=None):
    """Отражаем в локальных координатах до применения матрицы r."""
    if not flags and wheel_size is None:
        return BLOCK_MESHES.get(name)
    mask = int(flags) if flags in ("1", "2", "3", "4", "5", "6", "7") else 0
    if name in WHEELS_3X3:
        size = 1
        if wheel_size is not None:
            try:
                size = float(str(wheel_size).replace(",", "."))
            except ValueError:
                size = 1
            # Неполный ввод и технические значения не должны заслонять всю сцену.
            if not (0 <= size and 3 * _wheel_scale(size) <= 200):
                size = 1
        if size != 1 or mask:
            return wheel_3x3(mirrored=bool(mask & 2), size=size,
                             suspension=name == "wheel_advanced_3_sus",
                             inverted=bool(mask & 4), flip_x=bool(mask & 1))
    if mask and (name in _PYRAMIDS or name in _INVERSE_PYRAMIDS or name in PIPES
                 or name in SEATS or name in SIGNS):
        return _mirrored_mesh(BLOCK_MESHES[name], mask)
    if name == "window_1x1" and mask & 1:
        return _mirrored_mesh(BLOCK_MESHES[name], 1)
    if (name in _WEDGES or name == "door_panel_straight") and mask & 6:
        return _mirrored_mesh(BLOCK_MESHES[name], mask & 6)
    return BLOCK_MESHES.get(name)
