import subprocess
remote = subprocess.run(['git','show','origin/main:atlas/third_party.py'], cwd=r'D:\Hackthon\PJ06', capture_output=True, text=True, encoding='utf-8').stdout
open(r'D:\Hackthon\PJ06\atlas\third_party.py','w',encoding='utf-8',newline='\n').write(remote)
cap = subprocess.run(['git','show','origin/main:atlas/capabilities.py'], cwd=r'D:\Hackthon\PJ06', capture_output=True, text=True, encoding='utf-8').stdout
open(r'D:\Hackthon\PJ06\remote_capabilities.py','w',encoding='utf-8',newline='\n').write(cap)
app = subprocess.run(['git','show','origin/main:atlas/api/app.py'], cwd=r'D:\Hackthon\PJ06', capture_output=True, text=True, encoding='utf-8').stdout
open(r'D:\Hackthon\PJ06\remote_app.py','w',encoding='utf-8',newline='\n').write(app)
print(len(remote), len(cap), len(app))
