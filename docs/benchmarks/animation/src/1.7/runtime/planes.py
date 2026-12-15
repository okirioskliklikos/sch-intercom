"""Desktop GL, full-range BT.709 YUVA420P. The test asset is fixed."""
import ctypes as c
import numpy as np
from PySide6.QtOpenGL import QOpenGLShaderProgram,QOpenGLShader,QOpenGLBuffer
VERT="""
attribute vec2 corner;
uniform vec2 stretch;
varying vec2 uv;
void main(){
 uv=vec2(0.5+corner.x*0.5,0.5-corner.y*0.5);
 gl_Position=vec4(corner*stretch,0.,1.);
}
"""
FRAG="""
varying vec2 uv;
uniform sampler2D texY,texU,texV,texA;
void main(){
 float y=texture2D(texY,uv).r;
 float u=texture2D(texU,uv).r-128./255.;
 float v=texture2D(texV,uv).r-128./255.;
 float a=texture2D(texA,uv).r;
 vec3 rgb=vec3(y+1.5748*v,y-0.187324*u-0.468124*v,y+1.8556*u);
 gl_FragColor=vec4(mix(vec3(1.,0.,0.),clamp(rgb,0.,1.),a),1.);
}
"""
import sys
rgba='--worker' in sys.argv and sys.argv[sys.argv.index('--worker')+1][1]!='1'
if rgba:
    FRAG="""varying vec2 uv;
uniform sampler2D texY;
void main(){
 vec4 col=texture2D(texY,uv);
 gl_FragColor=vec4(mix(vec3(1.,0.,0.),col.rgb,col.a),1.);
}"""
T=0x0de1
class Planes:
    def __init__(self,w):
        ctx=w.context()
        if ctx.isOpenGLES() or ctx.format().majorVersion()<3:raise RuntimeError('Desktop GL 3 required')
        def proc(name,n,ptr=False):
            addr=ctx.getProcAddress(name.encode())
            if not addr:raise RuntimeError(name)
            return c.CFUNCTYPE(None,*([c.c_int]*n+([c.c_void_p] if ptr else [])))(int(addr))
        self.select=proc('glActiveTexture',1)
        self.bind=proc('glBindTexture',2)
        self.pixel=proc('glPixelStorei',2)
        self.send=proc('glTexSubImage2D',8,True)
        alloc=proc('glTexImage2D',8,True)
        param=proc('glTexParameteri',3)
        self.tex=(c.c_uint*4)()
        proc('glGenTextures',1,True)(4,self.tex)
        self.p=p=QOpenGLShaderProgram(w)
        for typ,s in ((QOpenGLShader.Vertex,VERT),(QOpenGLShader.Fragment,FRAG)):
            if not p.addShaderFromSourceCode(typ,s):raise RuntimeError(p.log())
        p.bindAttributeLocation('corner',0)
        if not p.link() or not p.bind():raise RuntimeError(p.log())
        for i,k in enumerate('Y' if rgba else 'YUVA'):
            self.bind(T,self.tex[i])
            for prop in (0x2800,0x2801):param(T,prop,0x2601)
            for prop in (0x2802,0x2803):param(T,prop,0x812f)
            div=2 if i in (1,2) else 1
            alloc(T,0,0x8058 if rgba else 0x8229,960//div,528//div,0,0x1908 if rgba else 0x1903,0x1401,None)
            p.setUniformValue1i('tex'+k,i)
        self.bind(T,0)
        p.release()
        self.v=QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        if not self.v.create() or not self.v.bind():raise RuntimeError('VBO')
        self.v.allocate(np.array([-1,-1,1,-1,-1,1,1,1],np.float32).tobytes(),32)
        self.v.release()
    def draw(self,w,frame):
        f=w.context().functions()
        f.glDisable(0x0be2)
        f.glDisable(0x0c11)
        f.glDisable(0x0b71)
        f.glClearColor(1.,0.,0.,1.)
        f.glClear(0x4000)
        self.p.bind()
        ratio=(960/528)*w.height()/getattr(w,"movie_width",w.width())
        self.p.setUniformValue('stretch',float(min(1.,ratio)),float(min(1.,1/ratio)))
        if self.previous is not frame:
            self.previous=frame
            self.upload_frame(frame)
        else:
            for i in range(4):
                self.select(0x84c0+i)
                self.bind(T,self.tex[i])
        self.finish_draw(f)
    previous=None
    def upload_frame(self,frame):
        if rgba:
            self.select(0x84c0)
            self.bind(T,self.tex[0])
            self.pixel(0x0cf2,0)
            pixels=np.frombuffer(frame.constBits(),np.uint8)
            self.send(T,0,0,0,960,528,0x1908,0x1401,pixels.ctypes.data)
            return
        for i,plane in enumerate(frame.planes):
            self.select(0x84c0+i)
            self.bind(T,self.tex[i])
            self.pixel(0x0cf2,plane.line_size)
            self.send(T,0,0,0,plane.width,plane.height,0x1903,0x1401,plane.buffer_ptr)
        self.pixel(0x0cf2,0)
    def finish_draw(self,f):
        self.v.bind()
        self.p.enableAttributeArray(0)
        self.p.setAttributeBuffer(0,0x1406,0,2)
        f.glDrawArrays(5,0,4)
        self.p.disableAttributeArray(0)
        self.v.release()
        self.p.release()
        for i in reversed(range(4)):
            self.select(0x84c0+i)
            self.bind(T,0)

def reference709(frame):
    # Independent first-frame check. Chroma nearest neighbour vs linear on GPU.
    y,u,v,a=[np.frombuffer(p,np.uint8).reshape(p.height,-1)[:,:p.width].astype('f') for p in frame.planes]
    cb,cr=[np.repeat(np.repeat(x-128,2,axis=0),2,axis=1) for x in (u,v)]
    kr,kb=.2126,.0722
    r=y+2*(1-kr)*cr
    b=y+2*(1-kb)*cb
    g=(y-kr*r-kb*b)/(1-kr-kb)
    return np.stack((r,g,b,a),axis=2).round().clip(0,255).astype('uint8')
