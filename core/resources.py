"""Поиск файлов проекта в исходниках и в сборке PyInstaller."""

from pathlib import Path
import sys


def resource_path(relative_path):
    """Возвращает абсолютный путь внутри каталога приложения."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return str(root / relative_path)
