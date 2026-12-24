import unittest
from single_screen import Focus, MonitorMap, SingleScreen, Shortcut


class SingleScreenTests(unittest.TestCase):
    def setUp(self):
        # Conventional DP-1 and HDMI-2 values are only a test fixture.
        self.profile=MonitorMap("synthetic-monitor", 0x0f, 0x12, True, True)
        self.c=SingleScreen(self.profile)
        self.arm()

    def arm(self):
        self.c.accept_session(paired=True, remote_ready=True, agreed_single_screen=True,
                              windows_owns_input=True)

    def toggle(self, code, now=10, **flags):
        return self.c.toggle(now, observed_monitor=self.profile.identity, observed_input=code, **flags)

    def to_mac(self):
        request=self.toggle(0x0f)
        self.assertEqual(request.target,0x12)
        self.assertEqual(self.c.keyboard_mouse_target,"windows")
        self.assertIsNone(self.c.audio_route)
        self.assertFalse(self.c.observed(request.id,10.3,request.monitor,0x0f))
        self.assertTrue(self.c.observed(request.id,10.5,request.monitor,0x12))
        self.assertEqual(self.c.keyboard_mouse_target,"mac")

    def test_explicit_toggle_no_crossing_either_way(self):
        for enter in (False,True):
            if enter:
                self.to_mac()
            for i in range(20):
                self.c.edge.observe(100,100,i,True)
                self.assertFalse(self.c.edge.push(100,100,15,0,i+1,i+1,True))
                self.assertFalse(self.c.return_edge.moved(20,0,20,True))
                self.assertFalse(self.c.return_edge.moved(-20,0,-40,True))
            self.assertFalse(self.c.allow_file_crossing)
            self.assertEqual(self.c.phase, Focus.MAC if enter else Focus.WINDOWS)
        self.assertIsNone(self.c.audio_route)

    def test_bluetooth_stays_on_windows(self):
        self.c.set_sound(True,both_ready=True)
        self.to_mac()
        self.assertEqual(self.c.audio_route,"mac-to-windows")
        self.c.set_sound(False,both_ready=True)
        self.assertIsNone(self.c.audio_route)
        self.c.set_sound(True,both_ready=False)
        self.assertIsNone(self.c.audio_route)
        self.c.set_sound(True,both_ready=True)
        back=self.toggle(0x12,11)
        self.assertEqual(back.target,0x0f)
        self.assertIsNone(self.c.audio_route)
        self.assertEqual(self.c.keyboard_mouse_target,"windows")
        self.assertTrue(self.c.observed(back.id,11.8,back.monitor,0x0f))

    def test_no_guessing_or_blind_switch(self):
        for a,b in ((False,True),(True,False),(False,False)):
            self.c=SingleScreen(MonitorMap("synthetic-monitor",0x0f,0x12,a,b))
            self.arm()
            self.assertIsNone(self.toggle(0x0f))
        with self.assertRaises(ValueError):
            MonitorMap("fixture",1,1)
        self.c=SingleScreen(self.profile)
        for missing in ("paired","remote_ready","agreed_single_screen","windows_owns_input"):
            flags=dict(paired=True,remote_ready=True,agreed_single_screen=True,windows_owns_input=True)
            flags[missing]=False
            self.c.accept_session(**flags)
            self.assertIsNone(self.toggle(0x0f))

    def test_shortcut_with_and_without_function_row(self):
        self.assertTrue(Shortcut().matches({"Ctrl","Shift"},"F10"))
        hotkey=Shortcut(frozenset(("Ctrl","Alt")),"K")
        self.assertTrue(hotkey.matches({"Ctrl","Alt"},"K"))
        self.assertFalse(hotkey.matches({"Ctrl","Shift"},"F10"))
        for flag in ["repeat","composing","alt_graph"]:
            self.assertFalse(hotkey.matches({"Ctrl","Alt"},"K",**{flag:True}))
        with self.assertRaises(ValueError):
            Shortcut(key="F12")

    def test_no_repeat_or_held_buttons(self):
        self.assertIsNone(self.toggle(0x0f,repeated=True))
        self.assertIsNone(self.toggle(0x0f,keys_or_buttons_held=True))
        request=self.toggle(0x0f)
        self.assertIsNone(self.toggle(0x0f))
        self.assertEqual(request,self.c.pending)

    def test_timeout_late_confirmation_and_manual_return(self):
        request=self.toggle(0x0f)
        self.c.tick(request.expires)
        self.assertEqual(self.c.phase,Focus.RECOVERY)
        self.assertFalse(self.c.observed(request.id,16,request.monitor,0x12))
        self.assertEqual(self.c.keyboard_mouse_target,"windows")
        self.assertFalse(self.c.confirm_local("other",0x0f))
        self.assertTrue(self.c.confirm_local(request.monitor,0x0f))

    def test_disconnect_releases_even_if_ddc_unreachable(self):
        self.c.set_sound(True,both_ready=True)
        self.to_mac()
        self.assertIsNone(self.c.return_local(16,connected=False,monitor_reachable=False))
        self.assertIsNone(self.c.audio_route)
        self.assertEqual(self.c.keyboard_mouse_target,"windows")
        self.assertFalse(self.c.paired)

    def test_emergency_release_beats_late_mac_switch(self):
        first=self.toggle(0x0f)
        back=self.c.return_local(11,connected=True,monitor_reachable=True)
        self.assertFalse(self.c.observed(first.id,11.5,first.monitor,first.target))
        self.assertTrue(self.c.observed(back.id,12,back.monitor,back.target))
        self.assertEqual(self.c.phase,Focus.WINDOWS)


if __name__=="__main__":
    unittest.main()
