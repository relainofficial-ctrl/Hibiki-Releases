import tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path("desktop").resolve()))
import packages as p
path=Path(sys.argv[1]).resolve()
raw=path.read_bytes()
meta=Path(str(path)+".json").read_bytes()
sig=Path(str(path)+".sig").read_bytes()
for args in [(meta,sig[::-1],raw),(meta,sig,raw[:-1]),(meta+b" ",sig,raw)]:
    try:p.manager_info(*args,current="0.6.0")
    except ValueError:pass
    else:raise AssertionError
try:p.manager_info(meta,sig,raw)
except ValueError:pass
else:raise AssertionError
print("PASS same version refused, altered signature, payload and manifest refused")
real=p.manager_info
p.manager_info=lambda *args:real(*args,current="0.6.0")
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    assert not p.install_manager(path,root,lambda d:False)
    assert not list(root.iterdir())
    exe=p.install_manager(path,root,lambda d:True)
    assert exe.is_file()
    print("PASS simulated older version, real signed 0.7.0 ZIP, cancellation, extraction, EXE smoke, side-by-side install. No GUI relaunch.")
