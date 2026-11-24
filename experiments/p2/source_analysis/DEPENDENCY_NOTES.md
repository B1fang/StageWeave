# DP-GEN 0.14.0 源码依赖初查（运行验证前）

归档副本 dpgen_run_0.14.0.py，运行时还将记录实际 import 源码 SHA256，避免仅按版本号假设一致。

- run_iter 5596起：九阶段串行调用，并在每阶段返回后写 record.dpgen；make/run/post 三阶段的全局屏障。
- make_train_dp 1113起：读取历史完整 FP datasets，fp_task_min 决定是否可用；前轮无数据可能复制模型；不能早于全部本轮应提交标签确定时开始下一轮训练。
- run_train_dp 1502起通过 make_submission + run_submission 阻塞等待训练；post_train_dp 1793起链接全部委员会模型。每个MD依赖完整模型委员会。
- run_model_devi 3266起调用run_md_model_devi，提交全部MD并等待；post_model_devi 3279为pass，非候选汇总逻辑。
- make_fp 5013起真正调用 _make_fp_vasp_configs 4488起，然后 make_fp_calculation；ABACUS也经过这个名称为vasp的通用候选选择路径。
- _make_fp_vasp_inner 3670起：按system id排序（~3720），在每个system内glob全部task并排序（~3755），汇总候选/accurate/failed，random.shuffle候选及两种rest列表（~3873），根据accurate_ratio调节fp_task_max（~3894），截断并排序候选（~3968），再创建FP输入。
- 这使“一个system中的部分MD已完成”不足以安全确定FP：候选列表、准确比例、阈值和shuffle输入长度都可能改变。即使本例trust固定、全候选、fp_task_max=1，也不允许取最先完成的候选代替原生随机筛选。
- 不同system的选择在默认LAMMPS固定阈值路径上互不汇总；全局Python RNG却跨system消费，故必须按原生system顺序完整筛选，并传递相同RNG状态。Calypso全局配额等分支不在原型支持范围。
- run_fp_inner 5156起：收集当前task.*、通过DPDispatcher生成一个submission，run_submission阻塞。task提交本身可细分成多个独立submission，无需修改求解器。
- post_fp 5561起：所有标注汇总、失败比例检查、可选清理轨迹。全局下一轮train仍要等待完整post_fp。

最小原型：不修改已安装DP-GEN，不重写selector。每个完整system使用独立目录视图调用原生make_fp和run_fp，按原生system顺序传递RNG；较早system的CPU FP可与较晚system DCU MD重叠。最终合并全部输出后才调用原生post_fp/make_train并推进全局迭代记录。需要以原生全局屏障流程逐项比较后才能判PASS；首轮已执行，见E3报告；最终011/012已通过目录枚举修复后的严格核对。

新增关键约束：DPDispatcher Submission.generate_jobs（运行包源码约811行）会 random.seed(42) 并 shuffle 全任务索引，修改与DP-GEN selector共享的全局Python RNG。仅保持system顺序仍不够；把一个全提交拆成多个单system提交会改变该副作用。原型在隔离控制进程中调用原生完整submission的generate_jobs（只生成调度分组、不产生计算结果）保留原生MD/FP分组后的RNG状态；实际应用仍全部真实运行。原生基线保存run_model_devi/run_fp返回后的状态，原型必须逐字节匹配 MD后、selector后、FP后以及下一轮训练输入。不能用简单的同seed重设替代这项核对。

运行中补充依赖：make_train_dp约1280行对历史FP的glob(data.*)未排序。数据集集合相同不足以证明固定种子训练输入等价，必须保留数据集次序和对应batch_size。首轮严格检查发现这一差异，未放宽断言；第二轮将目录枚举确定性作为两种模式共同的显式控制层修复，并与原始未改动参考input.json精确比较。
