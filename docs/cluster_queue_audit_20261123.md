# 曙光排队原因审计（2026-11-23）

审计对象：账户 `scnethpc26111`、分区 `hx1hdnormal01`。

## 结论

当前没有证据表明账号机时或 TRES 配额已经耗尽。账户关联、用户 QoS 和
分区 QoS 查询均未显示 `GrpTRESMins`、`GrpTRES`、`MaxTRES`、`MaxJobs` 或
`MaxSubmit` 限制。分区 QoS `partition_hx1hdnormal` 的 `DenyOnLimit` 是
通用超限拒绝标志，但本账户没有对应的已配置上限。

真正影响等待时间的是两项：

1. `sshare -u scnethpc26111 -l` 显示账户累计 RawUsage 为 `31600883`，
   FairShare 仅为 `0.016613`。这会显著降低新作业的 Priority；
2. `hx1hdnormal01` 当前节点状态为 `allocated=121`、`mixed=101`，另有
   `draining/drained` 节点，没有显示空闲节点。需要两节点并带 DCU 的作业
   当前也缺少立即可用的资源组合。

因此，P5-E 的 `sbatch --test-only` 预计启动到 2027-01-11，主要反映低
FairShare/Priority 与当前资源拥塞的共同作用，不是“账号机时余额为零”。

本轮没有提交新的 Pending 作业；`squeue -u scnethpc26111` 当前为空。
