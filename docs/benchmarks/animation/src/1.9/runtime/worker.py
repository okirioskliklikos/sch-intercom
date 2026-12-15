import os,sys,time,json,gc
clock=time.perf_counter
quick='--quick' in sys.argv
mode=sys.argv[sys.argv.index('--worker')+1]
app=None
stopped=False

def emit(**data):
    print('MB16 '+json.dumps(data),flush=True)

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
    if detected!=1:emit(note='WARN BLAS single thread not confirmed')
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
    mark('qt')
    if sys.platform=='win32':
        import loader
        loader.load()
    else:import av
    import scene as s
    from render import Native,Raster
    from PySide6.QtCore import QCoreApplication,QEvent
    import math,shiboken6
    mark('imports')
    raw=mode!='D'
    reuse=mode=='R'
    names={'D':'QPainter • νέο παράθυρο','F':'OpenGL • νέο παράθυρο','R':'OpenGL • ίδιο παράθυρο'}
    if raw:
        info=s.gl_info()
        emit(note='GL probe '+str(info))
        if not info or (any(k in str(info).lower() for k in ('llvmpipe','softpipe','swiftshader','gdi generic','basic render')) and '--software-test' not in sys.argv):
            emit(note='SKIP no accelerated OpenGL')
            return
        mark('probe')
    def create():
        w=Shell()
        w.setFixedSize(1120,630)
        w.setWindowTitle('School Intercom • GPU Memory 1.9')
        w.setStyleSheet('QWidget{background:#f3f6fc;color:#163456;font:15px "Segoe UI"}')
        title=QLabel(w)
        title.setGeometry(26,12,1070,40)
        title.setStyleSheet('font-size:21px;font-weight:bold')
        note=QLabel('Προετοιμασία…',w)
        note.setGeometry(26,54,1068,30)
        foot=QLabel('Αυτόματη μέτρηση μνήμης   •   Χωρίς ήχο   •   Esc για διακοπή',w)
        foot.setGeometry(26,515,1060,46)
        if raw:
            view=Native()
            view.setup('both')
            box=QWidget.createWindowContainer(view,w)
            box.setFocusPolicy(Qt.NoFocus)
        else:
            view=box=Raster(w)
            view.reset()
            view.shape(np.zeros(s.pp.POINTS))
        view.show_fft=True
        box.setGeometry(60,106,1000,360)
        return w,title,note,view,box

    def destroy(ui):
        w,title,note,view,box=ui
        if raw:
            view.makeCurrent()
            view.ok=False
            r=view.renderer
            fn=c.CFUNCTYPE(None,c.c_int,c.c_void_p)(int(view.context().getProcAddress(b'glDeleteTextures')))
            fn(4,r.tex)
            r.v.destroy()
            view.buffer.destroy()
            shiboken6.delete(r.p)
            shiboken6.delete(view.program)
            view.program=view.buffer=view.renderer=None
            view.context().functions().glFinish()
            view.doneCurrent()
            view.hide()
        dispose(box)
        if shiboken6.isValid(view):shiboken6.delete(view)
        dispose(w)
        if shiboken6.isValid(w):raise RuntimeError('Window still alive')

    def play(ui,n):
        w,title,note,view,box=ui
        title.setText(f'{list(names).index(mode)+1}/3    {names[mode]}     •     Κύκλος {n}/20')
        note.setText('WebM VP9 + Φάσμα    •    '+('Ακολουθεί αναμονή 60 s για μέτρηση RAM' if n==20 else 'Αυτόματη απόκρυψη και επανεμφάνιση'))
        view.reset()
        view.shape(np.zeros(s.pp.POINTS))
        view.blank=True
        w.show()
        box.show()
        wait(.05 if quick else .15)
        if raw:
            limit=clock()+4
            while not hasattr(view,'info') and clock()<limit:wait(.02)
            if not hasattr(view,'info'):raise RuntimeError('No GL window')
            if not reuse or n==1:
                view.makeCurrent()
                view.shaders()
                view.renderer.allocate()
                view.context().functions().glFinish()
                view.doneCurrent()
            if not view.ok:raise RuntimeError(view.error)
        decoder=s.Decode(raw)
        decoder.start()
        try:
            until=clock()+6
            while len(decoder.frames)<4 and clock()<until and not decoder.error:wait(.01)
            if len(decoder.frames)<4:raise RuntimeError(decoder.error or 'Decoder timeout')
            label=str(n)+'.play'
            emit(begin=label)
            start=clock()
            duration=.55 if quick else 2.5
            tick=0
            due=0
            view.blank=False
            while True:
                pump()
                t=clock()-start
                if t>=duration:break
                if decoder.error:raise RuntimeError(decoder.error)
                changed=False
                while decoder.frames and decoder.frames[0][2]<=t:
                    view.index,view.frame,pts=decoder.frames.popleft()
                    decoder.slots.release()
                    due+=1
                    changed=True
                if t>=tick/30:
                    tick=int(t*30)+1
                    view.shape(s.pp.ribbon(.48+.43*np.sin(np.arange(s.pp.BANDS)*.75+t*6)))
                    changed=True
                if changed:
                    if raw:view.requestUpdate()
                    else:view.update()
                if raw and not view.ok:raise RuntimeError(view.error)
                deadline=min(tick/30,decoder.frames[0][2] if decoder.frames else t+.003)
                time.sleep(max(.0005,min(.005,start+deadline-clock())))
            emit(end=label)
        finally:decoder.close()
        if decoder.error:raise RuntimeError(decoder.error)
        good=decoder.alpha and due>=duration*25 and len(view.indices)>=due*.9
        emit(note=('PASS ' if good else 'WARN ')+f'{mode} cycle {n}: {len(view.indices)}/{due} painted, alpha={decoder.alpha}, {s.gaps(view.video)}')
        view.frame=None
        view.blank=True
        if raw:
            view.renderer.previous=None
            view.makeCurrent()
            view.context().functions().glFinish()
            view.doneCurrent()
    ui=None
    for n in range(1,21):
        if ui is None:ui=create()
        play(ui,n)
        if reuse:ui[0].hide()
        else:
            destroy(ui)
            ui=None
        gc.collect()
        wait(.02 if quick else 1)
        mark(str(n)+'.idle')
    for sec in (5,30,60):
        wait(.03 if quick else (sec-{5:1,30:5,60:30}[sec]))
        mark('idle_'+str(sec)+'s')
    if reuse:
        destroy(ui)
        ui=None
    gc.collect()
    wait(.05 if quick else 2)
    mark('released')
