import unittest
import socket
from bridge import READY, Edge, ReturnEdge, Reader, Queue, office_ip, paired_mac_layout, valid_event, packet, win_return_x, relative_y, native_y
from mac import handle
from threading import Thread

class CoreTests(unittest.TestCase):
    def test_windows_contact_requires_fresh_motion_both_sides(self):
        for side,b,sign in (("left",0,-1),("right",1919,1)):
            with self.subTest(side=side):
                e=Edge(side)
                e.observe(b-8*sign,b,9,True)
                self.assertFalse(e.push(b-8*sign,b,4*sign,0,10,10,True))
                e.observe(b,b,12,True)  # arrive, but stop
                self.assertFalse(e.push(b,b,9*sign,0,12,12,True))  # same landing event
                self.assertFalse(hasattr(e,"tick"))  # no timer entry
                self.assertFalse(e.push(b,b,0,2,400,400,True))
                self.assertFalse(e.push(b,b,sign,0,401,401,True))
                self.assertTrue(e.push(b,b,sign,0,408,408,True))  # slow intentional push
                e.observe(b,b,420,True)
                self.assertFalse(e.push(b,b,45*sign,1,421,421,True))
                self.assertTrue(e.push(b,b,80*sign,2,422,422,True))  # fast gesture, no timer delay

    def test_guard_and_stale_raw_after_move_away(self):
        e=Edge()
        e.observe(1919,1919,100,True)
        self.assertFalse(e.push(1919,1919,10,0,101,101,True))
        e.observe(1909,1919,102,True)
        e.observe(1919,1919,103,True)
        self.assertFalse(e.push(1919,1919,15,0,102,104,True))  # old queue event
        self.assertFalse(e.push(1919,1919,15,0,104,300,True))  # too old to be intent
        self.assertFalse(e.push(1919,1919,4,0,301,301,True))
        self.assertFalse(e.push(1919,1919,-1,0,302,302,True)) # reverses pressure
        self.assertFalse(e.push(1919,1919,2,0,303,303,True))
        self.assertTrue(e.push(1919,1919,2,0,304,304,True))
        e.returned()
        e.observe(1919,1919,305,True)
        self.assertFalse(e.push(1919,1919,15,0,306,306,True))
        e.observe(1914,1919,307,True)
        e.observe(1919,1919,308,True)
        self.assertFalse(e.push(1919,1919,3,0,309,309,True))
        self.assertTrue(e.push(1919,1919,3,0,310,310,True))
        self.assertFalse(e.push(1919,1919,3,0,311,311,False))

    def test_raw_counter_wrap_and_pressure_gap(self):
        e=Edge()
        e.observe(1919,1919,0xffffffff,True)
        self.assertFalse(e.push(1919,1919,2,0,0,0,True))
        self.assertFalse(e.push(1919,1919,2,0,85,85,True))
        self.assertTrue(e.push(1919,1919,2,0,86,86,True))

    def test_quick_mac_reverse_and_held_button(self):
        for side,b,sign in (("left",1511,-1),("right",0,1)):
            with self.subTest(side=side):
                e=ReturnEdge(side)
                self.assertFalse(e.moved(b-sign,b,-3*sign,True))
                self.assertFalse(e.moved(b+5*sign,b,7*sign,True))
                self.assertFalse(e.moved(b,b,-5*sign,True))
                self.assertFalse(e.moved(b-sign,b,-sign,False))
                self.assertTrue(e.moved(b-sign,b,-sign,True))

    def test_near_edge_placement_and_scaled_current_y(self):
        self.assertEqual(win_return_x("left",1919),2)
        self.assertEqual(win_return_x("right",1919),1917)
        self.assertEqual(win_return_x("left",1919,-10),-8)
        self.assertEqual(relative_y(250,0,1000),2500)
        self.assertEqual(native_y(2500,25,2025),525)
        for e in (["back"],["back",False],["back",10001],["back",-1]):
            self.assertFalse(valid_event(e))
        self.assertTrue(valid_event(["back",0]))
        self.assertTrue(valid_event(["back",10000]))
    def test_layout_negotiation_rejects_old_protocol(self):
        a,b=socket.socketpair()
        with a,b:
            for e in (["ready"],["ready",1],["ready",2],["ready",True],["layout","up"]):
                self.assertFalse(valid_event(e))
            self.assertTrue(valid_event(READY))
            a.sendall(packet(["ping"]))
            with self.assertRaises(ValueError):
                paired_mac_layout(Reader(),b)
            self.assertEqual(a.recv(128),packet(READY))
    def test_no_button_reordering(self):
        q=Queue()
        for e in (["move",1,3],["move",2,4],["key",65,False,True],["move",1,0],["button",0,False]):
            self.assertTrue(q.push(e))
        self.assertEqual(q.drain(),[["move",3,7],["key",65,False,True],["move",1,0],["button",0,False]])
        self.assertTrue(all(q.push(["leave"]) for _ in range(128)))
        self.assertFalse(q.push(["leave"]))
        with self.assertRaises(BufferError):q.drain()
    def test_queue_preserves_quick_horizontal_reversal(self):
        for side in (-1,1):
            q=Queue()
            self.assertTrue(q.push(["move",6*side,2]))
            self.assertTrue(q.push(["move",-10*side,1]))
            self.assertEqual(q.drain(),[["move",6*side,2],["move",-10*side,1]])
    def test_frames_validation(self):
        a,b=socket.socketpair()
        with a,b:
            r=Reader()
            a.sendall(b'["pi')
            self.assertEqual(list(r.read(b)),[])
            a.sendall(b'ng"]\n'+packet(["move",18,19]))
            self.assertEqual(list(r.read(b)),[["ping"],["move",18,19]])
        self.assertFalse(valid_event(["move",True,3]))
        self.assertFalse(valid_event(["shell","no"]))
        with self.assertRaises(ValueError):office_ip("8.8.8.8")
    def test_fake_receiver_disconnect_releases_inputs(self):
        a,b=socket.socketpair()
        class Fake:
            def __init__(self):self.events=[];self.released=False
            def apply(self,e):self.events.append(e);return False
            def release_all(self):self.released=True
        dest=Fake()
        def recv():
            try:
                with b:handle(b,dest)
            except EOFError:pass
        with a:
            t=Thread(target=recv);t.start();a.settimeout(2)
            self.assertEqual(a.recv(128),packet(READY))
            a.sendall(packet(["layout","left"])+packet(["enter",5000])+packet(["key",65,False,True])+packet(["ping"]))
            self.assertEqual(a.recv(128),b'["pong"]\n')
        t.join(2)
        self.assertFalse(t.is_alive())
        self.assertEqual(dest.events,[["enter",5000],["key",65,False,True]])
        self.assertTrue(dest.released)
        self.assertEqual(dest.side,"left")

if __name__=="__main__":unittest.main()
