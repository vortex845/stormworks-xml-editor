"""Экспорт векторных ресурсов мастера в размеры, нужные Windows и Inno Setup."""

from pathlib import Path
import struct

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "build" / "installer"


def draw_svg(painter, path, x, y, w, h):
    svg = QSvgRenderer(str(ROOT / "assets" / path))
    if not svg.isValid():
        raise ValueError(path)
    svg.render(painter, QRectF(x, y, w, h))


def installer_icon(size):
    """Фирменная эмблема и зелёный знак установки с контрастным ободком."""
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size / 256, size / 256)
        draw_svg(p, "icons/app_icon.svg", 0, 0, 232, 232)
        p.setPen(QPen(QColor("#FFF8EB"), 8))
        p.setBrush(QColor("#126349"))
        p.drawEllipse(QRectF(136, 136, 116, 116))
        p.setPen(QPen(QColor("#FFFFFF"), 13, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(194, 162, 194, 204)
        p.drawLine(171, 184, 194, 207)
        p.drawLine(217, 184, 194, 207)
        p.drawLine(168, 224, 220, 224)
    return image


def write_icon():
    """В одном ICO хранятся PNG для панели задач, Проводника и экрана высокого DPI."""
    sizes = (16, 24, 32, 48, 64, 128, 256)
    header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    pixels = bytearray()
    for size in sizes:
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        if not installer_icon(size).save(buffer, "PNG"):
            raise OSError("PNG export failed")
        offset = 6 + 16 * len(sizes) + len(pixels)
        header.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0,
                                  1, 32, buffer.size(), offset))
        pixels.extend(buffer.data().data())
    (OUTPUT / "installer.ico").write_bytes(header + pixels)


def welcome_panel():
    """Панель приветствия и завершения с иллюстрацией с главной страницы."""
    image = QImage(164 * 3, 314 * 3, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(3, 3)
        gradient = QLinearGradient(0, 0, 148, 288)
        gradient.setColorAt(0, QColor("#FFF8EB"))
        gradient.setColorAt(1, QColor("#C9E8D5"))
        p.setBrush(gradient)
        p.setPen(QPen(QColor("#DFD1BA"), 0.7))
        p.drawRoundedRect(QRectF(10, 10, 151, 294), 9, 9)
        draw_svg(p, "icons/XML-icon.svg", 24, 33, 123, 123 * 24 / 310)
        p.setPen(QPen(QColor("#2720583E"), 0.45))
        for y in range(100, 226, 9):
            p.drawLine(11, y, 160, y + 72)
            p.drawLine(11, y + 72, 160, y)
        draw_svg(p, "images/home-cube.svg", 12, 126, 146, 146 * 185 / 260)
    return image


if __name__ == "__main__":
    app = QGuiApplication([])
    OUTPUT.mkdir(parents=True, exist_ok=True)
    write_icon()
    for name, image in (("wizard", welcome_panel()), ("header", installer_icon(192))):
        if not image.save(str(OUTPUT / f"{name}.png")):
            raise OSError(f"Could not write {name}.png")
