"""Геометрия блоков Stormworks. Соответствия именам XML задаются в BLOCK_MESHES."""

from dataclasses import dataclass, replace
from enum import Enum
from functools import lru_cache
from math import cos, sin, tau


GLASS = "glass"
OUTER_RIM = "outer_rim"


class Material(Enum):
    """Собственный цвет поверхности в общем виде и при редактировании."""

    RUBBER = "#25272D"
    TREAD = "#32343A"
    GROOVE = "#111216"
    RIM = "#B6C0C9"
    STEEL = "#818E99"
    ALLOY = "#E2E7EB"
    HUB = "#373D44"
    BOLT = "#171A1F"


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

    @classmethod
    def from_polygons(cls, polygons, *, convex=True, grid_size=(1, 1, 1), use_grid_bounds=False,
                      sort_center=None):
        """Грань задаётся осью цвета (0/1/2), материалом, стеклом GLASS или ободом OUTER_RIM.
        Обход против часовой стрелки снаружи. Общие вершины нумеруются автоматически.
        """
        vertices = {}
        faces = []
        for axis, polygon in polygons:
            points = tuple(dict.fromkeys(polygon))
            indices = tuple(vertices.setdefault(p, len(vertices)) for p in points)
            if len(indices) < 3:
                raise ValueError("Для грани нужны хотя бы три разные вершины")
            if axis == GLASS:
                sort_center = tuple(sum(coords) / len(points) for coords in zip(*points))
            faces.append((axis, indices))
        return cls(tuple(vertices), tuple(faces), convex, grid_size, use_grid_bounds, sort_center)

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

    def bounds(self, matrix):
        """Границы после применения r, по-прежнему относительно точки vp."""
        if self.use_grid_bounds:
            # Тонкая рама всё равно занимает целую ячейку в глубину.
            halves = (sum(abs(n) * size for n, size in zip(axis, self.grid_size)) / 2
                      for axis in zip(*matrix))
            return tuple((-half, half) for half in halves)
        result = []
        for x, y, z in zip(*matrix):
            values = [u * x + v * y + w * z for u, v, w in self.vertices]
            result.append((min(values), max(values)))
        return tuple(result)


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


def window_frame(width=1, height=1, *, depth=0.25, rim=0.07):
    """Наружная плоскость рамы совпадает с гранью −X ячейки, vp остаётся в центре."""
    if depth <= 0 or not 0 < 2 * rim < min(width, height):
        raise ValueError("Проверьте толщину и размеры рамы")

    def ring(x, inset):
        y, z = height / 2 - inset, width / 2 - inset
        return ((x, -y, -z), (x, y, -z), (x, y, z), (x, -y, z))

    # Смещение задаём до применения r, чтобы оно следовало повороту и масштабу окна.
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


def wheel_3x3(*, mirrored=False):
    """Штатное колесо. Центр крепления в vp, центр шины на одну ячейку дальше по Y."""
    mount, shaft, wheel = [], [], []

    def ring(y, radius, count=16, cx=0, cz=0):
        # Обход против часовой стрелки при взгляде со стороны +Y.
        return tuple((cx + radius * cos(tau * i / count), y, cz - radius * sin(tau * i / count))
                     for i in range(count))

    def band(a, b, material, layer=wheel):
        for i in range(len(a)):
            layer.append((material, (a[i - 1], a[i], b[i], b[i - 1])))

    # Квадратное основание с сужением и металлическая полуось.
    def square(y, r):
        return ((r, y, r), (r, y, -r), (-r, y, -r), (-r, y, r))

    base, neck = square(-0.5, 0.5), square(0.18, 0.36)
    mount.append((Material.HUB, base[::-1]))
    band(base, neck, Material.HUB, mount)
    mount.append((Material.HUB, neck))
    band(ring(0.18, 0.22, 12), ring(0.54, 0.22, 12), Material.RIM, shaft)

    # Диск и восемь болтов скрываются за ободом и шиной при взгляде с ребра.
    wheel.append((Material.STEEL, ring(0.54, 0.64)[::-1]))
    wheel.append((Material.RIM, ring(1.42, 0.54)))
    for x, _, z in ring(1.42, 0.47, 8):
        wheel.append((Material.BOLT, ring(1.42, 0.056, 6, x, z)))
    band(ring(1.42, 0.33), ring(1.49, 0.28), Material.ALLOY)
    band(ring(1.49, 0.28), ring(1.49, 0.23), Material.STEEL)
    wheel.append((Material.BOLT, ring(1.49, 0.23)))
    band(ring(1.49, 0.59), ring(1.42, 0.54), Material.STEEL)
    band(ring(1.46, 0.64), ring(1.49, 0.59), Material.ALLOY)

    # Профиль шины от внутреннего борта к наружному.
    band(ring(0.54, 0.64), ring(0.50, 1.06), Material.RUBBER)
    band(ring(0.50, 1.06), ring(0.55, 1.34), Material.RUBBER)
    band(ring(0.55, 1.34), ring(0.65, 1.50), Material.RUBBER)

    # V-образные канавки лежат в тех же плоскостях, что и шашки протектора.
    # Участки стыкуются без наложения, в том числе при взгляде изнутри.
    tread = ring(1, 1.50)
    for i, (x, _, z) in enumerate(tread):
        x0, _, z0 = tread[i - 1]

        def point(y, t):
            return (x0 + (x - x0) * t, y, z0 + (z - z0) * t)

        for a, b, start, end in ((0.65, 1, 0.16, 0.73), (1, 1.35, 0.73, 0.16)):
            left = [point(a, t) for t in (0, start, start + 0.10, 1)]
            right = [point(b, t) for t in (0, end, end + 0.10, 1)]
            for j, material in enumerate((Material.TREAD, Material.GROOVE, Material.TREAD)):
                wheel.append((material, (left[j], left[j + 1], right[j + 1], right[j])))

    band(ring(1.35, 1.50), ring(1.45, 1.34), Material.RUBBER)
    band(ring(1.45, 1.34), ring(1.50, 1.06), Material.RUBBER)
    band(ring(1.50, 1.06), ring(1.46, 0.64), Material.RUBBER)

    def assemble(body):
        layers = [mount, shaft, body]
        if mirrored:
            # Отражение меняет и обход вершин, и порядок слоёв вдоль оси.
            layers = [[(m, [(x, -y, z) for x, y, z in reversed(poly)]) for m, poly in layer]
                      for layer in reversed(layers)]
        return BlockMesh.from_layers(layers, axis=1, grid_size=(3, 2, 3),
                                     sort_center=(0, -1 if mirrored else 1, 0))

    # На дальнем плане болты и канавки меньше пикселя. Сохраняем контур и полуось.
    small = [(Material.RUBBER, ring(0.50, 1.34)[::-1]), (Material.STEEL, ring(0.50, 0.64)[::-1]),
             (Material.RUBBER, ring(1.50, 1.34)), (Material.RIM, ring(1.50, 0.64)),
             (Material.BOLT, ring(1.50, 0.23))]
    band(ring(0.50, 1.34), ring(0.65, 1.50), Material.RUBBER, small)
    band(ring(0.65, 1.50), ring(1.35, 1.50), Material.TREAD, small)
    band(ring(1.35, 1.50), ring(1.50, 1.34), Material.RUBBER, small)
    return replace(assemble(wheel), preview=assemble(small))


# Для нового размера достаточно одной строки с точным значением <c d="...">.
# Неизвестные имена рендерятся стандартным кубом.
BLOCK_MESHES = {
    "02_wedge": wedge(1),
    "05_wedge_2": wedge(2),
    "08_wedge_4": wedge(4),
    "window_1x1": window_frame(),
    "wheel_advanced_3": wheel_3x3(),
}

_MIRRORED_WHEEL = wheel_3x3(mirrored=True)
_WEDGES = frozenset(("02_wedge", "05_wedge_2", "08_wedge_4"))


def default_rotation(name):
    """Ориентация без r. У малого скоса высокая стенка смотрит по +X."""
    return DEFAULT_ROTATIONS.get(name, "1,0,0,0,1,0,0,0,1")


DEFAULT_ROTATIONS = {
    "wheel_advanced_3": "0,0,-1,-1,0,0,0,1,0",
    "02_wedge": "0,0,-1,0,1,0,1,0,0",
}


@lru_cache(maxsize=12)
def _mirrored_wedge(mesh, mask):
    # Локальная X симметрична. По Y отражаем основание, по Z — высокую стенку.
    sy, sz = (-1 if mask & 2 else 1), (-1 if mask & 4 else 1)
    vertices = tuple((x, sy * y, sz * z) for x, y, z in mesh.vertices)
    faces = tuple((a, ids[::-1]) for a, ids in mesh.faces) if sy != sz else mesh.faces
    return replace(mesh, vertices=vertices, faces=faces)


def block_mesh(name, flags=None):
    """Отражаем в локальных координатах до применения матрицы r."""
    if not flags:
        return BLOCK_MESHES.get(name)
    mask = int(flags) & 6 if flags in ("0", "1", "2", "3", "4", "5", "6", "7") else 0
    if name == "wheel_advanced_3" and mask & 2:
        return _MIRRORED_WHEEL
    if name in _WEDGES and mask:
        return _mirrored_wedge(BLOCK_MESHES[name], mask)
    return BLOCK_MESHES.get(name)
