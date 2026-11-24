# Task 级接管：第一版控制面原型

仓库总入口见 [../README.md](../README.md)，源码/Adapter/证据边界见 [../docs/REPOSITORY_GUIDE.md](../docs/REPOSITORY_GUIDE.md)。本目录是当前唯一的核心 Runtime 源码入口。

从E3提炼，保留其科学函数及已验收代码；本目录独立，不覆盖P2产物。P3-A已增加独立FIFO调度器、Slurm Runtime及真实科学闭环驱动。上机验收状态与证据以[集成报告](../experiments/p3a/P3A_INTEGRATION_REPORT.md)为准。

## 职责契约

代码按 `model/`、`state/`、`runtime/`、`scheduling/`、`adapters/`、`legacy/` 分层，调度统一为 `scheduling.engine.Scheduler` + `scheduling.policy` + `scheduling.ledger`；下表中的模块名是历史名称（现由 `legacy/` 转发），FIFO/LPT/Joint 等调度器名是组件的兼容组合。分层与依赖方向见 [仓库 README](../README.md#核心代码分层) 和 [ARCHITECTURE](../docs/ARCHITECTURE.md)。

| 模块 | 已实现 | 不属于它 / 当前未实现 |
|---|---|---|
| core.DependencyManager | SQLite任务状态、显式依赖、sealed集合、持久事件序列、幂等集合发布、显式重试及attempt校验 | 不解释system/RNG/原子构型，不检查科学输出内容，不选择资源 |
| dpgen.capture_tasks | 在实际run模块make_submission绑定上拦截，复用原生Task构造，提取每Task命令/目录/输入输出契约 | 不把run_model_devi当成一个计算Task；不提交原生Submission；不复刻selector |
| dpgen.OrderedSystemRelease | Adapter内按system顺序释放Select；不等待FP完成再处理下一Select | 此辅助类游标仅内存态；P3-A驱动独立持久化科学状态，但未实现事务恢复 |
| core.LocalRuntime | 独立执行一个TaskSpec的实际shell命令，保留日志，返回退出码与外部校验判据 | 无CPU/DCU/内存隔离，不能用于HPC性能结论 |
| slurm.FIFOScheduler / SlurmRuntime | 注册顺序FIFO、跳过暂不满足配额的Task、CPU/DCU/内存并发记账、独立srun、契约文件准备与回收、成功后科学校验 | 原型限单节点共享文件系统；不实现崩溃后Step认领、跨节点传输及资源性能预测 |

计算任务的状态流是pending→running(attempt)→succeeded/failed；exit=0且输出校验通过才算成功。失败不会触发scope_completed；重试增加attempt，旧事件被拒绝。任务scope必须seal且全员成功，空集合seal后也可完成。

事件通过events_after(cursor)重放，事件键保证同一成功集合不重复发事件；这不等于跨进程exactly-once计算。进程崩溃后的running任务重认领、事件消费者cursor与科学文件发布之间的原子提交尚未实现。

## Native capture使用方式

```python
from taskbridge.dpgen import capture_tasks
# 在独立Adapter worker中执行；cwd和jdata/mdata由Adapter准备。
with capture_tasks(dpgen_run, iteration=0, stage="md") as tasks:
    dpgen_run.run_model_devi(0, jdata, converted_mdata)
for task in tasks:
    manager.submit_task(task)
for scope in {t.scope for t in tasks}:
    manager.seal_scope(scope)
```

此处原生run函数会返回，但计算尚未执行；不能随后按原生同步语义直接调用post/select。必须等StageWeave执行并确认完整scope完成。零任务system需Adapter按预先声明的system清单显式seal，不能仅从捕获到的非空Task集合推断所有system。

当前只支持已固定源码的MD/FP路径；捕获前强制校验实际DP-GEN run.py及DPDispatcher submission.py SHA256，不只检查包版本。临时函数替换限单独进程，不支持多线程/嵌套capture。

TaskSpec的contract保留原生forward/backward/common files、资源、machine及group_size。LocalRuntime不实现这些文件契约；P3-A SlurmRuntime在独立staging目录复制common/forward文件并回收backward文件，由Adapter执行科学校验。当前严格支持相对子路径及通配符，缺失项直接失败，非任意DPDispatcher后端的完整替代。

E3机器配置的command本身调用含srun的e3_*_step.sh；不能将这些旧包装直接再套一层srun。P3-A接入时已将机器command改为同一已验证容器内部计算入口，把CPU/DCU/内存/环境与Slurm Step启动移交Runtime，保留原生LAMMPS restart命令和日志/文件契约。

## RNG与数据顺序

capture不调用generate_jobs，因此不自动产生E3原生整批提交的全局RNG副作用。E3的plan_md/plan_fp和原生system顺序消费仍必须由Adapter独立维护；P3-A scripts/integration.py与control.py已将该兼容流程接入新端到端工作流，独立保存各检查点的Python/NumPy状态。

OrderedSystemRelease只是顺序控制接口，可传入原生select_and_make_fp封装；其选择函数的RNG/候选持久化和失败后重放幂等由Adapter负责，尚无事务保证。不要认为通用管理器的任务发布幂等就自动保证科学选择只执行一次。

原生训练数据systems数组次序、batch_size和record推进仍归Adapter。E3固定目录排序修复不能直接推广为所有原生输入的确定性契约。

## 验证（本地控制面，不是MD/DFT计算）

在项目根执行：

```bash
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -v
```

测试使用真实固定版本DP-GEN/DPDispatcher构造提交，临时建立20个MD目录和2个FP目录，拦截执行；不包含物理求解输入，不运行LAMMPS/ABACUS，不申请Slurm资源。检查Task数/独立ID/system scope、原生restart分支和文件契约。其余测试覆盖多成员seal、校验失败/重试/过期事件、数据库重开重放、依赖门禁、逆序system完成和FP并行可调度，以及一个真实本地shell命令及输出校验。

当前 74 项本地测试通过（含 `test_engine.py`：全部策略 × 两种账本跑通非 DP-GEN 工作流、DAG 优先级、重试与回滚；`test_layering.py`：分层依赖、应用词汇、旧路径别名与旧默认值；`test_dpgen_order_invariance.py`：Select 与顺序和全局 RNG 无关）。原生run_md_model_devi有cur_job.json未显式关闭的ResourceWarning，不影响断言；本原型未修改该运行包。

## P3-A接入与边界

`experiments/p3a/scripts/integration.py`作为科学Adapter驱动：捕获MD→注册并seal各system scope→消费Manager持久事件→按原生顺序Select→动态发布FP→全部FP完成后原生post_fp/make_train。FP尚未生成时不伪造DAG节点；依赖证据由Scope成员与事件、Adapter控制日志共同表达。

`slurm.py`仅负责资源调度、独立Step及文件契约，不理解RNG/原子结构。Manager保持原实现。Slurm负责实际CPU/GRES隔离，FIFO负责Allocation内配额记账和单节点选择。

正常路径的科学状态快照不等于exactly-once：崩溃后的外部Step接管、科学文件与数据库原子发布、重复Select恢复仍未验收。下一轮仅准备训练输入，不将训练实际执行计入本轮闭环范围。
