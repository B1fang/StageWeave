# Task 级接管：第一版控制面原型

从E3提炼，保留其科学函数及已验收代码；本目录独立，不覆盖P2产物。当前交付是可执行的本地接口原型和原生提交边界验证，不是已上机的Task级DP-GEN闭环。

## 职责契约

| 模块 | 已实现 | 不属于它 / 当前未实现 |
|---|---|---|
| core.DependencyManager | SQLite任务状态、显式依赖、sealed集合、持久事件序列、幂等集合发布、显式重试及attempt校验 | 不解释system/RNG/原子构型，不检查科学输出内容，不选择资源 |
| dpgen.capture_tasks | 在实际run模块make_submission绑定上拦截，复用原生Task构造，提取每Task命令/目录/输入输出契约 | 不把run_model_devi当成一个计算Task；不提交原生Submission；不复刻selector |
| dpgen.OrderedSystemRelease | Adapter内按system顺序释放Select；不等待FP完成再处理下一Select | 游标仅内存态；科学状态持久化、事务恢复尚未实现 |
| core.LocalRuntime | 独立执行一个TaskSpec的实际shell命令，保留日志，返回退出码与外部校验判据 | 无CPU/DCU/内存隔离，不能用于HPC性能结论 |
| Scheduler / Slurm Runtime | 尚未实现 | 资源放置、allocation内独立srun、恢复和文件回收接入是后续工作 |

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

TaskSpec的contract保留原生forward/backward/common files、资源、machine及group_size。它们是契约，不代表本地Runtime已经实现staging、通配符回收或环境初始化。要真正接管执行，Runtime须处理这些契约并将结果发布回原生Task工作目录，再由Adapter校验。

E3机器配置的command本身调用含srun的e3_*_step.sh；不能将这些旧包装直接再套一层srun。未来Slurm Runtime接入前，须将机器command改为同一已验证容器内部计算入口，把CPU/DCU/内存/环境与Slurm Step启动移交Runtime，保留原生LAMMPS restart命令和日志/文件契约。

## RNG与数据顺序

capture不调用generate_jobs，因此不自动产生E3原生整批提交的全局RNG副作用。E3的plan_md/plan_fp和原生system顺序消费仍必须由Adapter独立维护；当前代码没有将该兼容流程接成新端到端工作流。

OrderedSystemRelease只是顺序控制接口，可传入原生select_and_make_fp封装；其选择函数的RNG/候选持久化和失败后重放幂等由Adapter负责，尚无事务保证。不要认为通用管理器的任务发布幂等就自动保证科学选择只执行一次。

原生训练数据systems数组次序、batch_size和record推进仍归Adapter。E3固定目录排序修复不能直接推广为所有原生输入的确定性契约。

## 验证（本地控制面，不是MD/DFT计算）

在项目根执行：

```bash
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -v
```

测试使用真实固定版本DP-GEN/DPDispatcher构造提交，临时建立20个MD目录和2个FP目录，拦截执行；不包含物理求解输入，不运行LAMMPS/ABACUS，不申请Slurm资源。检查Task数/独立ID/system scope、原生restart分支和文件契约。其余测试覆盖多成员seal、校验失败/重试/过期事件、数据库重开重放、依赖门禁、逆序system完成和FP并行可调度，以及一个真实本地shell命令及输出校验。

目前7项通过。原生run_md_model_devi有cur_job.json未显式关闭的ResourceWarning，不影响断言；本原型未修改该运行包。

## 下一项可验收工作

实现Scheduler→Slurm Runtime及Adapter科学状态持久化，然后在一个Allocation中对同system多MD Task逐个调度、回收和校验，再触发原生Select；以P2原生参考核对候选、标签、训练输入顺序和RNG。当前不声称已完成这项上机验收。
