import ctypes as c, wave,sys
import numpy as np
from client import popup as pp
D,P=c.c_uint32,c.c_void_p
class Format(c.Structure):
    _pack_=2
    _fields_=[('tag',c.c_ushort),('channels',c.c_ushort),('rate',D),('bps',D),('align',c.c_ushort),('bits',c.c_ushort),('extra',c.c_ushort)]
class Header(c.Structure):
    _fields_=[('data',P),('size',D),('recorded',D),('user',P),('flags',D),('loops',D),('next',P),('reserved',P)]
class Music:
    def __init__(self):
        with wave.open('music.wav','rb') as w:
            assert (w.getframerate(),w.getnchannels(),w.getsampwidth())==(48000,1,2)
            self.pcm=w.readframes(w.getnframes())
        self.signal=np.pad(np.frombuffer(self.pcm,'<i2').reshape(-1,3).mean(axis=1).astype('f')/32768,(pp.WINDOW,0))
        self.handle=P()
        self.prepared=False
        self.error=''
        self.last=0
    def call(self,name,*args):
        rc=getattr(self.api,'waveOut'+name)(*args)
        if rc:raise RuntimeError('waveOut'+name+' MMRESULT='+str(rc))
    def start(self):
        self.last=0
        self.error=''
        if sys.platform!='win32':
            self.error='Linux timing simulation'
            return
        try:
            self.api=c.WinDLL('winmm')
            fmt=Format(1,1,48000,96000,2,16,0)
            self.call('Open',c.byref(self.handle),D(-1),c.byref(fmt),P(),P(),0)
            self.buf=c.create_string_buffer(self.pcm)
            self.h=Header(c.addressof(self.buf),len(self.pcm))
            self.call('PrepareHeader',self.handle,c.byref(self.h),c.sizeof(self.h))
            self.prepared=True
            self.call('Write',self.handle,c.byref(self.h),c.sizeof(self.h))
        except Exception as e:
            self.error=str(e)
            self.stop()
    def position(self,t):
        if self.handle.value:
            pos=(D*3)(2,0,0)
            rc=self.api.waveOutGetPosition(self.handle,c.byref(pos),12)
            if not rc and pos[0] in (1,2,4):
                t=pos[1]/{1:1000,2:48000,4:96000}[pos[0]]
                self.last=max(self.last,t)
            else:self.error='Audio clock unavailable'
            return self.last
        return t if sys.platform!='win32' else 0.
    def past(self,t):
        i=max(0,min(int(t*pp.RATE),len(self.signal)-pp.WINDOW))
        return self.signal[i:i+pp.WINDOW]
    def stop(self):
        if self.handle.value:
            self.api.waveOutReset(self.handle)
            if self.prepared:self.api.waveOutUnprepareHeader(self.handle,c.byref(self.h),c.sizeof(self.h))
            self.api.waveOutClose(self.handle)
            self.handle=P()
            self.prepared=False
