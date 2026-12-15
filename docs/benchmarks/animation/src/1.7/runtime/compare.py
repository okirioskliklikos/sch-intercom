import json,sys
from pathlib import Path
from PySide6.QtGui import QImage,QImageReader
import scene
import numpy as np
times=json.loads(Path('times.json').read_text())
path='bear_v7.webp'
def direct():
    from webp._webp import ffi,lib
    data=Path(path).read_bytes()
    ptr=ffi.from_buffer('uint8_t[]',data)
    ref=ffi.new('WebPData*')
    ref.bytes=ptr
    ref.size=len(data)
    opt=ffi.new('WebPAnimDecoderOptions*')
    assert lib.WebPAnimDecoderOptionsInit(opt)
    opt.color_mode=lib.MODE_RGBA
    opt.use_threads=1
    dec=lib.WebPAnimDecoderNew(ref,opt)
    if dec==ffi.NULL:raise ValueError('WebP header')
    try:
        info=ffi.new('WebPAnimInfo*')
        assert lib.WebPAnimDecoderGetInfo(dec,info) and (info.canvas_width,info.canvas_height,info.frame_count)==(960,528,313)
        buf=ffi.new('uint8_t**')
        end=ffi.new('int*')
        for t in times[1:]:
            if not lib.WebPAnimDecoderGetNext(dec,buf,end) or end[0]!=t:raise ValueError('WebP timestamp')
            yield QImage(ffi.buffer(buf[0],960*528*4),960,528,3840,QImage.Format_RGBA8888).copy()
    finally:lib.WebPAnimDecoderDelete(dec)
def qt():
    r=QImageReader(path,b'webp')
    if not r.canRead() or not r.supportsAnimation():raise ValueError(r.errorString())
    for i in range(313):
        im=r.read()
        if im.isNull() or (im.width(),im.height())!=(960,528):raise ValueError(r.errorString())
        if r.nextImageDelay()!=times[i+1]-times[i]:raise ValueError('Qt timestamp '+str((i,r.nextImageDelay())))
        yield im.convertToFormat(QImage.Format_RGBA8888)
class WebDecode(scene.Decode):
    def run(self):
        try:
            while not self.stop.is_set():
                it=(direct if self.kind=='2' else qt)()
                try:
                    for i in range(313):
                        while not self.slots.acquire(timeout=.04):
                            if self.stop.is_set():return
                        if self.stop.is_set():return
                        img=next(it)
                        if not self.count:
                            a=np.frombuffer(img.constBits(),np.uint8)[3::4]
                            self.alpha=bool(a.min()==0 and a.max()==255)
                            del a
                        self.frames.append((self.count,img,(self.count//313*times[-1]+times[i])/1000))
                        self.count+=1
                finally:it.close()
        except Exception as e:self.error=repr(e)
