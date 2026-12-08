# 验证矩阵与边界

## 已实机验证

| 引擎 | 版本 | 场景 | 状态 |
|---|---|---|---|
| SQLite | 3.54 | 基础/类型/并行 | 通过 |
| MySQL | 8.0.46 | 同构、异构、自动检测 | 通过 |
| PostgreSQL | 16.16 | 同构 | 通过 |
| openGauss | 6.0.0 | 同构、MySQL→openGauss | 通过 |
| SQL Server | 2022 | 同构、Oracle→SQL Server | 通过 |
| Oracle | 23ai | 同构、Oracle→SQL Server | 通过 |
| MongoDB | 7.0 | 同构、MongoDB↔openGauss | 通过 |
| 达梦 DM | — | 无实例/驱动 | **未验证** |

## 数据类型边界（当前）

已覆盖：

- NULL / 空字符串（SQLite）
- Unicode
- REAL / Decimal
- TIMESTAMP / DATETIME
- BLOB / Binary
- INTEGER 布尔语义
- JSON 文本
- Oracle NUMBER / VARCHAR2 / TIMESTAMP → SQL Server INT / NVARCHAR / DATETIME2

仍需补：

- Oracle CLOB/BLOB/RAW/XMLTYPE
- SQL Server `uniqueidentifier` / `datetimeoffset` / `money`
- MongoDB `ObjectId`、`Decimal128`、嵌套文档/数组
- 达梦全部类型
- 时区/DST、字符集/排序规则、数值精度边界
- 超大 LOB 与流式处理

## 自动化

- `tests/test_type_matrix.py`：NULL/空串/Unicode/BLOB/Timestamp/JSON 与变化检测
- `tests/test_parallel.py`：表级并行结果与顺序
- `tests/test_i18n_assets.py`：中英文切换资源与加载顺序
- 当前 57 项测试（本机通过；远程主机待恢复后复测）
- CI：Python 3.9/3.12 Linux 测试

## 未覆盖/不可宣称

- 达梦成功审计
- 亿级数据性能
- 所有数据库版本的方言差异
- 业务语义正确性
- 生产环境渗透测试和合规认证
