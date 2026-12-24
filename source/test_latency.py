"""Synthetic latency telemetry for the real paired data workers, no device capture or playback."""
from contextlib import contextmanager,suppress
from concurrent.futures import ThreadPoolExecutor
import io
import math
import os
import queue
import socket
import struct
import threading
import time
import unittest
from uuid import uuid4

from audio_stream import receive_audio,send_audio
from bridge import tls_context
from clipboard_image import Bitmap
from session import Options,Session
from share_channel import AUDIO_BYTES,Playout,SILENCE
from share_streams import bound_client, SideStreams, sync_clipboard
from test_tls import LoopbackFixture


def report(label,seconds):
    ordered=sorted(t*1000 for t in seconds)
    point=lambda p:ordered[math.ceil(len(ordered)*p)-1]
    print(f"Loopback {label} n={len(ordered)} p50={point(.50):.2f}ms p95={point(.95):.2f}ms max={ordered[-1]:.2f}ms",flush=True)


class Board:
    def __init__(self):
        self.out=queue.SimpleQueue()
        self.received=queue.SimpleQueue()
    def collect(self):
        return True,None if self.out.empty() else self.out.get()
    def publish(self,ticket,value):
        self.received.put((time.monotonic(),value))
        return True


class Latency(LoopbackFixture):
    @contextmanager
    def pair(self,feature,options,mode,win_handler):
        session=Session("left",options,uuid4().hex)
        server=tls_context(True,self.c[0],*self.s)
        client=tls_context(False,self.s[0],*self.c)
        self.live=threading.Event()
        self.live.set()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(3)
            with SideStreams(listener,server,"127.0.0.1",self.c[0],session,
                             {feature:win_handler},lambda _:None,lambda _:self.live.is_set()):
                with socket.create_connection(listener.getsockname(),timeout=3) as raw:
                    raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                    with client.wrap_socket(raw,server_hostname="127.0.0.1") as sock:
                        channel=bound_client(sock,self.s[0],mode,session.token)
                        try:
                            yield channel
                        finally:
                            self.live.clear()
                            channel.close()

    def test_clipboard_worker(self):
        w=Board();m=Board();done=threading.Event()
        def serve(chan,stop,allowed):
            sync_clipboard(chan,w,stop,allowed)
        with self.pair("clipboard",Options(clipboard=True),"clipboard",serve) as ch,ThreadPoolExecutor(1) as t:
            future=t.submit(sync_clipboard,ch,m,done,self.live.is_set)
            timings=[]
            try:
                for i in range(40):
                    a,b=(w,m) if i%2==0 else (m,w)
                    time.sleep((i*7%11)/1000)
                    text=f"双向文本 {i} 👍"
                    start=time.monotonic()
                    a.out.put(text)
                    end,value=b.received.get(timeout=2)
                    timings.append(end-start)
                    self.assertEqual(value,text)
                report("clipboard text",timings)
                for size in [(1920,1080),(3840,2160)]:
                    item=Bitmap(*size,bytes([52,97,123,255])*(size[0]*size[1]))
                    start=time.monotonic()
                    w.out.put(item)
                    end,value=m.received.get(timeout=4)
                    self.assertEqual(value,item)
                    report(f"synthetic {size[0]}x{size[1]} RGBA",[end-start])
                opaque=bytearray(os.urandom(1920*1080*4))
                opaque[3::4]=bytes([255])*(1920*1080)
                image=Bitmap(1920,1080,bytes(opaque))
                samples=[]
                for i in range(5):
                    start=time.monotonic()
                    w.out.put(image)
                    end,value=m.received.get(timeout=4)
                    self.assertEqual(value,image)
                    samples.append(end-start)
                report("synthetic opaque photo 1080p",samples)
                self.assertTrue(w.received.empty())
            finally:
                done.set()
                self.live.clear()
                with suppress(EOFError,OSError):future.result(timeout=3)

    def test_pcm_clock(self):
        times=[]
        received=[]
        began=time.monotonic()
        count=0
        def reader(n):
            nonlocal count
            count+=1
            target=began+count*.005
            if time.monotonic()<target:
                time.sleep(target-time.monotonic())
            return struct.pack("<Qd",count,time.monotonic())+bytes(n-16)
        def source(chan,stop,allowed):
            send_audio(chan,reader,allowed)
        def write(frame):
            if frame==SILENCE:
                return
            seq,stamp=struct.unpack_from("<Qd",frame)
            received.append(seq)
            times.append(time.monotonic()-stamp)
        with self.pair("audio",Options(sound="windows"),"audio-sink",source) as ch:
            began=time.monotonic()
            receive_audio(ch,write,lambda:len(times)<120 and time.monotonic()-began<2.5)
            self.live.clear()
            self.assertGreaterEqual(len(times),100)
            self.assertEqual(received,sorted(set(received)))
            report("PCM software path",times)
        print(f"PCM sequence gaps={received[-1]-received[0]+1-len(received)}",flush=True)

    def test_stalled_output_discards_old_audio_without_replaying_a_burst(self):
        arrived=[]
        stamp=time.monotonic()
        def source(chan,stop,allowed):
            start=time.monotonic()
            for seq in range(1,151):
                if not allowed():
                    break
                time.sleep(max(0,start+.005*seq-time.monotonic()))
                chan.send(struct.pack("<Qd",seq,time.monotonic())+bytes(AUDIO_BYTES-16))
        def play(frame):
            if frame==SILENCE:
                return
            seq,at=struct.unpack_from("<Qd",frame)
            arrived.append((seq,time.monotonic()-at))
            if len(arrived)==8:
                time.sleep(.100)
        with self.pair("audio",Options(sound="windows"),"audio-sink",source) as ch:
            receive_audio(ch,play,lambda:len(arrived)<30 and time.monotonic()-stamp<3)
            self.live.clear()
        self.assertEqual(len(arrived),30)
        self.assertGreater(arrived[8][0]-arrived[7][0],8)
        self.assertLess(arrived[8][1],.075)
        print(f"Loopback after 100ms sink stall: resumed age={arrived[8][1]*1000:.2f}ms, "
              f"skipped={arrived[8][0]-arrived[7][0]-1}",flush=True)

    def test_stop_during_partial_pcm_frame_does_not_block_native_output(self):
        partial=threading.Event()
        def source(chan,stop,allowed):
            chan.stream.sendall(b"DS")
            partial.set()
            stop.wait(1)
        played=[]
        with self.pair("audio",Options(sound="windows"),"audio-sink",source) as ch:
            self.assertTrue(partial.wait(1))
            start=time.monotonic()
            receive_audio(ch,played.append,lambda:time.monotonic()-start<.065)
            self.live.clear()
            self.assertLess(time.monotonic()-start,.5)
            self.assertGreater(len(played),3)
            self.assertTrue(all(block==SILENCE for block in played))
            self.assertFalse(any(t.name=="dedge-pcm-receive" for t in threading.enumerate()))

    def test_slow_playback_recovers_to_the_start_depth(self):
        q=Playout(start=2,capacity=5,lifetime=.025,clock=lambda:.01)
        for n in range(1,6):
            q.push(bytes([n])*AUDIO_BYTES)
        q.catch_up()
        self.assertEqual(q.dropped,3)
        self.assertEqual(q.pull()[0],4)
        self.assertEqual(q.pull()[0],5)
        self.assertEqual(q.pull(),SILENCE)

    def test_expired_audio_blocks_do_not_start_playback(self):
        stamp=[0.]
        q=Playout(start=2,capacity=5,lifetime=.025,clock=lambda:stamp[0])
        block=bytes([5])*AUDIO_BYTES
        q.push(block);q.push(block)
        stamp[0]=.026
        self.assertEqual(q.pull(),SILENCE)
        self.assertEqual(q.dropped,2)
        q.push(block)
        self.assertEqual(q.pull(),SILENCE)
        q.push(block)
        self.assertEqual(q.pull(),block)
        stamp[0]=.053
        q.push(block)
        self.assertEqual(q.pull(),SILENCE)
        self.assertEqual(q.dropped,3)

    def test_playout_caps_stale_data_and_recovers(self):
        q=Playout(start=2,capacity=5)
        self.assertEqual(q.pull(),SILENCE)
        for i in range(100):
            q.push(bytes([i])*AUDIO_BYTES)
        self.assertEqual(q.pull()[0],95)
        self.assertEqual(q.dropped,95)
        q.stop()
        self.assertEqual(q.pull(),SILENCE)
