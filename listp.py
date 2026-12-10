
import json, urllib.request
BASE = "http://127.0.0.1:8000"
for p in json.load(urllib.request.urlopen(BASE + "/api/projects")):
    print(p["id"][:8], "|", p["name"][:44], "| imgs", p.get("image_count"), "| valid", p.get("has_valid_scene"))

