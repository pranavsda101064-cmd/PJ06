
import json, urllib.request
BASE = "http://127.0.0.1:8000"
s = json.load(urllib.request.urlopen(BASE + "/api/projects/8add6eb2-059c-4cea-a63d-273dd86aed04/scene"))
print("points", s["points"]["count"], "diag", s["points"]["diagonal"])
print("method", s["pointcloud"].get("method"))
print("notes", s["pointcloud"].get("density_notes"))

