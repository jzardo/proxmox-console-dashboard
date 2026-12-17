"""Synthetic rendering regressions for Matrix rain over the wake prompt."""
from collections import deque
import unittest

import test_screensaver as existing

dashboard = existing.dashboard
PROMPT = " PRESS ANY KEY TO RETURN "


class RecordingScreen(existing.Screen):
    def __init__(self, size):
        self.size = size
        self.cells = {}
        self.writes = []

    def erase(self):
        self.cells.clear()
        self.writes.clear()

    def addnstr(self, y, x, text, count, attr):
        super().addnstr(y, x, text, count, attr)
        text = text[:count]
        self.writes.append((y, x, text, attr))
        for i, character in enumerate(text):
            self.cells[y, x + i] = (character, attr)

    def text(self, y, x, length):
        return "".join(self.cells.get((y, column), (" ", 0))[0]
                       for column in range(x, x + length))


class OverlayTests(unittest.TestCase):
    def test_rain_crosses_prompt_then_prompt_reappears(self):
        height, width = 10, 40
        screen = RecordingScreen((height, width))
        saver = dashboard.MatrixScreensaver()
        saver.size = screen.size
        y = height - 2
        x = (width - len(PROMPT)) // 2
        crossing = x + 3
        saver.drops = [dashboard.MatrixDrop(crossing, y - 1, 10, deque("Z"))]
        saver.rng.choice = lambda _: "Z"

        saver.draw(screen, 0)
        self.assertEqual(screen.text(y, x, len(PROMPT)), PROMPT)
        saver.draw(screen, 0.1)
        self.assertEqual(screen.text(y, x, len(PROMPT)), PROMPT[:3] + "Z" + PROMPT[4:])
        prompt_write = next(i for i, write in enumerate(screen.writes) if write[2] == PROMPT)
        rain_write = next(i for i, write in enumerate(screen.writes) if write[:3] == (y, crossing, "Z"))
        self.assertLess(prompt_write, rain_write)
        saver.draw(screen, 0.2)
        self.assertEqual(screen.text(y, x, len(PROMPT)), PROMPT)

    def test_respawning_rain_eventually_crosses_every_prompt_column(self):
        height, width = 10, 30
        screen = RecordingScreen((height, width))
        saver = dashboard.MatrixScreensaver()
        saver.size = screen.size
        y = height - 2
        x = (width - len(PROMPT)) // 2
        saver.drops = [dashboard.MatrixDrop(column, y, 10, deque("Z"))
                       for column in range(1, width - 1, 3)]
        count = len(saver.drops)
        saver.rng.choice = lambda _: "Z"
        saver.rng.uniform = lambda low, high: -1 if low < 0 else 10
        visited = set()
        for frame in range(1000):
            saver.draw(screen, frame / 10)
            columns = [drop.x for drop in saver.drops]
            self.assertEqual(len(columns), count)
            self.assertEqual(len(set(columns)), count, "rain columns must not collide")
            visited.update(column for row, column, text, _ in screen.writes
                           if row == y and text == "Z")
        eligible = set(range(max(1, x), min(width - 1, x + len(PROMPT))))
        self.assertEqual(eligible - visited, set(), "some prompt columns were never crossed")

    def test_overlay_after_resize_uses_new_prompt_location(self):
        screen = RecordingScreen((10, 40))
        saver = dashboard.MatrixScreensaver()
        saver.rng.seed(4)
        saver.draw(screen, 0)
        screen.size = (14, 60)
        saver.draw(screen, 1)
        self.assertEqual(saver.size, screen.size)
        y = screen.size[0] - 2
        x = (screen.size[1] - len(PROMPT)) // 2
        saver.drops = [dashboard.MatrixDrop(x + 3, y, 0, deque("Z"))]
        saver.draw(screen, 1)
        self.assertEqual(screen.text(y, x, len(PROMPT)), PROMPT[:3] + "Z" + PROMPT[4:])
        prompt_write = next(i for i, write in enumerate(screen.writes) if write[2] == PROMPT)
        rain_write = next(i for i, write in enumerate(screen.writes) if write[:3] == (y, x + 3, "Z"))
        self.assertLess(prompt_write, rain_write)

    def test_respawns_stay_unique_and_in_bounds_across_small_resizes(self):
        screen = RecordingScreen((5, 30))
        saver = dashboard.MatrixScreensaver()
        saver.rng.seed(5)
        for width in (1, 2, 3, 4, 5, len(PROMPT), 3, 30):
            with self.subTest(width=width):
                screen.size = (5, width)
                saver.draw(screen, 0)
                count = len(range(1, max(1, width - 1), 3))
                visited = set()
                for _ in range(2 * width):
                    for drop in saver.drops:
                        drop.head = screen.size[0] + len(drop.glyphs)
                    saver.draw(screen, 0)
                    columns = [drop.x for drop in saver.drops]
                    self.assertEqual(len(columns), count)
                    self.assertEqual(len(set(columns)), count)
                    self.assertTrue(all(1 <= column < width - 1 for column in columns))
                    visited.update(columns)
                self.assertEqual(visited, set(range(1, max(1, width - 1))))

    def test_small_terminal_omits_prompt_and_remains_in_bounds(self):
        screen = RecordingScreen((10, 40))
        saver = dashboard.MatrixScreensaver()
        saver.rng.seed(3)
        saver.draw(screen, 0)
        for size in ((5, len(PROMPT) - 1), (2, len(PROMPT)), (1, 1)):
            with self.subTest(size=size):
                screen.size = size
                saver.draw(screen, 1)
                self.assertEqual(saver.size, size)
                self.assertFalse(any(write[2] == PROMPT for write in screen.writes))
        screen.size = (3, len(PROMPT))
        saver.draw(screen, 2)
        self.assertTrue(any(write[:3] == (1, 0, PROMPT) for write in screen.writes))


if __name__ == "__main__":
    unittest.main()
