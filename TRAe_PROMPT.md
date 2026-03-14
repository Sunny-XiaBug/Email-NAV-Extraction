你是 Trae Max。你正在接手一个“基金净值邮件ETL”项目，目标是把 fund_email_etl 代码改成可长期维护、可扩展规则的版本。

项目现状：
- 根目录已有：fund_etl.py（核心ETL库）、run_local_test.py、run_imap_once.py、config.example.json、requirements.txt、run_local_test.sh、run_imap_test.sh
- 现在要做的事情：在“保持可运行”的前提下，改接口/补规则/增强日志与报表，方便后续迭代。

你必须完成以下改造（按优先级从高到低）：

A. 规则与可维护性（必须）
1) 把 ALIASES（字段同义词）从 fund_etl.py 迁移到单独文件 rules/aliases.json（或 yaml），并在运行时加载；若文件缺失则使用默认值。
2) 增加 custodian 维护：根据发件人邮箱域名（From:）或发件人地址后缀映射托管机构。
   - 新增 rules/custodian_map.json，格式：{"citics.com":"中信证券", "guotaihaitong.com":"国泰海通", ...}
   - 解析邮件时写入 fund_info.custodian；若未知则为空但在 report 里标记 unknown。
3) 解析失败时，要求把失败原因细分（no_html_table / no_attachment / attachment_parse_failed / missing_required_fields 等），写入 report 的 error 字段。

B. 对接与接口（必须）
4) 增加一个统一入口 run_pipeline.py：
   - 支持 mode=local / mode=imap
   - local：参数 --input --limit
   - imap：参数 --limit --save-raw
   - 统一输出 report_json 路径，并打印 PASS/FAIL。
5) 增加 dry-run：--no-ingest 时不连接DB也不创建表，但照样输出 report。
6) DB：支持 sqlite（默认）和 mysql（配置切换）。mysql 连接失败时，要给出明确错误提示（host/port/user/password/database）。

C. 解析增强（尽量做）
7) excel/pdf 解析：对于“估值表”这种没有累计净值的情况，如果找不到 sum_nav，就把 sum_nav = nav，同时 notes 里写明 “sum_nav_filled_by_nav”。
8) 对水平表格多行（历史区间）：
   - local 模式默认保留所有行（prefer_latest_row=False）
   - imap 模式默认仅取最新一行（prefer_latest_row=True）
   - 两个模式通过参数覆盖。

D. 交付要求
- 你必须输出“修改后的完整代码”（所有新增/修改文件完整内容）。
- 你必须确保运行不报错（至少本地对 eml_samples 目录跑通）。
- 你必须给出一段最短的运行说明（Mac），包括：创建 venv、安装依赖、运行 local / imap 两种方式。

请开始改造，并输出所有文件内容。
