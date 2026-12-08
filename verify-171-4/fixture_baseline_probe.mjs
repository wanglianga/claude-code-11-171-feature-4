// 复现附件 171-4 原版冻结产物（/task-input/fixture.zip 解包后的 dist/）的缺陷对照探针。
//
// 用法：
//   cd <解包目录>/fixture && /opt/python-3.12/bin/python3 lab.py dist   # 打印 http://127.0.0.1:<端口>
//   FIXTURE_BASE=http://127.0.0.1:<端口> /opt/node-22/bin/node verify-171-4/fixture_baseline_probe.mjs
//
// 预期（已在本次环境实测）：冷开即预取 c1-rules.js(188994B,延迟750ms) 与
// c2-rules.js(189006B,延迟110ms)；竞态下迟到 c1 覆盖 c2，RACE_BUG_REPRODUCED=true。
import { chromium } from '/opt/node-22/lib/node_modules/playwright/index.mjs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.FIXTURE_BASE || 'http://127.0.0.1:41077'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } })
const reqs = []
page.on('request', (r) => reqs.push({ method: r.method(), url: r.url(), type: r.resourceType(), t: Date.now() }))
const bodies = new Map()
page.on('response', async (r) => { try { const b = await r.body(); bodies.set(r.url(), b.length) } catch { /* ignore */ } })
const t0 = Date.now()
await page.goto(`${BASE}/index.html`, { waitUntil: 'domcontentloaded' })
await sleep(300)
const cold = reqs.map((r) => ({ ...r, bytes: bodies.get(r.url()) ?? null, rel: r.t - t0 }))
console.log('=== 原版 fixture 冷开请求（前 300ms+）===')
for (const r of cold) console.log(`  ${r.type.padEnd(7)} ${String(r.bytes).padStart(7)}B +${r.rel}ms ${r.url.replace(BASE, '')}`)
const scriptBytes = [...bodies.entries()].filter(([u]) => u.endsWith('.js')).reduce((a, [, b]) => a + b, 0)
console.log(`脚本(.js)已完成响应体合计(早期快照)=${scriptBytes} B`)

await page.click('#history') // 默认 c1
await sleep(50)
await page.selectOption('select', 'c2')
await page.click('#history') // c2
await page.waitForFunction(() => document.querySelector('section')?.textContent.includes('乙区裁定 R-24'), null, { timeout: 3000 })
console.log('c2 已渲染：', (await page.textContent('section')).slice(0, 80))
await sleep(900) // 等 c1 750ms 迟到
const finalPanel = (await page.textContent('section')).replace(/\s+/g, ' ').trim()
const selectVal = await page.$eval('select', (s) => s.value)
const reproduced = finalPanel.includes('甲区裁定 Q-17') && selectVal === 'c2'
console.log('迟到 c1 回来后：select=', selectVal, ' panel=', finalPanel.slice(0, 120))
console.log('RACE_BUG_REPRODUCED=', reproduced)
await page.screenshot({ path: path.join(HERE, 'evidence', '13-fixture-original-race-bug.png') })
await browser.close()
process.exit(reproduced ? 0 : 1)
