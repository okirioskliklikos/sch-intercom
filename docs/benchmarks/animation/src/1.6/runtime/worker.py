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
    w=Shell()
    w.setFixedSize(1120,630)
    w.setWindowTitle('School Intercom • Render Benchmark 1.6')
    w.setStyleSheet('QWidget{background:#f3f6fc;color:#163456;font:15px "Segoe UI"}')
    title=QLabel(w)
    title.setGeometry(26,12,1070,40)
    title.setStyleSheet('font-size:21px;font-weight:bold')
    desc={'D2':'D2   •   QPainter','E':'E   •   QOpenGLWidget','F':'F   •   QOpenGLWindow'}
    title.setText(f'{list(desc).index(mode)+1} / 3     {desc[mode]}')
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
    import math
    raw=mode!='D2'
    if raw:
        info=s.gl_info()
        emit(note='OpenGL '+str(info))
        if not info or (any(x in str(info).lower() for x in ('llvmpipe','softpipe','swiftshader','gdi generic','basic render')) and '--software-test' not in sys.argv):
            emit(note='SKIP no accelerated OpenGL')
            return
    if mode=='F':
        view=Native()
        view.setup('both')
        box=QWidget.createWindowContainer(view,w)
        box.setFocusPolicy(Qt.NoFocus)
    elif raw:
        view=box=Widget(w)
        view.setup('both')
    else:
        view=box=Raster(w)
        view.reset()
        view.shape(np.zeros(s.pp.POINTS))
    box.setGeometry(60,106,1000,360)
    box.show()
    lamps=[]
    for i in range(3):
        q=QLabel(str(i+1),w)
        q.setAlignment(Qt.AlignCenter)
        q.setGeometry(764+76*i,478,54,54)
        lamps.append(q)
        q.show()
    def flash(active):
        for j,q in enumerate(lamps):
            style='background:#713ac6;color:white;' if j==active else 'background:#dce4f6;color:#415476;'
            q.setStyleSheet(style+'border-radius:27px;font-size:23px;font-weight:bold')
    flash(-1)
    cue=QLabel('640 × 360    /    bear_v7.webm',w)
    cue.setGeometry(60,480,680,52)
    cue.show()
    wait(.35)
    if raw and not view.ok:
        emit(note='SKIP '+view.error)
        return
    emit(note=f'Canvas {view.width()}x{view.height()} DPR {view.devicePixelRatioF()}, video 640x360 red, image 640x352')
    mark('ready')
    def update():
        if mode=='F':view.requestUpdate()
        else:view.update()
    def capture():
        if raw:
            view.capture=True
            update()
            limit=clock()+1
            while view.capture and clock()<limit:wait(.015)
            if view.capture:raise RuntimeError('No GL capture '+view.error)
            return view.sample
        q=view.grab().toImage().convertToFormat(s.QImage.Format_RGBA8888)
        return np.frombuffer(q.bits(),np.uint8).reshape(q.height(),q.width(),4)[::4,::4,:3].copy()
    def open_decoder():
        d=s.Decode(raw)
        d.start()
        limit=clock()+6
        while len(d.frames)<4 and not d.error and clock()<limit:wait(.01)
        if not d.frames or d.error:
            d.close()
            raise RuntimeError(d.error or 'decoder timeout')
        return d
    decoder=open_decoder()
    view.index,view.frame,_=decoder.frames[0]
    view.blank=False
    note.setText('Πρώτο καρέ • έλεγχος εικόνας και διαφάνειας')
    update()
    wait(.2)
    first=capture()
    split=round(first.shape[1]*.64)
    def visible(image):
        a=image[:,:split]
        red=(a[:,:,0]>240)&(a[:,:,1]<15)&(a[:,:,2]<15)
        return .25<float(red.mean())<.99 and np.mean(a[:,:,1]>32)>.01
    emit(note=('PASS' if visible(first) else 'WARN')+' first frame, foreground and red background')
    view.shape(s.pp.ribbon(np.linspace(.05,1.,s.pp.BANDS)))
    update()
    wait(.09)
    sample=capture()
    diff=np.count_nonzero(first[:,split:]!=sample[:,split:])
    emit(note=('PASS' if diff>50 else 'WARN')+f' spectrum pixels {diff}')
    view.shape(np.zeros(s.pp.POINTS))
    update()
    wait(.8 if not quick else .1)
    def play(label,seconds,audio):
        import bisect
        if audio:
            music=s.Music()
            fft=s.pp.Spectrum()
            note.setText('Τρεις χτύποι • σύγκρινε τον ήχο με τους φωτεινούς κύκλους 1, 2, 3')
        else:
            note.setText('Μόνο βίντεο • έλεγξε την κίνηση και την επανάληψη')
        pump()
        view.reset()
        loop=QEventLoop()
        timer=QTimer()
        timer.setSingleShot(True)
        timer.setTimerType(Qt.PreciseTimer)
        emit(begin=label)
        requested=clock()
        if audio:music.start()
        start=clock()
        firstpos=None
        firstshape=None
        beats=[]
        lamp=-1
        next_fft=0.
        previous_pos=0.
        music_caption=False
        due=[]
        shape_count=0
        def tick():
            nonlocal firstpos,firstshape,lamp,next_fft,previous_pos,music_caption,shape_count
            now=clock()
            t=now-start
            if stopped or t>=seconds or decoder.error:
                loop.quit()
                return
            redraw=False
            while decoder.frames and decoder.frames[0][2]<=t:
                view.index,view.frame,pts=decoder.frames.popleft()
                decoder.slots.release()
                due.append((view.index,pts))
                redraw=True
            if audio and t>=next_fft:
                next_fft=(int(t*30)+1)/30
                pos=music.position(t)
                if pos>previous_pos:
                    previous_pos=pos
                    if firstpos is None:firstpos=clock()-requested
                    active=next((k for k in range(3) if k+1<=pos<k+1.18),-1)
                    if active!=lamp:
                        lamp=active
                        flash(active)
                        if active>=0:beats.append((active+1,round((clock()-requested)*1000),round(pos*1000)))
                    if pos>=4 and not music_caption:
                        note.setText('Αρκουδάκι + Φάσμα • παρατήρησε την κίνηση και τον ρυθμό')
                        music_caption=True
                    shape=s.pp.ribbon(fft.update(music.past(pos)))
                    if pos<4 and active>=0:
                        shape=np.maximum(shape,36*(1-(pos-active-1)/.18)*(.6+.4*np.cos(6*s.pp.ANGLES)))
                    if firstshape is None and shape.max()>.22:firstshape=clock()-requested
                    view.shape(shape)
                    shape_count+=1
                    redraw=True
            if redraw:update()
            deadline=decoder.frames[0][2] if decoder.frames else t+.003
            if audio:deadline=min(deadline,next_fft)
            timer.start(max(1,math.ceil((start+min(seconds,deadline)-clock())*1000)))
        timer.timeout.connect(tick)
        timer.start(0)
        try:loop.exec()
        finally:
            timer.stop()
            if audio:music.stop()
        elapsed=clock()-start
        emit(end=label)
        if stopped:raise SystemExit(20)
        indices=view.indices
        shown=set(indices)
        lost=sum(i not in shown for i,p in due if p<elapsed-.01)
        jumps=[round((view.video[j]-view.video[j-1])*1000,1) for j,i in enumerate(indices) if j and i%313==0]
        fps=len(indices)/elapsed
        emit(note=f'{label} video {fps:.2f} fps, painted {len(indices)}, due {len(due)}, missed {lost} (10ms end margin), {s.gaps(view.video)}, loop gaps ms {jumps}, alpha {decoder.alpha}')
        if decoder.error or not decoder.alpha or not due or fps<26.9 or lost>len(due)*.02:emit(note='WARN video '+decoder.error)
        if raw and view.error:emit(note='WARN '+view.error)
        if audio:
            emit(note=f'waveOut submit {(start-requested)*1000:.1f} ms; first advancing clock {firstpos} s; first shape {firstshape} s; pulse (id, elapsed ms, position ms) {beats}')
            emit(note=f'audio {music.last:.3f}s / {elapsed:.3f}s, spectrum updates {shape_count/elapsed:.2f}/s, {music.error}')
            if music.error or music.last<seconds-.75 or len(beats)!=3 or firstshape is None:emit(note='WARN audio/visual timing')
            flash(-1)
    try:
        play('video',12 if quick else 24,False)
        second=capture()
        if np.count_nonzero(first[:,:split]!=second[:,:split])<80:emit(note='WARN video motion')
    finally:decoder.close()
    del decoder
    view.frame=None
    decoder=open_decoder()
    try:play('both',6 if quick else 40,True)
    finally:decoder.close()
    del decoder
    view.frame=None
    if raw and view.renderer is not None:view.renderer.previous=None
    if mode=='F':view.hide()
    dispose(box)
    del box,view,first,sample,second
    gc.collect()
    note.setText('Μέτρηση μνήμης μετά την προβολή')
    wait(.3 if quick else 5)
    mark('settled')
    dispose(w)
