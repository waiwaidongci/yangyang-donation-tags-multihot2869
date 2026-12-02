# 两站同班来货联合承诺 · 按单回读报告

- 案例：`lingwan-two-station-joint-s24`（菱湾社区互助站 · 两站同班来货联合承诺交接（s24））
- 交接运行钟：2026-12-02T22:30:00+08:00（下一班来货前，共 40 个历班情景）
- 接受门槛：>= 9/10（至少九成情景全部配齐）
- 联合分布：40 个历班按班次配对西站/市集站多标签来货，等权经验联合分布，保留两站同班相关性，不做独立边际假设
- 匹配口径：尺码一致且衣物标签覆盖全部必需标签；本站来货只配本站单，一件衣最多配一单；增广路求最大匹配，候选按衣 id 确定性排序
- 应急口径：两站共用应急衣物在同一情景最多抵一单；提前发衣即扣库存并核销该单，余下承诺（含余下应急库存）仍须 ≥90%
- 并发/重试：确认全程加锁线性化，后确认按余货余单重算；Idempotency-Key 同键重放不重复扣账记单

## 一、逐单结论总览

| 单号 | 站点 | 尺码 | 必需标签 | 来源 | 最终状态 | 接单时覆盖 | 过门 | 应急发衣 |
|---|---|---|---|---|---|---|---|---|
| OLD-W-01 | 西桥捐赠站 | adult_m | warm | old | `old` | 旧承诺保留 | — | — |
| OLD-W-02 | 西桥捐赠站 | adult_m | hood | old | `old` | 旧承诺保留 | — | — |
| OLD-W-03 | 西桥捐赠站 | adult_l | warm | old | `old` | 旧承诺保留 | — | — |
| OLD-M-01 | 市集捐赠站 | adult_l | rain_shell | old | `old` | 旧承诺保留 | — | — |
| OLD-M-02 | 市集捐赠站 | adult_s | washable | old | `old` | 旧承诺保留 | — | — |
| OLD-M-03 | 市集捐赠站 | adult_m | easy_zip | old | `old` | 旧承诺保留 | — | — |
| NEW-01 | 西桥捐赠站 | adult_m | easy_zip | new | `accepted` | 39/40 | ✅ | — |
| NEW-02 | 市集捐赠站 | adult_m | washable | new | `accepted` | 39/40 | ✅ | — |
| NEW-03 | 西桥捐赠站 | adult_m | hood.warm | new | `written_off` | 37/40 | ✅ | EMG-01（发后 37/40） |
| NEW-04 | 市集捐赠站 | adult_l | hood.rain_shell | new | `rejected` | 33/40 | ❌ | — |
| NEW-05 | 西桥捐赠站 | child_s | hood.warm | new | `rejected` | 35/40 | ❌ | — |
| NEW-06 | 市集捐赠站 | child_m | warm.washable | new | `rejected` | 17/40 | ❌ | — |

状态计数：{"old": 6, "accepted": 2, "written_off": 1, "rejected": 3}；应急库存共 6 件，可用 5，已发 1。

## 二、接单依据（按单回读）

### OLD-W-01 · 西桥捐赠站 · adult_m · warm
- 来源/状态：`old` → `old`
- 依据：OLD-W-01 是上一轮已接承诺（西桥捐赠站·adult_m·warm）；本轮按原承诺保留，不修改尺码与必需标签，在每一次新单合并评估中都计入承诺集。
- 该旧单被本轮 6 次新单评估原样并入，原承诺不变。

### OLD-W-02 · 西桥捐赠站 · adult_m · hood
- 来源/状态：`old` → `old`
- 依据：OLD-W-02 是上一轮已接承诺（西桥捐赠站·adult_m·hood）；本轮按原承诺保留，不修改尺码与必需标签，在每一次新单合并评估中都计入承诺集。
- 该旧单被本轮 6 次新单评估原样并入，原承诺不变。

### OLD-W-03 · 西桥捐赠站 · adult_l · warm
- 来源/状态：`old` → `old`
- 依据：OLD-W-03 是上一轮已接承诺（西桥捐赠站·adult_l·warm）；本轮按原承诺保留，不修改尺码与必需标签，在每一次新单合并评估中都计入承诺集。
- 该旧单被本轮 6 次新单评估原样并入，原承诺不变。

### OLD-M-01 · 市集捐赠站 · adult_l · rain_shell
- 来源/状态：`old` → `old`
- 依据：OLD-M-01 是上一轮已接承诺（市集捐赠站·adult_l·rain_shell）；本轮按原承诺保留，不修改尺码与必需标签，在每一次新单合并评估中都计入承诺集。
- 该旧单被本轮 6 次新单评估原样并入，原承诺不变。

### OLD-M-02 · 市集捐赠站 · adult_s · washable
- 来源/状态：`old` → `old`
- 依据：OLD-M-02 是上一轮已接承诺（市集捐赠站·adult_s·washable）；本轮按原承诺保留，不修改尺码与必需标签，在每一次新单合并评估中都计入承诺集。
- 该旧单被本轮 6 次新单评估原样并入，原承诺不变。

### OLD-M-03 · 市集捐赠站 · adult_m · easy_zip
- 来源/状态：`old` → `old`
- 依据：OLD-M-03 是上一轮已接承诺（市集捐赠站·adult_m·easy_zip）；本轮按原承诺保留，不修改尺码与必需标签，在每一次新单合并评估中都计入承诺集。
- 该旧单被本轮 6 次新单评估原样并入，原承诺不变。

### NEW-01 · 西桥捐赠站 · adult_m · easy_zip
- 来源/状态：`new` → `accepted`
- 依据：接新单 NEW-01（西桥捐赠站·adult_m·easy_zip）与新旧承诺合并评估：合并承诺 7 单（OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01）；共用应急衣 6 件（EMG-01, EMG-02, EMG-03, EMG-04, EMG-05, EMG-06），同一情景最多抵一单。覆盖 39/40 个情景（97.5%），达到门槛 90%，规则通过。未配齐情景：S-040。
- 未配齐情景（1）：S-040
- 合并承诺集（7 单）：OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01
- 应急抵单情景（每情景至多一单）：S-017→OLD-W-02/EMG-01; S-024→OLD-M-02/EMG-04; S-030→OLD-M-02/EMG-04; S-031→OLD-M-01/EMG-03; S-033→OLD-M-01/EMG-03; S-035→OLD-M-02/EMG-04

### NEW-02 · 市集捐赠站 · adult_m · washable
- 来源/状态：`new` → `accepted`
- 依据：接新单 NEW-02（市集捐赠站·adult_m·washable）与新旧承诺合并评估：合并承诺 8 单（OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02）；共用应急衣 6 件（EMG-01, EMG-02, EMG-03, EMG-04, EMG-05, EMG-06），同一情景最多抵一单。覆盖 39/40 个情景（97.5%），达到门槛 90%，规则通过。未配齐情景：S-040。
- 未配齐情景（1）：S-040
- 合并承诺集（8 单）：OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02
- 应急抵单情景（每情景至多一单）：S-017→OLD-W-02/EMG-01; S-024→OLD-M-02/EMG-04; S-027→OLD-M-03/EMG-01; S-030→OLD-M-02/EMG-04; S-031→OLD-M-01/EMG-03; S-033→OLD-M-01/EMG-03; S-035→OLD-M-02/EMG-04

### NEW-03 · 西桥捐赠站 · adult_m · hood.warm
- 来源/状态：`new` → `written_off`
- 依据：接新单 NEW-03（西桥捐赠站·adult_m·hood.warm）与新旧承诺合并评估：合并承诺 9 单（OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02, NEW-03）；共用应急衣 6 件（EMG-01, EMG-02, EMG-03, EMG-04, EMG-05, EMG-06），同一情景最多抵一单。覆盖 37/40 个情景（92.5%），达到门槛 90%，规则通过。未配齐情景：S-017, S-027, S-040。
- 未配齐情景（3）：S-017, S-027, S-040
- 合并承诺集（9 单）：OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02, NEW-03
- 应急抵单情景（每情景至多一单）：S-007→NEW-03/EMG-01; S-010→NEW-03/EMG-01; S-022→NEW-03/EMG-01; S-024→OLD-M-02/EMG-04; S-030→OLD-M-02/EMG-04; S-031→OLD-M-01/EMG-03; S-033→OLD-M-01/EMG-03; S-035→OLD-M-02/EMG-04
- **发衣依据**：提前发应急衣 EMG-01 给 NEW-03 并核销该单后的余下承诺：合并承诺 8 单（OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02）；共用应急衣 5 件（EMG-02, EMG-03, EMG-04, EMG-05, EMG-06），同一情景最多抵一单。覆盖 37/40 个情景（92.5%），达到门槛 90%，规则通过。未配齐情景：S-017, S-027, S-040。 已发出 EMG-01 并核销 NEW-03，应急库存余 5 件。

### NEW-04 · 市集捐赠站 · adult_l · hood.rain_shell
- 来源/状态：`new` → `rejected`
- 依据：接新单 NEW-04（市集捐赠站·adult_l·hood.rain_shell）与新旧承诺合并评估：合并承诺 10 单（OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02, NEW-03, NEW-04）；共用应急衣 6 件（EMG-01, EMG-02, EMG-03, EMG-04, EMG-05, EMG-06），同一情景最多抵一单。覆盖 33/40 个情景（82.5%），低于门槛 90%，规则不通过。未配齐情景：S-007, S-017, S-027, S-031, S-033, S-035, S-040。
- 未配齐情景（7）：S-007, S-017, S-027, S-031, S-033, S-035, S-040
- 合并承诺集（10 单）：OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02, NEW-03, NEW-04
- 应急抵单情景（每情景至多一单）：S-002→NEW-04/EMG-03; S-004→NEW-04/EMG-03; S-005→NEW-04/EMG-03; S-006→NEW-04/EMG-03; S-010→NEW-03/EMG-01; S-013→NEW-04/EMG-03; S-014→NEW-04/EMG-03; S-015→NEW-04/EMG-03; S-016→NEW-04/EMG-03; S-018→NEW-04/EMG-03; S-020→NEW-04/EMG-03; S-021→NEW-04/EMG-03; S-022→NEW-03/EMG-01; S-024→OLD-M-02/EMG-04; S-026→NEW-04/EMG-03; S-029→NEW-04/EMG-03; S-030→OLD-M-02/EMG-04; S-032→NEW-04/EMG-03; S-038→NEW-04/EMG-03

### NEW-05 · 西桥捐赠站 · child_s · hood.warm
- 来源/状态：`new` → `rejected`
- 依据：接新单 NEW-05（西桥捐赠站·child_s·hood.warm）与新旧承诺合并评估：合并承诺 10 单（OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02, NEW-03, NEW-05）；共用应急衣 6 件（EMG-01, EMG-02, EMG-03, EMG-04, EMG-05, EMG-06），同一情景最多抵一单。覆盖 35/40 个情景（87.5%），低于门槛 90%，规则不通过。未配齐情景：S-017, S-022, S-027, S-031, S-040。
- 未配齐情景（5）：S-017, S-022, S-027, S-031, S-040
- 合并承诺集（10 单）：OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02, NEW-03, NEW-05
- 应急抵单情景（每情景至多一单）：S-004→NEW-05/EMG-02; S-005→NEW-05/EMG-02; S-007→NEW-03/EMG-01; S-010→NEW-03/EMG-01; S-012→NEW-05/EMG-02; S-013→NEW-05/EMG-02; S-014→NEW-05/EMG-02; S-015→NEW-05/EMG-02; S-020→NEW-05/EMG-02; S-021→NEW-05/EMG-02; S-024→OLD-M-02/EMG-04; S-026→NEW-05/EMG-02; S-028→NEW-05/EMG-02; S-029→NEW-05/EMG-02; S-030→OLD-M-02/EMG-04; S-033→OLD-M-01/EMG-03; S-034→NEW-05/EMG-02; S-035→OLD-M-02/EMG-04; S-036→NEW-05/EMG-02

### NEW-06 · 市集捐赠站 · child_m · warm.washable
- 来源/状态：`new` → `rejected`
- 依据：接新单 NEW-06（市集捐赠站·child_m·warm.washable）与新旧承诺合并评估：合并承诺 10 单（OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02, NEW-03, NEW-06）；共用应急衣 6 件（EMG-01, EMG-02, EMG-03, EMG-04, EMG-05, EMG-06），同一情景最多抵一单。覆盖 17/40 个情景（42.5%），低于门槛 90%，规则不通过。未配齐情景：S-001, S-003, S-004, S-006, S-008, S-010, S-011, S-012, S-013, S-014, S-015, S-017, S-018, S-020, S-021, S-022, S-023, S-025, S-026, S-027, S-028, S-039, S-040。
- 未配齐情景（23）：S-001, S-003, S-004, S-006, S-008, S-010, S-011, S-012, S-013, S-014, S-015, S-017, S-018, S-020, S-021, S-022, S-023, S-025, S-026, S-027, S-028, S-039, S-040
- 合并承诺集（10 单）：OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02, NEW-03, NEW-06
- 应急抵单情景（每情景至多一单）：S-007→NEW-03/EMG-01; S-024→OLD-M-02/EMG-04; S-030→OLD-M-02/EMG-04; S-031→OLD-M-01/EMG-03; S-033→OLD-M-01/EMG-03; S-035→OLD-M-02/EMG-04

## 三、提前发应急衣物的闸门与执行

- 拦截尝试 `NEW-01` + `EMG-01`（键 `run-blocked-issue-NEW-01-EMG-01`）：HTTP 409 `issuance_gate_failed`；发后余下覆盖 35/40（87.5%，pass=False）。
  - 发衣闸门未过：核销 NEW-01 并扣出 EMG-01 后，余下承诺仅 35/40 情景可配齐（门槛 90%），本次发衣不执行、不扣库存、不记单。
  - 未扣库存=True；衣物仍可用=True；订单仍有效=True
- 成功发衣：`EMG-01` → `NEW-03`；扣库存=True，核销=True，发后应急余 5 件；闸门覆盖 37/40（92.5%，pass=True）。
  - 提前发应急衣 EMG-01 给 NEW-03 并核销该单后的余下承诺：合并承诺 8 单（OLD-W-01, OLD-W-02, OLD-W-03, OLD-M-01, OLD-M-02, OLD-M-03, NEW-01, NEW-02）；共用应急衣 5 件（EMG-02, EMG-03, EMG-04, EMG-05, EMG-06），同一情景最多抵一单。覆盖 37/40 个情景（92.5%），达到门槛 90%，规则通过。未配齐情景：S-017, S-027, S-040。 已发出 EMG-01 并核销 NEW-03，应急库存余 5 件。

## 四、重试幂等核对

- 接单重放 `NEW-01`（键 `run-accept-NEW-01`）：replayed=True，流水 6→6，无新增记单=True，余货 ['EMG-01', 'EMG-02', 'EMG-03', 'EMG-04', 'EMG-05', 'EMG-06']。
- 发衣重放 `NEW-03`（键 `run-issue-NEW-03-EMG-01`）：replayed=True，流水 8→8，无重复扣账=True；已发衣 ['EMG-01']，可用库存 5 件，订单状态 `written_off`。

## 五、联合分布估计与需求支持度

- 估计器：`empirical_joint_paired_shifts`；情景数 40，等权，配对方式：same_shift_id_pairs_two_station_manifests。
- 各站每班来货件数均值：west=39.475, market=34.8

各单需求在历班情景中的**本站常规来货单件支持度**（不含应急、不含其他单竞争）：

| 单号 | 站点 | 尺码 | 必需标签 | 常规支持情景 | 支持率 |
|---|---|---|---|---|---|
| OLD-W-01 | 西桥捐赠站 | adult_m | warm | 40/40 | 100.0% |
| OLD-W-02 | 西桥捐赠站 | adult_m | hood | 39/40 | 97.5% |
| OLD-W-03 | 西桥捐赠站 | adult_l | warm | 40/40 | 100.0% |
| OLD-M-01 | 市集捐赠站 | adult_l | rain_shell | 38/40 | 95.0% |
| OLD-M-02 | 市集捐赠站 | adult_s | washable | 36/40 | 90.0% |
| OLD-M-03 | 市集捐赠站 | adult_m | easy_zip | 40/40 | 100.0% |
| NEW-01 | 西桥捐赠站 | adult_m | easy_zip | 39/40 | 97.5% |
| NEW-02 | 市集捐赠站 | adult_m | washable | 40/40 | 100.0% |
| NEW-03 | 西桥捐赠站 | adult_m | hood.warm | 36/40 | 90.0% |
| NEW-04 | 市集捐赠站 | adult_l | hood.rain_shell | 21/40 | 52.5% |
| NEW-05 | 西桥捐赠站 | child_s | hood.warm | 23/40 | 57.5% |
| NEW-06 | 市集捐赠站 | child_m | warm.washable | 17/40 | 42.5% |

> 最终接单/发衣判定不是单看支持率：还要在每个联合情景内对全部承诺做一一匹配，并计入共用应急衣“同情景至多抵一单”的约束（见第二、三节逐情景证据）。

## 六、复现与校验

```bash
cd backend
python3 scripts/run_shift_commitment.py   # 重新生成 demo/shift_commitment/ 全部产物
python3 -m pytest tests/                   # 引擎/台账/HTTP/CLI 全部测试
```

HTTP 接口（完整服务前缀 `/api/shift-commitment`，写操作需 analyst）：
- `GET /readback`、`GET /orders/{order_id}/readback`：按单回读；
- `POST /orders/{order_id}/accept`（头 `Idempotency-Key`）：九成闸门接单；
- `POST /emergency-issues`（头 `Idempotency-Key`）：过闸发应急衣；
- `POST /evaluate` 只读试算；`GET /joint-distribution` 联合分布诊断。

