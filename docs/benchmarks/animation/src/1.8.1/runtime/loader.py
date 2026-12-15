import os,sys,ctypes,hashlib,json,tempfile
from pathlib import Path
handles=[]
def load(mark=lambda label: None):
    root=Path(__file__).absolute().parent
    target=Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir())/'SchoolIntercomBenchmark'/'ffmpeg-16.1.0'
    target.mkdir(parents=True,exist_ok=True)
    records=json.loads((root/'libraries.json').read_text())
    handles.append(os.add_dll_directory(str(target)))
    report=['Animation Benchmark 1.8.1 • DLL check',str(sys.getwindowsversion()),'Runtime drive '+root.drive,'Local cache drive '+target.drive]
    try:
        import zipfile
        with zipfile.ZipFile(root/'ffmpeg.zip') as archive:
            for name,digest,system in records:
                dst=target/name
                if not dst.is_file() or hashlib.sha256(dst.read_bytes()).hexdigest()!=digest:
                    data=archive.read(name)
                    if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('Integrity error: '+name)
                    with tempfile.NamedTemporaryFile(dir=target,delete=False) as f:
                        f.write(data)
                    os.replace(f.name,dst)
        report.append('PASS FFmpeg '+str(len(records))+' SHA256')
        data=None
        mark("cache_verified")
        checked=set()
        for name,digest,system in records:
            for dep in system:
                if dep.lower() in checked:continue
                try: handles.append(ctypes.WinDLL(dep,winmode=0x800))
                except OSError as err:
                    report.append('FAIL Windows '+dep+' '+str(err))
                    raise
                checked.add(dep.lower())
            try:handles.append(ctypes.WinDLL(str(target/name),winmode=0x900))
            except OSError as err:
                report.append('FAIL '+name+' '+str(err))
                raise
            report.append('PASS '+name)
        mark("ffmpeg_dlls")
        import av
        av.Codec('libvpx-vp9','r')
        report.append('PASS PyAV '+av.__version__+' libvpx-vp9')
    except Exception as err:
        report.append('FAIL '+repr(err))
        raise
    finally:
        for folder in (root.parent,Path.home(),Path(tempfile.gettempdir())):
            try:
                (folder/'Benchmark-DLL.txt').write_text('\n'.join(report),encoding='utf-8-sig')
                break
            except OSError:pass
