"""Read-only scan, including JSONL and documentation. Report paths only."""
from pathlib import Path
import re

def scan(root):
    pattern=re.compile(rb"sk\x2d|bearer\x20|api[_-]?key\s*['\"]?\s*[:=]\s*['\"][^'\"]+|authorization\s*:\s*['\"][^'\"]+",re.I)
    files=[p for p in root.rglob("*") if p.is_file()]
    hits=[str(p.relative_to(root)) for p in files if pattern.search(p.read_bytes())]
    print(len(files),"files;",len(hits),"hits",hits)
    return hits

if __name__=="__main__":
    raise SystemExit(bool(scan(Path(__file__).parent)))
