"""Only authenticated ciphertext goes to disk. Export is operator-local."""
import hashlib
import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.exceptions import InvalidTag

MAGIC=b"HIBIKI21"
BLOCK=2*1024**2


def key(password,salt):
    if len(password)<12:
        raise ValueError("パスワードは12文字以上にしてください")
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(password.encode("utf8"))


def decrypt(path,password,target=None):
    """Verify before exposing plaintext. Optional recovery to an unused ZIP."""
    result=hashlib.sha256()
    with Path(path).open("rb") as stream:
        head=stream.read(36)
        if not head.startswith(MAGIC) or len(head)!=36:raise ValueError("保全形式エラー")
        size=stream.seek(0,2)-52
        if size<=0:raise ValueError("保全データ不足")
        stream.seek(-16,2)
        aes=Cipher(algorithms.AES(key(password,head[8:24])),modes.GCM(head[24:],stream.read(16))).decryptor()
        aes.authenticate_additional_data(head)
        stream.seek(36)
        try:
            while size:
                buf=stream.read(min(BLOCK,size))
                if not buf:raise ValueError("保全データ不足")
                data=aes.update(buf)
                result.update(data)
                if target is not None:target.write(data)
                size-=len(buf)
            aes.finalize()
        except InvalidTag as ex:
            raise ValueError("パスワードまたは書庫の認証に失敗しました") from ex
    return result.hexdigest()


def restore(path,password,dest):
    digest=decrypt(path,password)
    with Path(dest).open("xb") as out:
        try:
            if decrypt(path,password,out)!=digest:raise ValueError("書庫が変更されました")
        except BaseException:
            out.close()
            Path(dest).unlink()
            raise
    return digest


def save(path,password,blocks,expected):
    path=Path(path)
    if path.exists():raise ValueError("未使用のファイル名を指定してください")
    salt=os.urandom(16)
    iv=os.urandom(12)
    head=MAGIC+salt+iv
    aes=Cipher(algorithms.AES(key(password,salt)),modes.GCM(iv)).encryptor()
    aes.authenticate_additional_data(head)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            temp=Path(f.name)
            f.write(head)
            for data in blocks:f.write(aes.update(data))
            f.write(aes.finalize()+aes.tag)
            f.flush()
            os.fsync(f.fileno())
        if decrypt(temp,password)!=expected:raise ValueError("保全対象が一致しません")
        if os.name=='nt':os.rename(temp,path)  # no replacement on Windows
        else:os.link(temp,path)
        with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
    finally:
        if temp:temp.unlink(missing_ok=True)
