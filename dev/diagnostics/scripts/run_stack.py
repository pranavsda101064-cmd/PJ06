import os, sys, time, json
root = r'D:\Hackthon\PJ06'
sys.path.insert(0, root)
os.environ['ATLAS_DATA_ROOT'] = root + r'\data_rail'
os.environ['ATLAS_MODELS_DIR'] = root + r'\data\models'
os.environ['ATLAS_MAPANYTHING'] = '1'
os.environ['ATLAS_PTV3'] = '1'
os.environ['ATLAS_COLMAP'] = root + r'\tools\colmap\bin\colmap.exe'
from atlas import db, storage
from atlas.config import get_settings
from atlas.pipeline import start_reconstruction_job
project = sys.argv[1]
preset = sys.argv[2] if len(sys.argv) > 2 else 'standard'
overrides = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
t0 = time.time()
job_id, run_id = start_reconstruction_job(project, preset, overrides)
print('JOB', job_id, 'RUN', run_id, flush=True)
deadline = time.time() + 3600
last = None
while time.time() < deadline:
    time.sleep(5)
    with db.session(get_settings().db_path) as conn:
        rows = db.query_all(conn, 'SELECT status, stage, error FROM reconstruction_runs WHERE id = ?', (run_id,))
    if not rows:
        continue
    status, stage, error = rows[0]['status'], rows[0]['stage'], rows[0]['error']
    key = (status, stage)
    if key != last:
        print('STATE %6.1fs %s / %s' % (time.time() - t0, status, stage), flush=True)
        last = key
    if status in ('completed', 'failed', 'cancelled'):
        print('DONE %6.1fs %s %s' % (time.time() - t0, status, (error or '')[:400]), flush=True)
        break
print('RUNID', run_id)
