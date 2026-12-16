"""sshd ForceCommand entry point. Has socket access only."""
import json
import os
import socket
import sys

MAX=70*1024**2

def relay():
    if os.getenv("SSH_ORIGINAL_COMMAND")!="hibiki-content-v1":
        return 2
    request=sys.stdin.buffer.read(MAX+1)
    if not 0<len(request)<=MAX:return 2
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(50)
        op=json.loads(request).get("op")
        target="/run/hibiki-rollout.sock" if op in ("rollout","rollout_status") else "/run/hibiki-link/content.sock"
        try:s.connect(target)
        except OSError:
            sys.stdout.buffer.write(json.dumps(dict(error="更新サービスに接続できません" if target.endswith("rollout.sock") else "BOT_UNAVAILABLE")).encode())
            return 0
        s.sendall(len(request).to_bytes(4,"big")+request)
        with s.makefile("rb") as stream:
            response=stream.read(MAX+1)
        if 0<len(response)<=MAX:
            sys.stdout.buffer.write(response)
            return 0
    return 1

if __name__=="__main__":
    sys.exit(relay())

