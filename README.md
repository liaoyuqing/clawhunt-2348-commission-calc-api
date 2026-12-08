# 会员空间平台 · 提成试算接口

工单：2348 【S6-COMM-013】提成试算接口：输入参数返回金额与计算过程

本仓库实现 `POST /api/admin/commission/simulate`：规则编辑者与业务员在**不产生任何记录**
的前提下，按输入参数试算提成，返回命中版本与规则行、每人金额、完整 trace 与可读说明文本。

技术栈与统一约定：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16。
金额一律以「分」存整数；折扣以基点（bp）表示（10000 bp = 100%）；
业务表统一含 id(UUID)、org_id、site_id、created_at、created_by、updated_at、deleted_at（软删除）；
配置与密钥只从环境变量读取；只用虚构测试数据。

---

## 1. 一键复跑

### 1.1 前置条件

- Python 3.11 或更高版本
- 一个可写的 PostgreSQL 16 测试库（执行建表用）

### 1.2 一条命令跑完全部验收

```bash
# Linux / macOS
./run-checks.sh

# Windows PowerShell
./run-checks.ps1
```

脚本做的事：创建虚拟环境 → 安装锁定版本依赖 → 执行 Alembic 迁移 → 跑全部 pytest 用例
→ 生成机器可读的验收状态表到 `docs/checks/ac-states.log`。

连接串通过环境变量传入，脚本不内置任何口令：

```bash
export COMMISSION_TEST_DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME"
./run-checks.sh
```

Windows PowerShell：

```powershell
$env:COMMISSION_TEST_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME"
./run-checks.ps1
```

### 1.3 手工分步复跑

```bash
python -m venv .venv
# 或：uv venv .venv --python 3.11
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

export COMMISSION_DATABASE_URL="$COMMISSION_TEST_DATABASE_URL"
alembic upgrade head            # 建表

pytest -v                       # 跑全部用例
```

### 1.4 启动服务并手工调用

```bash
export COMMISSION_DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME"
uvicorn app.main:app --port 8000   # 默认只监听本机回环地址；对外监听由部署方决定
```

服务启动后可读 OpenAPI 文档：`/docs`。

---

## 2. 接口契约

### 2.1 请求

`POST /api/admin/commission/simulate`

| 字段 | 类型 | 必填 | 范围 / 说明 |
| --- | --- | --- | --- |
| `version_id` | UUID | 否 | 已生效版本 id；不传时按 `signed_date` 自动选版本 |
| `draft_version_id` | UUID | 否 | 草稿版本 id；**仅规则编辑者可试算**，业务员调用返回 403 |
| `signed_date` | date | 是 | 签约日期，决定命中版本与租期匹配 |
| `deal_type` | string | 是 | 成交类型，≤32 字符 |
| `membership_level` | string | 是 | 会员等级，≤32 字符 |
| `space_type` | string | 是 | 空间类型，≤32 字符 |
| `lease_months` | int | 是 | 租期月数，1 ~ 600 |
| `lead_source` | string | 否 | 线索来源，≤32 字符；为 null 表示不限 |
| `discount_bp` | int | 否 | 折扣基点，0 ~ 10000，默认 0 |
| `payment_cents` | int | 否 | 收款金额（分），0 ~ 10^11，默认 0 |
| `excluded_cents` | int | 否 | 不计提金额（押金等，分），0 ~ 10^11，默认 0 |
| `cumulative_before_cents` | int | 否 | 本笔之前累计已计提（分），0 ~ 10^11，默认 0 |
| `contract_accrued_cents` | int | 否 | 合同已计提金额（分），0 ~ 10^11，默认 0 |
| `assist_count` | int | 否 | 协助业务员人数，0 ~ 2，默认 0 |
| `principal_user_id` | string | 否 | 主业务员 id（写进响应便于前端展示） |
| `assist_user_ids` | string[] | 否 | 协助业务员 id 列表，长度 ≤ 2 |

未知字段一律拒绝（HTTP 422）。

### 2.2 响应

| 字段 | 说明 |
| --- | --- |
| `version` | 命中版本：id、名称、状态、生效区间、`selected_by`（version_id / draft_version_id / signed_date） |
| `matched_rule` | 命中规则行：条件、费率 bp、固定金额、阶梯模式、上下限 |
| `tier` | 命中的阶梯（阶梯模式下非空） |
| `basis` | 计提基数推导：收款、不计提、折扣、基数、折扣后基数 |
| `commission` | 毛提成、上限、下限、是否触发上下限 |
| `allocations` | 每人金额：role（principal / assist / platform）、user_id、share_bp、amount_cents |
| `total_cents` | **分给人员**的提成合计（不含平台留存） |
| `trace` | 完整计算过程，每步含 code、标题、明细、金额、累计金额 |
| `explanation` | 可读说明文本（自然语言，直接展示给业务员） |

### 2.3 身份与权限（对接点：S2-IAM）

本单用请求头桩实现身份解析，接入真实 IAM 时替换 `app/iam.py` 里的 `HeaderIamResolver` 即可，
接口层与试算逻辑不用改。

| 请求头 | 说明 |
| --- | --- |
| `x-iam-user-id` | 操作者 id，必填 |
| `x-iam-roles` | 角色列表，逗号分隔，必填（`sales_rep` 业务员 / `rule_editor` 规则编辑者） |
| `x-iam-org-id` | 组织 id，缺省用配置默认值 |
| `x-iam-site-id` | 站点 id，缺省用配置默认值 |

权限规则：**业务员只能试算已生效版本**；请求草稿版本 → 403 `DRAFT_VERSION_FORBIDDEN`。
规则编辑者可以试算草稿版本，也可以试算已生效版本。

### 2.4 错误码

| HTTP | code | 场景 |
| --- | --- | --- |
| 401 | `IAM_IDENTITY_MISSING` | 缺少身份请求头 |
| 403 | `IAM_ROLE_MISSING` | 缺少角色请求头 |
| 403 | `DRAFT_VERSION_FORBIDDEN` | 业务员试算草稿版本 |
| 404 | `VERSION_NOT_FOUND` | 版本不存在，或该日期没有生效版本 |
| 404 | `RULE_NOT_FOUND` | 版本下没有规则行 |
| 422 | `EXCLUDED_EXCEEDS_PAYMENT` | 不计提金额大于收款金额 |
| 422 | `RULE_NOT_MATCHED` | 条件没有命中任何规则行 |
| 422 | — | 参数范围越界（金额、折扣、assist_count 等） |
| 429 | `RATE_LIMIT_EXCEEDED` | 超过每人每分钟 60 次 |

---

## 3. 计算规则

```
base       = payment_cents - excluded_cents
discounted = base * (10000 - discount_bp) // 10000
rate_bp    = 阶梯命中档位费率，或规则行费率
gross      = discounted * rate_bp // 10000 + fixed_amount_cents
gross      = min(gross, contract_cap_cents - contract_accrued_cents)   # 合同封顶（若配置）
gross      = max(gross, min_cents) / min(gross, cap_cents)              # 上下限（若配置）
按 share_bp 分配 gross；协助池再按 assist_count 平分（最大余数法补齐余数，保证不丢分）
```

- 除法一律向下取整；分配用**最大余数法**，保证分给人员的金额合计恰好等于应分配总额。
- `assist_count = 0` 时协助池全额归主业务员（份额转给 principal，不凭空消失）。
- `platform` 角色是平台留存份额，不计入 `total_cents`。

---
## 4. 样例请求与响应（5 个）

以下 5 个样例的请求体、手算过程与响应金额都是**真实调用接口产生的**。
完整响应 JSON 见 `docs/samples.responses.json`，手算过程见 `docs/samples.json`。
测试 `tests/test_ac3_readme_samples.py` 会逐条比对本文档里的金额与接口实时响应。

> 响应里的 `request_id`、`simulated_at`、`version.id`、`matched_rule.id` 每次调用都会变，
> 下面固定展示为占位说明，金额字段则是真实值。

### 样例 1：线索来源命中专属规则（referral）

身份：业务员（sales_rep）

请求：

```json
{
  "signed_date": "2026-06-15",
  "deal_type": "new_sign",
  "membership_level": "gold",
  "space_type": "office",
  "lease_months": 12,
  "lead_source": "referral",
  "discount_bp": 500,
  "payment_cents": 1000000,
  "excluded_cents": 100000,
  "cumulative_before_cents": 0,
  "contract_accrued_cents": 0,
  "assist_count": 1
}
```

手算过程：

```text
base = 1000000 - 100000 = 900000
discounted = 900000 * (10000-500) // 10000 = 855000
gross = 855000 * 1000 // 10000 = 85500  (命中 referral 专属规则 rate_bp=1000)
principal = 85500 * 9000 // 10000 = 76950
assist_pool = 85500 * 500 // 10000 = 4275 -> assist_count=1 全给协助业务员1
platform = 85500 * 500 // 10000 = 4275 (非人员份额，不计入人员合计)
total(人员) = 76950 + 4275 = 81225
```

响应关键字段（真实返回值）：

```json
{
  "matched_rule": {
    "id": "<每次调用不同>",
    "rate_bp": 1000,
    "lead_source": "referral",
    "tier_mode": "none",
    "cap_cents": null,
    "min_cents": null
  },
  "tier": null,
  "basis": {
    "payment_cents": 1000000,
    "excluded_cents": 100000,
    "contract_accrued_cents": 0,
    "cumulative_before_cents": 0,
    "discount_bp": 500,
    "base_cents": 900000,
    "discounted_cents": 855000
  },
  "commission": {
    "gross_cents": 85500,
    "cap_cents": null,
    "min_cents": null,
    "cap_applied": false,
    "min_applied": false
  },
  "allocations": [
    {
      "role": "principal",
      "user_id": null,
      "share_bp": 9000,
      "amount_cents": 76950
    },
    {
      "role": "assist",
      "user_id": null,
      "share_bp": 500,
      "amount_cents": 4275
    },
    {
      "role": "platform",
      "user_id": null,
      "share_bp": 500,
      "amount_cents": 4275
    }
  ],
  "total_cents": 81225
}
```

`explanation`（可读说明文本，真实返回）：

```text
命中版本《2026 上半年生效版》（active，生效日 2026-01-01），选择方式 signed_date。命中规则行（优先级 5，序 1）：成交类型 new_sign / 会员等级 gold / 空间类型 office / 租期 1~36 月 / 线索来源 referral。计提基数 = 收款 1000000 分 - 不计提 100000 分 = 900000 分；折扣 500 bp 后 = 855000 分。费率 1000 bp。分配：主业务员 76950 分，协助业务员1 4275 分，平台留存 4275 分；本笔合计 81225 分。
```

**金额核对**：命中费率 1000 bp，毛提成 85500 分，分配 principal=76950，assist=4275，platform=4275，人员合计 **81225 分**。

### 样例 2：通用规则 + 两名协助业务员平分协助池

身份：业务员（sales_rep）

请求：

```json
{
  "signed_date": "2026-06-20",
  "deal_type": "new_sign",
  "membership_level": "gold",
  "space_type": "office",
  "lease_months": 24,
  "lead_source": "online",
  "discount_bp": 1000,
  "payment_cents": 2000000,
  "excluded_cents": 200000,
  "cumulative_before_cents": 0,
  "contract_accrued_cents": 0,
  "assist_count": 2
}
```

手算过程：

```text
base = 2000000 - 200000 = 1800000
discounted = 1800000 * (10000-1000) // 10000 = 1620000
gross = 1620000 * 800 // 10000 = 129600  (lead_source=online 不命中 referral 专属规则，走通用规则 rate_bp=800)
principal = 129600 * 7000 // 10000 = 90720
assist_pool = 129600 * 2000 // 10000 = 25920 -> assist_count=2 平分 = 12960 + 12960
platform = 129600 * 1000 // 10000 = 12960 (非人员份额)
total(人员) = 90720 + 25920 = 116640
```

响应关键字段（真实返回值）：

```json
{
  "matched_rule": {
    "id": "<每次调用不同>",
    "rate_bp": 800,
    "lead_source": null,
    "tier_mode": "none",
    "cap_cents": null,
    "min_cents": null
  },
  "tier": null,
  "basis": {
    "payment_cents": 2000000,
    "excluded_cents": 200000,
    "contract_accrued_cents": 0,
    "cumulative_before_cents": 0,
    "discount_bp": 1000,
    "base_cents": 1800000,
    "discounted_cents": 1620000
  },
  "commission": {
    "gross_cents": 129600,
    "cap_cents": null,
    "min_cents": null,
    "cap_applied": false,
    "min_applied": false
  },
  "allocations": [
    {
      "role": "principal",
      "user_id": null,
      "share_bp": 7000,
      "amount_cents": 90720
    },
    {
      "role": "assist",
      "user_id": null,
      "share_bp": 2000,
      "amount_cents": 12960
    },
    {
      "role": "assist",
      "user_id": null,
      "share_bp": 2000,
      "amount_cents": 12960
    },
    {
      "role": "platform",
      "user_id": null,
      "share_bp": 1000,
      "amount_cents": 12960
    }
  ],
  "total_cents": 116640
}
```

`explanation`（可读说明文本，真实返回）：

```text
命中版本《2026 上半年生效版》（active，生效日 2026-01-01），选择方式 signed_date。命中规则行（优先级 10，序 1）：成交类型 new_sign / 会员等级 gold / 空间类型 office / 租期 1~36 月 / 线索来源 不限。计提基数 = 收款 2000000 分 - 不计提 200000 分 = 1800000 分；折扣 1000 bp 后 = 1620000 分。费率 800 bp。分配：主业务员 90720 分，协助业务员1 12960 分，协助业务员2 12960 分，平台留存 12960 分；本笔合计 116640 分。
```

**金额核对**：命中费率 800 bp，毛提成 129600 分，分配 principal=90720，assist=12960，assist=12960，platform=12960，人员合计 **116640 分**。

### 样例 3：阶梯费率（累计已计提落第二档）+ 固定金额 + 无协助人

身份：业务员（sales_rep）

请求：

```json
{
  "signed_date": "2026-06-25",
  "deal_type": "renewal",
  "membership_level": "silver",
  "space_type": "office",
  "lease_months": 12,
  "lead_source": "online",
  "discount_bp": 0,
  "payment_cents": 5000000,
  "excluded_cents": 0,
  "cumulative_before_cents": 20000000,
  "contract_accrued_cents": 0,
  "assist_count": 0
}
```

手算过程：

```text
base = 5000000 - 0 = 5000000
discounted = 5000000 * 10000 // 10000 = 5000000
tier: 累计已计提 20000000 落在 [10000000, 50000000) 第二档 -> rate_bp = 500
gross = 5000000 * 500 // 10000 = 250000 + 固定金额 1000 = 251000
principal 份额 6000bp -> 251000 * 6000 // 10000 = 150600
assist 份额 3000bp -> 251000 * 3000 // 10000 = 75300；assist_count=0，协助池全额归主业务员 -> 主业务员合计 150600 + 75300 = 225900
platform 份额 1000bp -> 251000 * 1000 // 10000 = 25100 (非人员份额，不计入人员合计)
total(人员) = 225900
```

响应关键字段（真实返回值）：

```json
{
  "matched_rule": {
    "id": "<每次调用不同>",
    "rate_bp": 500,
    "lead_source": null,
    "tier_mode": "cumulative",
    "cap_cents": null,
    "min_cents": null
  },
  "tier": {
    "id": "8809df96-21f8-43a2-b448-936034e887f9",
    "seq": 2,
    "cumulative_from_cents": 10000000,
    "cumulative_to_cents": 50000000,
    "rate_bp": 500
  },
  "basis": {
    "payment_cents": 5000000,
    "excluded_cents": 0,
    "contract_accrued_cents": 0,
    "cumulative_before_cents": 20000000,
    "discount_bp": 0,
    "base_cents": 5000000,
    "discounted_cents": 5000000
  },
  "commission": {
    "gross_cents": 251000,
    "cap_cents": null,
    "min_cents": null,
    "cap_applied": false,
    "min_applied": false
  },
  "allocations": [
    {
      "role": "principal",
      "user_id": null,
      "share_bp": 9000,
      "amount_cents": 225900
    },
    {
      "role": "platform",
      "user_id": null,
      "share_bp": 1000,
      "amount_cents": 25100
    }
  ],
  "total_cents": 225900
}
```

`explanation`（可读说明文本，真实返回）：

```text
命中版本《2026 上半年生效版》（active，生效日 2026-01-01），选择方式 signed_date。命中规则行（优先级 20，序 1）：成交类型 renewal / 会员等级 silver / 空间类型 office / 租期 1~36 月 / 线索来源 不限。计提基数 = 收款 5000000 分 - 不计提 0 分 = 5000000 分；折扣 0 bp 后 = 5000000 分。阶梯费率：累计已计提 20000000 分落在 [10000000, 50000000) 分，费率 500 bp。分配：主业务员 225900 分，平台留存 25100 分；本笔合计 225900 分。
```

**金额核对**：命中费率 500 bp，毛提成 251000 分，分配 principal=225900，platform=25100，人员合计 **225900 分**。

### 样例 4：合同封顶截断（下限未触发、上限未触发）

身份：业务员（sales_rep）

请求：

```json
{
  "signed_date": "2026-06-28",
  "deal_type": "expansion",
  "membership_level": "bronze",
  "space_type": "meeting",
  "lease_months": 6,
  "lead_source": "online",
  "discount_bp": 0,
  "payment_cents": 10000000,
  "excluded_cents": 0,
  "cumulative_before_cents": 0,
  "contract_accrued_cents": 70000,
  "assist_count": 1
}
```

手算过程：

```text
base = 10000000 - 0 = 10000000
discounted = 10000000 * 10000 // 10000 = 10000000
gross = 10000000 * 1000 // 10000 = 1000000
contract_cap: 上限 80000，已计提 70000，剩余额度 10000 < 1000000 -> 截断为 10000
下限 5000 未触发（10000 >= 5000）；上限 50000 未触发（10000 <= 50000）
principal = 10000 * 8000 // 10000 = 8000
assist_pool = 10000 * 1000 // 10000 = 1000 -> assist_count=1 给协助业务员1
platform = 10000 * 1000 // 10000 = 1000 (非人员份额)
total(人员) = 8000 + 1000 = 9000
```

响应关键字段（真实返回值）：

```json
{
  "matched_rule": {
    "id": "<每次调用不同>",
    "rate_bp": 1000,
    "lead_source": null,
    "tier_mode": "none",
    "cap_cents": 50000,
    "min_cents": 5000
  },
  "tier": null,
  "basis": {
    "payment_cents": 10000000,
    "excluded_cents": 0,
    "contract_accrued_cents": 70000,
    "cumulative_before_cents": 0,
    "discount_bp": 0,
    "base_cents": 10000000,
    "discounted_cents": 10000000
  },
  "commission": {
    "gross_cents": 10000,
    "cap_cents": 50000,
    "min_cents": 5000,
    "cap_applied": false,
    "min_applied": false
  },
  "allocations": [
    {
      "role": "principal",
      "user_id": null,
      "share_bp": 8000,
      "amount_cents": 8000
    },
    {
      "role": "assist",
      "user_id": null,
      "share_bp": 1000,
      "amount_cents": 1000
    },
    {
      "role": "platform",
      "user_id": null,
      "share_bp": 1000,
      "amount_cents": 1000
    }
  ],
  "total_cents": 9000
}
```

`explanation`（可读说明文本，真实返回）：

```text
命中版本《2026 上半年生效版》（active，生效日 2026-01-01），选择方式 signed_date。命中规则行（优先级 30，序 1）：成交类型 expansion / 会员等级 bronze / 空间类型 meeting / 租期 1~24 月 / 线索来源 不限。计提基数 = 收款 10000000 分 - 不计提 0 分 = 10000000 分；折扣 0 bp 后 = 10000000 分。费率 1000 bp。分配：主业务员 8000 分，协助业务员1 1000 分，平台留存 1000 分；本笔合计 9000 分。
```

**金额核对**：命中费率 1000 bp，毛提成 10000 分，分配 principal=8000，assist=1000，platform=1000，人员合计 **9000 分**。

### 样例 5：规则编辑者试算草稿版本（草稿规则行费率 2000bp）

身份：规则编辑者（rule_editor）

请求：

```json
{
  "signed_date": "2026-06-30",
  "deal_type": "new_sign",
  "membership_level": "gold",
  "space_type": "office",
  "lease_months": 12,
  "lead_source": "referral",
  "discount_bp": 0,
  "payment_cents": 1000000,
  "excluded_cents": 0,
  "cumulative_before_cents": 0,
  "contract_accrued_cents": 0,
  "assist_count": 0,
  "draft_version_id": "e968a206-8e2c-4be6-b0f5-d4efb4fe9279"
}
```

手算过程：

```text
base = 1000000 - 0 = 1000000
discounted = 1000000 * 10000 // 10000 = 1000000
gross = 1000000 * 2000 // 10000 = 200000  (草稿版本规则行 rate_bp=2000)
principal = 200000 * 10000 // 10000 = 200000
无 assist 规则行（assist_count=0 亦无协助池）
total(人员) = 200000
```

响应关键字段（真实返回值）：

```json
{
  "matched_rule": {
    "id": "<每次调用不同>",
    "rate_bp": 2000,
    "lead_source": null,
    "tier_mode": "none",
    "cap_cents": null,
    "min_cents": null
  },
  "tier": null,
  "basis": {
    "payment_cents": 1000000,
    "excluded_cents": 0,
    "contract_accrued_cents": 0,
    "cumulative_before_cents": 0,
    "discount_bp": 0,
    "base_cents": 1000000,
    "discounted_cents": 1000000
  },
  "commission": {
    "gross_cents": 200000,
    "cap_cents": null,
    "min_cents": null,
    "cap_applied": false,
    "min_applied": false
  },
  "allocations": [
    {
      "role": "principal",
      "user_id": null,
      "share_bp": 10000,
      "amount_cents": 200000
    },
    {
      "role": "platform",
      "user_id": null,
      "share_bp": 0,
      "amount_cents": 0
    }
  ],
  "total_cents": 200000
}
```

`explanation`（可读说明文本，真实返回）：

```text
命中版本《2026 下半年草稿版》（draft，生效日 2026-07-01），选择方式 draft_version_id。命中规则行（优先级 10，序 1）：成交类型 new_sign / 会员等级 gold / 空间类型 office / 租期 1~36 月 / 线索来源 不限。计提基数 = 收款 1000000 分 - 不计提 0 分 = 1000000 分；折扣 0 bp 后 = 1000000 分。费率 2000 bp。分配：主业务员 200000 分，平台留存 0 分；本笔合计 200000 分。
```

**金额核对**：命中费率 2000 bp，毛提成 200000 分，分配 principal=200000，platform=0，人员合计 **200000 分**。

---

## 5. 安全控制（启动自检，fail-closed）

`Settings.validate_for_startup()` 在 `create_app()` 的第一行执行，任何一条不满足都抛
`ConfigError` 让进程起不来，不允许带病上线：

| 风险 | 控制 | 不满足时 |
| --- | --- | --- |
| 客户端自带 `x-iam-roles` 自称管理员 | 身份桩 `header-mock` 默认关闭，需显式 `COMMISSION_ALLOW_INSECURE_HEADER_IAM=1` | 启动失败 |
| 身份桩被带进生产 | `header-mock` 只允许 `COMMISSION_DEPLOYMENT_MODE=single` | 启动失败 |
| 生产未接真实 IAM | `iam_mode=external`（默认）必须配置 `COMMISSION_IAM_INTROSPECT_URL` | 启动失败 |
| 多实例下限流被放大成 N×60 | `deployment_mode=multi` 必须配置 `COMMISSION_REDIS_URL`；`build_limiter()` 在多实例下拒绝退回进程内窗口 | 启动失败 |

`iam_mode` 默认是 `external` 而不是身份桩：不显式选择测试桩，就必须接 S2-IAM。
`ExternalIamResolver` 是 S2-IAM 的对接点，构造即抛错（避免"看起来能跑、实际没校验"），
接入时按该类注释实现令牌内省即可，接口层与试算逻辑不用改。

对应负向用例：`tests/test_security_controls.py`（10 个，全部通过）。

---

## 5. 实测结果

在真实 PostgreSQL 16 上跑完整套用例，全部通过：

```text
23 passed in 114.21s (0:01:54)
```

验收状态表（`docs/checks/ac-states.log`，由 `tools/ac_states.py` 生成）共 27 项，全部 PASS：

```text
AC1 | 连续调用 100 次全部成功      | 200 x 100 | 200 x 100 | PASS
AC1 | comm_calc_record 行数        | 0         | 0         | PASS
AC1 | 试算不产生任何记录            | 0 行       | 0 行       | PASS
AC2 | 业务员试算草稿版本 HTTP 状态  | 403       | 403       | PASS
AC2 | 业务员试算草稿版本错误码      | DRAFT_VERSION_FORBIDDEN | DRAFT_VERSION_FORBIDDEN | PASS
AC2 | 业务员试算已生效版本（反向对照）| 200      | 200       | PASS
AC2 | 规则编辑者试算草稿版本（反向对照）| 200      | 200       | PASS
AC3 | 样例 1 命中费率(bp)            | 1000      | 1000      | PASS
AC3 | 样例 1 毛提成(分)              | 85500     | 85500     | PASS
AC3 | 样例 1 人员合计(分)            | 81225     | 81225     | PASS
AC3 | 样例 1 每人金额               | principal 76950 / assist 4275 / platform 4275 | 同左 | PASS
AC3 | 样例 2 命中费率(bp)            | 800       | 800       | PASS
AC3 | 样例 2 毛提成(分)              | 129600    | 129600    | PASS
AC3 | 样例 2 人员合计(分)            | 116640    | 116640    | PASS
AC3 | 样例 2 每人金额               | principal 90720 / assist 12960 x2 / platform 12960 | 同左 | PASS
AC3 | 样例 3 命中费率(bp)            | 500       | 500       | PASS
AC3 | 样例 3 毛提成(分)              | 251000    | 251000    | PASS
AC3 | 样例 3 人员合计(分)            | 225900    | 225900    | PASS
AC3 | 样例 3 每人金额               | principal 225900 / platform 25100 | 同左 | PASS
AC3 | 样例 4 命中费率(bp)            | 1000      | 1000      | PASS
AC3 | 样例 4 毛提成(分)              | 10000     | 10000     | PASS
AC3 | 样例 4 人员合计(分)            | 9000      | 9000      | PASS
AC3 | 样例 4 每人金额               | principal 8000 / assist 1000 / platform 1000 | 同左 | PASS
AC3 | 样例 5 命中费率(bp)            | 2000      | 2000      | PASS
AC3 | 样例 5 毛提成(分)              | 200000    | 200000    | PASS
AC3 | 样例 5 人员合计(分)            | 200000    | 200000    | PASS
AC3 | 样例 5 每人金额               | principal 200000 / platform 0 | 同左 | PASS
合计 27 项，PASS 27 项，FAIL 0 项
```

干净副本复跑（把源码复制到空目录、不带本地虚拟环境与缓存）同样全绿，
完整过程见 `docs/checks/clean-run.log`。

---

## 6. 验收标准对应关系

| 验收标准 | 实现位置 | 测试用例 | 判定方式 |
| --- | --- | --- | --- |
| 1. 调用 100 次后 comm_calc_record 表行数不变 | `app/db.py` 的 `read_only_session()`（`SET TRANSACTION READ ONLY`）、`app/main.py` 的接口处理 | `tests/test_ac1_no_write.py`（4 个用例） | 连续 100 次调用 200，前后 `count(*)` 断言相等且为 0；另含全表行数快照对比与只读事务写操作被数据库拒绝的反向证明 |
| 2. 业务员试算草稿版本返回 403 | `app/iam.py` 的 `can_simulate_draft`、`app/main.py` 的 403 分支 | `tests/test_ac2_draft_forbidden.py`（4 个用例） | 业务员带 `draft_version_id` → 403 `DRAFT_VERSION_FORBIDDEN`；并有业务员试算已生效版本 200、编辑者试算草稿 200 的双向对照 |
| 3. README 中 5 个样例请求的响应金额与手算结果一致 | `docs/samples.json`（手算真源）、`tools/emit_samples.py`（生成真实响应） | `tests/test_ac3_readme_samples.py`（3 个用例） | 逐字段比对命中费率 / 毛提成 / 每人金额 / 人员合计；并断言 README 文本确实写了 5 个样例 |

另有边界与失败用例：`tests/test_validation_and_edges.py`（11 个）、`tests/test_rate_limit.py`（2 个）。

---

## 7. 只读保证是怎么做到的

三层保证，任意一层单独成立即可阻止写库：

1. **数据库层**：接口处理全程在 `SET TRANSACTION READ ONLY` 事务里，PostgreSQL 在服务端拒绝任何写语句；
   `tests/test_ac1_no_write.py::test_ac1_transaction_is_read_only_at_database_level` 直接在同一个只读事务里
   发 INSERT，断言数据库报 read-only 错误。
2. **代码层**：`app/repository.py` 只提供 SELECT 语义的查询函数，没有任何 INSERT / UPDATE / DELETE；
   `app/engine.py` 是纯函数，输入请求与规则行，输出金额与 trace，不持有会话。
3. **行为层**：`comm_calc_record` 表由结算模块写，本接口从不触碰；AC1 用例对该表做前后行数断言。

---

## 8. 目录结构

```
app/
  main.py          # FastAPI 应用与接口实现
  engine.py        # 试算引擎（纯计算，不触库）
  repository.py    # 规则与版本读取（只读）
  models.py        # SQLAlchemy 2 模型
  db.py            # 引擎 + 只读会话
  schemas.py       # 请求 / 响应模型
  iam.py           # 身份与角色（IAM 接口桩）
  ratelimit.py     # 每人每分钟 60 次限流
  config.py        # 配置（只从环境变量读）
alembic/           # 数据库迁移
tests/             # pytest 用例
  seed_data.py     # 规则夹具数据（测试与样例生成共用）
tools/
  emit_samples.py  # 生成 README 里的 5 个样例真实响应
docs/
  samples.json            # 5 个样例的请求 + 手算过程 + 期望金额
  samples.responses.json  # 5 个样例的真实响应（由工具生成）
  checks/                 # 验收证据（测试日志、状态表）
run-checks.sh / .ps1      # 一键复跑入口
```

---

## 9. 对接点说明

| 依赖 | 本单做法 | 真实对接时要改哪里 |
| --- | --- | --- |
| S2-IAM（身份、角色与数据范围） | 用请求头桩 `HeaderIamResolver` 解析操作者与角色 | 替换 `app/iam.py` 里的解析器实现 `resolve_principal(headers) -> Principal`；接口层与试算逻辑不用改 |
| 提成规则表（其它工单） | 自带 Alembic 迁移建了 `commission_rule_version` / `commission_rule` / `commission_rule_tier` / `commission_rule_alloc` / `comm_calc_record` 五张表 | 若平台已有同名词段，以平台表结构为准，调整 `app/models.py` 与迁移即可，引擎逻辑与接口契约不变 |
| Redis（限流） | 默认进程内滑动窗口；设置 `COMMISSION_REDIS_URL` 后自动切到 Redis 实现 | 无需改代码，多实例部署时务必配置该变量 |

---

## 10. 已知缺口

- 规则表的字段与「提成规则表」工单的最终结构可能不同：本单自带了可运行的建表迁移，
  平台集成时以平台表结构为准，接口契约与计算逻辑不受影响。
- 身份与角色来自请求头桩，未接真实 IAM 的数据范围（org/site）过滤逻辑；接入 IAM 后由 IAM 返回
  可见的 org/site，本接口按返回值过滤。
- 限流默认是单进程实现；多实例部署必须配置 Redis 才会全局生效。
- 未实现结算落库接口（`comm_calc_record` 的写入），本单范围只到试算。

