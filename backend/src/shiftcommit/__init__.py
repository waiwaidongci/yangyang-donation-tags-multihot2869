"""两站同班联合来货的九成情景承诺决策子系统。

模块组成：

* ``engine``   纯标准库的联合情景、多标签匹配与覆盖率判定；
* ``fixture``  固定种子的两站历班来货 / 承诺 / 应急库存演示案例；
* ``ledger``   带幂等键与串行确认的接单、发衣台账（线程安全）；
* ``schemas``  HTTP 请求/响应模型；
* ``routes``   FastAPI 路由（挂在 ``/api/shift-commitment``）；
* ``sql_store`` PostgreSQL 持久化（迁移 ``002_shift_commitments.sql``）。
"""

__all__ = ["engine", "fixture", "ledger", "schemas", "routes", "sql_store"]
