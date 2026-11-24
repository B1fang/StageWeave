# StageWeave P4：DP-GEN 单次 Train → MD → Select → FP 真实闭环

本次验收使用曙光 Slurm allocation `1170296`，分区 `hx1hdnormal01`，单节点、16 CPU、40 GiB、2 DCU。原生参考和 StageWeave 使用同一 DP-GEN 版本、同一输入、同一随机种子、同一机器资源配置。工作负载是 2 个 DeePMD 模型、2 个 System、每个 System 2 个 MD Task，FP 由真实 Select 动态生成。

## 结论

**P4 端到端接管：PASS。** StageWeave 真实接管了 2 Train、4 MD、2 FP 计算 Task；每个 Task 都由独立的 Slurm Job Step 启动，动态 Future Scope 在 MD System 完成后展开 FP，`post_fp` 最终成功。

**科学输出一致性：PASS。** 原生与 StageWeave 的 Train `input.json`/`lcurve.out`、MD `input.lammps`/轨迹/`model_devi.out`、FP `POSCAR`/`INPUT`/原始标签、`record.dpgen` 和下一轮训练数据通过逐项比较。训练浮点结果使用 `atol=1e-5, rtol=1e-4`，FP 标签使用 `atol=1e-6, rtol=1e-5`。

**RNG：核心状态和科学产物一致；序列化字节未完全一致。** `rng.after_md.pkl` 的字节完全一致；Train/FP 边界的 Python `random` 状态只在内部状态指针上有差异（DPDispatcher 的 job grouping shuffle 副作用），状态向量、NumPy 状态及实际生成的 MD/FP 输入一致。该限制已由验证器显式记录，不能表述为字节级 RNG 完全相同。

**性能对比：完成了小规模和一次扩展观测，仍不足以形成优劣结论。** 小规模端到端墙钟时间约为原生 319.3 s、StageWeave 231.7 s；扩展首轮已完成 8 System × 4 MD。StageWeave 的训练和 FP Job Step 并发明显可见，但两种后端的提交、文件 staging 和控制面路径不同，且扩展第 2、3 轮在原生参考阶段按要求停止，不能据此宣称 StageWeave 优于原生 DPDispatcher。

## 真实 Task 和资源

| 阶段 | Task 数 | 每 Task 资源 | 结果 |
|---|---:|---|---|
| Train | 2 | 8 CPU、20 GiB、1 DCU | 两个模型均完成训练、checkpoint 和 freeze/export |
| Model Devi | 4 | 8 CPU、20 GiB、1 DCU | 两个 System 各 2 个 Task，轨迹和 `model_devi.out` 完整 |
| Select | 2 次控制操作 | 控制面 | 按 System 顺序执行，真实生成 FP 输入 |
| FP | 2 | 8 CPU、20 GiB、1 DCU | ABACUS GPU/DCU 计算和标签回收完成 |

Allocation 记录显示所有 18 个 Slurm step（原生和 StageWeave 合计）均 `COMPLETED 0:0`；StageWeave manager 中 8 个科学 Task 全部 `succeeded`。

## StageWeave 时间线

StageWeave Task 实测持续时间（秒）：Train `70.9/71.1`，MD `51.3/51.3/51.6/51.6`，FP `15.4/15.4`。两个 Train Task 并发启动；两个 System 的 MD Task 分批启动；System 0 的 MD scope 完成后先注册 FP，但 FIFO 在空闲 DCU 上继续启动 System 1 MD，FP 随后启动。这证明了动态注册和资源约束均生效，也暴露了 FIFO 可能延迟已释放 FP 的策略空间。

完整事件、Scope、Task 生命周期和 Job Step 资源快照保存在 `results/run_1170296/stageweave/`；`event_epochs.jsonl` 共记录 781 个调度 epoch。

## 复现和验证

```bash
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -v
python3 -m py_compile stageweave_p4/scripts/*.py
```

曙光作业脚本为 [session_p4.sbatch](scripts/session_p4.sbatch)，完整原始结果为 [results/run_1170296](results/run_1170296)。验证器为 [verify_p4.py](scripts/verify_p4.py)，最终返回 `passed: true`。

GPU monitor 在本次运行中能读取 DCU 显存，但 `HCU use (%)` 始终为 0；这表示当前监控接口没有提供可用的 DCU 利用率，不把它伪装成有效利用率数据。Slurm allocation、Step GRES、CPU/内存配置和时间线仍以 `sacct`、`step.json`、`lifecycle.jsonl` 为准。

## 当前边界

这次验收证明了真实单次迭代的执行接管、8 System × 4 MD 的首轮扩展和科学等价性，尚未完成多次重复、ETA/LPT 或联合策略比较。

## 扩展首轮

作业 `1170724` 使用同一 16 CPU / 40 GiB / 2 DCU allocation，完成 2 Train、32 MD Task（8 System × 4 温度/Task）和 8 动态 FP Task。原生与 StageWeave 均通过 `verify_p4.py`，`scientific_equal=true`，原始结果在 `results/run_1170724/`。第 2、3 次重复作业 `1171090`、`1171091` 已在原生参考阶段按用户要求取消并清理，不计入通过次数。

## 1170724 时间分解

离线分析脚本为 `scripts/analyze_1170724.py`，结果见 `results/run_1170724/P4_1170724_METRICS.md` 和 `.json`。

| 后端 | 端到端 Makespan | Train | MD | FP | 控制操作耗时总和 |
|---|---:|---:|---:|---:|---:|
| 原生 DPDispatcher | 1085.004 s | 134.913 s | 839.187 s | 83.796 s | 27.093 s |
| StageWeave FIFO | 1009.522 s | 74.122 s critical span | 836.449 s critical span | 70.624 s critical span | 113.207 s |

StageWeave 的 32 个 MD Task 实际任务耗时总和为 1663.646 s，通过两 DCU 并发压缩为 836.449 s critical span；8 个 FP Task 总和为 129.107 s，critical span 为 70.624 s。FP 任务实际与最后一批 MD 重叠 6.097 s，但各 System 的 FP 从注册到获得资源的等待为 37.187–716.135 s，说明当前 FIFO 会让已释放的 FP 长时间等待后续 MD；这正是下一步 Dependency/Resource-aware 策略实验应优先分析的瓶颈。

两种后端各只有一次扩展观测，且原生 DPDispatcher 与 StageWeave 的提交/staging 路径不同；这些数字用于定位阶段和控制开销，不构成性能优劣结论。
