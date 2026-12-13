"""Runs only as discordbot. No manager-side secrets or dynamic commands."""
import os
import signal
import shutil
import subprocess
import time
from .common import RESERVE,check,read,save
from .update import python


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=45)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise RuntimeError("stop-timeout")


def start(l,probe=False):
    app=l.target(l.current)
    store=l.target(l.live)
    env=dict(os.environ,DATA_DIR=str(store),LOG_DIR="/var/log/discord-bot",
             BOT_OPERATIONS=str(l.state),PYTHONUTF8="1",TZ="Asia/Tokyo")
    check((store/"bot.sqlite3").is_file(),"missing-db")
    return subprocess.Popen([python(app),"-B","-m","bot",*(["--probe"] if probe else [])],
                            cwd=app,env=env)


def incident(l,reason):
    path=l.inbox/"incidents.json"
    try:
        save(path,([[int(time.time()),reason]]+read(path,[]))[:10])
    except Exception:
        print("Supervisor event",reason,flush=True)


def supervise(l):
    running=True
    def shutdown(*_):
        nonlocal running
        running=False
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    proc=None
    last=None
    try:
        while running:
            txn=read(l.journal)
            low=any(shutil.disk_usage(p).free<RESERVE for p in (l.state,l.app,"/var/log/discord-bot"))
            if txn or low:
                stop(proc)
                proc=None
                if txn and txn["nonce"]!=last:
                    last=txn["nonce"]
                    ok=txn["phase"]=="stop"
                    if txn["phase"]=="probe" and not low:
                        proc=start(l,True)
                        try:
                            ok=proc.wait(timeout=100)==0
                        except subprocess.TimeoutExpired:
                            stop(proc)
                            ok=False
                        proc=None
                    save(l.inbox/"reply.json",dict(nonce=last,ok=ok))
                if low and not txn:
                    incident(l,"disk-low")
                    return 75
            elif proc is None:
                proc=start(l)
            elif proc.poll() is not None:
                incident(l,f"exit {proc.returncode}")
                return proc.returncode or 1
            time.sleep(1)
    finally:
        stop(proc)
    return 0
