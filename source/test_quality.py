import unittest

from bridge import valid_event
from link_quality import LinkQuality


class QualityTests(unittest.TestCase):
    def test_stable_rtt_and_report_throttle(self):
        q = LinkQuality()
        self.assertIsNone(q.pong(0))
        self.assertIn("采样中", q.summary())
        reports = []
        for i in range(10):
            q.sent(i*.3)
            value = q.pong(i*.3+.006)
            if value:
                reports.append(value)
        self.assertEqual(reports, ["网络质量 · 稳定 · 往返中位数 6 ms · 抖动 0 ms"] * 2)
        self.assertIn("采样中", LinkQuality().summary())

    def test_receiver_spacing_is_not_latency(self):
        q = LinkQuality()
        for i in range(6):
            q.incoming(i*.3)
        self.assertIn("心跳间隔中位数 300 ms", q.summary())
        self.assertNotIn("往返", q.summary())
        q.incoming(2.3)
        self.assertIn("波动较大", q.summary())
        for i in range(30):
            q.incoming(2.6+i*.3)
        self.assertIn("稳定", q.summary())

    def test_delayed_ordered_pongs(self):
        q = LinkQuality()
        for i in range(3):
            q.sent(i)
            q.sent(i+.3)
            q.pong(i+.38)
            q.pong(i+.68)
        self.assertIn("延迟较高", q.summary())
        self.assertIn("380 ms", q.summary())

    def test_unmatched_and_jittery_responses(self):
        q = LinkQuality()
        for i, delay in enumerate([.005,.130,.003,.190,.006]):
            q.sent(i)
            q.pong(i+delay)
        self.assertIn("波动较大", q.summary())
        for i in range(25):
            q.sent(10+i*.3)
        self.assertIsNone(q.pong(20))
        self.assertNotIn("往返", q.summary())

    def test_diagnostics_are_not_peer_input_events(self):
        self.assertFalse(valid_event(["quality","sample"]))
        self.assertFalse(valid_event(["heartbeat-timeout"]))
        self.assertTrue(valid_event(["ping"]))
        self.assertTrue(valid_event(["pong"]))


if __name__ == "__main__":
    unittest.main()
