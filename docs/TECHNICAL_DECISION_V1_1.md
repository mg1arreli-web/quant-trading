# Quant Trading V1.1 — 审核后的实施决策

**日期：2026-07-10**  
**状态：历史决策记录；已被 [`SAFETY_CORE_V1_2_PLAN.md`](SAFETY_CORE_V1_2_PLAN.md) 取代**
**安全边界：本阶段永远只生成回测、研究计划、审批证据和 dry-run；不会提交 paper 或 real order。**

> V1.1 首轮实现证明了禁用下单路径、D-1 可见性和基础账本的方向，但后续对抗审查发现
> turnover 未接入、catalog 读取未复核 digest、universe 自引用、风险审批可伪造、SQLite
> 外键/事务不完整以及回测未强制 XNYS 连续性。V1.2 以内容寻址的 `ResearchPlan →
> ApprovalRecord → DryRunBundle` 取代 V1.1 的单一 plan/status 模型。以下内容仅保留为决策历史。

本文件逐项审核 `quant-trading-technical-decision-and-implementation-blueprint-2026-07-10.md`，将原则性方案压缩成今天可安全落地的 V1.1。除非明确写作“保留”，其余原方案不进入当前代码。

## 1. 逐项审核结果

| 原方案条目 | 结论 | V1.1 修改 / 理由 |
|---|---|---|
| 不立即整体迁移到大型框架 | **保留** | 现有最严重问题是时间泄漏和危险执行默认值；换框架不会自动修复。|
| Python 3.11 | **修改为 Python 3.12** | 当前可用、已验证的隔离运行时是 Python 3.12.13；LEAN 不在 V1.1 路径。未来若采用 LEAN，单独建立 Python 3.11 adapter 环境，避免现在为假设性需求降级。|
| `uv` + lockfile | **保留但不阻塞** | 先用当前 venv 构建；若免费安装 `uv` 成功，创建 `uv.lock`。功能和测试不依赖工具安装成功。|
| Pydantic v2 | **保留** | 用于不可绕过的 `paper_only`、日期、限额、路径和密钥设置验证。|
| Parquet + DuckDB | **保留，先实现最小 catalog** | V1.1 使用本地 CSV fixture / DataFrame 读取并实现 catalog 元数据；生产数据下载、企业行为和完整数据湖延期。|
| SQLite + SQLAlchemy + Alembic | **简化为 sqlite3 + schema version** | 单进程 paper/dry-run 阶段不值得引入 ORM 和迁移框架；保留表、唯一约束和事务，不牺牲正确性。|
| `exchange-calendars` | **保留** | 交易日边界不能手算；作为依赖安装并在回测 / CLI 中使用。|
| APScheduler + launchd | **延期** | 在没有可靠数据、账本和 dry-run 前自动调度只会自动化错误；V1.1 只提供显式 CLI。|
| JSON 日志 / 日报 | **简化为结构化 JSONL 审计事件** | 先保证每个计划和风险决定可审计；可读日报在下一阶段生成。|
| 禁止 Lumibot | **保留** | 当前 GPL-3.0 许可不适合作为项目核心依赖。|
| 暂不采用 LEAN CLI / 云 | **保留** | 当前无需为平台或数据付费；本机也没有 Docker/.NET。|
| 暂不采用 Qlib / VectorBT / Nautilus / Freqtrade | **保留** | 当前目标是正确的日频系统基础，不是新增研究工具或多资产复杂度。|
| 正式 MIT LICENSE | **保留** | 与现有 README 的“Intended as MIT”一致，补齐缺失法律文件。|
| 账本取代 JSON state | **保留** | SQLite 是订单、计划、风险事件和运行 lease 的唯一可审计状态源。|
| 所有关键失败 fail-closed | **保留并优先实现** | 账户、价格、持仓、计划、数据质量缺失均不能产生可执行订单。|
| `D-1 close → D open` 时间语义 | **保留并优先实现** | 反前视是本次重构的首要验证条件。|
| client order id / broker 对账 | **保留为接口与账本契约** | V1.1 不提交订单，但会生成确定性 id、记录意图、为后续 adapter 测试准备。|
| Alpaca paper execution | **延期为 dry-run adapter** | 先验证本地计划与风险；没有 API key 也必须完整测试。|
| V1 用等权真实 paper 验证 | **修改为等权 dry-run benchmark** | 没有通过完整 replay / 账本验证前，不改变任何 paper 账户。|
| `momentum_v1_shadow` | **保留但只产生日级分数 / 计划** | 不进入任何订单接口；仅作为反前视回测样本。|
| 20% 单标的 / 60% gross / 20% turnover | **保留为版本化安全上限** | 初始持仓的换手由明确的 bootstrap 规则处理；V1.1 dry-run 不伪造 broker 持仓。|
| 期权、财报文本、HMM、LLM | **冻结** | 没有可回放的点时数据或独立研究，不进入 V1.1。|
| Alpaca IEX / SEC 真实下载 | **拆分** | 已实现仅凭显式 market-data key 才运行的 Alpaca 只读日线 reader；SEC、企业行为和任何自动化抓取继续延期。|
| 本地 launchd / caffeinate | **延期** | 运维自动化是最后一步，不是第一步。|
| 安全与密钥扫描 | **保留，先做本地规则** | `.env` 保持忽略，配置不接受 live，测试使用 dummy key；CI secret scan 可随后补。|

## 2. V1.1 必须交付的最小闭环

1. 形式化 MIT license、Python 项目元数据与可复现测试环境；
2. 强类型 `Settings`，硬编码禁止 live endpoint / order submission；
3. 领域对象：`FactorSnapshot`、`ExecutionPlan`、`OrderIntent`、`RiskEvent`；
4. SQLite 账本：schema version、运行 lease、计划、风险事件、订单意图，含唯一约束；
5. 数据时间验证：`available_at <= decision_ts`；任何未来数据导致异常；
6. 正确的日频回测：只用 D-1 及以前数据，在 D open 模拟成交；无 `bfill`；
7. 等权基准和动量 shadow 信号；
8. 风险闸门：数据完整性、权重、总暴露、换手、paper-only、dry-run；
9. Alpaca adapter 的 dry-run：生成 deterministic client order id，永远不调用 `submit_order`；
10. CLI：`backtest`、`plan`、`dry-run`、`ledger`；
11. 单元与回放测试覆盖所有上述安全性质。

## 3. 明确不在 V1.1 范围的事项

- 真实或 paper 订单提交；
- 自动调度、launchd、Docker、云、VPS；
- SEC、企业行为与自动化生产数据抓取（只允许显式凭证触发的只读 Alpaca historical reader）；
- 宏观 HMM、NLP、期权、pairs、Kelly、Markowitz、LLM；
- 任何收益、alpha 或真实执行质量声明。

## 4. 通过条件

只有满足以下证据，V1.1 才算完成：

- `ruff check .`、`mypy src`、`pytest` 全部通过；
- 没有配置可以让代码在 V1.1 中调用任何 order submission；
- 回放测试证明未来数据不会进入 D 日计划；
- 同一 fixture / config / strategy version 重放，计划和 client id 完全相同；
- 任一数据、账户或风险异常生成 `NO_TRADE` / blocked plan，而非兜底值；
- 源仓库历史路径在新路径运行前不被删除。

## 5. 后续推进顺序

完成 V1.1 后，下一阶段是：使用现有只读 Alpaca historical reader 生成版本化 replay 数据集，仍保持 dry-run，再实现 paper-account snapshot 对账；只有连续对账和回放通过后，才讨论 paper order submission。所有涉及付费数据、云服务或真实资金的事均保持单独审批。

## 6. 实施状态（2026-07-10）

以下内容已经在分支 `codex/safety-core-v1` 落地：

- Python 3.12 + `uv.lock` 可复现环境、MIT `LICENSE`、Python 3.12 CI 与安全容器定义；
- `src/quant_trading` 安全核心：强类型设置、SQLite ledger、run lease、immutable plan/factor snapshot、风险事件、deterministic client id；
- validated Parquet catalog + read-only Alpaca IEX adjusted daily-bar reader；
- `D-1` 信息到 `D open` 成交的事件回测，含显式滑点和佣金；
- 等权 benchmark、动量 shadow、warm-up cash 处理；
- `quant backtest`、`quant ingest`、`quant plan`、`quant dry-run`、`quant ledger` CLI；
- legacy `main.py`、`live_trader.py`、`daemon.py` 和 legacy broker submission 全部显式禁用；
- synthetic fixture、反前视、数据可用时点、账本幂等、成本、风险、无订单提交、读数据 adapter 等测试。

尚未且不会在本阶段执行：任何 paper/real order submission、自动 scheduler、真实资金、付费数据/云服务。`ingest` 仅在显式提供 Alpaca **market-data** key 时读取历史 bars，且不导入 trading client。
