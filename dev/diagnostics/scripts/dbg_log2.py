
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
con.row_factory = sqlite3.Row
run = "c9d30e3c-d171-46ef-bae3-309490b4ca68"
names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%log%' OR name LIKE '%event%'")]
print(names)
for t in names:
    cols = [c[1] for c in con.execute("PRAGMA table_info(%s)" % t)]
    print(t, cols)
    for r in con.execute("SELECT * FROM %s WHERE run_id=? ORDER BY created_at" % t, (run,)):
        print("   ", dict(r))

