# -*- coding: utf-8 -*-
"""贴边几何：左右收起位置、触发条和纵向夹取。"""
from __future__ import annotations

import unittest

from PySide6.QtCore import QRect

from wordmem.ui.edge_dock import compute_dock_geometry, pick_side


SCREEN = QRect(0, 0, 1920, 1080)
WINDOW = QRect(0, 0, 430, 560)


class DockGeometryTestCase(unittest.TestCase):
    def test_right_side_keeps_a_peek_strip(self) -> None:
        geo = compute_dock_geometry(SCREEN, WINDOW, "right", peek=10)
        self.assertEqual(geo.visible_x, SCREEN.right() - WINDOW.width() + 1)
        self.assertEqual(geo.hidden_x, SCREEN.right() - 10 + 1)
        self.assertEqual(geo.y, 0)
        self.assertEqual(geo.side, "right")
        self.assertTrue(geo.trigger.contains(SCREEN.right() - 2, 20))

    def test_left_side_keeps_a_peek_strip(self) -> None:
        geo = compute_dock_geometry(SCREEN, WINDOW, "left", peek=12)
        self.assertEqual(geo.visible_x, SCREEN.left())
        self.assertEqual(geo.hidden_x, SCREEN.left() - WINDOW.width() + 12)
        self.assertTrue(geo.trigger.contains(4, 20))

    def test_y_is_clamped_into_screen(self) -> None:
        high = compute_dock_geometry(SCREEN, QRect(0, -100, 430, 560), "right")
        self.assertEqual(high.y, 0)
        low = compute_dock_geometry(SCREEN, QRect(0, 1000, 430, 560), "right")
        self.assertEqual(low.y, SCREEN.bottom() + 1 - 560)

    def test_pick_side_prefers_explicit_then_nearest(self) -> None:
        left = QRect(0, 0, 430, 560)
        right = QRect(1490, 0, 430, 560)
        self.assertEqual(pick_side(left, SCREEN, "right"), "right")
        self.assertEqual(pick_side(right, SCREEN, "left"), "left")
        self.assertEqual(pick_side(left, SCREEN, "auto"), "left")
        self.assertEqual(pick_side(right, SCREEN, "auto"), "right")

    def test_window_wider_than_screen_still_has_valid_trigger(self) -> None:
        geo = compute_dock_geometry(SCREEN, QRect(0, 0, 2400, 560), "right", 10)
        self.assertGreaterEqual(geo.trigger.width(), 10)
        self.assertLessEqual(geo.trigger.right(), SCREEN.right() + 8)


if __name__ == "__main__":
    unittest.main()