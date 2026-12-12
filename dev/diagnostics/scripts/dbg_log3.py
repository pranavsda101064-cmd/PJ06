
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
for r in con.execute("SELECT stage, level, message FROM reconstruction_logs WHERE run_id=? ORDER BY created_at",
                     ("877fda62-96af-4ed9-8397-bdfa771db44b",)):
    print(r[0], "|", r[1], "|", r[2][:190])

