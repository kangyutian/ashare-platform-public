# A 股全球智能投研平台后端

第一批后端骨架提供：

- PostgreSQL 初始数据模型。
- 官方全球 RSS、配置的 X 账号、国内市场快讯和重大公告采集。
- 跨来源事件聚合与可追溯证据集合。
- DeepSeek 模型健康检查、影响分析客户端、严格结构化输出和调用审计。
- 全球事件、影响链、个股情报、每日候选和模拟复盘 API。
- 可审计事件驱动候选评分、每日冻结和五日模拟组合。
- 可由 systemd timer 调度的任务入口。

## 本地运行

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
PYTHONPATH=backend .venv/bin/python -m app.tasks migrate
PYTHONPATH=backend .venv/bin/python -m app.tasks collect-information
PYTHONPATH=backend .venv/bin/python -m app.tasks run-information-cycle
PYTHONPATH=backend .venv/bin/python -m app.tasks analyze-global
PYTHONPATH=backend .venv/bin/python -m app.tasks check-deepseek
PYTHONPATH=backend .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8789
```

没有配置 DeepSeek Key 时，真实全球信息仍会持续采集、聚合，并保持“待 AI 分析”状态。密钥只能直接写入服务器受限配置文件，不得进入仓库或聊天记录。

服务器部署后使用以下交互式命令安全配置 DeepSeek Key，输入内容不会显示：

```bash
sudo /usr/local/sbin/ashare-configure-deepseek-key
```

## 已实现接口

- `GET /api/v1/global-information`：原始全球信息与事件归属。
- `GET /api/v1/global-events`：聚合后的全球事件。
- `GET /api/v1/global-events/{event_id}/impact`：对华与 A 股影响链、证据和失效条件。
- `GET /api/v1/global-market/snapshot`：全球指数、商品和汇率快照。
- `GET /api/v1/securities/search`：A 股证券与行业搜索。
- `GET /api/v1/sectors/catalog`：A 股行业目录。
- `GET /api/v1/sectors/market`：实时板块表现。
- `GET /api/v1/sectors/{sector_code}/stocks`：实时板块成分股。
- `GET /api/v1/stocks/{code}/intelligence`：公司、行业、盘面、财务、新闻公告和全球事件影响。
- `POST /api/v1/stocks/{code}/outlook-analysis`：用户打开个股详情时，按需调用 DeepSeek，且只使用全球市场、股票基础信息和价格走势判断未来五个交易日方向。
- `GET /api/v1/daily-brief`：每日冻结候选、核心全球趋势和模拟摘要。
- `GET /api/v1/candidates`：最新冻结候选及评分拆解。
- `GET /api/v1/simulation/performance`：模拟组合、持仓和估值历史。
- `GET /api/v1/system/health`、`/source-coverage`、`/jobs`、`/ai-runs`：系统健康与审计。

## 已实现任务

- `collect-information`：采集全球与中国信息并执行事件聚合。
- `collect-global`：兼容旧调度入口，行为与 `collect-information` 相同。
- `collect-incremental-cycle`：轮询全部来源，只写入新增内容，更新全球行情，执行七天清理并聚类全部新增文档。
- `run-information-cycle`：手动串行执行增量采集周期和全部待分析队列。
- `collect-global-market`：采集跨市场快照。
- `cleanup-information`：立即执行七天信息保留清理，供运维验证使用。
- `filter-pending-information`：按来源栏目与内容价值重新筛选待分析积压，归档低价值事件。
- `sync-a-share-master`：同步 A 股证券主表与行业关系。
- `analyze-global`：调用 DeepSeek 分析全球事件对中国与 A 股的影响。
- `analyze-all-global`：持续分批调用 DeepSeek，直至待分析队列清空或遇到模型、余额等真实阻断。
- `check-deepseek`：校验配置模型是否可用。
- `generate-candidates`：生成并冻结每日候选排序。
- `open-simulation`：建立当日独立等权模拟组合。
- `update-simulation`：更新持仓和组合净值，并在五个交易日后冻结结果。

## 全球与中国信息处理规则

- 每日 `00:00`、`08:30`、`12:00`、`18:00` 轮询全部已启用来源；内容哈希和 X 游标确保只写入新增内容。
- 采集数量较旧策略减少 50%；国内外新闻先按来源栏目、内容重要性、A 股关联和行情噪声评分，保留的新增内容才进入事件分析。新闻密集轮次继续保留原抓取候选池，但仅分析排名最高的约 70% 配额。
- 国内快讯附带的相关股票只作为待验证线索；重大公告按标题规则过滤后才进入事件分析。
- X 账号使用官方 X API v2，按 `since_id` 游标增量采集；需要在服务器配置 `X_BEARER_TOKEN` 与逗号分隔的 `X_ACCOUNTS`。
- 每次增量采集五分钟后启动独立分析服务，按每批 20 条持续调用 `deepseek-v4-flash`，直至高价值待分析队列清空或遇到模型不可用等真实阻断；长时间分析不会阻塞下一次采集。
- 分析完成后保存简体中文事件标题和摘要；原始文档与原始链接保持不变。
- 首次输出过长或结构校验失败时自动使用精简模式重试；中断超过五分钟的运行记录会自动恢复。
- 业务页面只展示已完成影响分析的事件，未完成队列仅在系统健康页监控。
- 新闻、原始文档、事件、AI 审计、任务日志和全球行情快照保留七天；证券、候选、模拟交易和绩效数据不受该清理规则影响。
- 来源反复返回的七天前旧内容会在入库前直接跳过。

服务器上使用以下交互式命令配置 X 账号和 Bearer Token：

```bash
sudo /usr/local/sbin/ashare-configure-x-source
```
