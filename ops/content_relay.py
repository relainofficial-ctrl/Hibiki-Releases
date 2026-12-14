"""sshd ForceCommand entry point. Has socket access only."""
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
        try:s.connect("/run/hibiki-link/content.sock")
        except OSError:
            sys.stdout.buffer.write(b'{"error":"BOT_UNAVAILABLE"}')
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

