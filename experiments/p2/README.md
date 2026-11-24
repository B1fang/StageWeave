# StageWeave P2

按 E1 → E2 → E3 顺序执行，结果报告仅按真实数据标记 PASS / FAIL / INCONCLUSIVE。

- scripts/：本次独立实验脚本，P0/P1 为只读复用。
- inputs/：最终固定算例；training_data_provenance.json 指向本次真实Si16 SCF，不将复制标签当作新的DFT标签。
- source_analysis/：DP-GEN 0.14.0 源码副本、哈希与依赖分析。
- results/：运行日志、原始CPU/DCU时间序列、数值输出与判据。
- EXPERIMENT_CONFIG.md：规模选择、配额、采样定义与测量边界。

远端 /public/home/scnethpc26111/stageweave_p2，固定Allocation 1146607。

保留所有短校准、放大pilot与失败日志；E1/E2正式重复的配置与排除项已明确，不能把不同输入混作重复实验。可复用运行包与镜像仍在 P0/P1 目录；本次结束后仅清理节点 /tmp 临时副本，保留结果。

P2已完成：E1 PASS、E2 PASS、E3在固定双system及数据集次序修复条件下PASS。入口报告为[P2_FEASIBILITY_REPORT.md](P2_FEASIBILITY_REPORT.md)。Allocation1146607已正常释放，节点临时副本已清理。最终E3原始证据为results/run_1146607/results/011/，原生参考明确链接到005/native_barrier；失败记录005/006、008/009均保留。
