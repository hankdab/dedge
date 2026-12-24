import unittest
from reverse_input import Receive, valid
from windows_sink import WindowsSink, keyboard

class Device:
    def __init__(self):self.calls=[];self.keys=set();self.buttons=set()
    def bounds(self):return 1000,800
    def permitted(self):return True
    def motion(self,x,y):self.calls.append(("motion",x,y));return True
    def key(self,k,b):
        self.calls.append(("key",k,b))
        if b:self.keys.add(k)
        else:self.keys.discard(k)
        return True
    def button(self,k,b):
        self.calls.append(("button",k,b))
        if b:self.buttons.add(k)
        else:self.buttons.discard(k)
        return True
    def scroll(self,v,h):self.calls.append(("scroll",v,h));return True

class Test(unittest.TestCase):
    def test_deny_early_input_and_invalid(self):
        r=Receive(Device(),"left")
        for m in (["motion",3,4],["key",12,True],["button",0,True],["scroll",1,2]):
            with self.assertRaises(ValueError):r.apply(m)
        self.assertFalse(valid(["shell","whoami"],True))
        self.assertFalse(valid(["key",12,1],True))
        self.assertFalse(valid(["motion",999999,0],True))
        self.assertFalse(valid(["layout","left"],False))

    def test_confirm_both_sides_and_avoid_bounce(self):
        for side,first,near,away,mult in (("left",987,999,959,-1),("right",12,0,40,1)):
            d=Device();now=[0];r=Receive(d,side,lambda:now[0])
            r.apply(["enter",5000]);self.assertEqual(d.calls[-1],("motion",first,399))
            now[0]=.15
            self.assertIsNone(r.apply(["motion", -40*mult,0]))
            self.assertEqual(r.x,near)
            self.assertIsNone(r.apply(["motion",40*mult,0]))
            self.assertEqual(r.x,away)
            self.assertEqual(r.apply(["motion",-40*mult,0]),["return",4994])
            self.assertIsNone(r.apply(["motion",-12*mult,0])) # harmless in-flight frames
            with self.assertRaises(ValueError):r.apply(["enter",1000])
            r.apply(["leave"]);r.apply(["enter",1000])
    def test_held_keys_buttons_released_and_no_cross_when_pressed(self):
        d=Device();now=[0];r=Receive(d,"left",lambda:now[0])
        r.apply(["enter",2000]);r.apply(["motion",-70,0]);now[0]=.3
        r.apply(["key",56,True]);r.apply(["button",0,True]);r.apply(["motion",90,0])
        self.assertTrue(r.active)
        r.cleanup()
        self.assertEqual(d.keys,set());self.assertEqual(d.buttons,set())
        self.assertIn(("key",56,False),d.calls)
        self.assertIn(("button",0,False),d.calls)
    def test_windows_injection_layout_offline(self):
        alloc=[];a=WindowsSink(emit=lambda e:alloc.append(e) or True,bounds=(1000,800),permitted=lambda:True)
        a.motion(999,799)
        self.assertEqual((alloc[0].i.m.x,alloc[0].i.m.y,alloc[0].i.m.flags),(65535,65535,0x8001))
        a.key(55,True); a.key(55,False)
        self.assertEqual((alloc[1].i.k.scan,alloc[1].i.k.flags,alloc[2].i.k.flags),(0x5b,9,11))
        a.button(1,True);a.button(1,False)
        self.assertEqual((alloc[3].i.m.flags,alloc[4].i.m.flags),(8,16))
        a.scroll(-2,1);self.assertEqual((alloc[5].i.m.data,alloc[6].i.m.data),(0xffffff10,120))
        self.assertIsNone(keyboard(127,True))
