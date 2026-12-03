# 公共菜园农具接力借用接口与数据说明

社区菜园轮值管理员查询公共菜园农具接力借用单时，使用 `POST /api/pair-borrow`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "借 菜园小锄",
  "facts": {
    "tool_types": [
      "hoe",
      "rake"
    ],
    "material": "soil",
    "start": 1796177100,
    "end": 1796181300,
    "station": "north",
    "walk_penalty": 15,
    "borrower": "gardener-a"
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/pair-borrow/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `tool_types` | 字符串数组 | `["hoe", "rake"]` |
| `material` | 字符串 | `"soil"` |
| `start` | 整数 | `1796177100` |
| `end` | 整数 | `1796181300` |
| `station` | 字符串 | `"north"` |
| `walk_penalty` | 整数 | `15` |
| `borrower` | 字符串 | `"gardener-a"` |

查询也接受 ` 工作材质=值`，可直接提供 `material`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `handoff_capacity` 展示本版业务目录。运行状态的 `traffic.return_schedule` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 回滚后的接力复查与原单号重试

`rollback` 生成新的版号并把清单内容恢复到 `target` 旧版；持续撤回标记与缩小后的授权范围跨回滚保留。回滚后再调用 `POST /api/pair-borrow` 复查可借时段时：

- 新报价一律按**当前发布版**（回滚后的版号，内容来自目标旧版）的 `cleaning_min` 裁决清理时长，行内 `edition` 为本次排位所用版号、`details.listing_revision` 为恢复后的对象修订号。
- 此前在新版下**已签发的回执即持久借单**：其每一行的 `details.opens` 至 `details.clean_until`（含签发版的清理尾巴）作为全园共享的交接占用，继续参与后续裁决的容量扫描。新报价必须避让这段保护区间；因此同一把锄头两版清理时长不同时，既不会照搬新版多留而挤掉后续单，也不会按旧版短清理压到新版借单的清理结束之前。占用按物理农具全局生效，与调用身份无关；当前请求自身名下的原单不重复遮挡自己的排位。
- 用**原请求键**重试且该键已发回执的版号与当前版不同（典型即回滚后）时，服务不重写 `served_requests` 中的已发回执，而是返回对账回执：顶层仍是当前版重新排位的结果；`retry`（及同义的 `replay`）块给出 `ranking_edition`（本次排位用版）、`order_edition`（原单签发用版）、`receipt_preserved: true`、`overwritten: false` 与逐字保留的 `original_receipt`；顶层另附 `ranking_edition`、`order_edition`、`provenance`，重试各行带 `ranking_edition` 以及能对应上原单时的 `order_edition`、`order_revision`。
- 同一版号内的同键重试保持既有幂等/授权刷新语义；请求键相同但输入摘要不同仍返回 `REQUEST_ID_CONFLICT`。
- 仍处 `block`（报修停借）状态的农具，其停用事件跨对象修订与回滚继续生效，回滚后仍在可见性检验处被剔除，不进入倒排集合、多路召回与排位；`GET /api/state` 的 `traffic` 只汇总实际落账的回执，重试留痕不新增回执计数。

`python3 -m toolturn demo` 的输出在四个既有阶段之外额外给出 `rollback_turnover`，用独立临时台账完整重放「旧版 12 分钟 → 新版 30 分钟借单 → 报修 block → 回滚 → 新单号复查避让 → 原单号重试双版标注且回执不覆盖」。

## 检索与响应

本服务使用 `按字段加权的 BM25F` 文本检索和 `anchor` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
