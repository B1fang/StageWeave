# StageWeave P4

P4 验证 DP-GEN 单次真实迭代的完整接管：

`make_train → Train Tasks → post_train → MD Tasks → Select → FP Tasks → post_fp`

关键脚本：

- `scripts/integration_p4.py`：原生参考与 StageWeave 对照流程。
- `scripts/control.py`：隔离的 DP-GEN 原生 make/run/post 和 Task 捕获。
- `scripts/task_exec_p4.sh`：训练 checkpoint/freeze、LAMMPS 和 ABACUS 的单 Task 执行契约。
- `scripts/session_p4.sbatch`：曙光固定 allocation 作业脚本。
- `scripts/verify_p4.py`：科学输出、标签、record、RNG 核心状态和 DAG 生命周期校验。

最终通过结果见 [P4_FEASIBILITY_REPORT.md](P4_FEASIBILITY_REPORT.md)。原始曙光结果保存在 `results/run_1170296/`（小规模）和 `results/run_1170724/`（8 System × 4 MD 首轮），包含 native reference、StageWeave runtime、Slurm accounting、GPU monitor 和所有 Task 输出。
