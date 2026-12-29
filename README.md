# ShopMind 智能电商客服系统

## 打开聊天页面

浏览器访问 [听澜耳机服务中心](http://127.0.0.1:5173)，选择登录，输入本机项目 .env 中 SHOP_TOKEN_A 等号右侧的值。不要包含 Bearer 前缀。当前标签页刷新会恢复会话，退出登录会移除令牌。后端文档位于 [Swagger](http://127.0.0.1:8010/docs)。[演示与代码导读](DEMO.md) 包含架构图、三条演示路线、失败分析和测试口径。

本地重新启动时，先确认下文的 MySQL、Ollama 和虚拟机服务正在运行。在项目根目录分别打开两个 PowerShell 终端。

```powershell
# 终端一，模型已经下载到 models 时可启用离线模式
$env:HF_HUB_OFFLINE="1"
$env:OMP_NUM_THREADS="5"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

```powershell
# 终端二，前端已安装依赖时可以直接执行 dev
Set-Location frontend
npm.cmd run dev
```

### 启动预热和显卡重排序

FastAPI 启动后默认在后台并行预热 Ollama、BGE-M3 和重排序模型。访问 [预热状态](http://127.0.0.1:8010/health/models) 查看最近一次预热结果和当前精排设备。三项都为 `ready` 后再测首字和检索耗时。预热期间可以使用订单、物流等直接查询，需要模型的请求仍可能等待。建议本机只启一个后端进程，多个 worker 会分别占用显存。

- `SHOP_WARMUP=0` 关闭预热和续期。普通聊天与预热共用 `SHOP_KEEP_ALIVE=30m`。本机设置 `SHOP_CHAT_REFRESH_SECONDS=1200`，后端运行期间每 20 分钟向本机 Ollama 发送固定问候、最多生成 1 个 token。设置为 0 可关闭续期，空闲超过驻留时间后可能再次冷启动。后端退出后不再续期。
- `BGE_DEVICE=cpu` 控制向量模型。精排单独使用 `BGE_RERANKER_DEVICE=directml` 或 `cpu`。Windows 显卡编号由 `BGE_DML_DEVICE_ID` 指定。本机测试 RTX 4050 为 1，其他电脑需核对设备编号。显卡不可用、模型文件过期或输出异常时，本进程会切回 CPU，修复后重启后端即可重试。
- `/health/models` 中的 `warmup` 只记录预热结果，`reranker_device` 表示实际使用的引擎。检查接口本身不会加载模型。

Windows x64 的 DirectML 可选安装步骤如下。先安装下文的基础依赖并准备本地 BGE-Reranker-v2-M3，再在激活的项目环境里运行。导出只需一次，生成的半精度文件在 `models/shopmind-dml`，不会修改原始权重。更换原始权重或分词器后，停止后端并重新导出。

```powershell
python -m pip install -r requirements-directml.txt
python -m app.rag.export_dml
```

### 新环境从头复现

1. Windows 上使用 Python 3.12、Node.js 24、MySQL 8 和 Ollama。准备独立的 UTF-8 开发库 shopmind_dev，在该库内授予应用账号建表、查询和写入权限。复制 .env.example 为 .env，填写实际数据库连接、Milvus 地址和三个不同的随机长令牌。可用 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 分别生成。已有 .env 时保留原配置。
2. 虚拟机内已有 Docker 容器时，先运行 `docker start milvus-etcd milvus-minio`，健康后执行 `docker start milvus-standalone`。核对 9091/healthz 和 19530，设置 MILVUS_URI。无需在 Linux 虚拟机安装前端或 Context7。
3. 本地准备 qwen3.5:4b，确认 Ollama 在 11434 可用。将两个模型目录放到 models，或清空 .env 中的 BGE 路径并允许首次加载从模型仓库下载。首发前勿在缺少模型时启用离线模式。
4. 在项目根目录运行下方命令。requirements.lock 为本次 Windows 环境锁文件，其他平台先核对 CPU 版 Torch 与本机的兼容性，可使用 requirements.txt。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m app.database.seed
.\.venv\Scripts\python.exe -m app.rag.ingest --publish
Push-Location frontend
npm.cmd ci
npm.cmd run build
Pop-Location
```

### 售后接口与数据边界

- GET /conversations 获取本人最近创建的 50 个会话。消息分页见下文。
- 在聊天中发送“退货”获得 return_options，可办理项才能调用 POST /conversations/{conversation_id}/returns/preview。请求体示例为 `{"order_id":"A1002","sku_id":"S-WHITE","reason":"颜色不合适","intact":true,"complete":true}`。按订单商品整行办理，不支持拆分数量。未确认完好或齐全时只能预览人工工单。
- POST /conversations/{conversation_id}/actions 接收 `{"action_id":"预览中实际返回的UUID","confirm":true}`。使用 false 取消未提交的预览。提交前新问题、换单和超时会使旧卡失效。确认后回放同一编号可取回回执。已提交申请的撤销、客服处理台和真实退款不在当前演示范围内。
- Vue 仅允许本机 5173 两个来源，使用 Authorization 请求头。服务端以认证用户和会话读取确认内容，用户消息和模型工具均不能替代按钮提交。业务记录在 support_cases，历史在 messages 和 chat_turns。演示令牌不适合公开部署。

### 超时和停止生成

普通请求限时 30 秒。聊天请求从发出到收到流式结束事件限时 240 秒，后端生成阶段限时 210 秒。生成时点击输入框右侧的方块可停止本轮请求。页面会移除未完成的回答，输入框为空时恢复原问题，已有新草稿时保留草稿。若断流或超时，点击聊天提示中的“重试”可沿用原请求编号。售后提交结果不明时，重试会先读取历史记录。

### 回归和对照实验

在项目根目录已激活的虚拟环境中执行。先运行前三条，模型评测建议单独执行。live 需要已启动的后端，将在 demo-a 下创建会话但不会提交售后单。

```powershell
python -m unittest discover -s tests/unit
python -m unittest discover -s tests/integration
node --test frontend/tests/client.test.js
python -m app.evaluation.agent_eval
python -m app.evaluation.rag_eval --compare
python -m app.evaluation.audit
python -m app.evaluation.live
```

## 命令行与 API 参考

单轮客服入口是 `app/agent/customer_agent.py`。LangChain 调用本机 Ollama 的 qwen3.5:4b，按问题查询 MySQL 或 Milvus。商品知识通过原生 BM25、BGE-M3、RRF 和 BGE-Reranker-v2-m3 检索。

## 多轮聊天与流式演示

在 D 盘项目目录运行，需先启动 MySQL、Ollama 和虚拟机 Milvus，准备好演示数据与知识库。首次配置见下方的建表、模型与知识库说明。服务启动时创建缺失的表，包括 chat_turns。

本机 .env 已为 demo-a、demo-b、demo-empty 分别配置 SHOP_TOKEN_A、SHOP_TOKEN_B、SHOP_TOKEN_EMPTY。新环境为每个账号单独生成随机长令牌，切勿提交或共享。缺失或重复的令牌无法登录。此方案仅用于本地演示。

```powershell
Set-Location D:\shop-mind
$env:HF_HUB_OFFLINE = "1"
$env:OMP_NUM_THREADS = "6"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

服务运行后，在另一个项目终端执行 ` .\.venv\Scripts\python.exe -X utf8 -m app.chat_demo`。脚本使用 demo-a 新建会话，依次推荐耳机、追问第二款续航、查询昨天的发货情况，最后读取历史。昨天按北京时间计算，演示库订单日期固定，隔天结果可能变化。

打开 [接口文档](http://127.0.0.1:8010/docs)，在 Authorize 填入一个令牌即可手动调用。HTTP 客户端使用 `Authorization: Bearer <令牌>`，账号由后端绑定。

| 路径 | 用法 |
|---|---|
| POST /conversations | 无请求体，返回 conversation_id |
| POST /conversations/{conversation_id}/chat | JSON 示例 `{"message":"第二款续航多久"}`，可附带 UUID 格式的 request_id |
| GET /conversations/{conversation_id}/messages?after=0&limit=50 | 按消息 ID 升序读取，下一页用 next_after，单页最多 100 条 |

聊天返回 text/event-stream。每个事件含 event 行、JSON data 行及空行。用 fetch 流式读取 POST 响应。start 返回 request_id 和 replay，status 表示工具调用，products、source、orders、logistics 分别展示商品、检索首位来源、订单与物流。拼接 delta.text 显示正文。只有 done.status 为 ok 时才确认该轮成功。收到 error 和失败状态时刷新历史，避免展示未提交的半条消息。

客户端可为每轮生成 UUID。网络重试沿用同一编号和正文，已完成的请求会回放，连续文本增量合并。编号复用到不同正文返回 409。并发写同一会话时，过期回答返回 conflict。未认证返回 401，会话不存在或属于其他账号均返回 404。

MySQL 在同一事务中保存问答、事件、会话状态和用户明确指定的偏好变更。模型按当前话题读取最近三轮，每条最多 400 字符。更早的同话题信息通过结构化状态和摘要补充。商品和订单之间切换会清除旧话题的选择状态。退出选择不会撤销已经提交的申请。

### 聊天中的偏好与摘要

| 输入示例 | 效果 |
|---|---|
| 记住我的预算是300元，喜欢白色，平时地铁通勤 | 在当前账号下保存指定偏好，后续会话的商品推荐会参考 |
| 查看我的偏好 | 显示当前账号保存的偏好 |
| 更新我的偏好，预算500元 | 只更新本次指定的字段 |
| 按我的偏好推荐耳机 | 查有货款，按预算筛选，颜色和部分功能用于排序 |
| 清除我的偏好 | 删除长期偏好，不删除聊天历史和会话摘要 |
| 会话摘要 | 汇总本会话问过的商品、订单、政策和售后操作，不读取其他会话 |

偏好是可选的。仅识别正整数预算、黑色或白色、通勤等常见场景及主动降噪、通话降噪、长续航等功能。订单号、地址、电话和原始聊天文本不会存入偏好表。聊天原文仍按历史记录保存。本轮明确预算优先于已保存预算，单次询价不会修改长期偏好。服务启动时通过现有建表流程创建 user_preferences。

### 常见查询的响应路径

明确预算的推荐、指定型号的库存价格、订单和物流查询可直接读取业务库。明确型号的常见参数与退货期限、商品状态从 Milvus 已发布的唯一匹配章节读取，附来源。章节缓存以集合快照、型号和标题为键，发布切换后读取新版本。未唯一匹配时继续检索。复杂请求保留 Agent 路径。退货咨询、否定、申请分开处理，确认提交仍须使用操作卡。

## 本机单轮客服

在 D 盘项目根目录执行。命令行仅用于开发，默认账号 demo-a；可选 demo-b、demo-empty。每次调用都是新会话。

```powershell
.\.venv\Scripts\python.exe -m app.agent.customer_agent "300元以内有货的耳机有哪些？"
.\.venv\Scripts\python.exe -m app.agent.customer_agent "订单 A1001 的两个包裹到哪了？"
.\.venv\Scripts\python.exe -m app.agent.customer_agent "听澜 Air S 开启主动降噪后单次续航多久？"
.\.venv\Scripts\python.exe -m app.agent.customer_agent --demo demo-b "查看订单 B2001"
```

开发库使用现有 MySQL 程序和独立目录 `.runtime/mysql`，仅监听 127.0.0.1:13306。进程已手动启动。电脑重启后若实例未运行，在本机执行下列第一条命令。第二条命令用于建表及补齐演示数据。

```powershell
Start-Process -WindowStyle Hidden -FilePath 'D:\Mysql8.0 server\bin\mysqld.exe' -ArgumentList '--defaults-file=D:\shop-mind\.runtime\mysql\my.ini'
.\.venv\Scripts\python.exe -m app.database.seed
```

数据库配置取自 .env 的 SHOP_DB_HOST、SHOP_DB_PORT、SHOP_DB_NAME、SHOP_DB_USER 和 SHOP_DB_PASSWORD。SHOP_CHAT_MODEL、SHOP_OLLAMA_URL 可覆盖本机模型与地址。订单、物流工具通过后端绑定的 authenticated_user_id 限定查询范围。

## 本机运行与复测

在 D 盘项目根目录打开 PowerShell。项目已安装独立 Python 3.12 环境，模型来自 ModelScope 的 BAAI/bge-m3 和 BAAI/bge-reranker-v2-m3。本机使用 CPU 向量化和 DirectML 显卡重排序。Milvus 运行在虚拟机中。

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:OMP_NUM_THREADS = "6"
.\.venv\Scripts\python.exe -m app.evaluation.rag_eval
```

评测读取已发布的 shop_catalog 快照。报告 `reports/knowledge_dev.json` 保存候选主键、精排结果、来源、知识块正文、分数与各阶段毫秒数。8 道有标注来源的问题参与排名，商品题使用已标注的商品 ID 过滤。另 2 道追问题仅记录检索结果。首次预热耗时单列。

在 `app/config.py` 统一加载根目录 .env，系统环境变量优先。MILVUS_URI、MILVUS_TOKEN 设置数据库连接，BGE_MODEL_PATH 和 BGE_RERANKER_PATH 指向两个本地目录，BGE_DEVICE 可选，SHOP_CATALOG 指定发布与评测别名。切换向量模型时请使用新别名重新发布。模型权重、环境和凭据已加入忽略列表。

遇到 ModuleNotFoundError 时检查当前解释器与 requirements.txt。遇到 Milvus 连接失败时检查虚拟机及服务地址。模型加载失败时检查对应模型目录的权重、分词文件和设备配置。

## 导入电商知识库

样本为虚构店铺资料。项目根目录执行 `python -m app.rag.ingest`，无需数据库或模型即可检查来源与分块。默认读取 data 下的 products、policies 和 faq 三个目录。预期输出 8 个商品章节、4 条现行政策和 6 个常见问答。10 道开发题见 `tests/fixtures/knowledge_dev.json`，其中 2 道需要追问。

- Markdown 文件用两行 `---` 包住 JSON 元数据，一级标题为文档名。LangChain 的 MarkdownHeaderTextSplitter 按二级标题划分章节、条款或问题，三级标题留在正文中。
- 商品章节通过 RecursiveCharacterTextSplitter 递归切分，默认上限 360 字符、目标重叠 50 字符，优先按段落和中文标点切分。重叠仅发生在同一章节内。自定义长度小于或等于重叠量时关闭重叠。
- 每个 FAQ 问答和每条售后政策都保留为一个知识块。超出数据库字段上限时导入会提示对应来源。Markdown 与 JSON 由项目直接读取，MinerU 预留给后续的 PDF 与复杂表格解析。
- JSON 使用 title 和 items。FAQ 使用 question、answer 字段，商品和政策使用 heading、content 字段。
- 每份文件都要填写 doc_id、正整数 version 和布尔值 active。商品还要填写 product_id。相同类型和 doc_id 以最高版本为准。下架时保留最高版本并将 active 设为 false，防止旧版重新生效。
- 主键格式为 类型:文档ID:v版本:标题摘要:分段序号。来源为相对路径加章节名。章节重排不改变主键。

完成下方环境准备后，执行 `python -m app.rag.ingest --publish`。首次发布会加载真实 BGE-M3。按内容摘要创建快照，核对写入数量后切换读取别名 `shop_catalog`。相同资料重复发布复用当前快照。新快照包含完整有效资料，删除段落后重新发布即可。历史集合保留用于回退，可能占用额外空间。

发布成功后，在已连接的 Python 会话中使用 `Retriever(client, "shop_catalog").search("打开降噪能听多久", product_id="AIR-S")`。该别名仅供查询，后续更新通过发布命令完成。

## 连接虚拟机中的 Milvus

在项目根目录用 Python 3.12 虚拟环境执行以下 PowerShell 命令。当前联调环境使用 Milvus 3.0.8 和 PyMilvus 3.0.7。将占位地址改为虚拟机对 Windows 开放的地址，启用认证时通过环境变量 MILVUS_TOKEN 提供凭据。

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests/unit -v
$env:MILVUS_URI = "http://虚拟机IP:19530"
python -m unittest discover -s tests/integration -v
```

联调测试使用临时集合与固定向量，结束时清理测试集合。实际检索首次使用时需要下载两个 BGE 模型。以下代码在新建的示例集合写入一条商品资料。

```python
from app.database.milvus import connect
from app.rag.retriever import Chunk, Retriever

client = connect()
try:
    retriever = Retriever(client, "shop_demo")
    retriever.upsert([Chunk("demo_1", "支持主动降噪", "product", "A", title="示例耳机")])
    print(retriever.search("支持降噪吗", product_id="A"))
finally:
    client.close()
```

| 路径 | 用途 |
| --- | --- |
| app/api | 聊天、商品、订单及知识库接口 |
| app/agent | LangChain 客服编排、提示词和工具定义 |
| app/rag | 分块、混合检索、融合排序和精排 |
| app/memory | MySQL 会话状态、用户偏好与近期消息 |
| app/services | 商品、订单、物流、退货和人工工单业务 |
| app/database | MySQL 与 Milvus 数据访问 |
| app/evaluation | 检索与客服任务评测 |
| data | 商品资料、售后政策、常见问答与脱敏历史案例 |
| frontend/src | Vue 页面、组件与接口调用 |
| tests | 单元测试与集成测试 |

## 开发入口

知识检索工具位于 `app/agent/tools/knowledge_tools.py`，业务工具注册在 `app/agent/tools/readonly.py`。多轮聊天入口为 `app/api/chat.py`，流式事件转换位于 `app/agent/streaming.py`。

价格、库存和订单状态由业务服务实时读取。退货与人工工单通过聊天页面操作，单轮命令行仅提供只读工具。
