"""Run the Windows hook/physical pointer handoff without opening input devices."""
from types import SimpleNamespace
import unittest

from bridge import Edge, EDGE_REARM, RAW_MAX_AGE_MS
from windows import observe_mouse_contact


class MouseContactTests(unittest.TestCase):
    def report(self, edge, stamp, *, over=12, actual=0, eligible=True, other=False,
               late=0, dx=4, dy=0, legacy=False):
        b = 0 if edge.sign < 0 else 3839
        point = SimpleNamespace(x=b+edge.sign*over, y=1080)

        def monitor_at(p, flags):
            self.assertIs(p, point)
            self.assertEqual(flags, 0)
            return 2 if other else None

        if legacy:
            edge.observe(point.x, b, stamp, eligible)
        else:
            observe_mouse_contact(edge, point, b, stamp, eligible, monitor_at)
        return edge.push(b+edge.sign*actual, b, edge.sign*dx, dy, stamp,
                         (stamp+late) & 0xffffffff, eligible)

    def test_desktop_overshoot_does_not_erase_contact(self):
        for side in ("left", "right"):
            for legacy in (True, False):
                with self.subTest(side=side, legacy=legacy):
                    edge = Edge(side)
                    trial = [self.report(edge, t, over=x, legacy=legacy)
                             for t, x in [(100, 9), (108, 4), (116, 17)]]
                    self.assertEqual(trial, [False, False, not legacy])

    def test_clipped_or_mixed_reports(self):
        for side in ("left", "right"):
            for offsets in ((0, 0, 0), (0, 13, 2), (9, 0, 3)):
                edge = Edge(side)
                self.assertEqual([self.report(edge, i*8, over=x)
                                  for i, x in enumerate(offsets)], [False, False, True])

    def test_adjacent_windows_display_cannot_trigger_a_handoff(self):
        for side in ("left", "right"):
            edge = Edge(side)
            self.assertFalse(self.report(edge, 0, over=0))
            self.assertFalse(self.report(edge, 8, over=0))
            for t in range(16, 80, 8):
                self.assertFalse(self.report(edge, t, other=True))
            self.assertIsNone(edge.contact)

    def test_real_cursor_must_be_exactly_on_the_boundary(self):
        for side in ("left", "right"):
            for delta in (-2, -1, 1, 17):
                edge = Edge(side)
                for t in range(0, 80, 8):
                    self.assertFalse(self.report(edge, t, actual=delta))

    def test_safe_exclusions_and_direction(self):
        for opts in (dict(eligible=False), dict(late=RAW_MAX_AGE_MS+1),
                     dict(dx=-1), dict(dx=0), dict(dy=9), dict(over=-1)):
            edge = Edge("left")
            for t in range(0, 80, 8):
                self.assertFalse(self.report(edge, t, **opts))
        edge = Edge("left", crossing=False)
        self.assertFalse(any(self.report(edge, t) for t in range(0, 80, 8)))

    def test_return_requires_inward_motion_to_rearm(self):
        for side in ("left", "right"):
            edge = Edge(side)
            edge.returned()
            for t in range(0, 80, 8):
                self.assertFalse(self.report(edge, t))
            self.assertFalse(self.report(edge, 80, over=-EDGE_REARM, actual=-EDGE_REARM))
            self.assertEqual([self.report(edge, t) for t in (88, 96, 104)], [False, False, True])

    def test_fresh_pressure_only_and_wrapping_clock(self):
        edge = Edge("left")
        self.assertEqual([self.report(edge, t) for t in (0xfffffff8, 0xfffffff8, 0, 8)],
                         [False, False, False, True])


if __name__ == "__main__":
    unittest.main()
