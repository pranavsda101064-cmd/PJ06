
import hashlib
from pathlib import Path
base = Path(r"D:\Hackthon\PJ06\data_rail\projects\abe09ca9-4b54-447f-9bfd-d8bd07524c1c\runs")
old = base / "1e8642a5-910f-47b3-8f40-171495736187" / "colmap" / "images"
new = base / "7a9ff5e5-c583-4484-90c9-15a0fd191b69" / "colmap" / "images"
o = sorted(p.name for p in old.iterdir())
n = sorted(p.name for p in new.iterdir())
print("old", len(o), "new", len(n), "same names", o == n)
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12]
diff = 0
for name in o[:5]:
    a, b = digest(old / name), digest(new / name)
    print(name[:40], a, b, "same" if a == b else "DIFFERENT")
    diff += a != b

