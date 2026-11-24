# P2 实验配置

远端独立目录 /public/home/scnethpc26111/stageweave_p2；复用 P0/P1 只读运行包。Allocation 1146607 / f12r1n08，16 CPU / 40GiB / 2 DCU，2小时上限。初次 64GiB 申请被平台 memory:CPU 策略拒绝，改为 40GiB 后成功；未修改集群配置。

每个应用 Step 固定 4 CPU、8GiB；GPU Task 申请 1 DCU，CPU FP 申请 GRES=none；--exclusive --exact --cpu-bind=cores，单进程，无 MPI ABI 混用。运行线程显式 1：不能把申请4核误报为实际用满4核。控制与采样另占 allocation 剩余资源。

数据：既有两帧真实 Si2 ABACUS 标注，精确 2×2×2 周期复制成16原子；能量/virial为广延量乘8，force逐原子复制，只有2个独立原始帧，并未创造新的独立标注。

Train：DeePMD PyTorch se_e2_a，descriptor [16,32,64]、fitting [64,64,64]，batch2、固定seed、2000steps；不含冻结，单独测真实训练Task。
MD：LAMMPS+DeepMD双模型，Si16、120steps、dt1e-5ps、20K NVE；模型沿用P0/P1，非物理精度或长时间稳定性验收。
FP：ABACUS PW Si16、Gamma、30Ry、64bands、scf_thr1e-6、80iterations上限，分别CPU与DCU；两者是不同资源候选，E2每个被选中的版本均保持输入不变。

采样：0.5秒 /proc 进程树CPU core equivalents、RSS sum（包含共享页重复计数的上限）；1秒 hy-smi HCU use、memory use、VRAM MiB。保留原始返回、错误和时间戳。HCU memory use不是GB/s内存带宽。应用输出逐行附墙钟时间，用原生日志的训练开始/结束、MD Loop time、SCF迭代时间分离初始化与计算；端到端时间另报。监控本身开销保留，两种模式一致。

E1：首次校准+两次独立重复，先看画像和正确性，再确定E2组合。E2：同一allocation、相同quota/输入，在新目录运行三次串行与并行配对；交替模式顺序控制顺序偏差。E3：源码限定安全边界，再运行原生屏障与最小原型，不提前消费不完整数据。
