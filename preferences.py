"""Параметры редактора, общие для настроек, XML и 3D."""

from dataclasses import dataclass, field
import re
from keybindings import DEFAULT_KEYS, load_keys


SYNTAX_COLORS = {
    "tag": "#8CCDFB", "attr": "#FFD193", "comment": "#97A3AF",
    "matrix": "#87F3BE", "name": "#F7ADDF",
}
QUALITY_MODES = ("auto", "fast", "high")
# QSlider принимает целые числа. Один отсчёт соответствует 1 / divisions.
SLIDER_DIVISIONS = (1, 2, 4, 10, 20, 100)
SLIDER_LIMIT = 1000


def read_int_setting(settings, key, default, minimum, maximum):
    try:
        value = int(settings.value(key, default))
    except (TypeError, ValueError, OverflowError):
        return default
    return max(minimum, min(maximum, value))


@dataclass(frozen=True)
class EditorPreferences:
    keys: dict = field(default_factory=DEFAULT_KEYS.copy)
    remember_folder: bool = False
    confirm_save: bool = False
    syntax_colors: dict = field(default_factory=SYNTAX_COLORS.copy)
    quality: str = "auto"
    sensitivity: int = 100
    slider_min: int = -10
    slider_max: int = 10
    divisions: int = 1

    @classmethod
    def load(cls, settings):
        quality = settings.value("render_quality", cls.quality)
        divisions = read_int_setting(settings, "slider_divisions", cls.divisions, 1, 100)
        lower = read_int_setting(settings, "slider_min", cls.slider_min, -SLIDER_LIMIT, SLIDER_LIMIT)
        upper = read_int_setting(settings, "slider_max", cls.slider_max, -SLIDER_LIMIT, SLIDER_LIMIT)
        if lower >= upper:
            lower, upper = cls.slider_min, cls.slider_max
        colors = SYNTAX_COLORS.copy()
        for kind in colors:
            color = settings.value("syntax/" + kind)
            if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                colors[kind] = color.upper()
        return cls(
            keys=load_keys(settings),
            remember_folder=bool(read_int_setting(settings, "remember_folder", 0, 0, 1)),
            confirm_save=bool(read_int_setting(settings, "confirm_save", 0, 0, 1)),
            syntax_colors=colors,
            quality=quality if quality in QUALITY_MODES else cls.quality,
            sensitivity=read_int_setting(settings, "camera_sensitivity", cls.sensitivity, 25, 300),
            slider_min=lower, slider_max=upper,
            divisions=divisions if divisions in SLIDER_DIVISIONS else cls.divisions,
        )

    def store(self, settings):
        for action, key in self.keys.items():
            settings.setValue("keys/" + action, key)
        settings.setValue("remember_folder", int(self.remember_folder))
        settings.setValue("confirm_save", int(self.confirm_save))
        settings.setValue("render_quality", self.quality)
        settings.setValue("camera_sensitivity", self.sensitivity)
        settings.setValue("slider_min", self.slider_min)
        settings.setValue("slider_max", self.slider_max)
        settings.setValue("slider_divisions", self.divisions)
        for kind, color in self.syntax_colors.items():
            settings.setValue("syntax/" + kind, color)
