"""Build an offline Manager exchange file. Never writes the live database."""
import argparse
import hashlib
import json
from pathlib import Path

from bot.content import DATA, decode, encode, unique
from bot.manager import check, validate


def compile_draft(raw, previous=DATA):
    check(len(raw)<=2_000_000,"size")
    draft=json.loads(raw.decode("utf8"),object_pairs_hook=unique)
    check(draft["revision"]==previous["revision"]+1,"revision")
    validate(draft,previous)

    return encode(draft)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("operation",choices=("export","compile","verify"))
    parser.add_argument("file",type=Path)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    if args.operation=="export":
        with args.file.open("x",encoding="utf8") as f:
            json.dump(DATA,f,indent=2,ensure_ascii=False)
        return
    check(args.file.stat().st_size<=2_000_000,"size")
    raw=args.file.read_bytes()
    if args.operation=="compile":
        check(args.out is not None,"output")
        raw=compile_draft(raw)
        with args.out.open("xb") as f:
            f.write(raw)
    else:
        validate(decode(raw),DATA)
    print(hashlib.sha256(raw).hexdigest())


if __name__=="__main__":
    main()
