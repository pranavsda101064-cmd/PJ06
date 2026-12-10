
"""Drive the live ATLAS API: create a project, upload the rendered views, reconstruct."""
import json
import mimetypes
import os
import time
import urllib.request
import uuid

BASE = "http://127.0.0.1:8000"
SHOTS = r"D:\Hackthon\PJ06\shots"


def post_json(path, payload):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def get_json(path):
    with urllib.request.urlopen(BASE + path, timeout=120) as r:
        return json.load(r)


def upload(project_id, paths):
    boundary = "----atlas" + uuid.uuid4().hex
    body = bytearray()
    for p in paths:
        name = os.path.basename(p)
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        body += ("--" + boundary + "\r\n").encode()
        body += ('Content-Disposition: form-data; name="files"; filename="' + name + '"\r\n').encode()
        body += ("Content-Type: " + ctype + "\r\n\r\n").encode()
        body += open(p, "rb").read()
        body += b"\r\n"
    body += ("--" + boundary + "--\r\n").encode()
    req = urllib.request.Request(
        BASE + "/api/projects/" + project_id + "/images",
        data=bytes(body),
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


project = post_json("/api/projects", {
    "name": "Synthetic wagon side - parallax demo",
    "description": "20 rendered views of a layered wagon-side scene. Synthetic subject used to exercise the pipeline.",
})
pid = project["id"]
print("project", pid)

paths = [os.path.join(SHOTS, n) for n in sorted(os.listdir(SHOTS)) if n.endswith(".png")]
res = upload(pid, paths)
print("uploaded", len(res["accepted"]), "rejected", len(res["rejected"]))

q = post_json("/api/projects/" + pid + "/quality", {})
print("quality job", q)

job = post_json("/api/projects/" + pid + "/reconstructions", {"preset": "preview", "overrides": {}})
print("reconstruction job", job)

job_id = job["job_id"]
for _ in range(180):
    time.sleep(2)
    j = get_json("/api/jobs/" + job_id)
    if j["status"] in ("completed", "failed", "cancelled"):
        print("job status", j["status"], "|", (j.get("message") or "")[-300:])
        break
    print("  ", j["status"], round(j.get("progress", 0), 1), j.get("stage"))

run = get_json("/api/runs/" + job["run_id"])
print("run valid:", run.get("is_valid"), "| reason:", run.get("invalid_reason"))
print("registered:", run.get("registered_images"), "points:", run.get("point_count"), "err:", run.get("mean_reprojection_error"))
print("scene:", json.dumps(get_json("/api/projects/" + pid + "/scene"))[:400])
print("PROJECT_ID=" + pid)
print("RUN_ID=" + job["run_id"])

