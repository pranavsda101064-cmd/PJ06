
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
for r in con.execute("SELECT stage, level, message FROM reconstruction_logs WHERE run_id=? ORDER BY created_at",
                     ("7a9ff5e5-c583-4484-90c9-15a0fd191b69",)):
    print(r[0], "|", r[1], "|", r[2][:400])

