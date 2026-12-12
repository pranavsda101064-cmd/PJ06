
import json, urllib.request
import numpy as np
s = json.load(urllib.request.urlopen("http://127.0.0.1:8000/api/projects/abe09ca9-4b54-447f-9bfd-d8bd07524c1c/scene"))
p = s["points"]
print("count", p["count"], "diag", round(p["diagonal"], 2))
print("min", np.round(p["bounds_min"], 2), "max", np.round(p["bounds_max"], 2))
c = np.array([x["center"] for x in s["cameras"]])
print("camera centers spread", np.round(c.max(0) - c.min(0), 2))
print("center of points", np.round((np.array(p["bounds_min"]) + np.array(p["bounds_max"])) / 2, 2))
print("camera mean", np.round(c.mean(0), 2))

