from contextlib import suppress
from pathlib import Path
from threading import Thread,Event
from unittest.mock import patch
import os
import time
import unittest

import test_share_channel
from drop_batch import Entry
from file_bridge import file_source,file_sink,EventPort,manifest,Selection,local_path,required_space


class PortTests(unittest.TestCase):
    def test_malformed_names_and_replaced_selection(self):
        for name in ["..","C:\\a","subfolder/name","LPT1.txt","con","PRN.avi","NUL","com1","x.lnk","bad.url"]:
            with self.assertRaises(ValueError):
                manifest([[name,2]],1)
        for data in ([[None,1]],[[False,0]],[["q",-1]],[["q",True]],[["q",1],["w",1]]):
            with self.assertRaises(ValueError):
                manifest(data,1)

    def test_repeated_cancel_busy_and_late_reply_are_scoped_to_one_gesture(self):
        p=EventPort(lambda _:None,follow=True)
        for i in range(1,3001):
            p.event(["down",i,2100,1])
            self.assertEqual(p.poll()[1],i)
            self.assertTrue(p.activate(i,source=True))
            p.armed=i
            self.assertFalse(p.confirm_landing(i,"0"*32))  # still held
            p.abort()
            self.assertFalse(p.live(i))
            self.assertEqual(p.poll(),["cancel",i])
            self.assertFalse(p.confirm_landing(i,"0"*32))
            p.stopped(i)
            self.assertTrue(p.live())
        p.event(["down",3001,2100,1])
        self.assertTrue(p.activate(3001,source=True))
        p.armed=3001
        p.event(["cancel",2999])
        p.stopped(3000)
        self.assertEqual(p.held,3001)
        p.event(["up",3001,["sample"]])
        p.event(["down",3002,3200,1])  # previous copy still busy
        self.assertIsNone(p.held)
        self.assertFalse(p.relay_motion(12,1))
        self.assertTrue(p.confirm_landing(3001,"a"*32))
        self.assertEqual(p.landed,(3001,"a"*32))
        p.abort()
        self.assertIsNone(p.landed)
        self.assertFalse(p.confirm_landing(3001,"a"*32))

    def test_coalesce_motion_not_release(self):
        port=EventPort(lambda _:None)
        port.event(["down",1,3000,2])
        port.event(["motion",1,3,4])
        port.event(["motion",1,7,-2])
        port.event(["up",1,["a","b"]])
        self.assertEqual(port.poll(),["down",1,3000,2])
        self.assertEqual(port.poll(),["motion",1,10,2])
        self.assertEqual(port.poll(),["up",1,["a","b"]])
        self.assertIsNone(port.poll())


class SelectionTests(unittest.TestCase):
    def test_path_and_handle_clocks_are_not_interchangeable(self):
        from types import SimpleNamespace
        metadata=dict(st_dev=11,st_ino=22,st_size=33,st_mtime_ns=440,st_birthtime_ns=300)
        path=SimpleNamespace(**metadata,st_ctime_ns=300)
        handle=SimpleNamespace(**metadata,st_ctime_ns=440)
        with patch("file_bridge.os.name","nt"):
            self.assertEqual(Selection.identity(path),Selection.identity(handle))
            handle.st_birthtime_ns+=1
            self.assertNotEqual(Selection.identity(path),Selection.identity(handle))
        with patch("file_bridge.os.name","posix"):
            self.assertNotEqual(Selection.identity(path),Selection.identity(handle))

    def test_delayed_write_is_not_a_replacement_and_selection_reads_no_data(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp).resolve()/"新建文件.bin"
            with path.open("xb") as writer:
                time.sleep(.025)
                writer.write(b"old")
            with patch.object(Selection,"open",side_effect=AssertionError("preflight is metadata only")):
                selected=Selection.from_local(str(path))
            with selected.verified_reader() as reader:
                self.assertEqual(reader.read(),b"old")

    def test_rewrite_cannot_hide_behind_restored_length_and_mtime(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp).resolve()/"original.bin"
            path.write_bytes(b"old")
            def change(data):
                before=path.stat()
                time.sleep(.025)
                path.write_bytes(data)
                os.utime(path,ns=(before.st_atime_ns,before.st_mtime_ns))
            selected=Selection.from_local(str(path))
            change(b"new")
            with self.assertRaises(ValueError),selected.verified_reader():
                self.fail("rewritten file was accepted")
            selected=Selection.from_local(str(path))
            with self.assertRaises(ValueError),selected.verified_reader() as reader:
                self.assertEqual(reader.read(),b"new")
                change(b"end")


class DragTests(test_share_channel.PairFixture):
    def setUp(self):
        super().setUp()
        self.origin=self.root.resolve()/"source"
        self.folder=self.root.resolve()/"destination"
        self.origin.mkdir();self.folder.mkdir()
        self.a=self.origin/"选择.txt"
        self.b=self.origin/"空白.png"
        self.a.write_bytes(b"hello")
        self.b.write_bytes(b"")
        self.paths=[str(self.a),str(self.b)]

    def simulate(self,*,cancel=False,accept=True,local=None):
        source_events=[];sink_events=[];done=Event()
        sent=[]
        def source_note(e):
            source_events.append(e)
            if e[0]=="armed":
                self.assertEqual(self.a.read_bytes(),b"hello")
                src.event(["motion",e[1],60,22])
                src.event(["cancel",e[1]] if cancel else ["up",e[1],local or self.paths])
            elif e[0]=="stop":
                if cancel:pass
                elif not accept:done.set()
        def sink_note(e):
            sink_events.append(e)
            if e[0]=="show":
                self.assertEqual(len(e),4)
                dst.event(["ready",e[1]])
            elif e[0]=="release":
                dst.event(["folder",e[1],str(self.folder)] if accept else ["cancel",e[1]])
            elif e[0] in ("finish","stop"):
                done.set()
        src=EventPort(source_note);dst=EventPort(sink_note)
        src.event(["down",77,4000,2])
        end=time.monotonic()+3
        def live():
            return not done.is_set() and time.monotonic()<end
        from file_bridge import pack
        def record(message):
            encoded=pack(message)
            sent.append(encoded)
            return encoded
        def source(chan):
            with suppress(EOFError,OSError):
                file_source(chan,src,live)
        def target(chan):
            with suppress(EOFError,OSError):
                file_sink(chan,dst,live)
        with patch("file_bridge.pack",side_effect=record):
            self.run_pair("file-source","file-sink",source,target)
        self.assertTrue(done.is_set())
        for packet in sent:
            self.assertNotIn(os.fsencode(self.root),packet)
        self.assertEqual(source_events[0],["armed",77])
        return sink_events

    def test_physical_up_required_and_no_implicit_inbox(self):
        with patch.object(Selection,"open",side_effect=AssertionError("must not read")):
            self.assertEqual(self.simulate(cancel=True)[-1][0],"stop")
            self.assertEqual(self.simulate(accept=False)[-1][0],"stop")
        self.assertFalse(list(self.folder.iterdir()))

    def test_live_batch_progress_and_concurrent_name(self):
        result=self.simulate()
        self.assertEqual([e[0] for e in result[:3]],["show","move","release"])
        self.assertEqual(result[-1][2:],[2,0])
        self.assertEqual(result[-2][-1],100)
        self.assertEqual((self.folder/self.a.name).read_bytes(),b"hello")
        self.assertEqual((self.folder/self.b.name).read_bytes(),b"")
        self.assertTrue(self.a.is_file())
        self.a.write_bytes(b"hello")
        (self.folder/self.a.name).write_bytes(b"original")
        result=self.simulate()
        self.assertEqual(result[-1][2:],[0,2])
        self.assertEqual((self.folder/self.a.name).read_bytes(),b"original")

    def test_no_space_rejects_before_read_and_skips_existing_names(self):
        from types import SimpleNamespace
        entries=[Entry("a",12),Entry("A",12),Entry("存档",90),Entry("e\u0301",5),Entry("é",5)]
        (self.folder/"存档").write_bytes(b"x")
        self.assertEqual(required_space(self.folder,entries),17)
        with patch("file_bridge.shutil.disk_usage",return_value=SimpleNamespace(free=4)), \
                patch.object(Selection,"open",side_effect=AssertionError("insufficient space must not read")):
            result=self.simulate()
        self.assertEqual([frame[0] for frame in result],["show","move","release","space","stop"])
        self.assertEqual([p.name for p in self.folder.iterdir()],["存档"])

    def test_same_size_change_during_read_is_rejected(self):
        selected=Selection.from_local(str(self.a))
        with self.assertRaisesRegex(ValueError,"Source changed"):
            with selected.verified_reader() as reader:
                self.assertEqual(reader.read(5),b"hello")
                self.a.write_bytes(b"other")
                st=self.a.stat()
                os.utime(self.a,ns=(st.st_atime_ns,st.st_mtime_ns+1_000_000_000))

    def test_original_replaced_or_link_ignored(self):
        selected=Selection.from_local(str(self.a))
        self.a.write_bytes(b"longer content")
        with self.assertRaises(ValueError):
            selected.open()
        link=self.origin/"link"
        link.symlink_to(self.a)
        with self.assertRaises(ValueError):
            local_path(str(link))
