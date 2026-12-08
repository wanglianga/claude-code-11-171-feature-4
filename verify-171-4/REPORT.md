# 171-4 交付与真实浏览器验证报告：甲/乙复核台按需加载裁定原文与竞态隔离

> 题目：值班审核员打开甲区复核台，只想撤销一条投稿限制，旧实现却在显示处理结果前下载甲、乙两个社区的整份裁定原文；切到乙区看原文时，迟到的甲区内容还会盖住乙区。
> 本报告所有数字均来自本次在本机用**真实 Chromium（Playwright 1.65.1 自带 Chromium 159，headless，1280×900，每阶段全新 BrowserContext）**对修订后父应用的实际运行，原始数据见 `evidence/browser-evidence.json`、`evidence/run-sh.log` 与 13 张截图。

## 一、结论

- 浏览器端到端断言 **44/44 通过**（`node browser_verify.mjs`，退出码 0；一键脚本 `run.sh` 同样 44/44）。
- 后端 171-4 契约专项 **46/46 通过**（`backend/verify_171_4.py`）。
- 既有回归全绿：领域场景 **55/55**（`verify_scenarios.py`，其中 1 条通知收件人断言随新增 `duty` 账号更新为按甲区版务名单核对，意图不变）、HTTP 冒烟全部通过（`verify_http.py`）、真实端口主时间线 5 个检查点全 OK（`verify_http_timeline.py`）。
- 前端 `tsc -b && vite build` 零错误，同时产出 React 父应用（`dist/index.html` + 182.7 KiB 主包）与独立轻量复核台（`dist/console.html` + **8.5 KiB** `console-*.js`）。
- 复现附件原版缺陷已在真实浏览器确认：冷开即预取 `/c1-rules.js`（188 994 B）与 `/c2-rules.js`（189 006 B），且竞态下迟到 c1 覆盖 c2（`evidence/13-fixture-original-race-bug.png`，探针输出 `RACE_BUG_REPRODUCED=true`）。

题面硬指标（最终 `run.sh` 那次运行，证据 JSON `summary=44/44`）：

| 指标 | 要求 | 实测 | 结论 |
| --- | --- | --- | --- |
| 冷开复核台→撤销 P→核对投稿结果 | ≤ 850 ms | 核心 **278 ms**（就绪后交互 63 ms；含显式核对全程 591 ms；首次手工跑为 175 ms） | ✅ |
| 该窗口脚本响应体合计 | ≤ 24 KiB | **10 007 B（9.77 KiB）**＝`console-*.js` 9 296 B + `modulepreload-polyfill` 711 B | ✅ |
| 冷开窗口请求任何区裁定原文 | 0 个 | **0**（P1 请求 #1–#8 中无 `/ruling`） | ✅ |
| 仅焦点停在甲区入口后离开的原文资源 | 0 | 6 个请求全为页面/脚本/紧凑状态；脚本 10 007 B、全部响应体 23 311 B；**ruling 0 B** | ✅ |
| c1 实际打开点击→正文可读（配套 750 ms 延迟） | 记录时长 | 页面计时 **759.2 ms**（墙钟 889 ms），响应 187 326 B / 1800 条 | ✅ |
| c2 实际打开点击→正文可读（配套 110 ms 延迟） | 记录时长 | 页面计时 **117.6 ms**（墙钟 213 ms），响应 187 337 B / 1800 条 | ✅ |
| 竞态：c1 先点、立即切 c2 点 c2 | 迟到 c1 不得覆盖 c2 | c2 **137.5 ms** 可读（R-24）；c1 迟到 **859 ms / 187 326 B** 回来后被代际守卫丢弃（`dropped:true, rendered:false`）；随后 1.5 s 内面板始终 `data-ruling-zone=c2`，无 Q-17 内容 | ✅ |
| 从已办记录打开当前社区原文 | 可打开 | P 撤销记录行按钮 → 仅请求 `/api/console/zones/c1/ruling` → 显示甲区 Q-17 原文 | ✅ |
| 撤 P 后投稿 | 仍因 Q 拒绝 | 闸门 blockers=`[Q]`，页面红色“核对结果：拒绝投稿…Q（Q-17）” | ✅ |
| Q 也撤销后本方投稿 | 应能送审 | 闸门 `allowed=true`；ben 在 React 父应用向甲区真实投稿成功，生成 pending 审核分享（post id=5 / share id=8），modjia 在甲区审核队列批准后 `active/full` | ✅ |
| 乙区 R 同期 | 仍生效、跨区独立 | 甲区 P/Q 撤销后 c2 状态仍 `[R active]`；ben 向乙区真实投稿被 403 `posting_restricted`（含 R-24）且事务回滚未落库；gina 乙区待审稿由 modyi 在**乙区**审核队列批准 | ✅ |

## 二、缺陷根因与修复设计

冻结复现产物 `/task-input/fixture.zip`（题 171-4）的 `dist/appeal.js` 把两个缺陷写得很典型，修订版在父应用中逐一消除：

1. **首屏 eager 预取两区整份原文**。旧样例第 11 行 `const cached={c1:import('/c1-rules.js'),c2:import('/c2-rules.js')}` 在模块加载时就并发下载两份各约 189 KiB、1800 条的裁定原文（合计 379 123 B 脚本），远早于用户点击。
   - 修复：裁定原文成为后端只读数据 `backend/app/rulings/c1.json`、`c2.json`（内容与附件资产逐字一致：首条分别为“甲区裁定 Q-17…”“乙区裁定 R-24…”，各 1800 条），仅由 `GET /api/console/zones/{c1|c2}/ruling` 在**显式点击**时返回；复核台首屏只取紧凑状态 `GET .../state`（c1 约 3.3 KiB、c2 约 2.0 KiB，含限制代号/摘要/已办记录/闸门结果，**不含 clauses**）。
   - 复核台本身是父应用 `npm run build` 的**第二个 Vite 入口** `frontend/console.html` + `frontend/src/console/console.ts`（原生 TS，零框架依赖，产物 8.5 KiB），由 FastAPI 在 `/console` 与 `/console.html` 托管；React 父应用顶栏新增“甲乙复核台”入口（`frontend/src/App.tsx`），登录页新增 `ben`、`duty` 速填账号。
   - 入口**不绑定** `focus/mouseenter/pointerover` 等任何预取事件；“焦点停在入口后离开”不产生任何原文请求（P2 实证）。

2. **异步响应无代际守卫，迟到内容覆盖当前区**。旧样例点击处理 `const key=pick.value, me=++turn; const result=await cached[key]; panel.textContent=...` 在 `await` 后不校验 `me===turn`/当前选择，c1（750 ms）晚于 c2（110 ms）返回时无条件写面板。
   - 修复（`frontend/src/console/console.ts` 的 `openRuling`）：每次切区 `generation++` 并立即清空面板为“尚未打开”提示；每次打开 `openSeq++`；响应回来后必须同时满足 `myGeneration===generation && myOpen===openSeq && key===currentZone` 才渲染，否则记一条 `[console1714] 丢弃迟到/过期的 …` 控制台日志并写入 `window.__console1714.timings`（`dropped:true`）。
   - **不 abort 在途请求**：c1 迟到响应仍真实返回（P3 抓到 187 326 B、+948 ms 响应完成），只是不落地——这正是题面“甲区迟到内容回来后页面仍只显示乙区原文，切回该区之前不能让它重现”的严格语义。

3. **P/Q/R 必须是独立判断，不能因减少加载而跳过**。
   - 新增 ORM `PostingRestriction`（`backend/app/models.py`）：`(社区, 作者, 代号)` 唯一，字段含 `code/ruling_no/summary/original_key/status/撤销人/日/理由`。种子为专用本方作者 `ben`（白本，甲+乙成员）建立：甲区 `P(P-09)`、`Q(Q-17)` 两条 active；乙区 `R(R-24)` 一条 active。另建跨两区值班审核员 `duty`（值班主任，甲/乙均为 approved moderator），对应题面“值班审核员”在同一复核台切区操作；既有 `modjia/karen/modyi/ella` 权限与流程不变。
   - 领域服务 `services.posting_gate / active_restrictions / assert_posting_allowed / revoke_restriction`：闸门**实时汇总当前社区该作者全部 active 限制**，返回所有 blockers；撤销只把指定 `(社区,作者,代号)` 置 revoked，写 `audit_events`（`console.restriction.revoke`）与作者通知，不触碰其他代号、其他社区。
   - 真实投稿路径强制过闸：`services.create_post`（多社区逐个校验）与 `share_existing_post` 在成员资格校验后调用 `assert_posting_allowed`，有任何 active 限制即抛 `DomainError("posting_restricted", 403)`，错误信息列出**全部**生效代号与裁定摘要；路由回滚事务，被拒稿件不落库（P6b 实证）。因此前端无论加载多少内容、走 React 表单还是 API，都不可能跳过 Q/R 判断。

4. **从已办记录打开当前社区原文**。`GET /api/console/zones/{key}/state` 的 `records` 合并两类已办：本台的限制撤销留痕（含代号/裁定号/撤销日/处理人/理由）与本社区**已提交的历史裁定**（`review_items` 已决定记录，即既有稿件审核/批准/拒批，原样保留）。每行带 `original_key=当前区`，“查看当前社区原文”按钮调用同一个竞态安全的 `openRuling(当前区)`；P4 用 P 撤销记录验证只请求 c1 原文并显示 Q-17。

5. **所有后续实际操作使用当前社区**。复核台所有接口以路径中的 `zone_key→community.slug`（c1→`jia` id=1，c2→`yi` id=2）解析社区并逐区做审核员权限校验（`duty` 两区可操作；`modjia` 调 c2 撤销返回 403，专项脚本覆盖）。P5/P6 的真实投稿与裁定推进走父应用既有链路：ben 甲区投稿→`ReviewItem` 进入甲区审核队列→modjia 在 React `审核队列` 批准（快照/回避/岗位等既有规则全部照旧）；ben 乙区投稿被 R 拒；gina 乙区投稿→modyi 在乙区队列批准。

## 三、真实浏览器请求顺序（最终 run.sh 运行，节选）

### P1 冷开复核台 + 撤 P + 核对（窗口内无原文）

| # | 方法 | 资源类型 | 状态 | 响应体 | 请求时刻(相对 goto) | 路径 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | GET | document | 200 | 9 355 B | +7 ms | `/console` |
| 2 | GET | script | 200 | 9 296 B | +38 ms | `/assets/console-pLgyrNMl.js` |
| 3 | GET | script | 200 | 711 B | +39 ms | `/assets/modulepreload-polyfill-B5Qt9EMX.js` |
| 4 | GET | fetch | 200 | 122 B | +73 ms | `/api/auth/me`（预置 `cs_token`=duty） |
| 5 | GET | fetch | 200 | 557 B | +87 ms | `/api/console/zones`（选择有权限的起始区） |
| 6 | GET | fetch | 200 | 3 275 B | +126 ms | `/api/console/zones/c1/state`（P,Q + 3 条历史裁定记录 + gate P,Q） |
| 7 | POST | fetch | 200 | 3 332 B | +240 ms | `/api/console/zones/c1/restrictions/P/revoke`（返回撤销后新状态：active=[Q]） |
| 8 | POST | fetch | 200 | 461 B | +337 ms | `/api/console/zones/c1/posting-check`（显式核对，blockers=[Q]） |

核心计时从 goto 到“结果中阻断代号恰好只剩 Q”的 DOM 条件成立 = **278 ms**；脚本响应体 #2+#3 = **10 007 B**；无 `/ruling` 请求。截图 `01-p1-cold-p-revoked-q.png`：P 卡片“已于第1日撤销（值班主任…）”，Q 仍“生效中”，红色核对结果因 Q-17 拒绝，原文面板仍是“尚未打开原文”提示。

### P2 焦点经过入口但不点击（离开前停留 600 ms）

请求仅 #1–#6（与 P1 同款页面/脚本/`/me`/`/zones`/`c1/state`），共 6 个请求；脚本 10 007 B、全部响应体 23 311 B；`/ruling` 请求 0、原文字节 0。截图 `02-p2-focus-c1-entry.png`。

### P3 差异延迟竞态（c1 先开→切 c2→开 c2）

| # | 方法 | 类型 | 状态 | 响应体 | 请求/响应相对时刻 | 路径 |
| --- | --- | --- | --- | --- | --- | --- |
| 1–6 | — | — | 200 | — | 冷启动同款 | `/console`、console.js、polyfill、`/me`、`/zones`、`c1/state` |
| 7 | GET | fetch | 200 | **187 326 B** | 请求 +144 / 响应 +948 ms（服务端 c1 延迟 750 ms） | `/api/console/zones/c1/ruling` |
| 8 | GET | fetch | 200 | 2 016 B | +190 / +201 ms | `/api/console/zones/c2/state`（切区） |
| 9 | GET | fetch | 200 | **187 337 B** | 请求 +238 / 响应 +373 ms（c2 延迟 110 ms） | `/api/console/zones/c2/ruling` |

页面侧点击到可读：c2 = **137.5 ms**（首条“乙区裁定 R-24。R 仍限制在读书讨论栏投稿，不受甲区复核影响。”）；c1 响应在其点击后 **859 ms** 到达并被丢弃（计时对象 `{key:'c1', clickToReadyMs:767, clauseCount:1800, dropped:true, rendered:false}`），c2 计时 `{rendered:true}`。c1 回来后及再等 1 s，面板 `data-ruling-zone="c2"` 且只含 c2 内容。截图 `03-p3-race-c2-only-after-c1-late.png`。

干净单次打开（P3b/P3c）：c1 点击→正文可读 **759.2 ms**（187 326 B，截图 `04`）；切到 c2 后 **117.6 ms**（187 337 B，截图 `05`）。

### P4 已办记录打开当前社区原文

`#records-list tr[data-record-code="P"]` 行（“限制撤销 / 已撤销限制 P / P-09 / 第1日 / 值班主任 / 值班审核员在复核台撤销该独立投稿限制”）内按钮 → 仅新增 #7 `GET /api/console/zones/c1/ruling`（187 326 B），面板显示甲区 Q-17 原文。截图 `06`。

### P5/P6 父应用真实业务闭环（React UI 真实登录与点击，截图 07–12）

- P5a：duty 在复核台撤销 Q → `#post-result[data-can-submit="true"]`“可送审”，active 计数 0（`07`）。
- P5b：Playwright 用真实登录页以 `ben/pass1234` 登录 React 父应用 → 社区→甲社区·手作邻里→发帖/跨区分享（默认仅勾选甲区，高亮社区=`["甲社区·手作邻里"]`）→ 提交《1714浏览器验证·甲区投稿·164331》→ 成功 toast“共享稿已创建，向 1 个社区分别提交待审”；API 核对 post id=5、甲 share id=8 `status=pending`（`08`）。
- P5c：modjia 真实登录 → 甲社区→审核队列 → 该稿卡片点“批准（仅本区）”（`window.prompt` 由浏览器自动接受空说明）→ toast“已批准（仅对本区该版本生效）”；API：review item `approved/decided_by=modjia`，share `active/display_mode=full`（`09`）。
- P6a：duty 切到乙区 → R 卡片 `active`（`[{code:'R',status:'active'}]`），核对结果因 R-24 拒绝，打开 c2 原文显示 R-24（`10`）。
- P6b：ben 登录 React → 乙社区·慢工生活区→发帖（默认仅乙区）→ 提交《…乙区投稿·164335》→ 红色错误 toast：“你在「乙社区·慢工生活区」仍有 1 项生效中的投稿限制：R。R（R-24）乙区裁定 R-24…。请值班审核员…逐项撤销…”；API 列表无该标题帖子（回滚）（`11`）。
- P6c：gina 经真实 API 向乙区投稿《1714浏览器验证·乙区读书会·164336》成功；modyi 真实登录 → 乙社区→审核队列批准 → item `approved/decided_by=modyi`（`12`）。

### 附件原版缺陷对照（同一台 Chromium，`python lab.py dist` + 仓库内探针 `verify-171-4/fixture_baseline_probe.mjs`，截图 `13`）

冷开 `/index.html` 后约 75 ms 内即出现：`appeal.js` 1 123 B、`/c1-rules.js` 188 994 B（750 ms 延迟）、`/c2-rules.js` 189 006 B（110 ms 延迟）——两个区整份原文在任何点击前已下载。竞态复现：默认 c1 点 `#history` → 立即选 c2 点 `#history` → c2 先渲染 R-24 → 约 750 ms 后 c1 续体无条件覆写，最终 `select=c2` 而 `section` 文本为“c1 甲区裁定 Q-17…”，探针判定 `RACE_BUG_REPRODUCED=true`。

## 四、复现方式

### 一键（本容器已具备运行时与 Playwright 浏览器）

```bash
cd /workspace/171-feature-4
# 首次：后端依赖与前端依赖（若尚未安装）
/opt/python-3.12/bin/python3 -m venv .venv
.venv/bin/pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r backend/requirements.txt
(cd frontend && /opt/node-22/bin/npm install --registry=https://registry.npmmirror.com)
# 一键：构建 → 播种独立库 /tmp/1714-verify/app.db → 起服务(750/110ms 延迟) → 44 项浏览器断言 → 关服
bash verify-171-4/run.sh
```

产物：`verify-171-4/evidence/browser-evidence.json`（全部请求/断言/计时）、`run-sh.log`（完整控制台）、`01`–`13` 截图。

### 分步（手动）

```bash
cd /workspace/171-feature-4/backend
APP_DB_PATH=/tmp/1714-browser/app.db ../.venv/bin/python seed_data.py
APP_DB_PATH=/tmp/1714-browser/app.db \
STATIC_DIR=/workspace/171-feature-4/frontend/dist \
CONSOLE_RULING_DELAY_C1_MS=750 CONSOLE_RULING_DELAY_C2_MS=110 \
../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
cd ../verify-171-4 && /opt/node-22/bin/node browser_verify.mjs
```

后端契约与既有回归：

```bash
cd /workspace/171-feature-4/backend
../.venv/bin/python verify_171_4.py        # 46/46
../.venv/bin/python verify_scenarios.py      # 55/55
../.venv/bin/python verify_http.py           # 全部通过
# 时间线脚本需先在 8000 端口起一个种子基线服务：
../.venv/bin/python seed_data.py && STATIC_DIR=../frontend/dist ../.venv/bin/python -m uvicorn app.main:app --port 8000 &
../.venv/bin/python verify_http_timeline.py  # 5 检查点 OK
```

Docker 一键启动（交付配置，本容器无 Docker 守护进程，未在此处实际构建镜像；前端多入口构建与后端托管路径已在本机以等价方式实际验证）：

```bash
cd /workspace/171-feature-4 && docker compose up --build   # http://localhost:8000
# 复核台：http://localhost:8000/console ；React 父应用：http://localhost:8000/
```

## 五、测试账号（密码统一 `pass1234`，均为虚构数据）

| 账号 | 身份 | 171-4 用途 |
| --- | --- | --- |
| `duty` | 值班主任 | 甲、乙两区在岗审核员；复核台跨 c1/c2 撤销 P/Q、竞态核对、已办记录打开原文 |
| `ben` | 白本（本方作者） | 甲区被 P、Q 两项独立限制；乙区被 R；用于真实 React 投稿验证 |
| `modjia` / `karen` | 甲社区主 / 甲区审核员 | 甲区既有审核队列批准 ben 解除限制后的投稿；karen 也可撤销 Q（专项脚本覆盖） |
| `modyi` / `ella` | 乙社区主 / 乙区审核员 | 乙区审核队列批准 gina 稿件；验证当前社区裁定推进 |
| `gina` | 乙区成员 | 无限制对照账号，产生乙区待审稿供 modyi 推进 |
| 其余既有账号 `alice/frank/.../admin` | 不变 | 既有 55 场景与全部原功能回归 |

## 六、交付/改动清单

**新增**
- `backend/app/routers/console.py`：`/api/console` 下 zones/state/revoke/posting-check/ruling（区映射、逐区审核员权限、可配差异延迟、只读原文）。
- `backend/app/rulings/c1.json`、`c2.json`：与附件冻结资产逐字一致的 1800 条裁定原文（各约 187 KiB）。
- `backend/verify_171_4.py`：46 项 HTTP/领域契约断言。
- `frontend/console.html`、`frontend/src/console/console.ts`：独立轻量复核台入口（按需加载 + 三重竞态守卫 + 已办记录原文）。
- `verify-171-4/`：`browser_verify.mjs`（44 项真实浏览器断言）、`run.sh`（一键）、`REPORT.md`（本报告）、`evidence/`（JSON/日志/13 截图）。

**修改（保持既有功能与数据模型兼容，`Base.metadata.create_all` 会自动建新表）**
- `backend/app/models.py`：新增 `PostingRestriction`。
- `backend/app/services.py`：限制闸门/撤销/汇总；`create_post`、`share_existing_post` 接入强制闸门。
- `backend/app/schemas.py`：`ConsoleRevokeIn`；`backend/app/main.py`：挂载 console 路由与 `/console` 页面。
- `backend/seed_data.py`：新增 `ben`+P/Q/R、`duty` 跨区审核员（置于既有场景之后，不影响原种子断言数据）。
- `frontend/vite.config.ts`：多页入口（main + console）；`frontend/src/App.tsx` 顶栏入口；`frontend/src/styles.css` 入口样式；`frontend/src/pages/LoginPage.tsx` 账号速填。
- `backend/verify_scenarios.py`：1 条通知收件人断言随新增甲区版务 `duty` 更新为 `{modjia,karen,duty}` 历史名单（断言强度不变）。
- 仓库内既有文本文件统一了 CRLF→LF（内容无变化；同时避免 `entrypoint.sh` 在 Linux 容器中因 CR 出错）。

**保留未动**：原社区成员资格与逐区权限、共享稿/版本/快照审核、举报/通知/审计/读取记录、已提交裁定与全部既有页面与 `verify_http*` 脚本；Dockerfile/Compose 一键启动结构不变（`npm run build` 自动构建两个入口，`COPY backend/` 含 `app/rulings/`）。
