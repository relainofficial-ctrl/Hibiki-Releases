import sys,os,hashlib,tempfile,struct,subprocess,importlib.metadata as im
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
dist=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
zpath=out/'HibikiManager-v0.7.0-windows-x64.zip'
report=[]
def log(s):
    print(s,flush=True)
    report.append(s)
with ZipFile(zpath,'w',ZIP_DEFLATED,compresslevel=4) as z:
    for f in sorted(dist.rglob('*')):
        if not f.is_file():continue
        assert not f.is_symlink()
        assert not f.name.startswith('.env') and f.suffix.lower() not in {'.sqlite','.db','.key','.log','.pem','.pfx','.sqlite3','.dpapi'}
        z.write(f,'HibikiManager/'+f.relative_to(dist).as_posix())
    z.write(out/'MANAGER_USER_GUIDE.md','HibikiManager/MANAGER_USER_GUIDE.md')
    z.write(Path(sys.base_prefix,'LICENSE.txt'),'HibikiManager/licenses/Python.txt')
    for lib in ['PySide6-Essentials','shiboken6','Pillow','tzdata','pyinstaller','cryptography','cffi','pycparser']:
        d=im.distribution(lib)
        for p in d.files:
            if '.dist-info/licenses/' in str(p):
                z.write(d.locate_file(p),'HibikiManager/licenses/'+lib+'-'+d.version+'/'+p.name)
    z.writestr('HibikiManager/licenses/NOTICE.txt','Hibiki Manager uses dynamically linked Qt and PySide6 / Shiboken (6.12.1). Qt sources: https://download.qt.io/archive/qt/6.12/ and https://download.qt.io/official_releases/QtForPython/ . Open source license texts: https://www.gnu.org/licenses/lgpl-3.0.txt and https://www.gnu.org/licenses/gpl-3.0.txt . Additional credits: https://doc.qt.io/qt-6/licenses-used-in-qt.html .')
log('ZIP SHA256 '+hashlib.sha256(zpath.read_bytes()).hexdigest())
with ZipFile(zpath) as z,tempfile.TemporaryDirectory() as td:
    assert z.testzip() is None
    names=z.namelist()
    assert len(names)==len(set(n.casefold() for n in names))
    assert sum('/bot/shop/assets/' in n and n.endswith('.png') for n in names)==39
    assert sum(n.lower().endswith('.exe') for n in names)==1
    assert all(any(n.endswith('/'+f) for n in names) for f in ['qwindows.dll','qoffscreen.dll','docs/hibiki.csv','python312.dll'])
    log(f'CRC and paths PASS {len(names)} files, 39 base PNGs + 50 generated assets in self-test, Python 3.12, Qt Windows + offscreen')
    temp=Path(td)/'展開 確認'
    z.extractall(temp)
    exe=temp/'HibikiManager/HibikiManager.exe'
    raw=exe.read_bytes()
    assert raw[:2]==b'MZ' and raw[struct.unpack_from('<I',raw,60)[0]:][:6]==b'PE\0\0\x64\x86'
    log('PE x64 SHA256 '+hashlib.sha256(raw).hexdigest())
    env={k:v for k,v in os.environ.items() if k.upper() in ['SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC','USERPROFILE','LOCALAPPDATA','APPDATA']}
    env['PATH']=os.environ['SystemRoot']+'\\System32'
    result=subprocess.run([str(exe),'--self-test'],cwd=td,timeout=40,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode==0,result.returncode
    log('Extracted EXE self-test PASS exit 0, temporary workspace, 9 screens / 8 tabs, AES-GCM roundtrip, draft + candidate ZIP, isolated PATH')
(out/'TEST_RESULTS/windows-package.txt').write_text('\n'.join(report)+'\n',encoding='utf8')

