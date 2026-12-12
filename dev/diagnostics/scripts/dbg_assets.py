
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
con.row_factory = sqlite3.Row
run = "877fda62-96af-4ed9-8397-bdfa771db44b"
for r in con.execute("SELECT kind, path, point_count FROM point_cloud_assets WHERE run_id=?", (run,)):
    print(dict(r))
from pathlib import Path
for p in (r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs" + "\\" + run + "\\scene").iterdir():
    print(p.name, p.stat().st_size)

