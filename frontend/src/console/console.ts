// 171-4 甲/乙复核台（轻量独立入口）。
//
// 修复点（对照冻结复现产物 appeal.js 的两个缺陷）：
// 1) 不再在模块加载时 eager import 两个区的整份原文（旧实现
//    `const cached={c1:import('/c1-rules.js'),c2:import('/c2-rules.js')}`
//    会在显示处理结果前下载约 378 KiB 原文）。本页只在用户显式点击原文入口时请求当前区原文。
// 2) 原文响应回来后必须通过“区代际 + 最新打开序号 + 当前区”三重校验才允许渲染；
//    切换区后迟到的甲区(c1, 750ms)响应会被丢弃，绝不能盖住当前乙区(c2, 110ms)原文。
//    不 abort 在途请求——迟到内容仍真实返回，只是不落地到面板。

const TOKEN_KEY = 'cs_token'

type ZoneKey = 'c1' | 'c2'

interface UserOut { id: number; username: string; display_name: string; is_platform_admin: boolean }
interface Blocker { code: string; ruling_no: string; title: string; summary: string; original_key: string }
interface Restriction extends Blocker {
  id: number; status: 'active' | 'revoked'; created_day: number
  revoked_day: number | null; revoke_reason: string | null
  revoked_by: UserOut | null
}
interface RecordRow {
  kind: 'restriction_revoked' | 'review_decision'
  id: string; code: string | null; ruling_no: string | null; title: string
  review_status?: string; day: number | null; actor: UserOut | null
  reason: string | null; original_key: ZoneKey; action_label: string
  item_id?: number
}
interface Gate {
  allowed: boolean; community_id: number; community_slug: string
  community_name: string; user_id: number; username: string
  blockers: Blocker[]; message: string
}
interface ZoneState {
  zone: { key: ZoneKey; label: string; community_id: number; community_slug: string; community_name: string }
  subject: UserOut
  day: number
  active: (Blocker & { id: number })[]
  restrictions: Restriction[]
  records: RecordRow[]
  gate: Gate
  revoked?: { code: string; status: string; revoked_day: number | null }
}
interface RulingDoc {
  key: ZoneKey; zone_key?: ZoneKey; community_slug: string
  title: string; headline_ruling_no: string; clause_count: number; clauses: string[]
}
interface RulingTiming { key: ZoneKey; clickToReadyMs: number; clauseCount: number; bytesApprox: number; rendered: boolean; dropped: boolean }

const ZONE_LABEL: Record<ZoneKey, string> = { c1: '甲区', c2: '乙区' }

// ---- 极简 fetch 封装（与 React 父应用共用 localStorage 令牌） ----
function getToken(): string | null { return localStorage.getItem(TOKEN_KEY) }
function setToken(t: string) { localStorage.setItem(TOKEN_KEY, t) }
function clearToken() { localStorage.removeItem(TOKEN_KEY) }

async function api<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const res = await fetch(path, { ...opts, headers })
  const text = await res.text()
  const data = text ? JSON.parse(text) as unknown : null
  if (!res.ok) {
    const detail = (data as { detail?: string } | null)?.detail ?? `请求失败（${res.status}）`
    throw new Error(detail)
  }
  return data as T
}

// ---- 页面状态 ----
let currentZone: ZoneKey = 'c1'
let generation = 0          // 每次切换区 +1；在途原文响应捕获当时的代际
let openSeq = 0             // 每次点击原文入口 +1；只允许最新一次打开渲染
let state: ZoneState | null = null
let authUser: UserOut | null = null
const rulingTimings: RulingTiming[] = []

// 供真实浏览器验证脚本读取的观测钩子（不影响业务）
;(window as unknown as { __console1714: unknown }).__console1714 = {
  get currentZone(): ZoneKey { return currentZone },
  get generation(): number { return generation },
  get openSeq(): number { return openSeq },
  timings: rulingTimings,
  state: () => state,
}

// ---- DOM 辅助 ----
const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T
function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag)
  if (cls) node.className = cls
  if (text !== undefined) node.textContent = text
  return node
}
function escapeAttr(s: string): string { return s.replace(/"/g, '&quot;') }

let toastTimer: number | undefined
function toast(text: string, kind: 'ok' | 'err' = 'ok'): void {
  const t = $('toast')
  t.textContent = text
  t.className = `toast${kind === 'err' ? ' err' : ''}`
  t.hidden = false
  window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => { t.hidden = true }, 3200)
}

// ---- 认证 ----
function showLogin(err?: string): void {
  $('login-panel').hidden = false
  $('console-panel').hidden = true
  $('login-err').textContent = err ?? ''
}
function showConsole(): void {
  $('login-panel').hidden = true
  $('console-panel').hidden = false
}

async function bootstrap(): Promise<void> {
  if (!getToken()) { showLogin(); return }
  try {
    authUser = await api<UserOut>('/api/auth/me')
    $('auth-who').textContent = `${authUser.display_name}（@${authUser.username}）`
    showConsole()
    // 落到当前账号有审核权的第一个区（值班主任两区均可，则默认甲区 c1）
    let start: ZoneKey = 'c1'
    try {
      const zones = await api<{ key: ZoneKey; is_moderator: boolean }[]>('/api/console/zones')
      start = zones.find((z) => z.is_moderator)?.key ?? 'c1'
    } catch { /* 状态接口会在 loadZone 中给出明确错误 */ }
    await loadZone(start)
  } catch {
    clearToken()
    authUser = null
    showLogin('登录态无效或已过期，请使用审核员账号登录。')
  }
}

async function doLogin(): Promise<void> {
  const username = ($('login-user') as HTMLInputElement).value.trim()
  const password = ($('login-pass') as HTMLInputElement).value
  $('login-err').textContent = ''
  try {
    const r = await api<{ token: string; user: UserOut }>('/api/auth/login', {
      method: 'POST', body: JSON.stringify({ username, password }),
    })
    setToken(r.token)
    authUser = r.user
    $('auth-who').textContent = `${r.user.display_name}（@${r.user.username}）`
    showConsole()
    await loadZone('c1')
  } catch (e) {
    $('login-err').textContent = (e as Error).message
  }
}

// ---- 区切换与紧凑状态渲染 ----
function syncZoneButtons(): void {
  document.querySelectorAll<HTMLButtonElement>('.zone-btn').forEach((b) => {
    const active = b.dataset.zone === currentZone
    b.classList.toggle('active', active)
    b.setAttribute('aria-selected', active ? 'true' : 'false')
  })
  const entry = $('open-ruling-btn') as HTMLButtonElement
  entry.dataset.rulingKey = currentZone
  entry.textContent = `查看${ZONE_LABEL[currentZone]}裁定原文（整份）`
}

function resetRulingPanelForZone(): void {
  const panel = $('ruling-panel')
  panel.dataset.rulingZone = currentZone
  panel.dataset.ready = 'false'
  panel.innerHTML = ''
  panel.appendChild(el('p', 'muted',
    `尚未打开${ZONE_LABEL[currentZone]}原文。点击上方“查看${ZONE_LABEL[currentZone]}裁定原文”后才会请求；`
    + '仅把焦点停在入口上、或悬停，都不会加载。'))
}

async function loadZone(key: ZoneKey): Promise<void> {
  currentZone = key
  generation += 1 // 切换区：使所有在途原文响应的代际过期
  syncZoneButtons()
  resetRulingPanelForZone()
  $('post-result').innerHTML = ''
  $('post-result').dataset.canSubmit = ''
  $('restriction-list').innerHTML = '<p class="muted">正在加载本区紧凑状态…</p>'
  $('records-list').innerHTML = '<p class="muted">加载中…</p>'
  try {
    const s = await api<ZoneState>(`/api/console/zones/${key}/state`)
    if (key !== currentZone) return // 旧区的状态响应晚到，不渲染
    state = s
    renderState(s)
  } catch (e) {
    if (key !== currentZone) return
    const msg = (e as Error).message
    $('restriction-list').innerHTML = ''
    $('restriction-list').appendChild(el('p', 'err-text', `本区状态加载失败：${msg}`))
    $('records-list').innerHTML = ''
    $('records-list').appendChild(el('p', 'muted small-text', '无本区审核权限或加载失败。'))
  }
}

function renderGate(gate: Gate): void {
  const box = $('post-result')
  box.dataset.canSubmit = gate.allowed ? 'true' : 'false'
  box.innerHTML = ''
  const notice = el('div', `notice ${gate.allowed ? 'success' : 'danger'}`)
  const head = el('strong', undefined, gate.allowed ? '核对结果：可送审' : '核对结果：拒绝投稿')
  notice.appendChild(head)
  notice.appendChild(el('div', undefined, gate.message))
  if (!gate.allowed) {
    const codes = el('div', 'row', '生效限制：')
    for (const b of gate.blockers) {
      const tag = el('span', `badge ${b.code === 'R' ? 'amber' : 'red'} code-tag`, b.code)
      tag.dataset.blockerCode = b.code
      codes.appendChild(tag)
      codes.appendChild(el('span', 'small-text muted', `${b.ruling_no} — ${b.summary}`))
    }
    notice.appendChild(codes)
  } else {
    notice.appendChild(el('div', 'small-text',
      '服务端闸门已汇总当前社区全部 active 限制；新建投稿将进入本区既有稿件审核队列（先审后公开）。'))
  }
  box.appendChild(notice)
}

function renderState(s: ZoneState): void {
  $('zone-title').textContent = `${s.zone.label}复核台`
  $('zone-community').textContent = s.zone.community_name
  $('zone-subject').textContent = `本方作者：${s.subject.display_name}（@${s.subject.username}）· 逻辑日第 ${s.day} 日`
  $('active-count').textContent = String(s.active.length)

  const list = $('restriction-list')
  list.innerHTML = ''
  const byCode = new Map(s.restrictions.map((r) => [r.code, r]))
  const codes = s.restrictions.map((r) => r.code)
  if (codes.length === 0) {
    list.appendChild(el('p', 'muted', '本区没有任何投稿限制记录。'))
  }
  for (const r of s.restrictions) {
    const card = el('div', `restriction-card${r.status === 'revoked' ? ' revoked' : ''}`)
    card.dataset.restrictionCode = r.code
    card.dataset.status = r.status
    const head = el('div', 'row')
    const tag = el('span', `badge ${r.status === 'active' ? 'red' : 'green'} code-tag`, r.code)
    tag.dataset.code = r.code
    head.appendChild(tag)
    head.appendChild(el('strong', undefined, `${r.ruling_no} · ${r.title}`))
    head.appendChild(el('span', `badge ${r.status === 'active' ? 'amber' : 'gray'}`,
      r.status === 'active' ? '生效中' : `已于第${r.revoked_day ?? '?'}日撤销`))
    card.appendChild(head)
    card.appendChild(el('p', undefined, r.summary))
    if (r.status === 'active') {
      const row = el('div', 'row')
      const btn = el('button', 'danger small', `撤销限制 ${r.code}（仅撤销本项）`) as HTMLButtonElement
      btn.type = 'button'
      btn.dataset.action = 'revoke'
      btn.dataset.code = r.code
      btn.addEventListener('click', () => void revokeOne(r.code, btn))
      row.appendChild(btn)
      card.appendChild(row)
    } else {
      card.appendChild(el('p', 'small-text muted',
        `撤销人：${r.revoked_by?.display_name ?? '—'}；理由：${r.revoke_reason ?? '—'}`))
    }
    list.appendChild(card)
  }
  // 保持 byCode 被引用（便于后续扩展），避免未使用告警
  void byCode

  renderGate(s.gate)
  renderRecords(s.records)
}

function renderRecords(records: RecordRow[]): void {
  const wrap = $('records-list')
  wrap.innerHTML = ''
  if (records.length === 0) {
    wrap.appendChild(el('p', 'muted small-text', '暂无已办记录。'))
    return
  }
  const table = el('table')
  const thead = el('thead')
  const hr = el('tr')
  for (const h of ['类型', '事项', '日期', '处理人', '理由', '原文']) hr.appendChild(el('th', undefined, h))
  thead.appendChild(hr)
  table.appendChild(thead)
  const tbody = el('tbody')
  for (const rec of records) {
    const tr = el('tr')
    tr.dataset.recordId = rec.id
    tr.dataset.recordCode = rec.code ?? ''
    tr.appendChild(el('td', 'small-text',
      rec.kind === 'restriction_revoked' ? '限制撤销' : `稿件裁定·${rec.action_label}`))
    const titleTd = el('td')
    titleTd.appendChild(el('div', undefined, rec.action_label))
    titleTd.appendChild(el('div', 'small-text muted', rec.title))
    if (rec.ruling_no) titleTd.appendChild(el('div', 'mono small-text', rec.ruling_no))
    tr.appendChild(titleTd)
    tr.appendChild(el('td', 'small-text', rec.day != null ? `第${rec.day}日` : '—'))
    tr.appendChild(el('td', 'small-text', rec.actor?.display_name ?? '系统'))
    tr.appendChild(el('td', 'small-text', rec.reason ?? '—'))
    const opTd = el('td')
    const btn = el('button', 'small', '查看当前社区原文') as HTMLButtonElement
    btn.type = 'button'
    btn.dataset.action = 'open-record-ruling'
    btn.dataset.code = rec.code ?? ''
    btn.dataset.rulingKey = rec.original_key
    btn.addEventListener('click', () => void openRuling(rec.original_key))
    opTd.appendChild(btn)
    tr.appendChild(opTd)
    tbody.appendChild(tr)
  }
  table.appendChild(tbody)
  wrap.appendChild(table)
}

// ---- 撤销单条限制（独立 P/Q/R；返回的新状态自带最新闸门结果） ----
async function revokeOne(code: string, btn: HTMLButtonElement): Promise<void> {
  btn.disabled = true
  try {
    const s = await api<ZoneState>(
      `/api/console/zones/${currentZone}/restrictions/${encodeURIComponent(code)}/revoke`,
      { method: 'POST', body: JSON.stringify({ reason: null }) },
    )
    if (s.zone.key !== currentZone) return
    state = s
    renderState(s)
    toast(`已撤销 ${ZONE_LABEL[currentZone]}限制 ${code}；投稿核对已按剩余全部限制重新计算`)
  } catch (e) {
    btn.disabled = false
    toast((e as Error).message, 'err')
  }
}

async function runPostingCheck(): Promise<void> {
  try {
    const gate = await api<Gate>(`/api/console/zones/${currentZone}/posting-check`, { method: 'POST' })
    renderGate(gate)
    toast(gate.allowed ? '核对完成：可送审' : `核对完成：仍被 ${gate.blockers.map((b) => b.code).join('、')} 拒绝`,
      gate.allowed ? 'ok' : 'err')
  } catch (e) {
    toast((e as Error).message, 'err')
  }
}

// ---- 裁定原文：唯一的原文请求入口，显式点击才触发，带竞态代际隔离 ----
async function openRuling(key: ZoneKey): Promise<void> {
  const myGeneration = generation
  const myOpen = ++openSeq
  const panel = $('ruling-panel')
  const startedAt = performance.now()

  panel.dataset.rulingZone = key
  panel.dataset.ready = 'false'
  panel.innerHTML = ''
  const loading = el('p', 'muted', `正在按需加载${ZONE_LABEL[key]}裁定原文（整份，配套延迟下 ${key === 'c1' ? '约 750ms' : '约 110ms'}）…`)
  loading.dataset.rulingLoading = 'true'
  panel.appendChild(loading)

  let doc: RulingDoc
  try {
    doc = await api<RulingDoc>(`/api/console/zones/${key}/ruling`)
  } catch (e) {
    if (myOpen === openSeq && key === currentZone) {
      panel.innerHTML = ''
      panel.appendChild(el('p', 'err-text', `原文加载失败：${(e as Error).message}`))
    }
    rulingTimings.push({ key, clickToReadyMs: performance.now() - startedAt, clauseCount: 0, bytesApprox: 0, rendered: false, dropped: false })
    return
  }

  const bytesApprox = new TextEncoder().encode(JSON.stringify(doc)).length
  // 三重校验：区代际未变、仍是最新一次打开、用户仍停在该区。
  const stale = myGeneration !== generation || myOpen !== openSeq || key !== currentZone
  const timing: RulingTiming = {
    key, clickToReadyMs: performance.now() - startedAt,
    clauseCount: doc.clause_count ?? doc.clauses.length, bytesApprox,
    rendered: !stale, dropped: stale,
  }
  rulingTimings.push(timing)

  if (stale) {
    // 迟到的他区/旧打开内容：真实响应已返回，但绝不渲染、不覆盖当前面板。
    // 仅在控制台留痕，供自动化核对“迟到内容回来后页面仍只显示当前区”。
    console.info(`[console1714] 丢弃迟到/过期的 ${key} 原文响应`, timing,
      { currentZone, generation, openSeq })
    return
  }

  panel.innerHTML = ''
  const meta = el('div', 'ruling-meta',
    `${doc.title} · 共 ${doc.clause_count ?? doc.clauses.length} 条 · 响应体约 ${(bytesApprox / 1024).toFixed(1)} KiB · `
    + `点击到正文可读 ${timing.clickToReadyMs.toFixed(0)} ms`)
  meta.dataset.rulingMeta = 'true'
  panel.appendChild(meta)
  const headline = el('p', 'ruling-headline', doc.clauses[0] ?? '')
  headline.dataset.rulingHeadline = key
  panel.appendChild(headline)
  const details = el('details')
  const summary = el('summary', undefined, '展开整份裁定原文（1800 条）')
  details.appendChild(summary)
  const ol = el('ol', 'ruling-clauses')
  for (const clause of doc.clauses) {
    ol.appendChild(el('li', undefined, clause))
  }
  details.appendChild(ol)
  panel.appendChild(details)
  panel.dataset.ready = 'true'
  panel.dataset.rulingZone = key
  // 标记正文可读时间点（与 timing 一致，供脚本轮询 data-ready）
  panel.dataset.readyAtMs = String(timing.clickToReadyMs.toFixed(1))
}

// ---- 事件绑定 ----
$('login-btn').addEventListener('click', () => void doLogin())
;($('login-pass') as HTMLInputElement).addEventListener('keydown', (e) => {
  if (e.key === 'Enter') void doLogin()
})
document.querySelectorAll<HTMLButtonElement>('.zone-btn').forEach((b) => {
  b.addEventListener('click', () => {
    const key = b.dataset.zone as ZoneKey
    if (key !== currentZone) void loadZone(key)
  })
})
$('check-post-btn').addEventListener('click', () => void runPostingCheck())
$('open-ruling-btn').addEventListener('click', () => {
  void openRuling(currentZone)
})
// 刻意不绑定 focus / mouseenter / pointerover / touchstart 任何预取：
// “焦点停在入口后离开”不得产生任何原文请求。

void bootstrap()
