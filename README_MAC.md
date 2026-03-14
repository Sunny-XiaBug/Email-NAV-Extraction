# fund_email_etl（Mac 本地可跑版本）

## 0. 你先别碰 MySQL（先用 SQLite 跑通解析）
本项目默认用 SQLite：不需要安装数据库、不需要密码，先验证“解析逻辑 + pass/fail 报告”。

## 1. 准备工作（Mac）
在项目根目录打开终端：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 2. 放入待测 eml
把你要测试的 .eml 放到 `./eml_samples/` 目录。

## 3. 跑一个“小范围测试”（默认前 20 封）
```bash
python3 run_local_test.py --input ./eml_samples --limit 20
```

你会得到：
- 控制台 PASS/FAIL
- 日志：`data/local_test.log`
- 报告：`data/reports/local_test_*.json` + `data/reports/local_test_*.csv`
- 附件落地：`data/attachments/`

## 4. 用 IMAP 抓最近 20 封并解析（可选）
先复制 `config.example.json` 为 `config.json`，填好邮箱账号密码：

```bash
cp config.example.json config.json
```

再运行：
```bash
python3 run_imap_once.py --limit 20 --save-raw
```

## 5. 什么时候再切 MySQL
等你确认“解析基本都 PASS”后，再切换到 MySQL。

你有两种方式拿到密码：

### 方式 A：你本机安装的 MySQL（你自己设置密码）
Homebrew 安装（如果你没有装）：
```bash
brew install mysql
brew services start mysql
```

第一次一般 root 可能是无密码或随机密码；最稳的做法是直接设置：
```bash
mysql -u root
```
进入后执行：
```sql
ALTER USER 'root'@'localhost' IDENTIFIED BY '你自己设的密码';
FLUSH PRIVILEGES;
```

然后创建数据库：
```sql
CREATE DATABASE fund_etl DEFAULT CHARACTER SET utf8mb4;
```

把 `config.json` 里：
- db.backend 改成 mysql
- db.mysql.password 填你刚设置的密码

### 方式 B：公司/服务器上的 MySQL（需要 DBA 给账号密码）
这种你本地不可能“猜出来”，只能问 DBA 或带教。

