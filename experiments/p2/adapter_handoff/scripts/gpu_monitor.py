import time,subprocess,json,sys
from pathlib import Path
out=Path(sys.argv[1]);stop=Path(sys.argv[2])
with out.open('w') as f:
 while not stop.exists():
  start=time.time()
  try:
   p=subprocess.run(['/opt/hyhal/bin/hy-smi','--showuse','--showmemuse','--showmeminfo','vram','--json'],capture_output=True,text=True,timeout=4)
   row={'time':start,'elapsed':time.time()-start,'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
  except Exception as e:row={'time':start,'error':str(e)}
  f.write(json.dumps(row)+'\n');f.flush();time.sleep(max(0,1-(time.time()-start)))
