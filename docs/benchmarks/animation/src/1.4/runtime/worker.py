import os,sys,time,json,gc
clock=time.perf_counter
quick='--quick' in sys.argv
mode=sys.argv[sys.argv.index('--worker')+1]
app=None
stopped=False

def emit(**data):
    print('MB14 '+json.dumps(data),flush=True)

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
    mark('python')
    import numpy as np
    mark('numpy')
    from PySide6.QtWidgets import QApplication,QWidget,QLabel,QHBoxLayout,QVBoxLayout
    from PySide6.QtCore import Qt
    mark('qt_widgets')
    app=QApplication([])
    app.setQuitOnLastWindowClosed(False)
    mark('qt_app')
    class Shell(QWidget):
        def closeEvent(self,event):
            global stopped
            stopped=True
        def keyPressEvent(self,event):
            if event.key()==Qt.Key_Escape:self.close()
    w=Shell()
    w.setFixedSize(1120,630)
    w.setWindowTitle('School Intercom • Memory Benchmark 1.4')
    w.setStyleSheet('QWidget{background:#f3f6fc;color:#163456;font:16px "Segoe UI"}')
    outer=QVBoxLayout(w)
    outer.setContentsMargins(26,22,26,22)
    title=QLabel('Έλεγχος βιβλιοθηκών…')
    title.setStyleSheet('font-size:23px;font-weight:bold')
    outer.addWidget(title)
    tag='Α   /   Χωρίς FFmpeg' if mode=='A' else 'Β   /   Με FFmpeg'
    note=QLabel(tag+'      •      1120 × 630      •      Esc για διακοπή')
    outer.addWidget(note)
    row=QHBoxLayout()
    outer.addLayout(row,1)
    w.show()
    wait(.2)
    mark('plain_window')
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from PySide6 import QtOpenGL
    import threading,wave,ctypes,hashlib,tempfile,zipfile
    mark('before_av')
    if mode=='B':
        if sys.platform=='win32':
            import loader
            loader.load(mark)
        else:
            import av
            emit(note='Linux validation • native av import, Windows DLL stages omitted')
    mark('after_av')
    import scene as s
    if mode=='A' and 'av' in sys.modules:raise RuntimeError('Unexpected PyAV import')
    mark('scene_import')
    title.setText('Αρχικοποίηση OpenGL')
    info=s.gl_info()
    emit(note='GL '+str(info))
    if not info or (any(x in str(info).lower() for x in ('llvmpipe','softpipe','swiftshader','gdi generic','basic render','software rasterizer')) and '--software-test' not in sys.argv):
        emit(note='SKIP accelerated graphics unavailable')
        mark('no_gl')
        return
    mark('gl_probe')
    blank=QOpenGLWidget()
    row.addWidget(blank)
    blank.show()
    wait(.25)
    mark('gl_empty')
    dispose(blank)
    del blank
    gc.collect()
    wait(.15)
    mark('gl_empty_released')
    def cycle(label,video,spectrum,seconds):
        from music import Music
        title.setText({'common':'Φάσμα και μουσική','bear':'Αρκουδάκι','both1':'Αρκουδάκι και Φάσμα • 1η προβολή','both2':'Αρκουδάκι και Φάσμα • 2η προβολή'}[label])
        movie=spec=decoder=music=None
        if video:
            movie=s.Movie()
            movie.times=[]
            row.addWidget(movie,2)
            movie.show()
        if spectrum:
            spec=s.Visual(1,w)
            spec.times=[]
            row.addWidget(spec,1)
            spec.show()
            wavefft=s.pp.Spectrum()
        wait(.3)
        if spec is not None:
            if not spec.ok:raise RuntimeError('Spectrum: '+spec.error)
            spec.scale=max(.5,min(spec.width(),spec.height())/260)
        mark(label+'_widgets')
        if spectrum:
            music=Music()
            mark(label+'_music')
        try:
            if video:
                decoder=s.Decode(True)
                decoder.start()
                deadline=clock()+6
                while not decoder.frames and not decoder.error and clock()<deadline:wait(.02)
                if not decoder.frames:raise RuntimeError(decoder.error or 'decoder timeout')
                movie.index,movie.frame=decoder.frames.popleft()
                decoder.slots.release()
                movie.update()
                wait(.2)
                if movie.error or not movie.painted:raise RuntimeError(movie.error or 'no video')
                mark(label+'_queue_shader')
            if music:music.start()
            duration=2 if quick else seconds
            emit(begin=label)
            start=clock()
            index=-1
            prev=-1
            while True:
                pump()
                t=clock()-start
                if t>=duration:break
                if int(t)!=prev:
                    prev=int(t)
                    note.setText(tag+f'      •      {int(t)+1} / {duration} s      •      Esc για διακοπή')
                if video and decoder.frames and decoder.frames[0][0]<=int(t*s.FPS):
                    movie.index,movie.frame=decoder.frames.popleft()
                    decoder.slots.release()
                    movie.update()
                if spectrum and index<int(t*30):
                    index=int(t*30)
                    spec.set_shape(s.pp.ribbon(wavefft.update(music.chunk(t))),[])
                    spec.update()
                time.sleep(.004)
            emit(end=label)
            if video:
                emit(note=f'{label} video painted={movie.painted} alpha={decoder.alpha} {decoder.error} {movie.error}')
                if decoder.error or movie.error or movie.painted<duration*10:raise RuntimeError('Video playback failed')
            if spectrum:
                emit(note=f'{label} spectrum paints={spec.frames} audio={music.last:.2f}s {music.error}')
                if sys.platform=='win32' and (music.error or music.last<duration-.8):emit(note='WARN audio clock')
            mark(label+'_active')
        finally:
            if music:music.stop()
            if decoder:decoder.close()
            if movie is not None:
                movie.frame=None
                dispose(movie)
            if spec is not None:dispose(spec)
    def clean(label,delay):
        title.setText('Μετά την προβολή • Μέτρηση μνήμης')
        gc.collect()
        pump()
        mark(label+'_released')
        start=clock()
        elapsed=0
        for sec in ([1] if quick else ([1,5,15,30] if delay==30 else [1,5])):
            note.setText(tag+f'      •      Αναμονή έως {sec} s      •      Esc για διακοπή')
            while clock()-start<sec:
                remain=sec-(clock()-start)
                note.setText(tag+f'      •      Μέτρηση σε {int(remain)+1} s      •      Esc για διακοπή')
                wait(min(.5,remain))
            elapsed=sec
            mark(label+'_plus'+str(sec))
    cycle('common',False,True,15)
    clean('common',30)
    if mode=='B':
        cycle('bear',True,False,15)
        clean('bear',5)
        for label in ('both1','both2'):
            cycle(label,True,True,20)
            clean(label,30)
    dispose(w)
    del w,outer,note,title,row
    gc.collect()
    wait(.3)
    mark('window_closed')
