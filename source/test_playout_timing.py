"""Deterministic playout and clock checks. No live stream or sound device."""
import inspect
import time
import unittest

from audio_stream import StreamPlayout
from session_io import client_session,server_session
from share_channel import AUDIO_BYTES,SILENCE


class TimingTests(unittest.TestCase):
    def test_input_rtt_uses_a_high_resolution_monotonic_clock(self):
        for fn in (client_session,server_session):
            self.assertIs(inspect.signature(fn).parameters["clock"].default,time.perf_counter)
        self.assertTrue(time.get_clock_info("perf_counter").monotonic)

    def setUp(self):
        self.stamp=0.
        self.buffer=StreamPlayout(lambda:self.stamp)
        self.data=b"\x01"*AUDIO_BYTES

    def push(self,ms,block=None):
        self.stamp=ms/1000
        self.buffer.push(self.data if block is None else block)

    def test_fast_start_and_normal_expiry(self):
        self.push(0)
        self.assertEqual(self.buffer.pull(),SILENCE)
        self.push(5)
        self.assertEqual(self.buffer.pull(),self.data)
        self.assertEqual(self.buffer.lifetime,.025)
        self.stamp=.031
        self.assertEqual(self.buffer.pull(),SILENCE)

    def test_sparse_sender_and_idle_silence_do_not_expand(self):
        for n in range(10):
            self.push(50*n)
        self.push(500,SILENCE)
        self.push(501)
        self.push(502)
        self.assertEqual(self.buffer.lifetime,.025)

    def test_burst_is_bounded_and_stall_catches_up(self):
        self.push(0)
        self.push(75)
        self.assertEqual(self.buffer.lifetime,.025)
        self.push(76)
        self.assertEqual(self.buffer.lifetime,.080)
        for n in range(30):
            self.push(77+n*.1,bytes([n+2])*AUDIO_BYTES)
        self.assertEqual(len(self.buffer.queue),16)
        self.buffer.catch_up()
        self.assertEqual(self.buffer.lifetime,.025)
        self.assertEqual(self.buffer.pull()[0],30)
        self.assertEqual(self.buffer.pull()[0],31)
        self.assertEqual(self.buffer.pull(),SILENCE)

    def test_quiet_boundary_drops_unused_reserve(self):
        self.push(0)
        self.push(55)
        self.push(56)
        self.assertAlmostEqual(self.buffer.lifetime,.065)
        for ms in range(61,3120,5):
            self.push(ms,SILENCE)
        self.assertEqual(self.buffer.lifetime,.025)
        self.buffer.stop()
        self.push(3150)
        self.assertEqual(self.buffer.pull(),SILENCE)

    def test_recurring_75ms_bursts_preserve_order_and_cut_sequence_gaps(self):
        from share_channel import Playout
        baseline=Playout(start=2,capacity=5,lifetime=.025,clock=lambda:self.stamp)
        queues=(baseline,self.buffer)
        results=[[],[]]
        pending=[]
        # One otherwise steady stream with a 75 ms delivery pause every 400 ms.
        for tick in range(1,961):
            self.stamp=tick*.005
            pending.append(tick.to_bytes(2,"little")+bytes(AUDIO_BYTES-2))
            if tick%80>=15:
                for block in pending:
                    for q in queues:
                        q.push(block)
                pending.clear()
            for q,out in zip(queues,results):
                block=q.pull()
                if block!=SILENCE:
                    out.append(int.from_bytes(block[:2],"little"))
                if q.queue:
                    self.assertLess(self.stamp-q.queue[0][0],.080)
        for ids in results:
            self.assertEqual(ids,sorted(set(ids)))
        old,new=[ids[-1]-len(ids) for ids in results]
        self.assertGreater(old,90)
        self.assertLess(new,old//4)
        self.assertGreater(len(results[1]),920)

    def test_partial_stream_and_long_pause_cannot_replay_old_audio(self):
        self.push(0)
        self.push(115)
        self.push(116)
        self.assertEqual(self.buffer.lifetime,.080)
        self.stamp=.197
        self.assertEqual(self.buffer.pull(),SILENCE)
        self.push(340)
        self.assertEqual(self.buffer.pull(),SILENCE)
        self.push(345)
        self.assertEqual(self.buffer.pull(),self.data)


if __name__=="__main__":
    unittest.main()
