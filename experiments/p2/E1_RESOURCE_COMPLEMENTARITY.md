# E1：资源画像与互补性

**状态：PASS（本次规模和后端限定）。** 18个正式Task数值检查通过；每个变体3次有效独立重复。CPU Train与GPU FP128显示稳定的CPU/DCU资源需求差异。

固定Allocation 1146607 / f12r1n08，16 CPU / 40GiB / 2 DCU。每个计算Task声明4 CPU / 8GiB，DCU变体再申请1 DCU，CPU变体GRES=none，所有运行线程显式1。实际使用量独立于声明配额报告。

最终选用：003 的 MD16/1200步、CPU FP32/128bands（各3次）；003b 的 GPU Train16/2000步、GPU FP128/512bands（各3次）；CPU Train16/2000步来自003b rep2/3与003c补测。003的GPU FP32只有约4秒SCF，保留为短窗限制，不作为稳定GPU密集画像。

早期标签复制pilot与本次真实SCF训练数据分开。最终Train用校准001的真实Si16 SCF两次求解标签，共2帧、仅1个独立几何。003中旧GPU Train不计正式画像；003b rep1 CPU20000-step过大校准已显式取消，不计有效重复。

采样：0.5秒应用进程树CPU核当量和RSS sum；1秒hy-smi HCU利用率、memory use与VRAM MiB。RSS sum可能重复统计共享页；CPU采样末尾有不足一个周期的遗漏；HCU利用率不是SM occupancy。无DCU配额的Task不以空采样伪造0%硬件读数。未取得可用GB/s内存带宽；perf权限探测原始结果保留。

计算区间按原生日志分离：Train为Start to train至结束，MD用Loop time，FP为SCF迭代TIME/s之和；MD和FP使用输出时间锚定，存在stdout缓冲及秒/百分秒显示精度误差。端到端应用时间另报。

依据最终画像进入E2的组合：GPU Train + CPU FP、GPU MD + CPU FP、CPU Train + GPU FP128。前两种GPU任务在此小算例中呈低DCU利用率，不能据此宣传典型的GPU密集训练/探索。FP128已形成稳定约72秒的GPU计算窗，支持与CPU Train的互补性判断。

## 实测画像

以下为3次均值，CPU为核当量，内存为应用进程树RSS峰值均值（共享页可能重复计数）。计算时间与包含初始化的应用时间分别列出。

| Task变体 | 计算秒 | 应用秒 | 实际CPU核 | 声明CPU核 | RSS峰值MiB | DCU平均利用率 | VRAM峰值MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| Train DCU / Si16 | 44.30 | 96.30 | 1.03 | 4 | 5589.01 | 2.17 | 614.00 |
| Train CPU / Si16 | 58.28 | 75.86 | 1.01 | 4 | 647.30 | 未分配 | 未分配 |
| MD DCU / Si16 | 12.90 | 57.65 | 0.97 | 4 | 5500.21 | 0.45 | 566.00 |
| FP CPU / Si32 | 82.90 | 89.67 | 0.99 | 4 | 333.42 | 未分配 | 未分配 |
| FP DCU / Si128 | 71.89 | 101.84 | 0.50 | 4 | 4466.01 | 64.34 | 2152.33 |
| FP DCU / Si32（短窗） | 4.41 | 20.10 | 0.98 | 4 | 3181.71 | 33.76 | 621.00 |

所有Task声明8GiB主机内存；DCU变体声明1张卡，CPU变体0张。CPU单线程约用1核，并未用满声明的4核。GPU FP128计算时间71.86–71.91秒、DCU均值61.86%–66.60%；CPU Train计算57.28–59.00秒，约1.006核。两者有稳定的资源需求差异，适合进入共置试验。

Train DCU计算44.18–44.48秒而应用约96秒，MD计算12.87–12.94秒而应用约58秒，初始化占比高。它们在本实现/规模上呈低DCU利用率，并不支持“Train或MD天然GPU密集”的结论。CPU FP虽然82.57–83.19秒且约1核，却不占DCU，值得检验是否能填入这些GPU Task的空闲CPU资源。

Si32 GPU FP只有约4.4秒SCF，三个采样均值11.88%–49.40%波动较大，不能用作稳定GPU画像；因此补测Si128。不能将不同原子数的CPU/GPU FP时间当作后端加速比。

优先共置组合：CPU Train + GPU FP128（最清晰的异构需求差异）；GPU Train + CPU FP、GPU MD + CPU FP（额外CPU并发机会，不能仅归因于GPU互补）。所有组合均需E2真实配对，画像本身不证明收益。未筛选两个小GPU Task共享同一DCU，也未测内存带宽互补性。

[资源时间序列图](figures/e1_resource_traces.png)中绿色为计算区间，未着色前段为初始化等开销。图选每个变体的一次原始轨迹；3次统计见[CSV](results/e1_resource_profiles.csv)，完整均值/标准差/范围、原始路径见[JSON](results/run_1146607/e1_summary.json)。逐Task正确性判据见[correctness_e1_e2.json](results/run_1146607/correctness_e1_e2.json)（已包含E2，共54个正式Task）。

perf系统范围事件读取被拒绝，原始错误及perf_event_paranoid=1见[能力探测](results/run_1146607/telemetry_capabilities.txt)。未取得GB/s内存带宽；不会将HCU memory use或PCIe估算值冒充该指标。

结论仅适用于本节点、单进程PW、纯PyTorch/该DeepMD插件实现、这些模型和规模。不同Stage标签本身不足以预测资源特征，必须把后端、任务规模和实际画像纳入判断。

设备映射补充核查：E1/E2全部GPU Task单独占用一张卡，主机两卡遥测显示仅card0有活动与显存增长、card1始终2 MiB/0%活动；任务内ROCR逻辑编号为0。见 `results/e1_e2_device_mapping_audit.json`。多GPU Step不能仅比较容器内逻辑编号，物理隔离另由E3前置探测的UUID/PCI确认。
