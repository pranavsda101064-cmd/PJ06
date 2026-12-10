
import json, time, urllib.request
BASE = "http://127.0.0.1:8000"
pid = "abe09ca9"  # prefix only; resolve full id
projects = json.load(urllib.request.urlopen(BASE + "/api/projects"))
pid = [p["id"] for p in projects if p["name"] == "room"][0]
req = urllib.request.Request(BASE + "/api/projects/" + pid + "/reconstructions",
    data=json.dumps({"preset": "preview", "overrides": {}}).encode(),
    headers={"Content-Type": "application/json"}, method="POST")
job = json.load(urllib.request.urlopen(req, timeout=60))
for _ in range(300):
    time.sleep(3)
    j = json.load(urllib.request.urlopen(BASE + "/api/jobs/" + job["job_id"]))
    if j["status"] in ("completed", "failed", "cancelled"):
        print("job", j["status"], "|", (j.get("message") or "")[-250:])
        break
run = json.load(urllib.request.urlopen(BASE + "/api/runs/" + job["run_id"]))
m = run.get("metrics") or {}
print("valid", run.get("is_valid"), "registered", m.get("images_registered"), "sparse", m.get("sparse_points"),
      "dense", m.get("dense_points"), "filtered", m.get("filtered_points"))
print("RUN", job["run_id"])

