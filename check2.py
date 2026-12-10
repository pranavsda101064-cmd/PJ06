
import json, urllib.request
BASE = "http://127.0.0.1:8000"
pid = "8add6eb2-059c-4cea-a63d-273dd86aed04"
imgs = json.load(urllib.request.urlopen(BASE + "/api/projects/" + pid + "/images"))
print("images:", len(imgs))
print("quality:", json.dumps(imgs[0].get("quality") or imgs[0].get("flags") or {})[:200])
p = json.load(urllib.request.urlopen(BASE + "/api/projects/" + pid))
print("project:", p["name"], p["status"], p["image_count"])
s = json.load(urllib.request.urlopen(BASE + "/api/projects/" + pid + "/scene"))
print("cameras", len(s["cameras"]), "points", s["points"]["count"], "diag", round(s["points"].get("diagonal", 0), 2))
print("dense:", s.get("dense_status"), "|", (s.get("dense_reason") or "")[:90])
print("unregistered:", len(s.get("unregistered_images") or []))

