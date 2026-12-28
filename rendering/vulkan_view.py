"""Внеэкранный QRhiWidget. Глубина, модель и карта выбора рисуются Vulkan."""

from array import array
from collections import defaultdict
from functools import lru_cache
import logging
from math import isqrt
from pathlib import Path
from struct import pack
from core.resources import resource_path

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor, QImage, QPainter, QRhi, QRhiBuffer, QRhiColorAttachment, QRhiDepthStencilClearValue,
    QRhiGraphicsPipeline, QRhiRenderBuffer, QRhiSampler, QRhiTexture, QRhiTextureRenderTargetDescription,
    QRhiShaderResourceBinding, QRhiShaderStage, QRhiVertexInputAttribute,
    QRhiVertexInputBinding, QRhiVertexInputLayout, QRhiViewport, QShader, QVector3D,
)
from PySide6.QtWidgets import QRhiWidget

from rendering.block_geometry import (
    BlockMesh, GLASS, Material, OUTER_RIM, PAINTED_MATERIALS, SIGN_FACE, SIGN_SIZE, cube,
)
from rendering.depth_buffer import count_visible_ids


_CUBE = cube()
_MARKER = ((-3, -1), (-1, -3), (1, -3), (3, -1), (3, 1), (1, 3), (-1, 3), (-3, 1))
_DOT = BlockMesh.from_polygons([(4, [(x, y, 0) for x, y in _MARKER])])
# X выбирает конец отрезка, YZ задают маркер для взгляда вдоль отрезка.
_LINE = BlockMesh.from_polygons([(5, [(int(x > 0), x, y) for x, y in _MARKER])])
_VERTEX_BYTES = 13 * 4
_INSTANCE_BYTES = 19 * 4


@lru_cache(maxsize=1024)
def _rgb(color):
    return QColor(color).getRgbF()[:3]


def _geometry(mesh, glass, vertices):
    uv = dict(zip(mesh.texture_corners, ((0, 0), (0, 1), (1, 1), (1, 0))))
    for kind, ids in mesh.faces:
        if (kind == GLASS) != glass:
            continue
        points = [QVector3D(*mesh.vertices[i]) for i in ids]
        normal = QVector3D.normal(points[0], points[1], points[2]).toTuple()
        if kind in PAINTED_MATERIALS:
            material = (0, 0, 0, -1)
        elif isinstance(kind, Material):
            material = (*_rgb(kind.value), 1)
        elif mesh is _DOT or mesh is _LINE:
            material = (0, 0, 0, kind)
        else:
            material = (0, 0, 0, 3 if glass else 2 if kind == OUTER_RIM else 0)
        # У внутренних диагоналей веера отключаем обводку.
        for j in range(1, len(ids)-1):
            for k, idx in enumerate((0, j, j+1)):
                edges = (k == 0, k == 1 or j+2 < len(ids), k == 2 or j != 1)
                if kind == SIGN_FACE:
                    material = (*uv[ids[idx]], SIGN_SIZE, -2)
                vertices.extend((*points[idx].toTuple(), *normal, *material, *edges))


@lru_cache(maxsize=1024)
def _instance_shape(mesh, matrix):
    # Схлопнутый XML-блок не даёт треугольников. Сохраняем возможность
    # выбрать его по маркеру тех же экранных размеров, что и в DepthBuffer.
    zero = (0, 0, 0)
    axis = next((v for v in matrix if any(v)), None)
    if axis is None:
        return _DOT, zero, matrix
    k = max(range(3), key=lambda i: abs(axis[i]))
    if any(v[i]*axis[k] != v[k]*axis[i] for v in matrix for i in range(3)):
        return mesh, zero, matrix
    points = [tuple(sum(a*b for a, b in zip(p, row)) for row in zip(*matrix)) for p in mesh.vertices]
    a, b = min(points), max(points)
    return _LINE, a, (tuple(y-x for x, y in zip(a, b)), zero, zero)


def _sign_atlas(images):
    """По одной плитке на уникальный рисунок, координаты в пикселях от левого верхнего угла."""
    if not images:
        blank = QImage(1, 1, QImage.Format_RGBA8888)
        blank.fill(Qt.white)
        return blank, {}
    columns = isqrt(len(images) - 1) + 1
    rows = (len(images) + columns - 1) // columns
    atlas = QImage(columns * SIGN_SIZE, rows * SIGN_SIZE, QImage.Format_RGBA8888)
    if atlas.isNull():
        raise MemoryError("Cannot allocate sign texture")
    atlas.fill(Qt.white)
    positions = {}
    with QPainter(atlas) as painter:
        for i, (key, image) in enumerate(images.items()):
            x, y = (i % columns) * SIGN_SIZE, (i // columns) * SIGN_SIZE
            painter.drawImage(x, y, image)
            positions[key] = (x, y, 0)
    return atlas, positions


class GpuScene:
    """Одна сетка на тип блока, один набор атрибутов на экземпляр."""

    def __init__(self, blocks, display_matrix):
        groups = defaultdict(list)
        images = {}
        for i, b in enumerate(blocks):
            mesh, delta, axes = _instance_shape(b.mesh or _CUBE, display_matrix(b.matrix))
            groups[mesh].append((i, delta, axes))
            if b.sign_image is not None:
                images[b.sign_image.cacheKey()] = b.sign_image
        self.atlas, tiles = _sign_atlas(images)
        vertices, instances = array("f"), array("f")
        self.draws = []
        for mesh, indices in groups.items():
            offset = len(instances) * 4
            for i, delta, (a, c, d) in indices:
                b = blocks[i]
                origin = tuple(x+y for x, y in zip(b.position, delta))
                # У знака нет оконного обода. Его три значения хранят адрес плитки.
                if mesh.texture_corners:
                    rim = tiles[b.sign_image.cacheKey()] if b.sign_image is not None else (-1, -1, 0)
                else:
                    rim = _rgb(b.rim_color or b.color)
                instances.extend((*origin, i+1, *a, *c, *d, *_rgb(b.color), *rim))
            for glass in (False, True):
                first = len(vertices) * 4
                _geometry(mesh, glass, vertices)
                count = (len(vertices)*4-first)//_VERTEX_BYTES
                if count:
                    self.draws.append((glass, first, offset, count, len(indices)))
        self.draws.sort(key=lambda item: item[0])
        self.vertices, self.instances = vertices.tobytes(), instances.tobytes()


class VulkanView(QRhiWidget):
    """Qt владеет устройством. Один кадр возвращается в компоновщик QWidget."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_DontShowOnScreen)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setApi(QRhiWidget.Api.Vulkan)
        self.failure = None
        self.renderFailed.connect(self._failed)
        self.resources = []
        self._aa_resources = []
        self._aa_target = self._aa_pipeline = None
        self._aa_attempted = self._id_pass = False
        self.scene = None
        self.upload = False
        self.camera = bytes(64)
        self.ids = None

    def _failed(self):
        self.failure = "Vulkan initialization failed"

    def _create(self, obj, *, multisample=False):
        if obj is None or not obj.create():
            raise RuntimeError("QRhi resource creation failed")
        resources = self._aa_resources if multisample else self.resources
        resources.append(obj)
        return obj

    def _release_msaa(self):
        for resource in reversed(self._aa_resources):
            resource.destroy()
        self._aa_resources.clear()
        self._aa_target = self._aa_pipeline = None
        self._aa_attempted = False

    def releaseResources(self):
        self._release_msaa()
        for resource in reversed(self.resources):
            resource.destroy()
        self.resources.clear()
        self.ids = None

    def initialize(self, cb):
        try:
            self.releaseResources()
            self._build()
        except Exception as error:
            self.failure = str(error)

    def _build(self):
        rhi = self.rhi()
        self.device = rhi
        if rhi.backend() != QRhi.Implementation.Vulkan:
            raise RuntimeError("Vulkan backend unavailable")
        vertex = QRhiBuffer.UsageFlag.VertexBuffer
        self.vertices = self._create(rhi.newBuffer(QRhiBuffer.Type.Immutable, vertex, len(self.scene.vertices)))
        self.instances = self._create(rhi.newBuffer(QRhiBuffer.Type.Immutable, vertex, len(self.scene.instances)))
        self.uniforms = self._create(rhi.newBuffer(QRhiBuffer.Type.Dynamic, QRhiBuffer.UsageFlag.UniformBuffer, 64))
        self.texture = self._create(rhi.newTexture(QRhiTexture.Format.RGBA8, self.scene.atlas.size()))
        nearest = QRhiSampler.Filter.Nearest
        clamp = QRhiSampler.AddressMode.ClampToEdge
        self.sampler = self._create(rhi.newSampler(nearest, nearest, QRhiSampler.Filter.None_, clamp, clamp))
        self.bindings = rhi.newShaderResourceBindings()
        binding = QRhiShaderResourceBinding
        self.bindings.setBindings([
            binding.uniformBuffer(0, binding.StageFlag.VertexStage, self.uniforms),
            binding.sampledTexture(1, binding.StageFlag.FragmentStage, self.texture, self.sampler),
        ])
        self._create(self.bindings)
        layout = QRhiVertexInputLayout()
        layout.setBindings([QRhiVertexInputBinding(_VERTEX_BYTES),
                            QRhiVertexInputBinding(_INSTANCE_BYTES, QRhiVertexInputBinding.Classification.PerInstance)])
        attr = QRhiVertexInputAttribute
        attrs = []
        for slot, sizes in enumerate(((3, 3, 4, 3), (4, 3, 3, 3, 3, 3))):
            offset = 0
            for n in sizes:
                fmt = attr.Format.Float3 if n == 3 else attr.Format.Float4
                attrs.append(attr(slot, len(attrs), fmt, offset))
                offset += 4*n
        layout.setAttributes(attrs)
        root = Path(resource_path(".")) / "assets" / "shaders"
        stages = []
        for suffix, kind in (("vert", QRhiShaderStage.Type.Vertex), ("frag", QRhiShaderStage.Type.Fragment)):
            shader = QShader.fromSerialized((root / f"vehicle.{suffix}.qsb").read_bytes())
            if not shader.isValid():
                raise RuntimeError(f"Invalid shader {suffix}")
            stages.append(QRhiShaderStage(kind, shader))
        self._stages, self._layout = stages, layout
        self.pipeline = self._pipeline(self.renderTarget())
        self.upload = True

    def _pipeline(self, target):
        """Цвет и номера блоков используют общие шейдеры, буферы и проверку глубины."""
        pipeline = self.rhi().newGraphicsPipeline()
        pipeline.setShaderStages(self._stages)
        pipeline.setVertexInputLayout(self._layout)
        pipeline.setShaderResourceBindings(self.bindings)
        pipeline.setRenderPassDescriptor(target.renderPassDescriptor())
        pipeline.setSampleCount(target.sampleCount())
        pipeline.setDepthTest(True)
        pipeline.setDepthWrite(True)
        pipeline.setDepthOp(QRhiGraphicsPipeline.CompareOp.LessOrEqual)
        blend = QRhiGraphicsPipeline.TargetBlend()
        blend.enable = True
        pipeline.setTargetBlends([blend])
        return self._create(pipeline, multisample=target.sampleCount() > 1)

    def _prepare_msaa(self):
        """Сглаживаем цвет на GPU, результат сразу попадает в текстуру виджета."""
        rhi = self.rhi()
        texture = self.colorTexture()
        size = texture.pixelSize()
        supported = rhi.supportedSampleCounts()
        for samples in (4, 2):
            if samples not in supported:
                continue
            try:
                color = self._create(rhi.newRenderBuffer(
                    QRhiRenderBuffer.Type.Color, size, samples, QRhiRenderBuffer.Flag(0), texture.format()
                ), multisample=True)
                depth = self._create(rhi.newRenderBuffer(
                    QRhiRenderBuffer.Type.DepthStencil, size, samples
                ), multisample=True)
                attachment = QRhiColorAttachment(color)
                attachment.setResolveTexture(texture)
                target = rhi.newTextureRenderTarget(QRhiTextureRenderTargetDescription(attachment, depth))
                descriptor = target.newCompatibleRenderPassDescriptor()
                self._aa_resources.append(descriptor)
                target.setRenderPassDescriptor(descriptor)
                self._aa_target = self._create(target, multisample=True)
                self._aa_pipeline = self._pipeline(target)
                break
            except RuntimeError:
                logging.warning("Vulkan MSAA %dx unavailable", samples, exc_info=True)
                self._release_msaa()
        # При отсутствии поддержки остаёмся на Vulkan без повторных попыток на каждом кадре.
        self._aa_attempted = True

    def render(self, cb):
        if self.failure:
            return
        started = False
        try:
            if not self.resources:
                self._build()
            if self.rhi() != self.device:
                raise RuntimeError("QRhi device changed")
            target, pipeline = self.renderTarget(), self.pipeline
            if not self._id_pass:
                if not self._aa_attempted:
                    self._prepare_msaa()
                if self._aa_target is not None:
                    target, pipeline = self._aa_target, self._aa_pipeline
            batch = self.rhi().nextResourceUpdateBatch()
            if self.upload:
                batch.uploadStaticBuffer(self.vertices, self.scene.vertices)
                batch.uploadStaticBuffer(self.instances, self.scene.instances)
                batch.uploadTexture(self.texture, self.scene.atlas)
                self.upload = False
            batch.updateDynamicBuffer(self.uniforms, 0, self.camera)
            size = target.pixelSize()
            cb.beginPass(target, QColor(0, 0, 0, 0), QRhiDepthStencilClearValue(1, 0), batch)
            started = True
            cb.setGraphicsPipeline(pipeline)
            cb.setViewport(QRhiViewport(0, 0, size.width(), size.height()))
            cb.setShaderResources(self.bindings)
            for _, start, offset, count, instances in self.scene.draws:
                cb.setVertexInput(0, [(self.vertices, start), (self.instances, offset)])
                cb.draw(count, instances)
        except Exception as error:
            self.failure = str(error)
        finally:
            if started:
                cb.endPass()

    def _read(self):
        frame = self.grabFramebuffer()
        if self.failure or frame.isNull():
            raise RuntimeError(self.failure or "Empty Vulkan frame")
        return frame

    def draw(self, scene, view, projection):
        if self.scene is not scene:
            if self.resources:
                self.releaseResources()
            self.scene = scene
        self.resize(view.size())
        origin, basis, camera, unit, _ = projection
        sx, sy = 2/view.width(), 2/view.height()
        scale = 0.45 / max(1, sum(view.extent))
        center = sum(a*b for a, b in zip(view.center, camera.toTuple()))
        edge = min(1.25, unit / 12)
        self.camera = pack("16f", *(p.x()*sx for p in basis), origin.x()*sx-1,
                           *(p.y()*sy for p in basis), origin.y()*sy-1,
                           *(-v*scale for v in camera.toTuple()), 0.5+center*scale,
                           view.selected+1, edge, sx, sy)
        self.ids = None
        # Невидимое окно с собственным backing store удерживает одно устройство
        # между grabFramebuffer. Без show() Qt может заменять QRhi на каждом кадре.
        if not self.isVisible():
            self.show()
        if self.failure:
            raise RuntimeError(self.failure)
        return self._read()

    def id_image(self):
        if self.ids is None:
            previous = self.camera
            try:
                # Смешивание номеров соседних деталей создало бы ложный номер.
                self._id_pass = True
                self.camera = previous[:48] + pack("2f", 0, -1) + previous[56:]
                self.ids = self._read().convertToFormat(QImage.Format_RGBA8888)
            finally:
                self.camera = previous
                self._id_pass = False
        return self.ids

    def pick(self, point):
        ids = self.id_image()
        x, y = int(point.x()*ids.width()/self.width()), int(point.y()*ids.height()/self.height())
        if ids.valid(x, y):
            r, g, b, _ = ids.pixelColor(x, y).getRgb()
            index = r + (g << 8) + (b << 16)
            if index:
                return index-1
        return None

    def count_visible(self):
        return count_visible_ids(self.id_image(), len(self.scene.instances) // _INSTANCE_BYTES)

    def cache_bytes(self):
        size = len(self.scene.vertices) + len(self.scene.instances) + self.scene.atlas.sizeInBytes()
        return size + (self.ids.sizeInBytes() if self.ids is not None else 0)
