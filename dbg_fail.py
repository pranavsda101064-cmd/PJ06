
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
for r in con.execute("SELECT stage, level, message FROM reconstruction_logs WHERE run_id=? ORDER BY created_at",
                     ("6c4eaa59-152f-48a9-8c1a-3b73701fdf36",)):
    print(r[0], "|", r[1], "|", r[2][:300])
print("--- job events")
for r in con.execute("SELECT stage, level, message FROM job_events ORDER BY created_at DESC LIMIT 8"):
    print(r[0], "|", r[1], "|", (r[2] or "")[:400])

