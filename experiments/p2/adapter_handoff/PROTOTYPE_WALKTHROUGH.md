# 已验证原型如何工作

以下行号指本包最终v3，保留原始代码，不把后续设计包装成已实现功能。

## 1. 输入与参考

`e3_driver_v3.py:10`读取已完成005原生参考的计时，:13链接其目录；最终原型只重跑ready_system。:16–43准备两个system、模型委员会与原生MD目录，并固定随机状态。初始训练来自P0检查点，record中的0/0–2为恢复标记，不是本次重新训练。

两个system为Si32/1200步与应变Si16/24000步。较长MD的input.lammps和job.json在两种流程中一致；这些规模和编号是实验配置，不是通用Adapter逻辑。

## 2. system完成检测

:48–51的launch/finish使用子进程和`p.wait()`，返回码为0才继续。:63–71为各system建立隔离目录视图并启动原生run_model_devi；:73–79按原生system顺序等待。

`worker:23`调用原生run_model_devi，其run_submission阻塞至该视图的任务提交完成并回收。因而system_ready不是看到一个输出文件就触发，也不是从原生DP-GEN收到逐Task回调。此算例每system仅1个MD Task；多MD/system的完整集合判断没有实测。即使后面的system先完成，也不能越过前面的system消费selector RNG。

退出码0只代表执行完成；最终科学正确性由独立validate_e3.py核对。当前release路径没有逐system预先运行全部科学验收，也没有失败重试/恢复状态机，不能直接用于生产。

## 3. FP生成与跨Stage重叠

:75–79在完整system视图中运行select，然后立即启动fp子进程，不等待它结束，继续等待下一system MD。因此FP0可与MD1重叠。

worker:25直接调用原生make_fp：通用候选选择、随机shuffle、准确比例/配额及ABACUS输入生成全部复用。没有按先到帧挑选，没有自己重写FP候选算法。视图只暴露一个完整的原生system；不能把原来的同system拆组来改变配额。

MD/FP应用由e3_md_step.sh、e3_fp_step.sh启动，分别申请1 DCU / GRES=none，均4CPU/8GiB，使用独立srun --exclusive --exact与CPU绑定。应用命令、forward/backward文件列表仍来自原生DP-GEN/DPDispatcher提交路径。

## 4. RNG隔离

worker:11–23先恢复Python和NumPy状态。plan_md/plan_fp临时替换本进程d.make_submission返回对象的run_submission，只调用原生generate_jobs捕获完整提交的RNG副作用，不执行或生成数值结果；实际MD/FP仍单独真实运行。

原因是实际DPDispatcher generate_jobs会random.seed(42)及shuffle全任务索引，拆分submission改变其副作用。driver通过完整分组计划恢复原生状态，再按system顺序传递selector状态；每system的实际FP提交在隔离worker进程内消耗自己的局部状态，不能污染下一system选择。

它是固定版本下的兼容机制。计划阶段仍会创建Submission/Job相关控制对象，不能当成保证无副作用的通用公共plan API。

## 5. 数据、输入和全局状态

:80–94等待全部FP，合并目录（解除视图局部符号链接），捕获完整FP分组后的RNG，再调用finalize。worker:27依次执行原生post_model_devi、post_fp；后者负责完整标签回收和失败比例检查。

worker:30–40仅在make_train调用期间替换glob，对本例iter.000000/02.fp/data.*排序，随后恢复。这里硬编码两个data目录，不能泛化：首轮原生未排序glob返回顺序不同，即使标签集合相同也会改变固定种子下训练采样。最终严格要求生成的两个input.json与未修改原生参考完全一致，而非忽略数组顺序。最终v3的原生参考005未加排序shim；v2曾尝试两模式共用shim，但控制器断言错误导致退出。代码注释的“BOTH modes”描述那次修复设计，不表示最终基线也加了补丁。

worker:41–42在全部完成后写阶段record。它是事后补齐的全局标记，不是可恢复的逐Task提交日志；中途故障没有事务回滚或exactly-once保证。

## 6. 不能外推的边界

保留完整模型委员会→MD、完整system候选→该system FP、全部应回流FP→下一轮Train。只放宽不同system之间的全局MD屏障。未覆盖Calypso全局配额、其他selector分支、任意完成顺序、多MD/system、下一轮实际训练、崩溃恢复。全局数据顺序契约仍需Adapter显式建模，不能用固定排序替代任意原生参考的既定顺序。
