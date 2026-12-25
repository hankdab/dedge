"""Handoff cursor ownership and cleanup without touching the desktop."""
import unittest
from unittest.mock import Mock, call

from windows_cursor import HandoffCursor, SHOW_NO_ACTIVATE, TOPMOST


class CursorTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.LoadCursorW.return_value = 15
        self.api.WindowFromPoint.return_value = 42
        self.api.GetCursorPos.return_value = True
        self.now = 0.0
        self.cover = HandoffCursor(self.api, clock=lambda: self.now)
        self.cover.attach(42)

    def test_hidden_only_when_parked_and_owned(self):
        self.assertFalse(self.cover.set_cursor(42))
        self.assertTrue(self.cover.park(0, 1080))
        self.assertTrue(self.cover.park(0, 1080))
        self.api.SetWindowPos.assert_called_once_with(42, TOPMOST, 0, 1080, 1, 1, SHOW_NO_ACTIVATE)
        self.assertFalse(self.cover.set_cursor(33))
        self.assertTrue(self.cover.set_cursor(42))
        self.cover.restore()
        self.cover.restore()
        self.assertFalse(self.cover.set_cursor(42))
        self.assertEqual(self.api.SetCursor.call_args_list, [call(None), call(None), call(15)])
        self.api.ShowWindow.assert_called_once_with(42, 0)
        self.api.ShowCursor.assert_not_called()
        self.api.SetSystemCursor.assert_not_called()
        self.api.ClipCursor.assert_not_called()
        self.api.SetCursorPos.assert_not_called()

    def test_other_window_keeps_control(self):
        self.api.WindowFromPoint.return_value = 55
        self.assertFalse(self.cover.park(3839, 1080))
        self.assertFalse(self.cover.active)
        self.api.SetCursor.assert_not_called()
        self.api.ShowWindow.assert_called_once_with(42, 0)

    def test_lost_ownership_only_hides_our_window(self):
        self.assertTrue(self.cover.park(3839, 1080))
        self.api.WindowFromPoint.return_value = 55
        self.cover.restore()
        self.api.SetCursor.assert_called_once_with(None)
        self.api.ShowWindow.assert_called_once_with(42, 0)

    def test_unavailable_alpha_or_system_arrow_keeps_original_pointer(self):
        for arrow, layer in ((0, 1), (15, 0)):
            self.api.LoadCursorW.return_value = arrow
            self.api.SetLayeredWindowAttributes.return_value = layer
            cover = HandoffCursor(self.api)
            cover.attach(42)
            self.assertFalse(cover.park(0, 1080))
            cover.restore()
        self.api.SetCursor.assert_not_called()
        self.api.SetWindowPos.assert_not_called()

    def test_position_failure_leaves_cursor_unchanged(self):
        self.api.SetWindowPos.return_value = False
        self.assertFalse(self.cover.park(0, 1080))
        self.assertFalse(self.cover.active)
        self.api.SetCursor.assert_not_called()
        self.assertFalse(self.cover.set_cursor(42))

    def pointer(self, x, y, visible=True):
        def read(data):
            info = data._obj
            info.point.x, info.point.y = x, y
            info.flags = int(visible)
            info.shape = 15 if visible else None
            return True
        self.api.GetCursorInfo.side_effect = read

    def test_queued_motion_before_first_hide(self):
        self.api.WindowFromPoint.return_value = 55
        self.assertFalse(self.cover.park(0, 1080, 2))
        self.pointer(0, 1091)
        self.api.WindowFromPoint.return_value = 42
        self.cover.refresh()
        self.api.SetWindowPos.assert_called_with(42, TOPMOST, 0, 1091, 1, 1, SHOW_NO_ACTIVATE)
        self.api.SetCursor.assert_called_once_with(None)
        self.cover.restore()
        self.api.SetCursor.assert_called_with(15)

    def test_restores_after_a_readjustment_and_does_not_chase_the_desktop(self):
        self.assertTrue(self.cover.park(3839, 100, 3837))
        self.api.WindowFromPoint.side_effect = [55, 42]
        self.pointer(3838, 101)
        self.cover.refresh()
        self.api.SetWindowPos.assert_called_with(42, TOPMOST, 3838, 101, 1, 1, SHOW_NO_ACTIVATE)
        self.api.WindowFromPoint.side_effect = None
        self.api.WindowFromPoint.return_value = 55
        self.pointer(3000, 101)
        self.cover.refresh()
        self.assertFalse(self.cover.active)
        self.assertEqual(self.api.SetWindowPos.call_count, 2)
        self.assertEqual(self.api.SetCursor.call_args_list, [call(None), call(None)])
        self.cover.restore()
        self.pointer(3839, 101)
        self.cover.refresh()
        self.assertEqual(self.api.SetWindowPos.call_count, 2)

    def test_cursor_redraw_is_corrected_without_repositioning(self):
        self.cover.park(0, 1080)
        self.pointer(0, 1080, False)
        for _ in range(8):
            self.cover.refresh()
        self.api.SetCursor.assert_called_once_with(None)
        self.pointer(0, 1080)
        self.cover.refresh()
        self.assertEqual(self.api.SetCursor.call_args_list, [call(None), call(None)])
        self.assertEqual(self.api.SetWindowPos.call_count, 1)
        self.cover.restore()
        self.cover.refresh()
        self.api.SetCursor.assert_called_with(15)

    def test_failed_placement_cannot_run_after_return(self):
        self.api.SetWindowPos.return_value = False
        self.assertFalse(self.cover.park(0, 1080))
        self.cover.restore()
        self.api.SetWindowPos.return_value = True
        self.pointer(0, 1080)
        self.cover.refresh()
        self.api.GetCursorInfo.assert_not_called()
        self.api.SetCursor.assert_not_called()
        self.assertEqual(self.api.SetWindowPos.call_count, 1)

    def test_occlusion_backoff_and_recovery(self):
        self.api.WindowFromPoint.return_value = 55
        self.pointer(0, 1080)
        self.assertFalse(self.cover.park(0, 1080))
        for _ in range(90):
            self.cover.refresh()
        self.assertEqual(self.api.SetWindowPos.call_count, 3)
        self.api.SetCursor.assert_not_called()
        self.api.WindowFromPoint.return_value = 42
        self.now = 0.26
        self.cover.refresh()
        self.api.SetCursor.assert_called_once_with(None)
        self.cover.restore()

    def test_unavailable_cursor_info_does_not_change_display(self):
        self.api.GetCursorInfo.return_value = False
        self.cover.park(0, 1080)
        self.cover.refresh()
        self.api.SetCursor.assert_called_once_with(None)
        self.assertEqual(self.api.SetWindowPos.call_count, 1)
        self.cover.restore()

    def test_repeated_round_trips(self):
        for i in range(100):
            self.assertTrue(self.cover.park(0, i))
            self.cover.restore()
        self.assertEqual(self.api.ShowWindow.call_count, 100)
        self.assertEqual(self.api.SetCursor.call_args_list, [call(None), call(15)]*100)


if __name__ == "__main__":
    unittest.main()
