
from pathlib import Path
p = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\877fda62-96af-4ed9-8397-bdfa771db44b\scene")
for f in sorted(p.iterdir()):
    print(f.name, f.stat().st_size)

