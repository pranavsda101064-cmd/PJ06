
import json, urllib.request
BASE = "http://127.0.0.1:8000"
for p in json.load(urllib.request.urlopen(BASE + "/api/projects")):
    print(p["name"], "|", p["id"], "|", p["status"], "|", p["image_count"])
    if p["image_count"]:
        try:
            imgs = json.load(urllib.request.urlopen(BASE + "/api/projects/" + p["id"] + "/images"))
            for im in imgs[:6]:
                print("   ", im.get("original_name"), im.get("width"), "x", im.get("height"), im.get("flags"))
        except Exception as e:
            print("   ", e)

