"""Authenticated Mac physical-key protocol and cleanup for the Windows receiver."""
import time

DEAD=1.25
SIDES=("left","right")

def bounded(x,a,b):return type(x) is int and a<=x<=b

def valid(m,by_source):
    if not isinstance(m,list) or not m or not isinstance(m[0],str):return False
    k=m[0];x=m[1:]
    if not by_source:return (k=="pong" and not x) or (k=="return" and len(x)==1 and bounded(x[0],0,10000))
    if k in ("ping","leave"):return not x
    if k=="enter":return len(x)==1 and bounded(x[0],0,10000)
    if k=="motion":return len(x)==2 and all(bounded(v,-4096,4096) for v in x)
    if k=="button":return len(x)==2 and bounded(x[0],0,2) and type(x[1]) is bool
    if k=="scroll":return len(x)==2 and all(bounded(v,-24,24) for v in x)
    if k=="key":return len(x)==2 and bounded(x[0],0,127) and type(x[1]) is bool
    return False

class Receive:
    """Source-declared Windows placement determines the entry/return edge."""
    def __init__(self,sink,side,clock=time.monotonic):
        if side not in SIDES:raise ValueError("invalid side")
        self.sink=sink;self.clock=clock;self.active=False;self.away=False
        self.width,self.height=sink.bounds()
        if self.width<200 or self.height<200:raise ValueError("No usable display")
        self.bound=self.width-1 if side=="left" else 0
        self.sign=-1 if side=="left" else 1
        self.keys=set();self.buttons=set();self.returned_at=None
    def cleanup(self):
        self.active=False
        for b in sorted(self.buttons):
            if self.sink.button(b,False):self.buttons.discard(b)
        for k in sorted(self.keys):
            if self.sink.key(k,False):self.keys.discard(k)
        if self.buttons or self.keys:
            raise OSError("Windows did not accept all releases")
    def apply(self,m):
        if not valid(m,True):raise ValueError("bad source event")
        k=m[0]
        if k=="ping":return ["pong"]
        if k=="leave":self.cleanup();self.returned_at=None;return
        if k=="enter":
            if self.active or self.returned_at is not None:raise ValueError("enter before previous exit")
            self.x=self.bound+12*self.sign
            self.y=(self.height-1)*m[1]//10000
            self.away=False;self.at=self.clock()
            self.sink.motion(self.x,self.y);self.active=True
            return
        if not self.active:
            if self.returned_at is not None and self.clock()-self.returned_at<=DEAD:
                return # authenticated stragglers until source acknowledges Return with Leave
            raise ValueError("input without active screen")
        if k=="motion":
            dx,dy=m[1:]
            self.x=max(0,min(self.width-1,self.x+dx))
            self.y=max(0,min(self.height-1,self.y+dy))
            distance=self.sign*(self.x-self.bound)
            if distance>=26:self.away=True
            if self.away and not self.buttons and not self.keys and distance==0 and dx*self.sign<0 and self.clock()-self.at>=.13:
                self.sink.motion(self.x,self.y)
                self.cleanup()
                self.returned_at=self.clock()
                return ["return",round(10000*self.y/(self.height-1))]
            self.sink.motion(self.x,self.y)
        elif k=="button":
            n,down=m[1:]
            if down and n not in self.buttons:
                if self.sink.button(n,down):self.buttons.add(n)
            if not down and n in self.buttons:
                if self.sink.button(n,down):self.buttons.remove(n)
        elif k=="key":
            code,down=m[1:]
            if down:
                if self.sink.key(code,down):self.keys.add(code)
            elif code in self.keys:
                if self.sink.key(code,down):self.keys.remove(code)
        else:self.sink.scroll(*m[1:])
