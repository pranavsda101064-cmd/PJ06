
import json, urllib.request
s = json.load(urllib.request.urlopen("http://127.0.0.1:8000/api/projects/8add6eb2-059c-4cea-a63d-273dd86aed04/scene"))
print("top keys:", sorted(s.keys()))
print("points:", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in s["points"].items()})
for k in ("geometry_source", "pointcloud", "dense_reason"):
    print(k, "->", str(s.get(k))[:220])

