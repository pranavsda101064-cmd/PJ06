
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
for r in con.execute("SELECT message FROM job_events WHERE level='error' ORDER BY created_at DESC LIMIT 1"):
    print(r[0])

