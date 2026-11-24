# Repository Guide

## 三类内容

### 1. 核心源码

`taskbridge/` 是唯一实现，所有通用执行语义都改在这里，并在 `taskbridge/tests/` 加测试。模块职责见 [README](../README.md#核心模块) 和 [ARCHITECTURE](ARCHITECTURE.md)。

### 2. 阶段 Adapter 与实验驱动

| 目录 | 主要入口 | 作用 |
|---|---|---|
| `experiments/p0_platform/` | `preflight/*.sbatch`、`reports/` | 平台探测、容器/DCU/MPI 可行性、P0/P1 报告 |
| `experiments/p2/adapter_handoff/scripts/` | `e3_driver_v3.py` | E3 原型和 DP-GEN 控制协议 |
| `experiments/p3a/scripts/` | `integration.py` | P3-A Adapter |
| `experiments/p3a5/scripts/` | `integration_a5.py` | DynamicGraph/EventDriven 回归 |
| `experiments/p3b/scripts/` | `integration_b.py` | 8 System 工作负载和 P3-B 策略 |
| `experiments/p3c/scripts/` | `smoke_joint.py`、重放/验证脚本 | P3-C Smoke、策略审计和 Tie 修复验证 |
| `experiments/p4/scripts/` | `integration_p4.py` | 单节点 4-DCU 整轮迭代 |
| `experiments/p4/resource_audit/scripts/` | `submit_matrix.sh` | 资源利用率与扩展性矩阵 |
| `experiments/p5/scripts/` | `integration_p5e.py`、`p5_d_*.py` | 多节点账本、跨节点 MPI、双节点 DP-GEN |
| `experiments/p6/scripts/` | `integration_p6.py` | 异构负载 + MPI FP，按名字选择策略 |

`control.py` 是隔离的 DP-GEN 原生操作进程，不属于通用 Scheduler。`*.sbatch` 只负责 Allocation、环境和编排。

### 3. 证据与不可变快照

以下内容用于复现和审计，不作为源码修改：

- `experiments/*/results/`、`artifacts/`、`run_*`、`audits/*/evidence/`：运行结果和归档；
- `experiments/p3a/execution_snapshot/`：提交时冻结的源码副本；
- `experiments/p3c/tie_fix/`、`replay/`：ResourcePacking 修复的原始材料；
- `SOURCE_MANIFEST.json`、`*sha256*.json`：记录的是**当时**的路径和哈希，目录重组后不改写。

超过 5 MB 的证据（压缩归档、ABACUS restart 密度、扩展性原始 lifecycle）保留在磁盘上，但不进 git，清单见 `.gitignore`。

## 本地目录与集群目录

集群上的目录名保持原样，阶段 README 和 sbatch 中的命令以集群 home（`/public/home/scnethpc26111`）为基准：

| 本地 | 集群 |
|---|---|
| `experiments/p2` | `~/stageweave_p2` |
| `experiments/p3a`、`p3a5`、`p3b`、`p3c` | `~/stageweave_p3a`、`~/stageweave_p3a5`、`~/stageweave_p3b`、`~/stageweave_p3c` |
| `experiments/p4` | `~/stageweave_p4` |
| `experiments/p4/resource_audit` | `~/stageweave_resource` |
| `experiments/p5` | `~/stageweave_p5` |
| `experiments/p6` | `~/stageweave_p6` |
| `experiments/p0_platform` | `~/stageweave-p0-20261116` |

集群分区 `hx1hdnormal01` 的 QoS 要求每个作业至少 1 张 DCU，且每张 DCU 最多配 16 个 CPU；排队情况见 [cluster_queue_audit_20261123.md](cluster_queue_audit_20261123.md)。

## 修改规则

1. 通用执行语义只进入 `taskbridge/` 对应的层，并加测试；`taskbridge/tests/test_layering.py` 强制分层依赖方向，禁止通用层导入 DP-GEN 代码或解析 Task ID。
2. 应用知识进入 `taskbridge/adapters/` 或实验 Adapter：要么写进 `TaskSpec.attrs`，要么作为显式传入的对象（如 `adapters.dpgen.dpgen_features`）。
3. 新策略用 `taskbridge.scheduling.register_policy` 注册，通过 `make_policy(name)` 选择，不按类名分支。
4. 新实验放 `experiments/<阶段>/scripts/`，报告放阶段根目录，原始数据放 `results/`。
5. 已完成的 `run_*`、快照和压缩包只读；如需更新须重新生成 manifest/hash。
6. 新代码使用分层导入路径（`taskbridge.model`、`taskbridge.scheduling` 等）；旧平铺路径只为归档脚本保留。

## 常用命令

```bash
# 控制面完整本地回归
PYTHONPATH=provisioning/site:. python3 -m unittest discover -s taskbridge/tests -v

# P3-C 首轮 Tie 修复离线重放
PYTHONPATH=. python3 experiments/p3c/scripts/replay_resource_tie.py \
  experiments/p3c/replay/joint_1163114_epoch1.json /tmp/tie_replay.json
```
