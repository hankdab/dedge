"""Passive application heartbeat statistics. No socket, host discovery or persistent log."""
from collections import deque
from math import ceil
from statistics import median

from bridge import DEAD, HEARTBEAT


class LinkQuality:
    """Per connection, on its transport thread. All timestamps are monotonic seconds.

    Protocol 4 pairs every pulse, acknowledgment and return echo with a sequence.
    Both ends time their own round trips. The older protocol 3 uses arrival spacing on Mac.
    """
    def __init__(self):
        self._pending = deque()
        self._last_ping = None
        self._reported = None
        self._rtt = None
        self._samples = deque(maxlen=30)

    def sent(self, now):
        self._pending.append(now)
        # Never silently match an older pong to a newer ping.
        if len(self._pending) > ceil(DEAD / HEARTBEAT) + 1:
            self._pending.clear()
            self._samples.clear()
            self._rtt = False  # lost correspondence, suppress RTT until reconnect

    def pong(self, now):
        if not self._pending or self._rtt is False:
            return None
        sent = self._pending.popleft()
        if now < sent:
            return None
        return self._record(now, (now - sent) * 1000, True)

    def incoming(self, now):
        previous, self._last_ping = self._last_ping, now
        if previous is None or now < previous:
            return None
        return self._record(now, (now - previous) * 1000, False)

    def _record(self, now, value, is_rtt):
        self._rtt = is_rtt
        self._samples.append(value)
        if len(self._samples) < 5 or (self._reported is not None and now - self._reported < 1):
            return None
        self._reported = now
        return self.summary()

    def summary(self,*,detail=False):
        if len(self._samples) < 5:
            return "网络质量 · 采样中"
        times = list(self._samples)
        typical = round(median(times))
        p95 = round(sorted(times)[ceil(.95 * len(times)) - 1])
        jitter = round(sum(abs(a-b) for a, b in zip(times, times[1:])) / (len(times)-1))
        excess = p95 if self._rtt else max(0, p95 - round(1000 * HEARTBEAT))
        level = "稳定"
        if excess > 100 or jitter > 30:
            level = "波动较大" if not self._rtt or jitter > 30 else "延迟较高"
        elif excess > 35 or jitter > 10:
            level = "轻微波动" if not self._rtt or jitter > 10 else "延迟略高"
        metric = "往返" if self._rtt else "心跳间隔"
        tail=f" · P95 {p95} ms" if detail else ""
        return f"网络质量 · {level} · {metric}中位数 {typical} ms{tail} · 抖动 {jitter} ms"
