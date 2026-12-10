
import json, time, urllib.request, urllib.error
BASE = "http://127.0.0.1:8000"
pid = None
for p in json.load(urllib.request.urlopen(BASE + "/api/projects")):
    if p["name"] == "springs":
        pid = p["id"]
print("springs project", pid)

req = urllib.request.Request(
    BASE + "/api/projects/" + pid + "/reconstructions",
    data=json.dumps({"preset": "preview", "overrides": {}}).encode(),
    headers={"Content-Type": "application/json"}, method="POST")
try:
    job = json.load(urllib.request.urlopen(req, timeout=60))
except urllib.error.HTTPError as e:
    print("HTTP", e.code, e.read().decode()[:300]); raise SystemExit

for _ in range(60):
    time.sleep(2)
    j = json.load(urllib.request.urlopen(BASE + "/api/jobs/" + job["job_id"]))
    if j["status"] in ("completed", "failed", "cancelled"):
        print("job", j["status"])
        break
run = json.load(urllib.request.urlopen(BASE + "/api/runs/" + job["run_id"]))
print("is_valid:", run["is_valid"], "| error:", run.get("error"))
print("metrics:", json.dumps(run.get("metrics"))[:300])

