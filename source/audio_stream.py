"""48 kHz PCM clocking with a bounded jitter queue. No audio devices in this module."""
from contextlib import suppress
import queue
import select
import socket
import threading
import time

from share_channel import AUDIO_BYTES, Playout, SILENCE
from share_streams import exact


class StreamPlayout(Playout):
    """Keep the normal two-block start. Absorb bursts after a timed delivery gap."""
    NORMAL=.025
    LIMIT=.080

    def __init__(self,clock=time.perf_counter):
        super().__init__(start=2,capacity=16,lifetime=self.NORMAL,clock=clock)
        self.last_data=None
        self.last_burst=None
        self.gap=0.

    def push(self,pcm):
        if self.closed:
            return
        now=self.clock()
        if self.last_data is not None and pcm!=SILENCE:
            interval=now-self.last_data
            if interval<.003 and .020<=self.gap<=.150:
                # A delayed block immediately followed by more data, not a sparse stream.
                self.lifetime=min(self.LIMIT,max(self.lifetime,self.gap+.010))
                self.last_burst=now
            self.gap=interval
        else:
            self.gap=0.
        self.last_data=now if pcm!=SILENCE else None
        if self.last_burst is not None and now-self.last_burst>=3.:
            # Avoid cutting through speech just to reduce the reserve.
            if (not self.queue or now-self.queue[0][0]<self.NORMAL or
                    all(block==SILENCE for _,block in self.queue)):
                self.lifetime=self.NORMAL
                self.last_burst=None
        super().push(pcm)

    def catch_up(self):
        super().catch_up()
        self.lifetime=self.NORMAL
        self.last_data=self.last_burst=None
        self.gap=0.


def send_audio(channel,reader,live):
    # Reading a native loopback device may block indefinitely when nothing is playing.
    # Its owner closes the pipe on stop. Emit silence without building up a backlog.
    data=queue.Queue(maxsize=4)
    ended=threading.Event()
    def capture():
        try:
            while not ended.is_set():
                block=exact(reader,AUDIO_BYTES)
                entry=(time.perf_counter(),block)
                while True:
                    try:
                        data.put_nowait(entry)
                        break
                    except queue.Full:
                        try:data.get_nowait()
                        except queue.Empty:pass
        except (OSError,EOFError,ValueError):
            pass
        finally:
            ended.set()
    thread=threading.Thread(target=capture,daemon=True,name="native-audio-input")
    thread.start()
    try:
        while live():
            if ended.is_set() and data.empty():
                raise EOFError("Audio source ended")
            if select.select([channel.stream],[],[],0)[0]:
                # The stream is strictly one way. A readable peer has closed or broken protocol.
                try:
                    channel.stream.settimeout(.01)
                    if not channel.stream.recv(1):
                        break
                    raise ValueError("Unexpected audio return data")
                except socket.timeout:
                    pass
                finally:
                    channel.stream.settimeout(2)
            try:
                stamp,block=data.get(timeout=.050)
                if time.perf_counter()-stamp>.020:
                    continue
            except queue.Empty:
                block=SILENCE
            if live():
                channel.send(block)
    finally:
        ended.set()


def receive_audio(channel,write,live):
    """Keep the TLS reader moving even if an output device stalls.

    The arrival clock is local. It bounds residence in our queue, not time
    already spent in transit or inside the audio device.
    """
    output=StreamPlayout()
    ended=threading.Event()
    mutex=threading.Lock()
    errors=[]
    def receive():
        try:
            while not ended.is_set():
                block=channel.receive()
                with mutex:
                    if not ended.is_set():
                        output.push(block)
        except Exception as exc:
            if not ended.is_set():
                errors.append(exc)
        finally:
            ended.set()
    reader=threading.Thread(target=receive,daemon=True,name="dedge-pcm-receive")
    if not live():
        return
    reader.start()
    tick=time.perf_counter()
    try:
        while not ended.is_set() and live():
            now=time.perf_counter()
            if now<tick:
                time.sleep(min(.005,tick-now))
                continue
            with mutex:
                if now-tick>=.010:
                    output.catch_up()
                block=output.pull()
            if ended.is_set() or not live():
                break
            write(block)
            # A blocked endpoint must not trigger a burst of missed playback ticks.
            tick+=.005
            if tick<now:
                # A slightly late wakeup should not cost another whole 5 ms frame.
                tick=now+(.005 if now-tick>=.005 else .0025)
        if errors and live():
            raise errors[0]
    finally:
        ended.set()
        # The audio-only stream is never reused. Wake a partial TLS read on a focus change.
        with suppress(OSError,ValueError):
            channel.stream.shutdown(socket.SHUT_RDWR)
        reader.join(timeout=1)
        with mutex:
            output.stop()
