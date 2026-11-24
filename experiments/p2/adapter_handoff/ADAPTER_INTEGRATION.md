# make/run/post调用链与Adapter接入位置

依据runtime_sources中的实际运行源码，以下建议尚未实现成正式Adapter。

## 原生调用链

`dpgen_run.py:5596 run_iter`在九个阶段之间阻塞并写record：

```text
make_train(956) → make_train_dp(1113)
run_train(1494) → run_train_dp(1502) → make_submission(1751) → run_submission(1764)
  └─ 某些模型导出路径还有export_submission(1769)/run_submission(1782)
post_train(1785) → post_train_dp(1793) → 完整委员会模型
make_model_devi(2186) → MD输入目录/轨迹配置
run_model_devi(3266) → run_md_model_devi(3096)
  → make_submission(3250) → run_submission(3263)
post_model_devi(3279) → pass
make_fp(5013) → _make_fp_vasp_configs(4488) → _make_fp_vasp_inner(3670)
  → make_fp_calculation(5031) → make_fp_abacus_scf(4609)
run_fp(5233) → run_fp_inner(5156)
  → make_submission(5217) → run_submission(5230)
post_fp(5561) → post_fp_dpdata（ABACUS路径，外部模块）
  → post_fp_check_fail(5400) → 可选轨迹清理
→ 下一轮make_train
```

_make_fp_vasp_*是通用候选路径的历史命名，不表示本例用了VASP。post_model_devi不是候选筛选入口。

`dpgen_dispatcher.py:9 make_submission`将run_tasks/commands和文件列表构造成原生DPDispatcher对象：:37 Task(command, task_work_path, forward_files, backward_files, outlog, errlog)，:47 Submission(work_base, machine, resources, task_list, common_files)。该函数本身不调用run_submission；各run_*函数随后执行阻塞提交。`dpdispatcher_submission.py:790 generate_jobs`在:811/813修改全局Python RNG；:321 run_submission管理实际提交/完成/回收。此版本虽有async_run_submission(:629)，只是将整个阻塞调用放入executor，不等于逐Task完成事件或解除科学依赖。

## 建议：两个接入层，保持原生生成逻辑

| 层 | 推荐位置 | Adapter责任 | 原生复用 |
|---|---|---|---|
| 依赖与数据层 | 九阶段编排外层；make_fp调用前/完整post_fp前 | 冻结system→全部MD任务清单，追踪完整回收，按原生顺序释放selector，管理RNG/数据次序manifest | make_model_devi、make_fp和各求解器输入生成、post_fp、make_train |
| 执行层 | run_*中make_submission返回后、run_submission之前 | 接收Task及文件/命令清单，注册StageWeave依赖和资源要求，驱动提交及回收 | make_submission生成的原生Task，不重写求解命令或文件契约 |

只在run_submission层换执行后端，不会自动解除run_iter的阶段屏障。只改外层run_iter而继续一次提交全部MD，也无法早收到完整system的完成信息。E3先采用每system独立进程/视图复用阻塞run_*；正式Adapter可先保留这一路径，再实现任务事件接口。

`run.py`使用from ... import make_submission，接管时应针对实际运行模块的绑定（原型为d.make_submission）；仅改Dispatcher模块的函数名可能不影响已导入绑定。原型的临时替换限于隔离worker进程，不建议在多线程控制器中原样操作共享全局glob/RNG。

## 能否完全复用原生Task生成？

在本次已支持分支内，可以复用原生计算输入、候选选择和DPDispatcher Task构造，无需从零重写；E3已实际走这些路径。不能理解为“无需Adapter代码”或“任意DP-GEN输入都透明支持”：原生run_*把Task构造和阻塞执行连在一起，尚无本原型已实现的稳定任务导出API。需要抽取/封装该接缝，并保留forward/common/backward文件、日志、退出状态、模型导出子步骤与完整回收语义。

StageWeave获得的最早合法FP输入是完整system经原生make_fp后的目录，不是MD刚返回的一帧。不要复制selector实现来提前推测候选。下一轮训练仍必须经完整post_fp。

## 下一版Adapter必须显式定义（未验证）

1. 计划manifest：iteration、stage、system、原生Task路径/输入摘要，以及每system预期完整MD集合。完成须包含成功执行、文件回收和必要结构校验；不能用任意输出文件存在作为完成。
2. selector状态：保存原生system顺序、Python/NumPy状态及dispatcher分组副作用；后完成system不可擅自越序消费RNG。候选发布应幂等且可恢复。
3. 数据manifest：保留训练systems数组次序及对应batch_size，不只保存集合；对未排序原生枚举须先明确兼容策略，不能默认为所有参考都等价于排序。
4. 发布/提交协议：先完整写入候选/标签，再原子发布；全局record仅在对应科学后处理完成后推进，轨迹清理不可早于消费者结束。
5. 回归：先以现有validate_e3.py和原生参考做验收，再加多MD/system、逆序完成、零候选、失败/重试恢复及其他分支。当前没有证据把这些标为已通过。

建议首个Adapter范围保持LAMMPS固定阈值 + ABACUS单进程，先复用system级目录视图和隔离控制进程；随后再替换Task执行层，避免同时改变候选算法、数据组织与调度机制。
