
import json, time, urllib.request
BASE = "http://127.0.0.1:8000"
pid = "8add6eb2-059c-4cea-a63d-273dd86aed04"
req = urllib.request.Request(BASE + "/api/projects/" + pid + "/reconstructions",
    data=json.dumps({"preset": "preview", "overrides": {}}).encode(),
    headers={"Content-Type": "application/json"}, method="POST")
job = json.load(urllib.request.urlopen(req, timeout=60))
for _ in range(150):
    time.sleep(2)
    j = json.load(urllib.request.urlopen(BASE + "/api/jobs/" + job["job_id"]))
    if j["status"] in ("completed", "failed", "cancelled"):
        print("job", j["status"], "|", (j.get("message") or "")[-300:])
        break
run = json.load(urllib.request.urlopen(BASE + "/api/runs/" + job["run_id"]))
print("valid", run.get("is_valid"), "error", run.get("error"))
m = run.get("metrics") or {}
print("registered", m.get("images_registered"), "sparse", m.get("sparse_points"),
      "dense", m.get("dense_points"), "filtered", m.get("filtered_points"))
print("RUN", job["run_id"])

