
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.sqlite3")
names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
print(names)

