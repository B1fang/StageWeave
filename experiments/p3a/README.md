# P3-A 实际环境集成

验收结论：[P3A_INTEGRATION_REPORT.md](P3A_INTEGRATION_REPORT.md)。配置与严格通过条件：[EXPERIMENT_PROTOCOL.md](EXPERIMENT_PROTOCOL.md)。

## 代码入口

- `../../taskbridge/slurm.py`：FIFO、配额记账、独立Step、文件契约，不解释科学数据。
- `scripts/integration.py`：Adapter持续驱动与T1/T2/T3，依赖Manager的sealed Scope事件增量生成FP。
- `scripts/control.py`：隔离的原生DP-GEN操作、版本固定、RNG兼容及训练数据顺序维护。
- `scripts/step_runner.py`：容器初始化、CPU/DCU环境、真实Step元数据及退出信息。
- `scripts/verify.py`：计算完成之后的独立科学一致性、Scope和资源隔离验收。
- `scripts/analyze.py`、`scripts/plot.py`：从闭合证据生成统计与时间线，不产生实验数据。

## 复现

目标环境已具备P0/P2运行包、DTK26.04、Singularity3.7.3。保持`session.sbatch`中的三个根目录与现有安装一致，在远端独立P3目录放置本目录scripts和完整taskbridge包，不覆盖P2。执行：

```bash
sbatch scripts/session.sbatch
```

每次新Allocation生成`run_JOBID`；禁止在既有case上覆盖重跑。批作业顺序执行T1、T2、新原生参考、T3及独立verify，`final.exit`为0且`P3A_VERDICT.json`全通过才可验收。脚本退出清理本次节点`/tmp/sw_p3_JOBID`与`/tmp/sw_p0_JOBID`副本，不删科学输出和P0/P2。

归档下载后，在项目根分析（`RUN`指本地解压目录）：

```bash
PYTHONPATH=stageweave_p2/scripts python3 stageweave_p3a/scripts/analyze.py "$RUN"
PYTHONPATH=provisioning/site python3 stageweave_p3a/scripts/plot.py "$RUN" stageweave_p3a/figures
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -v
```

## 验收范围

本轮继承已验证模型/初始数据，实际执行MD、ABACUS标注和原生post，并准备下一轮训练输入。不是重新训练完整势函数，不验证精度或性能优化收益。CPU FP与DCU MD提供异构重叠；不把CPU FP称为DCU求解。

Runtime当前支持单节点共享文件系统，严格相对文件清单及通配符；每Task独立staging与回收，禁止使用旧的含srun包装。通用Manager保持原实现，科学控制在Adapter中；Scope完成事件表示sealed且所有成员成功、输出检查通过。不存在的FP节点在Select之后动态生成，不是预先生成全图。

状态快照与持久事件可供审计，不构成跨文件/SQLite的事务恢复或exactly-once保证。没有验收崩溃恢复、多控制器、运行中作业接管、其他Workflow或多节点后端。
