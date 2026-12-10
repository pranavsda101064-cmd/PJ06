
import json, urllib.request
BASE = "http://127.0.0.1:8000"
pid = "8add6eb2-059c-4cea-a63d-273dd86aed04"
run = "1ab4ee13-7c35-4ba9-adf8-7adeacb96678"
r = json.load(urllib.request.urlopen(BASE + "/api/runs/" + run))
print(json.dumps(r, indent=1)[:1500])
s = json.load(urllib.request.urlopen(BASE + "/api/projects/" + pid + "/scene"))
print("SCENE KEYS", list(s.keys()))
for k in ("points", "cameras", "objects", "version", "geometry"):
    if k in s and not isinstance(s[k], (list, dict)):
        print(k, s[k])
print("cameras:", len(s.get("cameras", [])))
p = s.get("points", {})
print("points:", {k: p.get(k) for k in ("count", "geometry", "bounds_min", "bounds_max") if isinstance(p, dict) and k in p})

