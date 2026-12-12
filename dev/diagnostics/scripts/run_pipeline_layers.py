import os, sys, time, json
root = r'D:\Hackthon\PJ06'
sys.path.insert(0, root)
os.environ['ATLAS_DATA_ROOT'] = root + r'\data_rail'
os.environ['ATLAS_MODELS_DIR'] = root + r'\data\models'
os.environ['ATLAS_MAPANYTHING'] = '1'
os.environ['ATLAS_PTV3'] = '1'
os.environ['ATLAS_COLMAP'] = root + r'\tools\colmap\bin\colmap.exe'
from atlas import db
from atlas.config import get_settings
from atlas.pipeline import start_reconstruction_job
import atlas.storage as storage
project = '8add6eb2-059c-4cea-a63d-273dd86aed04'
job_id, run_id = start_reconstruction_job(project, 'preview', {'mapanything': 'on', 'ptv3': 'on'})
print('JOB', job_id, 'RUN', run_id, flush=True)
deadline = time.time() + 2400
status = None
while time.time() < deadline:
    time.sleep(10)
    with db.session(get_settings().db_path) as conn:
        rows = db.query_all(conn, 'SELECT status, stage FROM reconstruction_runs WHERE id = ?', (run_id,))
    if rows:
        status, stage = rows[0]['status'], rows[0]['stage']
        print('STATE', status, stage, flush=True)
        if status in ('succeeded', 'failed', 'cancelled'):
            break
print('FINAL', status)
