
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
print([r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")])
print("recent runs:")
for r in con.execute("SELECT id, preset, status, is_valid, created_at FROM reconstruction_runs WHERE project_id='8add6eb2-059c-4cea-a63d-273dd86aed04' ORDER BY created_at DESC LIMIT 4"):
    print("  ", r)
for r in con.execute("SELECT run_id, images_registered, sparse_points, dense_points, filtered_points FROM reconstruction_metrics ORDER BY rowid DESC LIMIT 4"):
    print("  M", r)

