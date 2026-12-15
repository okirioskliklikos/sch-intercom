import os,sys,time,json,gc
clock=time.perf_counter
quick='--quick' in sys.argv
mode=sys.argv[sys.argv.index('--worker')+1]
app=None
stopped=False

def emit(**data):
    print('MB15 '+json.dumps(data),flush=True)

def mark(label):
    emit(point=label)
    if not sys.stdin.readline():raise SystemExit(2)

def pump():
    app.processEvents()
    if stopped:raise SystemExit(20)

def wait(t):
    until=clock()+t
    while clock()<until:
        pump()
        time.sleep(.015)

def dispose(w):
    from PySide6.QtCore import QCoreApplication,QEvent
    if getattr(w,'renderer',None) is not None:
        w.makeCurrent()
        import ctypes as c
        fn=c.CFUNCTYPE(None,c.c_int,c.c_void_p)(int(w.context().getProcAddress(b'glDeleteTextures')))
        fn(4,w.renderer.tex)
        w.renderer.v.destroy()
        w.renderer=None
        w.doneCurrent()
    w.hide()
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
    pump()

def run():
    global app
    import ctypes as c
    from pathlib import Path
    if mode=='E':
        os.environ['OPENBLAS_NUM_THREADS']='1'
    mark('python')
    import numpy as np
    mark('numpy')
    detected='unknown'
    try:
        lib=next((Path(np.__file__).parent.parent/'numpy.libs').glob('*openblas*'))
        blas=c.CDLL(str(lib))
        for name in ('scipy_openblas_get_num_threads64_','scipy_openblas_get_num_threads_64_','scipy_openblas_get_num_threads','openblas_get_num_threads'):
            if hasattr(blas,name):
                detected=getattr(blas,name)()
                break
    except Exception as exc:emit(note='BLAS query '+repr(exc))
    emit(note=f'NumPy {np.__version__}, OPENBLAS_NUM_THREADS={os.getenv("OPENBLAS_NUM_THREADS","default")} detected threads={detected}')
    if mode=='E' and detected!=1:emit(note='WARN BLAS single thread not confirmed')
    from PySide6.QtWidgets import QApplication,QWidget,QLabel,QHBoxLayout,QVBoxLayout
    from PySide6.QtCore import Qt,QTimer,QEventLoop
    app=QApplication([])
    app.setQuitOnLastWindowClosed(False)
    class Shell(QWidget):
        def closeEvent(self,event):
            global stopped
            stopped=True
        def keyPressEvent(self,event):
            if event.key()==Qt.Key_Escape:self.close()
    w=Shell()
    w.setFixedSize(1120,630)
    w.setWindowTitle('School Intercom • Render Benchmark 1.5')
    w.setStyleSheet('QWidget{background:#f3f6fc;color:#163456;font:15px "Segoe UI"}')
    title=QLabel(w)
    title.setGeometry(26,12,1070,40)
    title.setStyleSheet('font-size:21px;font-weight:bold')
    desc={'A':'2 × QOpenGLWidget','B':'Κοινό QOpenGLWidget','C':'Κοινό QOpenGLWindow','D':'QPainter • CPU','E':'Κοινό QOpenGLWidget • OpenBLAS 1'}
    title.setText(f'{ord(mode)-64} / 5     {desc[mode]}')
    note=QLabel('Φόρτωση…',w)
    note.setGeometry(26,54,1068,27)
    foot=QLabel('1120 × 630     •     Esc για διακοπή     •     Το επόμενο παράθυρο ανοίγει αυτόματα',w)
    foot.setGeometry(26,568,1068,40)
    w.show()
    wait(.15)
    mark('shell')
    if sys.platform=='win32':
        import loader
        loader.load()
    else:import av
    import scene as s
    from render import Widget,Native,Raster
    mark('imports')
    def phase(label,caption,seconds,draw=None):
        duration=seconds if not quick else (2.5 if label=='both' else .7)
        note.setText(caption)
        pump()
        emit(begin=label)
        start=clock()
        loop=QEventLoop()
        timer=QTimer()
        timer.setSingleShot(True)
        timer.setTimerType(Qt.PreciseTimer)
        def tick():
            t=clock()-start
            if stopped or t>=duration:
                loop.quit()
                return
            i=int(t*30)
            if draw:draw(i,t)
            timer.start(max(1,math.ceil((start+(i+1)/30-clock())*1000)))
        timer.timeout.connect(tick)
        timer.start(0)
        loop.exec()
        timer.stop()
        emit(end=label)
        if stopped:raise SystemExit(20)
        return clock()-start
    import math
    raw=mode!='D'
    if raw:
        info=s.gl_info()
        emit(note='OpenGL '+str(info))
        if not info or (any(x in str(info).lower() for x in ('llvmpipe','softpipe','swiftshader','gdi generic','basic render')) and '--software-test' not in sys.argv):
            emit(note='SKIP no accelerated OpenGL')
            return
    surfaces=[]
    boxes=[]
    for part in (['movie','fft'] if mode=='A' else ['both']):
        if mode=='C':
            view=Native()
            view.setup(part)
            box=QWidget.createWindowContainer(view,w)
            box.setFocusPolicy(Qt.NoFocus)
        elif mode=='D':
            view=box=Raster(w)
            view.reset()
            view.shape(np.zeros(s.pp.POINTS))
        else:
            view=box=Widget(w)
            view.setup(part)
        box.setGeometry(734 if part=='fft' else 26,91,{'movie':708,'fft':360,'both':1068}[part],464)
        boxes.append(box)
        surfaces.append(view)
        box.show()
    wait(.45)
    movie,spec=surfaces[0],surfaces[-1]
    if raw and not all(v.ok for v in surfaces):
        emit(note='SKIP OpenGL '+str([v.error for v in surfaces]))
        return
    emit(note='Surfaces '+str([(v.width(),v.height(),v.devicePixelRatio()) for v in surfaces]))
    mark('ready')
    def updates(i,t):
        for v in surfaces:
            if mode=='C':v.requestUpdate()
            else:v.update()
    def proof():
        out=[]
        for v in surfaces:
            q=v.grabFramebuffer() if raw else v.grab().toImage()
            q=q.convertToFormat(s.QImage.Format_RGBA8888)
            if q.isNull():raise RuntimeError('No framebuffer')
            img=np.frombuffer(q.bits(),np.uint8).reshape(q.height(),q.width(),4)
            out.append(img[::4,::4,:3].copy())
        return np.concatenate(out,axis=1)
    def reset():
        for v in surfaces:v.reset()
    phase('idle','Αναμονή με ενεργό παράθυρο',4)
    reset()
    seconds=phase('blank','Κενή επιφάνεια • 30 ανανεώσεις ανά δευτερόλεπτο',6,updates)
    emit(note=f'blank paints/s {movie.paints/seconds:.2f}')
    decoder=s.Decode(raw)
    decoder.start()
    deadline=clock()+6
    while not decoder.frames and not decoder.error and clock()<deadline:wait(.02)
    if not decoder.frames:raise RuntimeError(decoder.error or 'decoder timeout')
    movie.index,movie.frame=decoder.frames[0]
    decoder.close()
    del decoder
    for v in surfaces:v.blank=False
    updates(0,0)
    wait(.15)
    first=proof()
    if np.mean(first[:,:170,0]<210)<.01:emit(note='WARN empty movie area')
    reset()
    seconds=phase('static','Στατικό πρώτο καρέ • επανασχεδίαση στα 30 FPS',6,updates)
    emit(note=f'static paints/s {movie.paints/seconds:.2f}')
    music=s.Music()
    fft=s.pp.Spectrum()
    def fft_only(i,t):
        s.pp.ribbon(fft.update(music.chunk(t)))
    phase('fft','FFT μουσικής • χωρίς ανανέωση εικόνας ή έξοδο ήχου',5,fft_only)
    decoder=s.Decode(raw)
    decoder.start()
    deadline=clock()+6
    while not decoder.frames and not decoder.error and clock()<deadline:wait(.02)
    if not decoder.frames:raise RuntimeError(decoder.error or 'decoder timeout')
    fft=s.pp.Spectrum()
    reset()
    def animate(i,t):
        while decoder.frames and decoder.frames[0][0]<=int(t*s.FPS):
            movie.index,movie.frame=decoder.frames.popleft()
            decoder.slots.release()
        spec.shape(s.pp.ribbon(fft.update(music.chunk(t))))
        updates(i,t)
    try:
        music.start()
        seconds=phase('both','Αρκουδάκι + Φάσμα • μουσική και FFT',30,animate)
    finally:
        music.stop()
        decoder.close()
    fps=len(movie.video)/seconds
    rate=spec.frames/seconds
    emit(note=f'video {fps:.2f} fps, spectrum {rate:.2f} fps, {s.gaps(movie.video)}, alpha={decoder.alpha}, audio={music.last:.2f}s {music.error}')
    if music.error or music.last<seconds-.8:emit(note='WARN audio clock')
    if fps<28 or rate<28.5 or decoder.error or not decoder.alpha:emit(note='WARN timing '+decoder.error)
    if raw and any(v.error for v in surfaces):emit(note='WARN '+str([v.error for v in surfaces]))
    second=proof()
    split=round(first.shape[1]*708/1068)
    motion=[int(np.count_nonzero(a!=b)) for a,b in zip(np.split(first,[split],1),np.split(second,[split],1))]
    emit(note='Framebuffer changed components (bear/spectrum) '+str(motion))
    if min(motion)<20:emit(note='WARN no visible motion')
    movie.frame=None
    del music,decoder,fft,first,second
    for v,box in zip(surfaces,boxes):
        if mode=='C':
            v.hide()
            dispose(box)
        else:dispose(v)
    del v,box,surfaces,boxes,view,spec,movie
    gc.collect()
    phase('released','Μετά την αποδέσμευση των γραφικών',5)
    mark('settled')
    dispose(w)
