
import sqlite3
con = sqlite3.connect(r"D:\Hackthon\PJ06\data_rail\atlas.db")
for r in con.execute("""SELECT rr.id, rr.preset, rr.is_valid, m.images_registered, m.sparse_points, m.filtered_points
FROM reconstruction_runs rr LEFT JOIN reconstruction_metrics m ON m.run_id=rr.id
WHERE rr.project_id LIKE 'abe09ca9%' ORDER BY rr.created_at DESC LIMIT 6"""):
    print(r)

