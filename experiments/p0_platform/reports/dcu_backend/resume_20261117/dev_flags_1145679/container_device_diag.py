import ctypes,json,os
out={'uid':os.getuid(),'gid':os.getgid(),'groups':os.getgroups(),'environment':{k:v for k,v in os.environ.items() if k in ('HIP_VISIBLE_DEVICES','ROCR_VISIBLE_DEVICES','CUDA_VISIBLE_DEVICES','LD_LIBRARY_PATH','HYDMI_LIB')},'devices':{}}
for p in ['/dev/null','/dev/zero','/dev/random','/dev/urandom','/dev/kfd','/dev/mkfd']+['/dev/dri/renderD'+str(i) for i in range(128,136)]:
 try:
  fd=os.open(p,os.O_RDWR);os.close(fd);out['devices'][p]='open OK'
 except OSError as e:out['devices'][p]={'errno':e.errno,'error':str(e)}
try:
 lib=ctypes.CDLL('libamdhip64.so');n=ctypes.c_int(-1);rc=lib.hipGetDeviceCount(ctypes.byref(n));lib.hipGetErrorString.restype=ctypes.c_char_p
 out['hip']={'status':rc,'count':n.value,'error':lib.hipGetErrorString(rc).decode()}
except Exception as e:out['hip']={'exception':str(e)}
print(json.dumps(out,indent=2),flush=True)
print('loaded GPU libraries:',flush=True)
for line in open('/proc/self/maps'):
 if any(x in line for x in ('libhsa','libgalaxy','libhydmi','librocm_smi')): print(line.rstrip())
import stat
for p in ['/dev/kfd','/dev/mkfd','/dev/dri/renderD128']:
 try:
  st=os.stat(p);print('stat',p,oct(st.st_mode),st.st_uid,st.st_gid,os.major(st.st_rdev),os.minor(st.st_rdev))
 except OSError as e:print(e)
for f in ['/proc/self/status','/proc/self/uid_map','/proc/self/gid_map','/proc/self/cgroup']:
 print(f)
 for line in open(f):
  if f.endswith('status') and not line.startswith(('Uid:','Gid:','Groups:','Cap','NoNewPrivs','Seccomp')):continue
  print(line.rstrip())
print('device mount flags')
for line in open('/proc/self/mountinfo'):
 if '/dev' in line:print(line.rstrip())
