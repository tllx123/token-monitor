# Token Prism · 本地 AI Token 用量透镜

**Token Prism** 是一款纯本地离线运行的 Windows 桌面 AI Token 用量统计与费用分析工具（基于 Python + PyWebView + ECharts），采用 **Liquid Glass（液态玻璃）浅色 / 暗色双主题**设计。它可以自动扫描本机主流 AI 编程助手的本地日志与数据库，按日、周、月及自定义区间精准统计 Token 消耗、缓存命中率、估算费用，并支持下钻查看单次会话中**每一个提问的模型与 Token 消耗**。

---

## 核心功能

### 1. 多 AI 客户端自动扫描与增量缓存
- **开箱即用**：自动识别当前 Windows 用户目录（`%USERPROFILE%`）下的本机 AI 客户端日志与数据库，**零配置即可统计**。
- **已支持数据源**：
  - **Antigravity**：合并解析 `transcript.jsonl` 与会话 SQLite Protobuf 元数据（自动还原缺失模型名与迁移前旧会话，兼容主目录与旧版 `antigravity-ide`）
  - **WorkBuddy** / **CodeBuddy**：自动解析会话 JSONL 并按请求/消息/步骤严格去重，防止双写重复计费
  - **Claude Code**：解析本地会话 JSONL 并按消息定稿去重
  - **OpenAI Codex**：解析会话 JSONL 与 `codex_session_usage.sqlite`，精确拆分缓存命中与新增输入
  - **OpenCode**：只读解析 `opencode.db`（排除报错未成功请求）
  - **Gemini CLI**：解析 `.gemini/tmp` 会话记录
- **自定义目录扩展**：可在界面右上角「**数据源**」中开关数据源，或追加自定义盘符扫描路径。
- **毫秒级增量缓存**：本地使用 SQLite 增量索引文件修改时间与大小，初次扫描后日常切换与增量同步仅需数百毫秒。

### 2. 灵活的时间维度与多维筛选
- **快捷时间预设**：`本周`、`上周`、`近7天`、`本月`、`上月`、`近30天`、`今年全部`、`全量`
- **自定义区间**：支持任意起止日期筛选（统一按北京时间 `UTC+8` 归属日/周/月）
- **趋势粒度**：支持按**天 / 周 / 月**动态聚合，切换区间时带 Liquid Glass 流光加载状态与防并发竞态保护
- **软件 / 模型联动**：支持顶部软件胶囊多选筛选，也可直接点击图表扇区或条形图下钻过滤

### 3. 6 项核心指标 + 5 组交互图表
- **核心 KPI 概览**：总 Token 消耗、新增输入（Uncached）、缓存读取与命中率、输出 Token（含思考链）、调用次数与活跃会话数、估算总费用
- **可视化图表（全离线 ECharts）**：
  1. **Token 与费用消耗趋势**：支持切换 `Token / 估算费用`、`按软件 / 按模型` 堆叠、`柱状 / 折线` 视图，Tooltip 自动汇总当日合计
  2. **软件用量占比环形图**：点击扇区直接联动过滤对应软件
  3. **模型消耗排行 Top 12**：支持按 Token 或费用排行，点击模型过滤走势
  4. **输入 / 缓存 / 输出构成图**：各软件 Token 结构堆叠与缓存命中率折线对比
  5. **年度日消耗热力图**：直观展示全年每日使用强度，点击日期格可定位到当日明细

### 4. 四维明细表格 & 单会话问答级下钻
- **4 个视图 Tab**：`软件 × 模型明细`、`按软件汇总`、`按日期明细`、`会话明细 (含标题)`（支持搜索、列头升降序及一键导出 UTF-8 BOM CSV）。
- **会话列表多维排序**：在「**会话明细 (含标题)**」工具栏中支持 **`按费用`（默认） / `按提问时间` / `按 Token`** 快速排序，并自动关联本地会话标题与「子代理」标记。
- **单会话问答明细弹窗**：点击 **Antigravity / WorkBuddy / CodeBuddy** 任意会话行或「**问答明细 ▸**」按钮，即可查看：
  - 该会话总提问数、总调用、总 Token、缓存命中率、估算费用与模型分布
  - **逐问拆分卡片（Q1, Q2...）**：展示清洗后的提问正文（长内容支持展开/收起）、该问使用的模型标签、按模型拆分的 Token/费用表，以及可折叠的逐步调用明细
  - 支持单会话内按模型过滤、搜索提问文本，以及切换 `按费用 / 按提问时间 / 按 Token` 排序

### 5. 估算费用与自定义模型单价
- 内置主流模型参考单价（USD / 百万 Token，区分输入、缓存读取、缓存写入、输出）。
- 点击顶部「**模型单价**」或「**估算费用**」卡片，可切换 `CNY (¥)` / `USD ($)`、调整汇率、内联修改任意模型单价、新增自定义模型定价并实时重算，也支持一键恢复默认参考价。

### 6. Liquid Glass 液态玻璃双主题
- 支持 **浅色主题（Alabaster Prism）** 与 **暗色主题（Obsidian Refraction）** 一键切换，毛玻璃折射层次、高光描边、表格与全部 ECharts 图表配色实时同步刷新。

---

## 快速开始

### 环境要求
- **操作系统**：Windows 10 / 11（系统已内置 Microsoft Edge WebView2 运行时）
- **Python**：3.10 及以上版本

### 1. 源码运行（推荐）

```powershell
# 1. 克隆仓库
git clone https://github.com/tllx123/token-monitor.git
cd token-monitor

# 2. 创建虚拟环境并安装依赖
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

# 3. 启动桌面窗口（也可直接双击 start.bat）
start.bat
```

### 2. 命令行模式

```powershell
# 启动桌面程序
.venv\Scripts\python.exe main.py

# 以本地 Web 服务模式启动（便于浏览器预览调试）
.venv\Scripts\python.exe main.py --web --port 18923

# 执行全量扫描自检并在终端输出月度统计摘要
.venv\Scripts\python.exe main.py --check
```

### 3. 打包独立 EXE（方便分享给无 Python 环境的同事）

在本机已配置好 `.venv` 后，直接双击运行 **`build_exe.bat`**，脚本会自动安装 PyInstaller 并将前端静态资源一起打包到 `dist\TokenPrism\TokenPrism.exe`。

> **分享提示**：
> - 若分享源码，请勿连带复制 `.venv/` 目录（包含本地 Python 解释器路径）。
> - 若打包后分享，将整个 `dist\TokenPrism\` 文件夹压缩发送，对方解压后双击 `TokenPrism.exe` 即可运行。

---

## 数据安全与隐私说明

1. **纯本地离线**：所有日志文件、SQLite 与 Protobuf 解析均在本机完成，前端资源（含 `echarts.min.js`）全部本地加载，**不向任何外部服务器上传数据**。
2. **只读访问**：读取各 AI 客户端的数据库时统一使用 `mode=ro` 只读模式与超时保护，不会影响或锁定正在运行的 IDE。
3. **自动适配多用户电脑**：程序通过 `os.path.expanduser("~")` 自动定位当前系统用户的默认工具目录，无需硬编码用户名；程序自身的缓存库与用户配置统一存放在 `%USERPROFILE%\.token-monitor\`（包含 `cache.sqlite` 与 `config.json`）。若某工具存储在自定义盘符，可在界面「数据源」中额外添加路径。

---

## 项目结构

```text
token-monitor/
├── main.py                     # 程序入口（PyWebView 桌面窗体 / 本地 Web 服务 / CLI 自检）
├── start.bat                   # Windows 一键启动桌面程序脚本
├── build_exe.bat               # PyInstaller 打包独立 EXE 脚本
├── requirements.txt            # Python 依赖（pywebview）
├── backend/
│   ├── api.py                  # 前后端统一 API 控制器
│   ├── aggregator.py           # 多维聚合统计与 CSV 导出引擎
│   ├── cache_db.py             # SQLite 增量扫描缓存库
│   ├── models.py               # 统一 UsageEvent 数据模型与时间分桶
│   ├── pricing.py              # 模型参考单价表、自定义定价与费用计算
│   ├── protobuf_utils.py       # 纯 Python Protobuf Wire 解析器
│   ├── session_titles.py       # 多工具会话标题与子代理关联读取
│   ├── session_detail.py       # 单会话逐问拆分与步骤明细解析
│   └── parsers/                # 各 AI 工具专用解析器
│       ├── antigravity.py
│       ├── workbuddy.py
│       ├── claude_code.py
│       ├── codex.py
│       ├── opencode.py
│       └── gemini_cli.py
└── web/
    ├── index.html              # 主页面与弹窗结构
    ├── styles.css              # Liquid Glass 浅色/暗色双主题样式
    ├── app.js                  # 交互控制、ECharts 图表与明细渲染
    └── vendor/
        └── echarts.min.js      # 离线 ECharts 5.5.1
```
