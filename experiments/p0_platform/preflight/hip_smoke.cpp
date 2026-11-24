#include <hip/hip_runtime.h>
#include <cstdio>
#define CHECK(expr) do { hipError_t e=(expr); if(e!=hipSuccess){std::fprintf(stderr,"%s: %s\n",#expr,hipGetErrorString(e));return 1;} } while(0)
__global__ void write_value(int *p) { *p = 42; }
int main() {
  int count=0; CHECK(hipGetDeviceCount(&count));
  std::printf("visible_device_count=%d\n",count);
  if(count<1) return 2;
  hipDeviceProp_t props; CHECK(hipGetDeviceProperties(&props,0));
  std::printf("device=%s arch=%s\n",props.name,props.gcnArchName);
  CHECK(hipSetDevice(0)); int *p=nullptr, value=0;
  CHECK(hipMalloc(&p,sizeof(int)));
  hipLaunchKernelGGL(write_value,dim3(1),dim3(1),0,0,p);
  CHECK(hipGetLastError()); CHECK(hipDeviceSynchronize());
  CHECK(hipMemcpy(&value,p,sizeof(int),hipMemcpyDeviceToHost));
  CHECK(hipFree(p)); std::printf("value=%d\n",value);
  return value==42 ? 0 : 3;
}
