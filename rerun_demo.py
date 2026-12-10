
import json, time, urllib.request
BASE = "http://127.0.0.1:8000"
pid = "8add6eb2-059c-4cea-a63d-273dd86aed04"
req = urllib.request.Request(BASE + "/api/projects/" + pid + "/reconstructions",
    data=json.dumps({"preset": "preview", "overrides": {}}).encode(),
    headers={"Content-Type": "application/json"}, method="POST")
job = json.load(urllib.request.urlopen(req, timeout=60))
for _ in range(120):
    time.sleep(2)
    j = json.load(urllib.request.urlopen(BASE + "/api/jobs/" + job["job_id"]))
    if j["status"] in ("completed", "failed", "cancelled"):
        print("job", j["status"], "|", (j.get("message") or "")[-200:])
        break
run = json.load(urllib.request.urlopen(BASE + "/api/runs/" + job["run_id"]))
m = run["metrics"]
print("valid", run["is_valid"], "registered", m["images_registered"], "sparse", m["sparse_points"],
      "filtered", m["filtered_points"], "reproj", round(m["mean_reprojection_error"], 3))
print("RUN", job["run_id"])

