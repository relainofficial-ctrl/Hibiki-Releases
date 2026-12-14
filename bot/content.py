"""Versioned, non-executable content. The compiled package is read once per process."""
import csv
import io
import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]/"docs"/"hibiki.csv"


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def decode(raw):
    if len(raw) > 2_000_000:
        raise ValueError("content too large")
    reader = csv.reader(io.StringIO(raw.decode("utf8")), strict=True)
    if next(reader, None) != ["section", "json"]:
        raise ValueError("content header")
    return unique([(k, json.loads(v, object_pairs_hook=unique)) for k,v in reader])


def encode(data):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["section","json"])
    for key,value in data.items():
        writer.writerow([key,json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False)])
    return out.getvalue().encode()


BASE = decode(SOURCE.read_bytes())
CANDIDATE = SOURCE.with_name("hibiki_next.csv")
DATA = decode(CANDIDATE.read_bytes()) if CANDIDATE.exists() else decode(encode(BASE))
UI = DATA["ui"]
