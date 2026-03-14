# 私募投研邮件解析公开展示版

这是一个我独立完成的私募投研邮件解析工程。项目聚焦于一个很具体但很常见的投研运营问题：不同券商、托管方和管理人会用格式各异的邮件正文、Excel、PDF、ZIP 附件发送净值信息，人工整理成本高、稳定性差，因此我做了一套可本地运行的邮件解析 ETL，把非结构化邮件沉淀为可查询、可复盘、可追踪异常的结构化结果。

当前仓库是适合公开展示的脱敏版本：保留了真实项目的处理链路、数据规模和异常分布，但移除了真实邮箱配置、真实附件、真实产品名称与真实净值水平。

## 页面概览

### 1. 公开演示总览
![公开演示总览](showcase/screenshots/overview.png)

### 2. 邮件明细
![邮件明细](showcase/screenshots/email-detail.png)

### 3. 异常与边界
![异常与边界](showcase/screenshots/anomalies.png)

## 项目亮点

- 面向真实业务场景：处理私募净值邮件而不是抽象示例数据，覆盖邮件正文、附件、失败样本和入库结果。
- 解析链路完整：从 IMAP/`.eml` 获取，到正文与附件解析、报告输出、SQLite/MySQL 入库，再到公开演示界面。
- 兼顾成功率与可复盘性：除了结构化结果，还保留了邮件级解析结果、失败邮件、来源分布和复杂样本。
- 脱敏策略可复用：公开版数据不是手工造的，而是通过脚本从私有报告/SQLite 稳定映射生成。

## 业务流程

```mermaid
flowchart LR
    A["IMAP / 本地 .eml"] --> B["邮件正文解析"]
    A --> C["附件解析<br/>Excel / PDF / ZIP"]
    B --> D["净值字段抽取"]
    C --> D
    D --> E["解析报告<br/>PASS / FAIL / 来源分布"]
    D --> F["结构化净值表<br/>SQLite / MySQL"]
    E --> G["Streamlit 公开演示台"]
    F --> G
```

## 解析能力

- 支持输入：
  - IMAP 抓取邮件
  - 本地 `.eml` 批量解析
- 支持邮件载体：
  - HTML 正文表格
  - HTML 键值对
  - 纯文本兜底扫描
  - Excel 附件（`.xls` / `.xlsx`）
  - ZIP 附件解包后扫描
  - PDF 文本兜底抽取
- 支持输出：
  - 解析报告 JSON / CSV
  - SQLite 或 MySQL 入库
  - 脱敏后的中文可交互展示界面

## 快速开始

### 1. 安装依赖

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 生成公开演示数据

如果你手头有私有报告 JSON 和 SQLite，可以直接生成新的脱敏演示数据：

```bash
python3 scripts/sanitize_demo_data.py \
  --report-json /path/to/private_report.json \
  --sqlite-path /path/to/private.sqlite \
  --output-dir showcase
```

当前仓库已经附带一份可直接展示的脱敏产物：

- `showcase/demo_emails.json`
- `showcase/demo_nav.csv`
- `showcase/demo_kpis.json`

### 3. 启动中文演示界面

```bash
python3 -m streamlit run app.py
```

启动后默认读取 `showcase/` 目录下的脱敏数据，不依赖真实邮箱、真实附件或真实数据库。

## 截图再生成

如果你更新了演示数据或页面样式，可以重新生成 README 使用的截图。

先启动 Streamlit：

```bash
python3 -m streamlit run app.py --server.headless true --server.port 8501
```

再执行截图脚本：

```bash
python3 scripts/capture_showcase.py \
  --base-url http://127.0.0.1:8501 \
  --browser auto \
  --output-dir showcase/screenshots
```

说明：

- 脚本会优先尝试 Safari WebDriver。
- 如果本机没有开启 Safari 的远程自动化，脚本会自动回退到 Chrome。
- 截图输出固定为：
  - `showcase/screenshots/overview.png`
  - `showcase/screenshots/email-detail.png`
  - `showcase/screenshots/anomalies.png`

## 公开版脱敏说明

公开版采用“结构保留替换”的策略，不是简单打码：

- 产品代码、产品名称、发送方、邮件标题、附件名都做了稳定映射，保证跨页面一致但不可反推。
- `nav` / `sum_nav` 按产品做固定扰动与缩放，保留相对趋势、数量级分布和小数精度，但不暴露真实净值水平。
- 保留邮件日期、解析来源、成功率、记录量级、异常分布等展示工程能力所必需的信息。
- 仓库内不包含真实 `config.json`、真实 `.eml`、真实附件、真实 SQLite。

## 目录结构

```text
.
├── app.py                         # Streamlit 中文演示台
├── fund_etl.py                    # 原始邮件净值 ETL 核心逻辑
├── run_imap_once.py               # IMAP 抓取 + 解析入口
├── run_local_test.py              # 本地 .eml 批量测试入口
├── scripts/
│   ├── sanitize_demo_data.py      # 私有结果 -> 脱敏演示数据
│   └── capture_showcase.py        # 页面截图生成脚本
├── showcase/
│   ├── demo_emails.json           # 脱敏后的邮件级演示数据
│   ├── demo_nav.csv               # 脱敏后的结构化净值数据
│   ├── demo_kpis.json             # 统计指标与推荐截图样本
│   └── screenshots/               # README 页面概览截图
├── config.example.json            # 示例配置
└── requirements.txt
```

## 解析边界

- 当前实现偏向规则驱动和结构识别，对极度非标准、图片化严重、OCR 才能识别的附件不做强保证。
- 对一封邮件中包含大量历史净值序列的情况，公开版界面会展示其复杂度，但不会展开完整业务解释。
- 公开版重点展示工程能力与产品化表达，不包含真实投研数据本身。

## 后续可扩展方向

- 增加 OCR / 图像表格解析，补强扫描版 PDF 和截图类附件。
- 引入模板学习或轻量模型分类，降低新渠道接入成本。
- 增加增量任务编排、告警通知和质量评分面板。
- 把“解析规则命中原因”进一步做成可解释的审核视图。

## 私有运行提示

如果你是基于这个仓库继续做私有版本：

- 复制 `config.example.json` 为本地私有 `config.json`
- 将真实 `.eml`、附件和 SQLite 放在仓库外或 `.gitignore` 覆盖的目录
- 使用 `run_local_test.py` 或 `run_imap_once.py` 做私有解析验证

这套公开版仓库的目标不是替代私有生产数据，而是把真实项目经验整理成一个可以放在 GitHub、简历和面试场景里稳定展示的工程作品。
