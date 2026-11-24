#include <mpi.h>
#include <stdio.h>
int main(int argc, char **argv) {
  MPI_Init(&argc,&argv);
  int rank,size,sum=-1;
  MPI_Comm_rank(MPI_COMM_WORLD,&rank);
  MPI_Comm_size(MPI_COMM_WORLD,&size);
  MPI_Allreduce(&rank,&sum,1,MPI_INT,MPI_SUM,MPI_COMM_WORLD);
  printf("rank=%d size=%d sum=%d expected=%d\n",rank,size,sum,size*(size-1)/2);
  int ok=(size==2 && sum==1);
  MPI_Finalize(); return ok ? 0 : 1;
}
