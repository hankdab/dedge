import queue
import time
import unittest

from windows_display import (Chord, DisplaySession, SwitchWorker, calibrate, parse_code,
                             load_profile, load_shortcut, as_settings, verify_change)
from single_screen import MonitorMap, Shortcut, Focus


class Screen:
    def __init__(self):
        self.name="fixture"
        self.input=15
        self.commands=[]
        self.noop=False
        self.now=0
        self.disconnect=False

    def read(self):
        if self.input==18 and self.disconnect:
            raise OSError()
        return self.name,self.input

    def write(self,identity,expected,target):
        assert self.read()==(identity,expected)
        self.commands.append(target)
        if not self.noop:
            self.input=target

    def wait(self,t):
        self.now+=t

    def clock(self):
        return self.now


class Worker:
    def __init__(self):
        self.jobs=[]
        self.results=queue.SimpleQueue()
    def submit(self,r):
        self.jobs.append(r)
    def cancel(self):
        pass


class Test(unittest.TestCase):
    def setUp(self):
        self.screen=Screen()
        self.profile=MonitorMap("fixture",15,18,True,True)
        self.worker=Worker()
        self.actions=[]
        self.router=DisplaySession(self.profile,Shortcut(),self.worker,
                lambda:self.actions.append("Mac") or True,
                lambda:self.actions.append("Windows"),lambda _:None)

    def calibrate(self):
        return calibrate(self.screen,15,18,wait=self.screen.wait,clock=self.screen.clock)

    def test_readback_and_settings(self):
        self.assertEqual(self.calibrate(),self.profile)
        self.assertEqual(self.screen.commands,[18,15])
        self.assertEqual(parse_code("DP 1"),15)
        self.assertEqual(parse_code("HDMI 2"),18)
        self.assertEqual(parse_code("0x12"),18)
        stored=as_settings(self.profile,Shortcut())
        self.assertEqual(load_profile(stored["monitor"]),self.profile)
        self.assertEqual(load_shortcut(stored["shortcut"]),Shortcut())
        stored["monitor"]["tested_to_mac"]=1
        self.assertIsNone(load_profile(stored["monitor"]))
        self.assertIsNone(load_profile({"mac":15}))
        self.assertEqual(load_shortcut(["Ctrl","Shift","F12"]),Shortcut())

    def test_automatic_fallback_is_not_a_confirmed_reverse_command(self):
        def wait(t):
            self.screen.wait(t)
            if t>1:
                self.screen.input=15
        with self.assertRaises(OSError):
            calibrate(self.screen,15,18,wait=wait,clock=self.screen.clock)
        self.assertEqual(self.screen.commands,[18])

    def test_no_blind_write_or_unconfirmed_profile(self):
        self.screen.input=12
        with self.assertRaises(ValueError):
            self.calibrate()
        self.assertEqual(self.screen.commands,[])
        self.screen.input=15
        self.assertFalse(verify_change(self.screen,"other",15,18,99,clock=self.screen.clock,wait=self.screen.wait))
        self.assertEqual(self.screen.commands,[])
        self.screen.noop=True
        with self.assertRaises(OSError):
            self.calibrate()
        self.screen.noop=False
        self.screen.disconnect=True
        with self.assertRaises(OSError):
            self.calibrate()

    def chord(self):
        c=self.router.chord
        self.assertFalse(c.key(162,True))
        self.assertFalse(c.key(160,True))
        self.assertTrue(c.key(121,True))
        self.assertTrue(c.key(121,True))
        self.assertTrue(c.key(121,False))
        self.assertFalse(c.take())
        c.key(162,False)
        c.key(160,False)

    def test_no_altgr_or_ime_or_other_keys(self):
        for modifiers in [[162,165],[162,164,65]]:
            c=Chord(Shortcut(frozenset(["Ctrl","Alt"]),"K"))
            for k in modifiers:c.key(k,True)
            self.assertFalse(c.key(75,True))
        for flag in ("blocked","composing"):
            c=Chord(Shortcut())
            c.key(162,True);c.key(160,True)
            self.assertFalse(c.key(121,True,**{flag:True}))
        c=Chord(Shortcut(key="F"))
        self.assertEqual(c.vk,70)
        self.chord()
        self.router.tick(True)
        self.assertEqual(self.worker.jobs,[])

    def test_confirm_first_and_return_immediately(self):
        self.chord()
        self.router.tick(False)
        self.assertEqual(self.actions,[])
        req=self.worker.jobs[-1]
        self.assertEqual(req.target,18)
        self.worker.results.put((req,True))
        self.router.tick(False)
        self.assertEqual(self.actions,["Mac"])
        self.chord()
        self.router.tick(False)
        self.assertEqual(self.actions,["Mac","Windows"])
        self.assertEqual(self.worker.jobs[-1].target,15)

    def test_ignore_late_response_and_held_key(self):
        self.chord()
        self.router.tick(False)
        req=self.worker.jobs[-1]
        self.router.emergency()
        self.worker.results.put((req,True))
        self.router.tick(False)
        self.assertEqual(self.actions,["Windows"])
        self.worker.results.put((self.worker.jobs[-1],True))
        self.router.tick(False)
        self.assertEqual(self.router.core.phase,Focus.WINDOWS)
        self.chord()
        self.router.tick(False)
        self.worker.results.put((self.worker.jobs[-1],True))
        self.router.tick(True)
        self.assertNotIn("Mac",self.actions)

    def test_real_worker_fake_monitor(self):
        worker=SwitchWorker(self.screen,self.profile)
        self.router.worker=worker
        try:
            self.chord()
            self.router.tick(False)
            req,ok=worker.results.get(timeout=2)
            self.assertTrue(ok)
            worker.results.put((req,ok))
            self.router.tick(False)
            self.router.emergency(connected=False)
        finally:
            worker.close()
        self.assertEqual(self.actions,["Mac","Windows"])
        self.assertEqual(self.screen.commands,[18,15])
        self.assertFalse(worker.thread.is_alive())
