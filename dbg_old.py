
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
for r in con.execute("SELECT stage, level, message FROM reconstruction_logs WHERE run_id=? ORDER BY created_at",
                     ("1e8642a5-910f-47b3-8f40-171495736187",)):
    print(r[0], "|", r[1], "|", r[2][:220])
print("--- run rows")
for r in con.execute("SELECT id, preset, status, is_valid, created_at, finished_at FROM reconstruction_runs WHERE project_id LIKE 'abe09ca9%' ORDER BY created_at"):
    print(r)

