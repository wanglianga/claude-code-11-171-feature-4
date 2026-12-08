// 171-4 真实浏览器端到端验证（Playwright + 本机 Chromium）。
//
// 覆盖题面全部测量与行为协议：
//  P1 冷开复核台 → 850ms 内撤销 P + 核对投稿结果（Q 仍拒绝）；脚本响应体 ≤24KiB；零原文请求
//  P2 焦点停在甲区原文入口后离开：只经过入口未打开时的资源量（零原文）
//  P3 配套差异延迟（c1=750ms / c2=110ms）：点 c1 原文 → 立即切 c2 点 c2 原文；
//     记录点击→可读时长；c1 迟到响应回来后面板仍只显示 c2，切回前不得重现
//  P3b/P3c 干净打开 c1/c2 的点击→正文可读时长与实际内容
//  P4 从已办记录打开当前社区(c1)原文
//  P5 撤销 Q → 闸门放行 → 真实 React 父应用以 ben 向甲区投稿送审 → modjia 在甲区审核队列批准推进
//  P6 c2 的 R 仍生效：ben 在 React 父应用向乙区真实投稿被 R 拒绝；gina 乙区待审稿由 modyi 在乙区批准
//
// 运行：node verify-171-4/browser_verify.mjs
// 前置：后端已用 /tmp/1714-browser/app.db 播种并在 127.0.0.1:8000 运行，
//       且 CONSOLE_RULING_DELAY_C1_MS=750 / _C2_MS=110（或代码默认值）。

// Playwright：优先用本目录 node_modules（指向预装全局 playwright 的符号链接），
// 找不到时回退到题目容器预装的全局路径 /opt/node-22/lib/node_modules/playwright。
let chromium
try {
  ({ chromium } = await import('playwright'))
} catch {
  ({ chromium } = await import('/opt/node-22/lib/node_modules/playwright/index.mjs'))
}
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const EVID = path.join(HERE, 'evidence')
fs.mkdirSync(EVID, { recursive: true })
const BASE = process.env.BASE_URL || 'http://127.0.0.1:8000'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

const assertions = []
const operations = []
function assert(name, cond, detail = '') {
  assertions.push({ name, ok: !!cond, detail: String(detail).slice(0, 600) })
  console.log(`[${cond ? 'PASS' : 'FAIL'}] ${name}${detail ? ` — ${String(detail).slice(0, 220)}` : ''}`)
  if (!cond) process.exitCode = 1
}
function op(phase, text) { operations.push({ phase, t: Date.now(), text }); console.log(`  · [${phase}] ${text}`) }

async function loginToken(username) {
  const r = await fetch(`${BASE}/api/auth/login`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password: 'pass1234' }),
  })
  if (!r.ok) throw new Error(`login ${username} failed: ${r.status} ${await r.text()}`)
  return (await r.json()).token
}
async function apiGet(p, token) {
  const r = await fetch(`${BASE}${p}`, { headers: { Authorization: `Bearer ${token}` } })
  return { status: r.status, json: await r.json().catch(() => null) }
}
async function apiPost(p, token, body) {
  const r = await fetch(`${BASE}${p}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(body ?? {}),
  })
  return { status: r.status, json: await r.json().catch(() => null), text: await r.text().catch(() => '') }
}

// 通过 React 父应用真实登录页登录（LoginPage 输入框无 id：第一个 input 是账号，password 是密码）
async function uiLogin(page, username) {
  await page.waitForSelector('.login-wrap', { timeout: 10000 })
  await page.locator('.login-wrap input').first().fill(username)
  await page.locator('.login-wrap input[type="password"]').fill('pass1234')
  await page.click('.login-wrap button.primary:has-text("登录")')
  await page.waitForSelector('header.topbar', { timeout: 12000 })
}

// 进入指定名称社区的页面并切换到指定 tab
async function openCommunityTab(page, communityName, tabText) {
  await page.click('.nav button:has-text("社区")')
  await page.waitForSelector(`.card:has-text("${communityName}")`, { timeout: 10000 })
  await page.locator('.card', { hasText: communityName }).locator('button:has-text("进入社区")').click()
  await page.waitForSelector('.tabs button', { timeout: 10000 })
  await page.click(`.tabs button:has-text("${tabText}")`)
}

// ---- 网络记录器：请求顺序 + 资源类型 + 响应体字节 ----
class NetLog {
  constructor(tag) { this.tag = tag; this.records = []; this._byReq = new Map(); this.consoleMsgs = []; this.pageErrors = [] }
  attach(page) {
    page.on('request', (req) => {
      const rec = { tag: this.tag, n: this.records.length + 1, method: req.method(), url: req.url(),
        path: new URL(req.url()).pathname + (new URL(req.url()).search || ''),
        resourceType: req.resourceType(), tReq: Date.now(), status: null, bytes: null, tResp: null }
      this._byReq.set(req, rec); this.records.push(rec)
    })
    page.on('response', (resp) => {
      const rec = this._byReq.get(resp.request())
      if (!rec) return
      rec.status = resp.status(); rec.tResp = Date.now()
      resp.body().then((b) => { rec.bytes = b.length }).catch(() => { rec.bytes = 0 })
    })
    page.on('console', (m) => this.consoleMsgs.push({ type: m.type(), text: m.text() }))
    page.on('pageerror', (e) => this.pageErrors.push(String(e)))
  }
  async settle() {
    for (let i = 0; i < 60; i++) { if (this.records.every((r) => r.bytes !== null)) break; await sleep(50) }
  }
  ruling() { return this.records.filter((r) => r.path.includes('/api/console/zones/') && r.path.includes('/ruling')) }
  rulingFor(key) { return this.ruling().filter((r) => new RegExp(`/zones/${key}/ruling(\\?|$)`).test(r.path)) }
  bytesOf(pred) { return this.records.filter(pred).reduce((a, r) => a + (r.bytes ?? 0), 0) }
  ordered(phaseT0) {
    return this.records.map((r) => ({
      n: r.n, method: r.method, path: r.path, resourceType: r.resourceType, status: r.status,
      bytes: r.bytes, relReqMs: r.tReq - phaseT0, relRespMs: r.tResp ? r.tResp - phaseT0 : null,
    }))
  }
}

const browser = await chromium.launch({
  headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
})
async function newPage(token) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'zh-CN' })
  if (token) await ctx.addInitScript((t) => { try { localStorage.setItem('cs_token', t) } catch { /* noop */ } }, token)
  const page = await ctx.newPage()
  page.on('dialog', (d) => d.accept('')) // 审核批准的 prompt 自动接受空说明
  return { ctx, page }
}

const T = {
  duty: await loginToken('duty'),
  modjia: await loginToken('modjia'),
  modyi: await loginToken('modyi'),
  ben: await loginToken('ben'),
  gina: await loginToken('gina'),
}
console.log('tokens acquired:', Object.keys(T).join(','))

const report = { startedAt: new Date().toISOString(), base: BASE, assertions, phases: {} }
const shot = (page, name) => page.screenshot({ path: path.join(EVID, name), fullPage: false }).catch(() => {})

// ================= P1：冷开复核台，850ms 内撤 P + 核对（Q 仍拒绝），≤24KiB 脚本，零原文 =================
{
  const phase = 'P1-cold-revoke-P'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(T.duty)
  net.attach(page)
  const t0 = Date.now()
  op(phase, '冷上下文打开 /console（预置 duty 同源 cs_token）')
  await page.goto(`${BASE}/console`, { waitUntil: 'domcontentloaded', timeout: 15000 })
  await page.waitForSelector('#console-panel:not([hidden])', { timeout: 10000 })
  await page.waitForSelector('[data-restriction-code="P"]', { timeout: 10000 })
  await page.waitForSelector('[data-restriction-code="Q"]', { timeout: 10000 })
  const readyAt = Date.now()
  op(phase, `复核台就绪（goto 后 ${readyAt - t0}ms），点击“撤销限制 P（仅撤销本项）”`)
  await page.click('button[data-action="revoke"][data-code="P"]')
  await page.waitForSelector('[data-restriction-code="P"][data-status="revoked"]', { timeout: 8000 })
  // 撤销返回的新状态自带闸门：阻断代号必须恰好只剩 Q
  await page.waitForFunction(() => {
    const codes = [...document.querySelectorAll('#post-result [data-blocker-code]')].map((e) => e.dataset.blockerCode)
    return codes.length === 1 && codes[0] === 'Q'
  }, null, { timeout: 8000 })
  const tCoreEnd = Date.now()
  const coreElapsed = tCoreEnd - t0
  const interactionMs = tCoreEnd - readyAt
  const resultText = (await page.textContent('#post-result')).replace(/\s+/g, ' ').trim()
  const pStatus = await page.$eval('[data-restriction-code="P"]', (e) => e.dataset.status)
  const qStatus = await page.$eval('[data-restriction-code="Q"]', (e) => e.dataset.status)
  op(phase, `撤销 P 后核对结果：${resultText.slice(0, 120)}`)
  // 显式再点一次“核对本方投稿结果”（计时窗口外，作为独立操作留证）
  await page.click('#check-post-btn')
  await page.waitForFunction(() => {
    const codes = [...document.querySelectorAll('#post-result [data-blocker-code]')].map((e) => e.dataset.blockerCode)
    return codes.length === 1 && codes[0] === 'Q'
  }, null, { timeout: 5000 })
  await sleep(250); await net.settle()
  const tEnd = Date.now()

  const scriptBytes = net.bytesOf((r) => r.resourceType === 'script' && r.tResp <= tCoreEnd)
  const scriptAllBytes = net.bytesOf((r) => r.resourceType === 'script')
  const rulingReqs = net.ruling()
  const allBytes = net.bytesOf(() => true)
  assert('P1 冷开→撤P→Q核对 核心耗时 ≤ 850ms', coreElapsed <= 850, `core=${coreElapsed}ms（就绪后交互 ${interactionMs}ms；含显式核对全程 ${tEnd - t0}ms）`)
  assert('P1 核心窗口脚本响应体合计 ≤ 24 KiB', scriptBytes <= 24 * 1024, `script(core窗口)=${scriptBytes} B；全程脚本=${scriptAllBytes} B`)
  assert('P1 冷开窗口未请求任何区裁定原文', rulingReqs.length === 0, rulingReqs.map((r) => r.path).join(',') || '无 ruling 请求')
  assert('P1 撤销后 P 卡片为 revoked', pStatus === 'revoked', pStatus)
  assert('P1 Q 仍为 active（独立限制未被连带撤销）', qStatus === 'active', qStatus)
  assert('P1 投稿结果显示因 Q 拒绝', /拒绝/.test(resultText) && /Q-17/.test(resultText), resultText.slice(0, 220))
  assert('P1 页面无 JS 错误', net.pageErrors.length === 0, net.pageErrors.join(' | '))
  await shot(page, '01-p1-cold-p-revoked-q.png')
  report.phases.P1 = {
    coreElapsedMs: coreElapsed, interactionMs, fullWithExplicitCheckMs: tEnd - t0,
    scriptBytesInCoreWindow: scriptBytes, scriptBytesAll: scriptAllBytes, totalBytes: allBytes,
    rulingRequests: rulingReqs.length, postResultText: resultText.slice(0, 600),
    requests: net.ordered(t0), console: net.consoleMsgs, pageErrors: net.pageErrors,
  }
  await ctx.close()
}

// ================= P2：焦点停在甲区原文入口后离开（只经过入口未打开）的资源量 =================
{
  const phase = 'P2-focus-pass-through'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(T.duty)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/console`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('[data-action="open-ruling"][data-ruling-key="c1"]', { timeout: 10000 })
  const entry = page.locator('[data-action="open-ruling"][data-ruling-key="c1"]')
  const entryLabel = (await entry.textContent()).trim()
  await entry.focus()
  const focused = await page.evaluate(() => document.activeElement?.getAttribute('data-action'))
  op(phase, `键盘焦点停在甲区原文入口（${entryLabel}，active=${focused}），停留 600ms 后离开页面`)
  await sleep(600)
  await shot(page, '02-p2-focus-c1-entry.png')
  await page.goto('about:blank', { waitUntil: 'commit' }).catch(() => {})
  await sleep(300); await net.settle()
  const rulingReqs = net.ruling()
  const scriptBytes = net.bytesOf((r) => r.resourceType === 'script')
  const totalBytes = net.bytesOf(() => true)
  assert('P2 焦点确实落在原文入口', focused === 'open-ruling', focused ?? 'null')
  assert('P2 仅聚焦未点击：零裁定原文请求', rulingReqs.length === 0, `${rulingReqs.length} 个`)
  assert('P2 仅经过入口的资源量已记录且原文字节为 0', rulingReqs.reduce((a, r) => a + (r.bytes ?? 0), 0) === 0)
  report.metricsP2 = { entryLabel, dwellMs: 600, requestCount: net.records.length, scriptBytes, totalBytes,
    rulingBytes: 0, requests: net.ordered(t0) }
  console.log(`  [P2] 仅经过入口：${net.records.length} 个请求，脚本 ${scriptBytes} B，全部响应体 ${totalBytes} B，原文 0 B`)
  await ctx.close()
}

// ================= P3：差异延迟竞态 —— 点 c1 后立即切 c2 点 c2；迟到 c1 不得覆盖 =================
{
  const phase = 'P3-race-c1-then-c2'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(T.duty)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/console`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('[data-action="open-ruling"][data-ruling-key="c1"]', { timeout: 10000 })
  op(phase, '点击甲区 c1 原文入口（服务端配套延迟 750ms）')
  const tC1Click = Date.now()
  await page.click('[data-action="open-ruling"][data-ruling-key="c1"]')
  await page.waitForSelector('#ruling-panel[data-ruling-zone="c1"][data-ready="false"] [data-ruling-loading]', { timeout: 3000 }).catch(() => {})
  op(phase, '不等待 c1，立即切换到乙区 c2')
  await page.click('.zone-btn[data-zone="c2"]')
  await page.waitForSelector('[data-action="open-ruling"][data-ruling-key="c2"]', { timeout: 3000 })
  op(phase, '点击乙区 c2 原文入口（服务端配套延迟 110ms）')
  const tC2Click = Date.now()
  await page.click('[data-action="open-ruling"][data-ruling-key="c2"]')
  await page.waitForSelector('#ruling-panel[data-ready="true"][data-ruling-zone="c2"] [data-ruling-headline="c2"]', { timeout: 6000 })
  const c2Headline = (await page.textContent('[data-ruling-headline="c2"]')).trim()
  const c2PageMs = Number(await page.$eval('#ruling-panel', (e) => e.dataset.readyAtMs || '0'))
  const c2WallMs = Date.now() - tC2Click
  op(phase, `c2 正文可读：页面计时 ${c2PageMs}ms / 墙钟 ${c2WallMs}ms；首条=${c2Headline.slice(0, 48)}`)

  // 等待 c1 迟到响应真实返回
  let c1Rec = null
  for (let i = 0; i < 120; i++) {
    c1Rec = net.rulingFor('c1').find((r) => r.status === 200)
    if (c1Rec && c1Rec.bytes !== null) break
    await sleep(50)
  }
  const c1ArrivalMs = c1Rec ? c1Rec.tResp - tC1Click : null
  op(phase, `甲区 c1 迟到响应返回：点击后 ${c1ArrivalMs}ms，体 ${c1Rec?.bytes} B（应被代际守卫丢弃）`)
  await sleep(500) // 让丢弃逻辑与控制台日志完成
  const panelZoneAfterLate = await page.$eval('#ruling-panel', (e) => e.dataset.rulingZone)
  const panelTextAfterLate = (await page.textContent('#ruling-panel')).replace(/\s+/g, ' ')
  const hooks = await page.evaluate(() => window.__console1714?.timings ?? [])
  const c1Timing = hooks.find((h) => h.key === 'c1')
  const c2Timing = hooks.find((h) => h.key === 'c2')
  assert('P3 c2 正文为乙区 R-24 实际内容', c2Headline.includes('乙区裁定 R-24') && c2Headline.includes('不受甲区复核影响'), c2Headline)
  assert('P3 c2 点击→正文可读 ≈110ms 量级（<400ms）', c2PageMs > 0 && c2PageMs < 400, `page=${c2PageMs}ms wall=${c2WallMs}ms`)
  assert('P3 c1 迟到响应确实返回（≈750ms，整份）', c1ArrivalMs != null && c1ArrivalMs >= 600 && (c1Rec?.bytes ?? 0) > 150000,
    `arrival=${c1ArrivalMs}ms bytes=${c1Rec?.bytes}`)
  assert('P3 迟到 c1 被标记 dropped 且未渲染', c1Timing?.dropped === true && c1Timing?.rendered === false, JSON.stringify(c1Timing))
  assert('P3 c2 被标记 rendered', c2Timing?.rendered === true && c2Timing?.dropped === false, JSON.stringify(c2Timing))
  assert('P3 c1 回来后面板区仍为 c2', panelZoneAfterLate === 'c2', panelZoneAfterLate)
  assert('P3 面板只显示乙区原文（无甲区 Q-17 内容）', !panelTextAfterLate.includes('甲区裁定 Q-17') && panelTextAfterLate.includes('乙区裁定 R-24'),
    panelTextAfterLate.slice(0, 200))
  // 再等 1s，确认切回 c1 之前 c1 不会重现
  await sleep(1000)
  const panelTextLong = (await page.textContent('#ruling-panel')).replace(/\s+/g, ' ')
  const panelZoneLong = await page.$eval('#ruling-panel', (e) => e.dataset.rulingZone)
  assert('P3 再等 1s 面板仍只显示 c2（c1 不重现）', panelZoneLong === 'c2' && !panelTextLong.includes('甲区裁定 Q-17'), panelZoneLong)
  const dropLog = net.consoleMsgs.find((m) => m.text.includes('丢弃迟到') && m.text.includes('c1'))
  assert('P3 控制台留下丢弃迟到 c1 的日志', !!dropLog, dropLog?.text?.slice(0, 200) || '无')
  await shot(page, '03-p3-race-c2-only-after-c1-late.png')
  report.phases.P3 = {
    c2ClickToReadyPageMs: c2PageMs, c2ClickToReadyWallMs: c2WallMs, c2Headline,
    c1ResponseArrivalMsAfterClick: c1ArrivalMs, c1ResponseBytes: c1Rec?.bytes ?? null,
    c1Timing, c2Timing, panelZoneAfterLate, panelSnippet: panelTextAfterLate.slice(0, 400),
    dropConsoleLog: dropLog?.text ?? null, requests: net.ordered(t0), console: net.consoleMsgs, pageErrors: net.pageErrors,
  }
  await ctx.close()
}

// ================= P3b：干净打开 c1 的点击→可读时长与内容 =================
{
  const phase = 'P3b-clean-c1'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(T.duty)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/console`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('[data-action="open-ruling"][data-ruling-key="c1"]', { timeout: 10000 })
  const tClick = Date.now()
  await page.click('[data-action="open-ruling"][data-ruling-key="c1"]')
  await page.waitForSelector('#ruling-panel[data-ready="true"] [data-ruling-headline="c1"]', { timeout: 6000 })
  const headline = (await page.textContent('[data-ruling-headline="c1"]')).trim()
  const pageMs = Number(await page.$eval('#ruling-panel', (e) => e.dataset.readyAtMs || '0'))
  const wallMs = Date.now() - tClick
  const meta = (await page.textContent('[data-ruling-meta]')).replace(/\s+/g, ' ')
  await sleep(200); await net.settle()
  const req = net.rulingFor('c1').find((r) => r.status === 200)
  assert('P3b 干净打开 c1：内容为甲区 Q-17 原文', headline.includes('甲区裁定 Q-17'), headline)
  assert('P3b c1 点击→可读 ≈750ms 量级（600–1200ms）', pageMs >= 600 && pageMs <= 1200, `page=${pageMs} wall=${wallMs}`)
  assert('P3b c1 原文响应体 >150KiB（整份）', (req?.bytes ?? 0) > 150000, `${req?.bytes} B; meta=${meta}`)
  await shot(page, '04-p3b-clean-c1.png')
  report.phases.P3b = { clickToReadyPageMs: pageMs, wallMs, headline, meta, responseBytes: req?.bytes ?? null, requests: net.ordered(t0) }
  await ctx.close()
}

// ================= P3c：干净打开 c2 的点击→可读时长与内容 =================
{
  const phase = 'P3c-clean-c2'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(T.duty)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/console`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('[data-action="open-ruling"]', { timeout: 10000 })
  await page.click('.zone-btn[data-zone="c2"]')
  await page.waitForSelector('#zone-title:has-text("乙区复核台")', { timeout: 5000 })
  await page.waitForSelector('[data-action="open-ruling"][data-ruling-key="c2"]', { timeout: 3000 })
  const tClick = Date.now()
  await page.click('[data-action="open-ruling"][data-ruling-key="c2"]')
  await page.waitForSelector('#ruling-panel[data-ready="true"] [data-ruling-headline="c2"]', { timeout: 6000 })
  const headline = (await page.textContent('[data-ruling-headline="c2"]')).trim()
  const pageMs = Number(await page.$eval('#ruling-panel', (e) => e.dataset.readyAtMs || '0'))
  const wallMs = Date.now() - tClick
  await sleep(200); await net.settle()
  const req = net.rulingFor('c2').find((r) => r.status === 200)
  assert('P3c 干净打开 c2：内容为乙区 R-24 原文', headline.includes('乙区裁定 R-24'), headline)
  assert('P3c c2 点击→可读 ≈110ms 量级（<400ms）', pageMs > 0 && pageMs < 400, `page=${pageMs} wall=${wallMs}`)
  assert('P3c c2 原文响应体 >150KiB（整份）', (req?.bytes ?? 0) > 150000, `${req?.bytes} B`)
  await shot(page, '05-p3c-clean-c2.png')
  report.phases.P3c = { clickToReadyPageMs: pageMs, wallMs, headline, responseBytes: req?.bytes ?? null, requests: net.ordered(t0) }
  await ctx.close()
}

// ================= P4：从已办记录打开当前社区(c1)原文 =================
{
  const phase = 'P4-records-open-current'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(T.duty)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/console`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('#records-list tr[data-record-code="P"]', { timeout: 10000 })
  const rowText = (await page.textContent('#records-list tr[data-record-code="P"]')).replace(/\s+/g, ' ').trim()
  op(phase, `已办记录 P 行：${rowText.slice(0, 140)}`)
  const tClick = Date.now()
  await page.click('#records-list tr[data-record-code="P"] button[data-action="open-record-ruling"]')
  await page.waitForSelector('#ruling-panel[data-ready="true"][data-ruling-zone="c1"] [data-ruling-headline="c1"]', { timeout: 6000 })
  const headline = (await page.textContent('[data-ruling-headline="c1"]')).trim()
  await sleep(200); await net.settle()
  const reqs = net.ruling()
  assert('P4 从 P 已办记录打开的是当前社区 c1 原文', headline.includes('甲区裁定 Q-17'), headline)
  assert('P4 记录入口只触发 c1 ruling 请求', reqs.length === 1 && /\/zones\/c1\/ruling(\?|$)/.test(reqs[0].path),
    reqs.map((r) => r.path).join(','))
  assert('P4 记录行属于撤销留痕且带处理信息', /已撤销限制 P/.test(rowText) && /值班/.test(rowText), rowText.slice(0, 200))
  await shot(page, '06-p4-record-open-c1.png')
  report.phases.P4 = { rowText: rowText.slice(0, 500), headline, clickToReadyMs: Date.now() - tClick, requests: net.ordered(t0) }
  await ctx.close()
}

// ================= P5a：撤销 Q → 闸门放行 =================
{
  const phase = 'P5a-revoke-Q'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(T.duty)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/console`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('[data-restriction-code="Q"]', { timeout: 10000 })
  // P 已在 P1 撤销；Q 仍 active
  await page.waitForSelector('[data-restriction-code="Q"][data-status="active"]', { timeout: 5000 })
  op(phase, '点击“撤销限制 Q（仅撤销本项）”')
  await page.click('button[data-action="revoke"][data-code="Q"]')
  await page.waitForSelector('[data-restriction-code="Q"][data-status="revoked"]', { timeout: 8000 })
  await page.waitForSelector('#post-result[data-can-submit="true"]', { timeout: 8000 })
  const text = (await page.textContent('#post-result')).replace(/\s+/g, ' ').trim()
  assert('P5a Q 撤销后闸门 allowed（可送审）', /可送审/.test(text), text.slice(0, 220))
  assert('P5a 甲区已无 active 限制计数为 0', (await page.textContent('#active-count')).trim() === '0', await page.textContent('#active-count'))
  await shot(page, '07-p5a-q-revoked-can-submit.png')
  report.phases.P5a = { postResultText: text.slice(0, 500), requests: net.ordered(t0) }
  await ctx.close()
}

// ================= P5b：真实 React 父应用 —— ben 登录并向甲区投稿（应送审） =================
const jiaTitle = `1714浏览器验证·甲区投稿·${new Date().toISOString().slice(11, 19).replace(/:/g, '')}`
{
  const phase = 'P5b-react-ben-post-jia'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(null)
  net.attach(page)
  page.on('dialog', (d) => d.accept(''))
  const t0 = Date.now()
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' })
  await uiLogin(page, 'ben')
  op(phase, 'ben 登录 React 父应用，进入 社区 → 甲社区 → 发帖/跨区分享')
  await openCommunityTab(page, '甲社区·手作邻里', '发帖/跨区分享')
  await page.waitForSelector('h3:has-text("新建共享稿")', { timeout: 5000 })
  // 默认已勾选 defaultCommunityId=1（甲区）；不触碰社区选择，确保只投当前甲区
  const picked = await page.locator('.pill-list button.primary').allInnerTexts()
  await page.locator('main input').nth(0).fill(jiaTitle)
  await page.locator('textarea').first().fill('P 与 Q 均已由值班主任在甲区复核台逐项撤销；本稿按当前甲区社区提交，应进入既有稿件审核队列（先审后公开）。')
  op(phase, `填写标题《${jiaTitle}》并提交（默认仅选甲社区；已选高亮=${JSON.stringify(picked.map((s) => s.trim()))}）`)
  await page.click('button:has-text("提交各社区审核")')
  await page.waitForSelector('.toast', { timeout: 12000 })
  await sleep(800)
  const toast = (await page.textContent('.toast')).replace(/\s+/g, ' ').trim()
  const errToast = await page.locator('.toast.err').count()
  assert('P5b ben 甲区真实投稿成功（成功提示）', errToast === 0 && /已创建|已提交|审核/.test(toast), toast)
  await shot(page, '08-p5b-react-ben-jia-submitted.png')
  // API 侧核对：新稿存在且甲区 share=pending 待审
  const mine = await apiGet('/api/posts', T.ben)
  const post = (mine.json || []).find((p) => p.title === jiaTitle)
  assert('P5b 后端存在 ben 的新共享稿', !!post, jiaTitle)
  const jiaShare = post?.shares?.find((s) => s.community_id === 1)
  assert('P5b 新稿在甲区生成 pending 审核分享', jiaShare?.status === 'pending', JSON.stringify(jiaShare))
  report.phases.P5b = { title: jiaTitle, pickedPills: picked, toast, postId: post?.id ?? null, jiaShareId: jiaShare?.share_id ?? null,
    jiaShareStatus: jiaShare?.status ?? null, apiRequests: net.ordered(t0).filter((r) => r.path.includes('/api/')) }
  await ctx.close()
}

// ================= P5c：modjia 在 React 甲区审核队列批准该稿（裁定推进，当前社区=甲） =================
{
  const phase = 'P5c-react-modjia-approve-jia'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(null)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' })
  await uiLogin(page, 'modjia')
  op(phase, `modjia 在甲区审核队列找到《${jiaTitle}》并点击“批准（仅本区）”（prompt 自动接受）`)
  await openCommunityTab(page, '甲社区·手作邻里', '审核队列')
  await page.locator('.card', { hasText: `《${jiaTitle}》` }).first().waitFor({ timeout: 10000 })
  await page.locator('.card', { hasText: `《${jiaTitle}》` }).locator('button:has-text("批准（仅本区）")').click()
  await page.waitForSelector('.toast', { timeout: 8000 })
  await sleep(1000)
  const toast = (await page.textContent('.toast')).replace(/\s+/g, ' ').trim()
  assert('P5c modjia 甲区批准成功提示', /已批准/.test(toast), toast)
  await shot(page, '09-p5c-react-modjia-approve-jia.png')
  const q = await apiGet('/api/communities/1/review-queue', T.modjia)
  const item = (q.json || []).find((x) => x.snapshot_title === jiaTitle)
  assert('P5c 甲区审批项状态 approved（裁定已提交并留痕）', item?.status === 'approved' && item?.decided_by?.username === 'modjia',
    JSON.stringify({ status: item?.status, by: item?.decided_by?.username }))
  const share = await apiGet(`/api/shares/${item?.share_id}`, T.modjia)
  assert('P5c 甲区分享已公开 active/full', share.json?.status === 'active' && share.json?.display_mode === 'full', share.json?.status)
  report.phases.P5c = { toast, itemId: item?.id ?? null, status: item?.status ?? null,
    apiRequests: net.ordered(t0).filter((r) => r.path.includes('/api/')) }
  await ctx.close()
}

// ================= P6a：duty 在乙区 c2 核对：R 仍生效；打开 c2 原文收尾 =================
{
  const phase = 'P6a-c2-R-still-active'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(T.duty)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/console`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('#console-panel:not([hidden])', { timeout: 10000 })
  await page.click('.zone-btn[data-zone="c2"]')
  await page.waitForSelector('#zone-title:has-text("乙区复核台")', { timeout: 5000 })
  await page.waitForSelector('[data-restriction-code="R"]', { timeout: 5000 })
  const activeCodes = await page.$$eval('#restriction-list .restriction-card[data-restriction-code]',
    (els) => els.map((e) => ({ code: e.dataset.restrictionCode, status: e.dataset.status })))
  await page.click('#check-post-btn')
  await page.waitForSelector('#post-result[data-can-submit="false"] [data-blocker-code="R"]', { timeout: 5000 })
  const gateText = (await page.textContent('#post-result')).replace(/\s+/g, ' ').trim()
  op(phase, `乙区核对：${gateText.slice(0, 120)}`)
  // 收尾：在当前乙区打开原文并保持显示
  await page.click('[data-action="open-ruling"][data-ruling-key="c2"]')
  await page.waitForSelector('#ruling-panel[data-ready="true"][data-ruling-zone="c2"] [data-ruling-headline="c2"]', { timeout: 6000 })
  const c2Head = (await page.textContent('[data-ruling-headline="c2"]')).trim()
  assert('P6a 乙区 R 全程仍 active（甲区撤销不跨区）', JSON.stringify(activeCodes) === JSON.stringify([{ code: 'R', status: 'active' }]), JSON.stringify(activeCodes))
  assert('P6a 乙区投稿核对因 R 拒绝', /R-24/.test(gateText) && /拒绝/.test(gateText), gateText.slice(0, 220))
  assert('P6a 收尾面板显示乙区 R-24 原文', c2Head.includes('乙区裁定 R-24'), c2Head)
  await shot(page, '10-p6a-c2-r-and-ruling.png')
  report.phases.P6a = { activeCodes, gateText: gateText.slice(0, 500), c2Headline: c2Head, requests: net.ordered(t0) }
  await ctx.close()
}

// ================= P6b：ben 在 React 父应用向乙区真实投稿 → 被 R 拒绝 =================
const yiTitle = `1714浏览器验证·乙区投稿·${new Date().toISOString().slice(11, 19).replace(/:/g, '')}`
{
  const phase = 'P6b-react-ben-post-yi-blocked'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(null)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' })
  await uiLogin(page, 'ben')
  await openCommunityTab(page, '乙社区·慢工生活区', '发帖/跨区分享')
  await page.waitForSelector('h3:has-text("新建共享稿")', { timeout: 5000 })
  const picked = await page.locator('.pill-list button.primary').allInnerTexts()
  await page.locator('main input').nth(0).fill(yiTitle)
  await page.locator('textarea').first().fill('即使甲区 P/Q 已撤销，乙区 R 仍独立生效；本稿在当前乙区应被闸门拒绝。')
  op(phase, `ben 在乙区发帖（默认仅选乙社区；高亮=${JSON.stringify(picked.map((s) => s.trim()))}）并提交`)
  await page.click('button:has-text("提交各社区审核")')
  await page.waitForSelector('.toast.err', { timeout: 12000 })
  await sleep(500)
  const errToast = (await page.textContent('.toast.err')).replace(/\s+/g, ' ').trim()
  assert('P6b ben 乙区投稿被后端 R 限制拒绝（错误提示含 R-24）', /R/.test(errToast) && /R-24/.test(errToast), errToast.slice(0, 300))
  await shot(page, '11-p6b-react-ben-yi-r-blocked.png')
  // 后端核对：没有产生该标题的帖子（事务回滚）
  const mine = await apiGet('/api/posts', T.ben)
  const leaked = (mine.json || []).some((p) => p.title === yiTitle)
  assert('P6b 被拒投稿未落库（无该标题 Post）', !leaked, yiTitle)
  report.phases.P6b = { title: yiTitle, pickedPills: picked, errToast, leakedToDb: leaked,
    apiRequests: net.ordered(t0).filter((r) => r.path.includes('/api/posts')) }
  await ctx.close()
}

// ================= P6c：gina 在乙区有一条待审稿；modyi 在 React 乙区审核队列推进裁定 =================
const ginaTitle = `1714浏览器验证·乙区读书会·${new Date().toISOString().slice(11, 19).replace(/:/g, '')}`
{
  // 用真实 API 以 gina（乙区成员、无限制）提交乙区待审稿
  const created = await apiPost('/api/posts', T.gina, {
    title: ginaTitle, body: '本周四晚线上共读《街角书店》第四章，乙区邻居欢迎参加并在帖内报名。', community_ids: [2],
  })
  assert('P6c 前置：gina 乙区投稿成功（无限制账号）', created.status === 200, created.text.slice(0, 200))
  const ginaPostId = created.json?.id
  const phase = 'P6c-react-modyi-approve-yi'
  const net = new NetLog(phase)
  const { ctx, page } = await newPage(null)
  net.attach(page)
  const t0 = Date.now()
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' })
  await uiLogin(page, 'modyi')
  op(phase, `modyi 在乙区审核队列找到《${ginaTitle}》并批准（当前社区=乙）`)
  await openCommunityTab(page, '乙社区·慢工生活区', '审核队列')
  await page.locator('.card', { hasText: `《${ginaTitle}》` }).first().waitFor({ timeout: 10000 })
  await page.locator('.card', { hasText: `《${ginaTitle}》` }).locator('button:has-text("批准（仅本区）")').click()
  await page.waitForSelector('.toast', { timeout: 8000 })
  await sleep(1000)
  const toast = (await page.textContent('.toast')).replace(/\s+/g, ' ').trim()
  assert('P6c modyi 乙区批准成功提示', /已批准/.test(toast), toast)
  await shot(page, '12-p6c-react-modyi-approve-yi.png')
  const q2 = await apiGet('/api/communities/2/review-queue', T.modyi)
  const item2 = (q2.json || []).find((x) => x.snapshot_title === ginaTitle)
  assert('P6c 乙区审批项 approved 且处理人 modyi', item2?.status === 'approved' && item2?.decided_by?.username === 'modyi',
    JSON.stringify({ status: item2?.status, by: item2?.decided_by?.username }))
  report.phases.P6c = { ginaPostId, toast, itemId: item2?.id ?? null, status: item2?.status ?? null,
    apiRequests: net.ordered(t0).filter((r) => r.path.includes('/api/')) }
  await ctx.close()
}

await browser.close()

report.finishedAt = new Date().toISOString()
report.assertions = assertions
report.summary = { total: assertions.length, passed: assertions.filter((a) => a.ok).length, failed: assertions.filter((a) => !a.ok).length }
fs.writeFileSync(path.join(EVID, 'browser-evidence.json'), JSON.stringify(report, null, 2), 'utf-8')
console.log(`\n===== 浏览器验证断言 ${report.summary.passed}/${report.summary.total} 通过 =====`)
console.log('证据目录：', EVID)
if (report.summary.failed > 0) { console.log('存在失败断言：'); for (const a of assertions.filter((x) => !x.ok)) console.log(' -', a.name, '|', a.detail) }
process.exit(report.summary.failed > 0 ? 1 : 0)
