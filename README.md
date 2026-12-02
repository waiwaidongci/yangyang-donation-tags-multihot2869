# 社区衣物捐赠成包匹配

菱湾社区互助站两处捐赠点和五名成包志愿者的纯后端工作流。接受捐赠时逐件打暖层、易穿脱、带帽等纸签，领用单可同时有多个必需特征。手工按首个标签找货会漏查辅标签，常用标签和临时标签混杂，先挑单也可能抢走后一单唯一合适的衣物。交接固定顺序的多标签位图、词表覆盖及按装包人数和库存稀缺度安排的一件对一单取货表。

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18300/healthz
curl --fail http://127.0.0.1:18300/api/workflow
```

直接访问 API 使用端口 19300，通过网关使用 18300，PostgreSQL 映射至 17800。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `lingwan-donation-bundles-s24.json` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-donation-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/clothing-bundle-cards` 定位 `lingwan-donation-bundles-s24.json`。自有批次通过 `POST /api/clothing-bundle-cards` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 多标签指示编码（MultiLabelBinarizer） 指标 `catalog_tag_coverage`。门槛为 ≥ 0.95，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18300/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-donation-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/textile-package-pairings?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

使用 item 和 request 两类卡片。点号分隔签片属性，none 代表没有属性。单张卡的属性字段限 512 个字符。词表只从库存卡采样，达到最低支持次数的属性按字典序排列；请求和库存都由 MultiLabelBinarizer 转为同一条 0/1 位串。每张卡片内的重复属性只计一次。逐卡逆变换核对已知标签，目录覆盖率用已编码的标签指派数除以总标签指派数。未收录的属性单列并交人工核对。每批目录最多支持 64 个词，超过时归并历史纸签再装包。

每个名额代表拣一件衣物并装入一个领用包。匹配同时检查尺码、全部必需属性和库存唯一性。请求依优先级、可选库存数、等待天数处理。新单没有空闲库存时搜寻增广路径，允许给已排定的请求换一件同样符合的衣物，以保留已承诺请求并尽量多配。计划给出取货点、交接点、没有候选库存的单、缺标签定义的单和未分配单。

样本为 120 件库存和 60 张领用单。检查签片乱序或重复不会改变位图、临时需求不会被当作无要求、一件衣物最多出现一次，以及零名额的待办和缺货状态。

## 两站联合承诺与应急衣物交接（s24 新增）

下一班来货前，西桥、市集两站要决定是否接新一轮领用单。该子系统在 `backend/src/shiftcommit/` 独立实现，只依赖标准库的决策引擎可脱离数据库直接运行；固定种子 `20261202` 生成 40 个历班、每班两站配对的多标签来货（`backend/src/shiftcommit/fixture.py`），演示案例号 `lingwan-two-station-joint-s24`。

**计算口径（与交班规则逐条对应）**

1. **联合分布**：每个历班是一个联合情景，配对保存西站、市集站同班来货的多标签衣物清单；经验联合分布即 40 个等权情景，保留两站同班的工况相关，不把两站当独立边际。`GET /api/shift-commitment/joint-distribution` 返回情景权重与诊断。
2. **配齐判定**：情景内每张单按“同站 + 尺码一致 + 衣物标签覆盖全部必需标签”找货，Kuhn 增广路求一一匹配，一件衣物最多配一单，候选按衣 id 确定性排序。
3. **九成接单闸门**：旧承诺（6 张已接单）原样保留，与本轮已确认新单、待确认新单合并为承诺集；`可配齐情景数 / 40 ≥ 0.90`（整数交叉相乘，36/40 即过、35/40 不过）才确认接单，否则记 `rejected` 并回写逐情景依据。
4. **共用应急衣物**：6 件应急衣两站通用，但在同一情景里**最多抵一单**——先尝试完全不用应急；失败后枚举唯一的“应急配单 + 应急衣”，其余单仍走本站常规来货匹配。
5. **提前发衣**：对已接承诺单指定（或自动选标签冗余最小的）一件符合的应急衣；先算“核销该单、扣出该衣后”的余下承诺覆盖，仍 ≥90% 才在同一临界区内扣库存（衣物 `issued`）并把单置 `written_off`；闸门不过返回 `409 issuance_gate_failed`，不扣库存、不核销、不写幂等成功记录，只留 `emergency.issue_blocked` 流水。
6. **并发与重试**：台账全程持锁，接单/发衣确认线性化，后确认者按当时余单、余货重算（`tests/test_shift_commitment_ledger.py` 含同键并发、单件应急衣竞态）；写操作支持 `Idempotency-Key`，同键同载荷重放返回首次回执且不新增流水/扣账，同键不同载荷返回 `409 request_key_conflict`。数据库兜底见 `backend/migrations/002_shift_commitments.sql`（`sc_*` 表、`(case_id,order_id)` 核销唯一、`(case_id,garment_id)` 发衣唯一、幂等键唯一、案例行 `FOR UPDATE` 串行化）与 `backend/src/shiftcommit/sql_store.py`。
7. **按单回读**：`GET /api/shift-commitment/readback` 与 `GET /api/shift-commitment/orders/{order_id}/readback` 逐单返回接单依据（合并承诺集、覆盖率、未配齐情景、逐情景分配与应急抵单见证）和发衣依据（衣号、扣库存、核销、发后闸门覆盖）。

**本批 s24 实算结论**（`python3 backend/scripts/run_shift_commitment.py` 复现，产物在 `backend/demo/shift_commitment/`，中文报告见仓库根 `SHIFT_COMMITMENT_READBACK.md`）：

| 单 | 结论 | 合并覆盖 | 依据要点 |
|---|---|---|---|
| NEW-01 西桥 adult_m `easy_zip` | 接 | 39/40 (97.5%) | 仅 S-040 不齐；应急在 S-017/024/027/030/031/033/035 抵旧单 |
| NEW-02 市集 adult_m `washable` | 接 | 39/40 (97.5%) | 同上合并 8 单，仅 S-040 不齐 |
| NEW-03 西桥 adult_m `warm.hood` | 接后提前发 `EMG-01` 核销 | 接时 37/40 (92.5%)；发后余下 37/40 | 接时 S-017/S-027/S-040 不齐；发衣闸门通过，库存余 5 |
| NEW-04 市集 adult_l `rain_shell.hood` | 拒 | 33/40 (82.5%) | 低频双标签，7 个情景不齐 |
| NEW-05 西桥 child_s `warm.hood` | 拒 | 35/40 (87.5%) | 儿童码稀缺 + 应急上限，5 个情景不齐 |
| NEW-06 市集 child_m `warm.washable` | 拒 | 17/40 (42.5%) | 无符合应急衣，23 个情景不齐 |

另实测一次被拦发衣：`EMG-01 → NEW-01` 发后余下承诺仅 35/40（87.5%），闸门拒绝且无任何变更；`EMG-01 → NEW-03` 为唯一既匹配又过闸的提前发衣。两次同键重放均 `replayed=true`、流水不增、库存不重复扣。

**接口**（经网关 `http://127.0.0.1:18300/api/shift-commitment` 或直连 `:19300`，写操作需 analyst 令牌）：`GET /case`、`GET /joint-distribution`、`GET /readback`、`GET /orders/{order_id}/readback`、`POST /orders/{order_id}/accept`、`POST /emergency-issues`、`POST /evaluate`。

**测试与产物**：`cd backend && python3 -m pytest tests/`（33 项，含引擎对拍暴力 oracle、台账幂等/并发、HTTP TestClient、CLI 端到端）；`python3 scripts/run_shift_commitment.py` 重新生成 `shift_case.json`、`shift_commitment_readback.json`、`order_readback.csv`、`joint_scenarios.csv`、`operation_journal.json`、`READBACK.md`。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `kind` | 类别字符串 |
| `size_band` | 类别字符串 |
| `tags` | 类别字符串 |
| `queue_days` | 0–90 |
| `priority` | 0–3 |
| `location` | 类别字符串 |

调优字段为 `min_stock_support`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/shiftcommit/` 是两站联合承诺子系统：`engine.py`（联合情景/多标签匹配/九成覆盖/应急上限）、`ledger.py`（幂等与并发台账、按单回读）、`fixture.py`（固定种子两站历班案例）、`routes.py`/`schemas.py`（HTTP）、`sql_store.py` 与 `migrations/002_shift_commitments.sql`（持久化兜底）。
- `backend/tests/` 为该子系统的 33 项 pytest（引擎、台账、HTTP、CLI 端到端）；`backend/scripts/run_shift_commitment.py` 执行交接并落盘回读产物。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
