# 性能与规模

## 当前实现（Phase 2 第一步）

- 新增任务选项 `parallel_tables`（1–8，默认 1）。
- 大于 1 时，按表并行执行；每个 worker 使用独立的源库/目标库连接，避免共享连接。
- 单表内部检查仍按顺序执行，结果顺序、进度、诊断事件保持稳定。
- 默认 1 保持既有行为和最低资源占用。

UI 位置：

```text
编辑任务 → 高级选项 → 表并行度（1–8）
```

## 基准

```bash
.venv/bin/python benchmarks/benchmark_sqlite.py --tables 20 --rows 2000 --workers 1,2,4
```

本机 SQLite 小数据基准（仅供回归，不代表网络数据库）：

```text
8 tables x 300 rows:   1 worker 0.044s / 2 workers 0.046s / 4 workers 0.057s
20 tables x 2000 rows: 1 worker 0.685s / 2 workers 0.767s / 4 workers 0.965s
```

SQLite 是本地 CPU/IO 密集型，Python GIL 和 SQLite 文件锁会抵消并行收益；真实收益更可能出现在网络数据库、单表查询等待较高的场景，需要按实际链路压测。

## 仍待完成

- 大表流式哈希 / 分块 diff
- 断点续跑与分片
- 查询超时、重试、限流
- 并发连接池与数据库连接上限保护
- 百万/千万/亿行级基准
- 内存上限与资源隔离

当前“并行”只解决了**表与表之间**的等待，不等于单张超大表的横向扩展。
