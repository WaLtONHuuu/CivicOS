# CivicOS 数据库说明

所有和数据库有关的东西都在这个文件夹里。`civicos.db` 是数据库本身，存着四个页面需要的数据。

| 文件 | 作用 |
| --- | --- |
| `civicos.db` | 数据库 |
| `create_database.py` | 建表并导入数据 |
| `schema.sql` | 建表语句 |
| `download_history.py` | 从 NYC 官网下载每日汇总 |
| `update_data.py` | 更新：补新投诉，刷新旧投诉的结案状态 |
| `shrink_database.py` | 缩小数据库文件 |
| `update_data.bat` | 给 Windows 任务计划程序用，每天自动运行上面的脚本 |
| `test_database.py`、`test_update.py` | 自动测试 |
| `.gitignore` | 不让数据库和下载的数据进 Git |

## 1. 需要什么

| 需要的东西 | 是什么 | 现在的状态 |
| --- | --- | --- |
| 数据库软件 | SQLite。Python 自带 `sqlite3`，不用装服务器 | 已有 |
| 明细数据 | 一行一条投诉，给总览和地图用 | 仓库自带样本 10,000 条，只覆盖 2026-10-01 的 00:00–20:07；更多日期用 `update_data.py` 补 |
| 历史汇总数据 | 每天、每区、每类各多少条，给预测和异常检测用 | 运行 `download_history.py` 下载 |
| 表结构 | 建表语句 | `schema.sql` |
| 导入程序 | 把 CSV 写进表里 | `create_database.py` |
| 异常结果 | 异常检测算出来的事件 | 表已建好，等算法写入 |

## 2. 怎么建

在项目根目录打开终端，依次运行（`py` 不行就换成 `python`）：

```sh
py Database/download_history.py   # 1. 下载 24 个月的每日汇总（需要联网）
py Database/create_database.py    # 2. 建表并导入，生成 Database/civicos.db
```

没网时可以跳过第 1 步，只是汇总表会是空的。两步都可以重复运行，不会重复计数。只用到 Python 自带的库，不用安装别的。

运行测试：

```sh
cd Database
py -m unittest
```

让网页使用这个数据库（PowerShell，在项目根目录；需要先拉取有 `app/` 的最新代码）：

```sh
$env:CIVICOS_DB_PATH = "Database/civicos.db"
py -m streamlit run app/streamlit_app.py
```

不设置这个变量，网页会去找 `data/processed/civicos.db`。

### 更新数据

```sh
py Database/update_data.py
```

每次运行做两件事：

1. **旧投诉：** 找出上次更新之后结案的，把状态和结案时间改成最新的。
2. **新投诉：** 从库里最后一天往回 3 天开始，一天一天下载，直到官网最后一个完整的日子，并重算这些天的每日汇总。

最后删掉 90 天以前的投诉明细，每日汇总不删。想改天数，就改 `update_data.py` 里的 `KEEP_DAYS`，写成 `None` 表示全部保留。

中途断网不要紧，再运行一次会接着来。局限：超过 3 天的旧投诉如果只是从 Open 变成 In Progress，还没结案，不会被更新。

### 缩小数据库

```sh
py Database/shrink_database.py
```

把旧的汇总表换成更省空间的存法，删掉 90 天以前的明细，再整理文件。先关掉网页，也不要和 `update_data.py` 同时运行。平时不用跑：删掉旧明细后空出来的位置，会留给新数据用。

### 自动更新

每天中午自动运行（PowerShell，在项目根目录执行一次即可）：

```sh
schtasks /Create /TN "CivicOS Update" /TR "$PWD\Database\update_data.bat" /SC DAILY /ST 12:00
```

结果写在 `update_log.txt` 里。立刻试跑：`schtasks /Run /TN "CivicOS Update"`。取消：`schtasks /Delete /TN "CivicOS Update"`。

## 3. 有哪些表

```mermaid
flowchart LR
  A[明细 CSV] -->|create_database.py| S[(service_requests)]
  B[NYC 官方汇总] -->|download_history.py + create_database.py| C[(daily_category_counts)]
  C --> D[daily_demand 视图]
  C --> E[异常检测] --> F[(anomaly_events)]
  D --> G[需求预测]
  F -->|日期 + 区 + 类型| S
  S --> H[地图 / 总览]
```

| 名称 | 一行代表 | 谁用 |
| --- | --- | --- |
| `service_requests` 表 | 一条投诉 | 总览、地图 |
| `daily_category_counts` 表 | 某天 + 某区 + 某类的总数 | 异常检测 |
| `daily_demand` 视图 | 某天 + 某区的总数 | 需求预测 |
| `anomaly_events` 表 | 一个异常事件 | 异常页面 |
| `data_metadata` 表 | 一张数据表的来源、日期范围、行数 | 页面上的数据说明 |
| `update_log` 表 | 一次更新：时间、新增条数、核对条数 | 查看更新记录 |
| `detail_coverage` 视图 | 某天的明细条数和官方总数 | 检查明细是否完整 |

### service_requests

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `unique_key` | TEXT，主键 | 官方请求编号。编号不拿来计算，所以用文本 |
| `created_date` | TEXT，必填 | 创建时间，纽约本地时间 |
| `closed_date` | TEXT | 关闭时间，没关闭就是 NULL |
| `borough` | TEXT | 五个区，另有少量 `Unspecified` |
| `complaint_type` | TEXT | 投诉类型 |
| `status` | TEXT | 下载那一刻的状态 |
| `latitude`、`longitude` | REAL | 坐标。样本里 182 条没有坐标：统计要算，地图不画 |
| `local_date` | TEXT，必填 | 从 `created_date` 取出的日期，专门用来按天筛选 |

### daily_category_counts

`date`、`borough`、`complaint_type`、`request_count`。前三列合起来是主键，所以同一天、同一区、同一类只能有一行。

某天某类没有投诉时，**表里没有这一行**，而不是存一行 0。画线或训练前要自己补 0，但只能补在 `data_metadata` 记录的日期范围之内。

### anomaly_events

`event_id`、`date`、`borough`、`complaint_type`、`observed`（实际数量）、`expected`（正常应有的数量）、`severity`（严重程度）。重新载入历史汇总后，要重跑异常检测，不然结果是旧的。

### data_metadata

`table_name`、`source`、`snapshot_at`（下载或最近一次更新的时间，UTC）、`min_date`、`max_date`、`row_count`。

`snapshot_at` 为 NULL 表示下载时间不确定。只有下载记录的行数和库里一致时才会写入。

## 4. 为什么这样设计

- **明细和汇总分开。** 样本是按时间取的前 10,000 条，连一整天都不到。拿它数出来的"每日总量"是错的，所以 `daily_category_counts` 用官方统计；只有 `update_data.py` 完整下载、并和官方条数核对过的日子，才从明细重算。
- **`daily_demand` 是视图。** 视图是存起来的一条查询，读的时候才计算。它永远等于类别之和，不会出现两张表对不上的情况。
- **汇总表用 `WITHOUT ROWID`。** 普通表会把数据和主键索引各存一份。这张表几乎整行都是主键，直接按主键存放就只需要一份。
- **日期存成 `YYYY-MM-DD` 文本。** SQLite 没有专门的日期类型。这种写法按文字排序就是按时间排序，可以直接用 `>=` 和 `<=`。
- **索引 `(local_date, borough, complaint_type)`。** 索引像书的目录，不用翻完整张表。这三列正是"异常 → 地图"下钻时的三个条件。
- **类型名称保持原样。** 样本里同时有 `PLUMBING` 和 `Plumbing`、`ELEVATOR` 和 `Elevator`。没确认是不是同一类之前不合并；合并的话，两张数据表必须一起改。

## 5. 常用查询

`?` 的值由 Python 传入，不要自己拼字符串，否则有 SQL 注入风险。

```sql
-- 预测：某区每天的总量
SELECT date, request_count FROM daily_demand WHERE borough = ? ORDER BY date;

-- 异常检测：某区某类的历史
SELECT date, request_count FROM daily_category_counts
WHERE borough = ? AND complaint_type = ? ORDER BY date;

-- 从异常跳到地图：条件和异常事件的三个字段一一对应
SELECT unique_key, latitude, longitude FROM service_requests
WHERE local_date = ? AND borough = ? AND complaint_type = ?
  AND latitude IS NOT NULL AND longitude IS NOT NULL
LIMIT 2000;

-- 哪些天的明细不完整
SELECT * FROM detail_coverage
WHERE official_count IS NULL OR detail_count <> official_count;
```

最后一条里，`official_count` 为 NULL 表示还没有那天的官方总数。相差很少也可能是两次下载之间官方更新了数据；相差很多才说明明细没下全。

## 6. 注意

- 数据库文件不提交到 Git（本文件夹的 `.gitignore` 已忽略），每个人自己运行脚本生成。
- `create_database.py` 重复导入明细时会跳过已有编号；要更新状态，运行 `update_data.py`。
- 导入别的明细：`py Database/create_database.py --details 文件.csv --details-meta 文件的metadata.json`。加 `--db 路径` 可以另建一个数据库。
