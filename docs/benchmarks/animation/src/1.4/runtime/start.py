import os,sys,traceback
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
def fail(*exc):
    import tempfile
    for folder in (Path('..'),Path.home(),Path(tempfile.gettempdir())):
        try:
            (folder/'benchmark-error.txt').write_text(''.join(traceback.format_exception(*exc)),encoding='utf8')
            break
        except OSError: pass
    if sys.stderr: traceback.print_exception(*exc)
    os._exit(1)
sys.excepthook=fail
if sys.platform=='win32':
    paths=[os.add_dll_directory(str(Path(d).resolve())) for d in ['PySide6','shiboken6','numpy.libs']]
    os.environ['QT_PLUGIN_PATH']=str(Path('PySide6/plugins').resolve())
    os.environ['QT_QPA_PLATFORM_PLUGIN_PATH']=str(Path('PySide6/plugins/platforms').resolve())
if '--worker' in sys.argv:
    from worker import run
    run()
else:
    from monitor import main
    main()
