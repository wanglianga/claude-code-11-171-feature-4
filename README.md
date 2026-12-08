# 兴趣社区讨论与跨社区分享应用（共享稿成稿关系）

一个完整的全栈演示系统：成员申请加入社区、经社区主批准后发帖，值班审核员按本社区**明示规则**先审再公开；
作者可修改、撤回本人内容；跨社区分享严格隔离讨论、回复、引用、搜索、通知与举报可见性。

- **前端**：React 18 + TypeScript + Vite（纯函数组件 + Hooks，无 UI 框架依赖）
- **后端**：FastAPI + SQLAlchemy 2 + Pydantic 2
- **持久化**：SQLite（单文件，命名卷持久化）
- **时间**：可手动推进的**逻辑日历**（整数日），不使用真实时间戳，不预填更新时间
- **数据**：全部为虚构账号、虚构内容；不接任何社交平台，不做自动内容识别

## 一、成稿关系的选择（题目允许二选一，本系统实现第一种）

题目允许两种结构，本系统实现并完整交付 **A. 共享稿（多个社区共用一份作者正文）**：

| 维度 | 本系统实现（共享稿） |
| --- | --- |
| 作者正文 | 多个社区共用同一份来源稿（`Post` + 不可变 `PostVersion`），作者只改这一份 |
| 各区讨论 | 每个社区一条 `Share`，讨论回复、审核记录彼此独立，绝不合并 |
| 新版本生效 | **新正文须所有在区（ACTIVE）社区都批准才共同替换**；慢社区拖住其他处 |
| 对外承诺 | 任意时刻只有一个“当前承诺版本”= 所有在区社区已批准版本号的最小值 |
| 每区新文 | 始终先审后公开；批准永远钉住提交时的不可变文本快照，**批准不跨区通用** |
| 旧文确认有误 | 立即停止错文作为现行指引、改挂“待更正说明”，不为等审批继续展示错内容，也不自动猜地址 |
| 撤回/删源 | 撤回只停本人在该区的公开内容并保留合法回复占位；删来源不静默删他区已获准内容，转为只读快照并标明来源状态 |

> 题目中的另一种“独立稿（按社区生成独立稿、先批处先更新、需维护多份正文与更正去向）”**未实现**，
> 按题目要求“只须实现选定成稿结构”。单区发帖、多区分享、回复引用、作者改删、举报、版务理由及通知均已完整实现。

## 二、一键启动（Docker，推荐）

```bash
cd /workspace/171-feature-4
docker compose up --build        # 首次构建并启动，浏览器打开 http://localhost:8000
```

- 容器入口 `backend/entrypoint.sh`：首次启动自动播种虚构数据（逻辑日第 1 日）；数据库已存在则保留演示进度。
- 重置演示：`docker compose down -v && docker compose up --build`
- SQLite 数据位于命名卷 `app-data`（容器内 `/app/data/app.db`）。
- 同一容器同时提供 API 与前端页面；FastAPI 自带交互式文档：`http://localhost:8000/docs`。

> 说明：本验证容器未安装 Docker 守护进程，无法在此处实际执行镜像构建；
> Dockerfile/compose 已按多阶段构建规范编写（`npm run build` 会构建 React 父应用与 `/console` 复核台两个入口，
> `COPY backend/` 含裁定原文数据），入口脚本已通过 `sh -n` 语法检查；
> 等价的本地“构建前端 + venv 跑 uvicorn 托管 dist + 真实浏览器”全链路已实际执行并通过（见第六、七节与 `verify-171-4/REPORT.md`）。

## 三、本地开发启动（无需 Docker）

要求使用仓库约定的运行时（Python 3.12、Node 22，本容器固定路径 `/opt/python-3.12/bin/python3`、`/opt/node-22/bin/node`）。

```bash
# 1) 后端
cd /workspace/171-feature-4
/opt/python-3.12/bin/python3 -m venv .venv
.venv/bin/pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r backend/requirements.txt
cd backend
../.venv/bin/python seed_data.py                 # 初始化 SQLite 到第 1 日基线（含 171-4 的 ben/duty/P/Q/R）
STATIC_DIR=../frontend/dist ../.venv/bin/python -m uvicorn app.main:app --port 8000

# 2) 前端（另开终端，热更新）
cd /workspace/171-feature-4/frontend
/opt/node-22/bin/npm install --registry=https://registry.npmmirror.com
/opt/node-22/bin/npm run dev                     # http://localhost:5173 ，/api 代理到 8000
```

也可只构建前端后由后端统一托管：`npm run build` 后用上面的 `STATIC_DIR` 方式访问 `http://localhost:8000`。
构建产出两个页面：React 父应用 `/` 与 171-4 轻量复核台 `/console`。

## 四、测试账号（全部虚构，密码统一 `pass1234`）

| 账号 | 身份 | 资格 |
| --- | --- | --- |
| `alice` | 林安安，活动作者 | 甲、乙、丙成员（**不是**丁区成员） |
| `ben` | 白本（171-4 本方作者） | 甲、乙成员；**甲区被 P、Q 两项独立投稿限制，乙区被 R 限制** |
| `duty` | 值班主任（171-4 值班审核员） | **甲、乙两区在岗审核员**，可在 `/console` 跨 c1/c2 撤销限制、核对与打开原文 |
| `modjia` / `modyi` / `modbing` / `modding` | 甲/乙/丙/丁 社区主兼审核员 | 各自社区 |
| `karen` | 甲区审核员 | 甲（可演示授岗/撤岗；也可撤销 Q） |
| `ella` | 乙区审核员 | 乙 |
| `frank` | 房克明 | 甲 + 乙成员 |
| `gina` | 金娜 | 乙成员 |
| `henry` | 韩磊 | 丙成员 |
| `ivan` | 艾文 | 甲 + **丁（私密）**成员 |
| `dana` | 达娜 | 丁区成员 |
| `admin` | 平台管理员 | 全局审计 |

种子基线（第 1 日）：同一作者 `alice` 的 **100 字活动说明**（含错误地址“旧街十七号”）已在甲、乙、丙三社区分别审批公开；
丁区有一条私密书单帖；另有拼车征集帖（用于源稿删除）与甲区版务值班帖（用于本人帖举报回避）。

## 五、题目演示场景的页面操作路径

顶栏可随时“推进 1 日 / 2 日”。建议按下列顺序切换账号复现：

1. **新稿未齐而旧地址已知错误（样例主时间线）**
   - 登录 `alice` → 我的共享稿 → 《周六手作聚会活动说明》→ 版本/改稿：正文改为“新园路八号”，
     勾选“旧版本已确认有误”并填写待更正说明 → 提交。
   - 立即用 `frank/gina/henry` 查看三社区：**错文停展，只见待更正说明**。
   - 第 1 日由甲、丙审核员批准（审核队列）；乙不处理 → 三处对外承诺仍停在 v1。
   - 顶栏推进到第 3 日，乙审核员批准 → **三处共同替换**为新地址 v2，待更正解除。
2. **乙拒批**：任一作者向乙区发帖，`modyi/ella` 在审核队列拒批（必填理由）；本区保持待办不公开，不自动猜内容，
   作者通知中可见版务理由。
3. **源稿删除**：`alice` 打开《周末拼车征集》→ 删除来源稿（填原因）；甲、乙两区帖子变为**只读快照**并标明来源状态，
   合法回复保留，不会被静默删除。
4. **只一处撤成员资格**：`modyi` 在乙社区成员页对 `frank` 撤资格（填理由）；`frank` 立刻无法读乙区，
   但其甲区资格与内容完全不受影响。
5. **引用私密社区**：甲区帖内 `ivan` 的回复引用了丁区回复。`frank`（无丁区资格）只看到“无正文来源提示”；
   切换 `ivan/dana` 可看到引用正文。无权限者尝试引用他区回复会被后端拒绝。
6. **作者改文时另区刚通过**：在多区共享稿上提交修订，先在一个社区批准，查看其他社区仍展示旧当前承诺，
   “我的共享稿”页清楚显示每区“本区已批 / 待审 / 对外当前承诺”。
7. **审核员不办本人帖举报 & 撤岗即失权**：`frank` 举报《甲区版务值班安排》，`modjia` 处理会被拒（本人帖回避），
   换 `karen` 可结案；社区主撤销 `karen` 审核员后，其旧审核页面上的任何审批在后端直接 403。
8. **作者不能删他人合法回复**：帖子内只有本人回复可“本人撤回”；他人回复仅版务可带理由移除。
9. **分区搜索/通知不泄露**：用 `frank` 搜索“书单”无丁区结果；通知中心只收到本人或有权社区的消息。

## 六、171-4 甲乙复核台：投稿限制 P/Q/R 与裁定原文按需加载（本轮修复）

针对题面“值班审核员只想撤销一条投稿限制，旧前端却在显示结果前下载两区整份裁定原文、迟到的甲区原文盖住乙区”，在**不改动既有成员资格、稿件审核与已提交裁定**的前提下新增并修复了复核台：

- **入口**：React 父应用顶栏“甲乙复核台”（或直接打开 `http://localhost:8000/console`）。它是 Vite 多页构建中的独立轻量入口（原生 TS，产物约 8.5 KiB，不打包 React），与父应用共用 `cs_token` 登录态。
- **领域模型**：`posting_restrictions` 表保存按社区/作者/代号独立的限制。种子基线：`ben` 在**甲区 c1（jia, id=1）有 P(P-09)、Q(Q-17) 两条独立限制**，在**乙区 c2（yi, id=2）有 R(R-24)**；`duty` 是甲乙两区在岗审核员。每条限制带紧凑摘要（首屏列表/拒绝原因直接用）与 `original_key`（c1/c2）。
- **按需原文**：两份各 1800 条、约 187 KiB 的整份裁定原文存于 `backend/app/rulings/c1.json|c2.json`（与复现附件逐字一致），**仅在显式点击“查看裁定原文”或已办记录的“查看当前社区原文”时**经 `/api/console/zones/{c1|c2}/ruling` 获取；首屏状态接口只回数 KiB 紧凑 JSON，绝不预取原文；焦点停留/悬停不触发任何请求。原文端点支持配套差异延迟（默认 c1=750 ms、c2=110 ms，可用 `CONSOLE_RULING_DELAY_C1_MS/_C2_MS` 或 `?delay_ms=` 调整）。
- **竞态隔离**：前端用“区代际 generation + 最新打开序号 openSeq + 当前区”三重校验，迟到的他区响应真实返回但**丢弃不渲染**；切区立即清空面板。P3 实测 c1 迟到（859 ms/187 326 B）后面板始终只显示 c2 的 R-24。
- **判断不被减载跳过**：撤销单条只改该代号并留审计/通知；投稿闸门 `services.posting_gate` 在服务端实时汇总当前社区**全部** active 限制，并强制挂到 `create_post` 与跨区分享。撤 P 后投甲仍因 **Q** 被拒；撤 Q 后 ben 投甲成功进入既有审核队列（modjia 可批准）；乙区 **R 全程独立生效**，ben 投乙被 403 且不落库，modyi 在乙区推进 gina 稿件。
- **已办记录**：复核台“已办记录”合并限制撤销留痕与本社区既有已提交裁定（审核决定），每行可打开**当前社区**原文。
- **一键真实浏览器验证**（Playwright + 真实 Chromium，44 项断言，含请求顺序/字节/点击到可读时长/截图）：

```bash
bash verify-171-4/run.sh          # 构建→播种独立库→起服务(750/110ms)→浏览器断言→关服
```

完整请求顺序、用户操作、实际内容与前后对照见 **[`verify-171-4/REPORT.md`](verify-171-4/REPORT.md)** 与 `verify-171-4/evidence/`（`browser-evidence.json`、13 张截图、运行日志）。

## 七、验证方式与实际验证结论

以下均为本次交付中**实际执行过**的命令与结果（在 `backend/` 目录，venv 为 `/workspace/171-feature-4/.venv`）：

| 验证 | 命令 | 实际结果 |
| --- | --- | --- |
| 171-4 契约专项（P/Q/R 独立性、撤销权限、原文按需内容/延迟、真实投稿闸门与裁定推进，46 断言） | `../.venv/bin/python verify_171_4.py` | **46/46 通过** |
| 171-4 真实浏览器 E2E（冷开 850ms/24KiB/零原文、焦点经过资源量、差异延迟竞态、已办记录、React 投稿与两区审批，44 断言） | `bash verify-171-4/run.sh`（或 `node verify-171-4/browser_verify.mjs`） | **44/44 通过**；P1 核心 278 ms、脚本 10 007 B、原文请求 0；c2 可读 117–138 ms、c1 迟到 759–859 ms 被丢弃 |
| 复现附件原版缺陷对照（fixture `lab.py dist` + `verify-171-4/fixture_baseline_probe.mjs`） | `FIXTURE_BASE=http://127.0.0.1:<lab端口> /opt/node-22/bin/node verify-171-4/fixture_baseline_probe.mjs` | 确认冷开预取 c1+c2 原文 379 123 B、竞态 c1 覆盖 c2（`RACE_BUG_REPRODUCED=true`，截图存 `verify-171-4/evidence/13-*.png`） |
| 领域规则端到端（55 个断言，覆盖 A–P 全部场景；1 条通知收件人断言随新增 duty 账号更新为甲区版务名单） | `../.venv/bin/python verify_scenarios.py` | **55/55 通过** |
| HTTP 路由/认证/权限码冒烟（17 项） | `../.venv/bin/python verify_http.py` | **全部通过** |
| 真实 HTTP 端口主时间线（待更正→拖住→共同替换） | 起 uvicorn 后 `../.venv/bin/python verify_http_timeline.py` | **5 个检查点全部 OK** |
| 前端类型检查与生产构建（React 父应用 + `/console` 复核台双入口） | `npm run build`（`tsc -b && vite build`） | **零错误**，产出 `frontend/dist`（console 脚本 8.5 KiB） |
| 100 字基线 | 种子脚本输出 | v1/v2 正文均为 **100 字符** |
| 容器入口 | `sh -n entrypoint.sh` + 临时库首启模拟 | 语法 OK，首启自动播种 15 用户、逻辑日 1（含 ben/duty 与 P/Q/R） |

关键可追查能力：

- **读取记录**：普通成员打开分区帖才记录“人 × 分享 × 实际读到的版本 × 逻辑日”，同版本去重；
  前端“我的读取记录”与作者侧“成员读取追查”均可查。
- **审计**：申请、批准/拒批理由、撤岗、撤回、举报处置、待更正标记全部落 `audit_events`，
  社区版务可看本区审计，`admin` 可看全局审计。
- **快照核对**：审批项冻结提交文本；若快照与不可变版本不一致，审批返回 409 `snapshot_mismatch`。

## 八、目录结构

```
.
├── Dockerfile                 # 多阶段：Node 构建前端（含 /console 双入口）→ Python 运行时托管
├── docker-compose.yml         # 一键启动 + 命名卷持久化 + 健康检查
├── verify-171-4/              # 171-4 专项：REPORT.md、browser_verify.mjs（44 项真实浏览器断言）、run.sh、evidence/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI 入口、静态托管、/console 页面、SPA 回退
│   │   ├── models.py          # ORM（用户/社区/共享稿/版本/分享/审核/回复/引用/举报/通知/审计/读取记录/投稿限制）
│   │   ├── services.py        # 全部领域规则与权限边界（含投稿限制闸门，发帖/跨区分享强制过闸）
│   │   ├── routers/
│   │   │   ├── console.py     # 171-4 甲乙复核台：紧凑状态/撤销/投稿核对/按需裁定原文（差异延迟）
│   │   │   ├── communities.py / posts.py / moderation.py / misc.py
│   │   ├── rulings/           # c1.json / c2.json：甲乙两区整份裁定原文（各 1800 条，按需返回）
│   │   ├── serializers.py schemas.py deps.py security.py database.py
│   ├── seed_data.py           # 虚构种子（重建基线；含 ben 的 P/Q/R 与 duty 跨区审核员）
│   ├── verify_171_4.py        # 171-4 契约 46 断言
│   ├── verify_scenarios.py    # 55 项领域场景断言
│   ├── verify_http.py         # HTTP 冒烟
│   ├── verify_http_timeline.py# 真实端口主时间线
│   └── entrypoint.sh
└── frontend/
    ├── console.html           # 171-4 轻量复核台入口（Vite 多页入口之一）
    ├── src/console/console.ts # 复核台逻辑：按需加载 + 代际竞态守卫 + 已办记录
    └── src/（React 父应用：pages、components、api.ts、state.tsx、types.ts、styles.css）
```
