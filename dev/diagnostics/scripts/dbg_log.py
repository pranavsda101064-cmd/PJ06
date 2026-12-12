
"""Read the run's own log and metrics to see where the count was lost."""
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.sqlite3")
con.row_factory = sqlite3.Row
run = "c9d30e3c-d171-46ef-bae3-309490b4ca68"
for r in con.execute("SELECT stage, level, message, ts FROM run_events WHERE run_id=? ORDER BY ts", (run,)):
    print(r["stage"], "|", r["level"], "|", (r["message"] or "")[:150])
print("----")
for r in con.execute("SELECT * FROM reconstruction_metrics WHERE run_id=?", (run,)):
    d = dict(r)
    print({k: d[k] for k in ("images_registered", "sparse_points", "dense_points", "filtered_points")})

