import { useState } from 'react'
import { useAuth, useToast } from '../state'

const DEMO_ACCOUNTS = [
  ['alice', '林安安（活动作者，甲乙丙成员）'],
  ['ben', '白本（171-4 本方作者：甲区 P/Q、乙区 R 限制）'],
  ['duty', '值班主任（171-4 甲乙两区复核台审核员）'],
  ['modjia', '周甲管（甲社区主/审核员）'],
  ['modyi', '吴乙管（乙社区主/审核员）'],
  ['modbing', '郑丙管（丙社区主/审核员）'],
  ['modding', '丁堂主（丁私密社区主）'],
  ['karen', '卡伦（甲区审核员）'],
  ['ella', '艾拉（乙区审核员）'],
  ['frank', '房克明（甲+乙成员）'],
  ['gina', '金娜（乙区成员）'],
  ['henry', '韩磊（丙区成员）'],
  ['ivan', '艾文（甲+丁成员）'],
  ['dana', '达娜（丁区成员）'],
  ['admin', '平台管理员'],
]

export default function LoginPage() {
  const { login } = useAuth()
  const toast = useToast()
  const [username, setUsername] = useState('alice')
  const [password, setPassword] = useState('pass1234')
  const [busy, setBusy] = useState(false)

  const submit = async () => {
    setBusy(true)
    try {
      await login(username.trim(), password)
    } catch (e) {
      toast((e as Error).message, 'err')
    } finally { setBusy(false) }
  }

  return (
    <div className="login-wrap">
      <div className="panel">
        <h2>登录（全部为虚构测试账号）</h2>
        <p className="muted small-text">应用不接任何社交平台，不做自动内容识别；日期使用可手动推进的逻辑日历。</p>
        <label>账号</label>
        <input value={username} onChange={(e) => setUsername(e.target.value)} />
        <label>密码</label>
        <input type="password" value={password}
          onChange={(e) => setPassword(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && void submit()} />
        <div style={{ marginTop: 14 }}>
          <button className="primary" disabled={busy} onClick={() => void submit()}>
            {busy ? '登录中…' : '登录'}
          </button>
        </div>
        <h3>测试账号速填（密码统一 pass1234）</h3>
        <div className="pill-list">
          {DEMO_ACCOUNTS.map(([name, desc]) => (
            <button key={name} className="small" title={desc}
              onClick={() => setUsername(name)}>{name}</button>
          ))}
        </div>
        <p className="muted small-text" style={{ marginTop: 12 }}>
          成稿关系：本系统实现「共享稿」——多个社区共用一份作者正文，各保本区讨论与逐区审批；
          新正文须所有在区社区都批准才共同替换，慢社区会拖住其他处。
        </p>
      </div>
    </div>
  )
}
