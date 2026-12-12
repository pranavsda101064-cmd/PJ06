import json, time, urllib.request

API = 'http://127.0.0.1:8000'
PROJECT = '8add6eb2-059c-4cea-a63d-273dd86aed04'  # Synthetic wagon side

def post(path, payload):
    req = urllib.request.Request(API + path, data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    return json.load(urllib.request.urlopen(req, timeout=60))

def get(path):
    return json.load(urllib.request.urlopen(API + path, timeout=60))

payload = {
    'preset': 'standard',
    'matcher': 'auto',
    'run_dense': 'on',
    'mono_depth': 'on',
    'mesh': True,
}
job = post('/api/projects/%s/reconstructions' % PROJECT, payload)
jid = job.get('job_id') or job.get('id')
print('job', jid)
start = time.time()
while time.time() - start < 5400:
    s = get('/api/jobs/%s' % jid)
    print(round(time.time()-start), s.get('status'), s.get('stage'), (s.get('message') or '')[:110])
    if s.get('status') in ('completed', 'failed', 'cancelled'):
        print('RESULT', json.dumps({k: s.get(k) for k in ('status','error','result')})[:600])
        break
    time.sleep(20)
