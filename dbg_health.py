
import sys
from pathlib import Path
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.pycolmap_backend import _match_health
base = Path(r"D:\Hackthon\PJ06\data_rail\projects\abe09ca9-4b54-447f-9bfd-d8bd07524c1c\runs")
for run in ("1e8642a5-910f-47b3-8f40-171495736187", "7a9ff5e5-c583-4484-90c9-15a0fd191b69"):
    print(run, _match_health(base / run / "colmap" / "database.db"))

