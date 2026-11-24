#include <hip/hip_runtime_api.h>
#include <dlfcn.h>
#include <atomic>
#include <cstdio>
#include <cstdlib>
static std::atomic<unsigned long long> direct_count{0}, module_count{0};
extern "C" hipError_t hipLaunchKernel(const void* f, dim3 grid, dim3 block, void** args, size_t shared, hipStream_t stream) {
  static auto real = reinterpret_cast<decltype(&hipLaunchKernel)>(dlsym(RTLD_NEXT,"hipLaunchKernel"));
  if (!real) std::abort();
  auto rc=real(f,grid,block,args,shared,stream);
  if(rc==hipSuccess) ++direct_count;
  return rc;
}
extern "C" hipError_t hipModuleLaunchKernel(hipFunction_t f, unsigned gx,unsigned gy,unsigned gz,unsigned bx,unsigned by,unsigned bz,unsigned shared,hipStream_t stream,void** params,void** extra) {
  static auto real = reinterpret_cast<decltype(&hipModuleLaunchKernel)>(dlsym(RTLD_NEXT,"hipModuleLaunchKernel"));
  if (!real) std::abort();
  auto rc=real(f,gx,gy,gz,bx,by,bz,shared,stream,params,extra);
  if(rc==hipSuccess) ++module_count;
  return rc;
}
__attribute__((destructor)) static void save_counter() {
  const char* path=std::getenv("SW_HIP_COUNTER_FILE");
  if(!path) return;
  FILE* f=std::fopen(path,"w");
  if(!f)return;
  std::fprintf(f,"{\"hipLaunchKernel_success\":%llu,\"hipModuleLaunchKernel_success\":%llu}\n",direct_count.load(),module_count.load());
  std::fclose(f);
}
