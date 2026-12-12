"""Blender theme data tests. No UI, service, saved preferences or runtime required."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from blender_assistant._window import _theme_options  # noqa: E402


def bridge(*, appearance=None):
    pass


def color(*channels):
    return tuple(v / 255 for v in channels)


def sample():
    space = Obj(back=color(48, 48, 48), text=color(230, 230, 230))
    controls = Obj(
        wcol_text=Obj(inner=color(29, 29, 29, 255)),
        wcol_regular=Obj(inner_sel=color(71, 114, 179, 255), text_sel=color(255, 255, 255)),
    )
    theme = Obj(properties=Obj(space=space), user_interface=controls)
    return Obj(context=Obj(preferences=Obj(themes=[theme]))), space, controls


class AppearanceTests(unittest.TestCase):
    def test_factory_palette_and_legacy_sdk(self):
        bpy, _, _ = sample()
        self.assertEqual(_theme_options(bpy, lambda: None), {})
        self.assertEqual(
            _theme_options(bpy, bridge),
            {
                "appearance": {
                    "theme": "dark",
                    "colors": {
                        "canvas": "#303030",
                        "text": "#E6E6E6",
                        "inset": "#1D1D1D",
                        "accent": "#4772B3",
                        "action": "#4772B3",
                        "onAction": "#FFFFFF",
                    },
                }
            },
        )

    def test_light_editor_skips_translucent_buttons_and_low_contrast_inputs(self):
        bpy, space, controls = sample()
        space.back, space.text = color(245, 246, 247), color(24, 24, 24)
        controls.wcol_regular.inner_sel = color(71, 114, 179, 24)
        self.assertEqual(
            _theme_options(bpy, bridge)["appearance"],
            {"theme": "light", "colors": {"canvas": "#F5F6F7", "text": "#181818"}},
        )

    def test_invalid_or_inaccessible_theme_falls_back_without_mutation(self):
        self.assertEqual(_theme_options(None, bridge), {})
        bpy, space, _ = sample()
        for invalid in ((1,), (float("nan"), 0, 1), (1, -1, 0), ("0", 1, 0), space.text, None):
            space.back = invalid
            self.assertEqual(_theme_options(bpy, bridge), {})
            self.assertIs(space.back, invalid)
        bpy.context.preferences.themes.clear()
        self.assertEqual(_theme_options(bpy, bridge), {})
