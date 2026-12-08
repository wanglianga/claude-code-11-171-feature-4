import { useAuth, useRouter, useAsync, useToast, type Route } from './state'
import { endpoints } from './api'
import LoginPage from './pages/LoginPage'
import CommunitiesPage from './pages/CommunitiesPage'
import CommunityPage from './pages/CommunityPage'
import SharePage from './pages/SharePage'
import MyPostsPage from './pages/MyPostsPage'
import SearchPage from './pages/SearchPage'
import NotificationsPage from './pages/NotificationsPage'
import ReadEventsPage from './pages/ReadEventsPage'
import AuditPage from './pages/AuditPage'

const NAV: { key: Route['name']; label: string }[] = [
  { key: 'communities', label: '社区' },
  { key: 'my-posts', label: '我的共享稿' },
  { key: 'search', label: '全文搜索' },
  { key: 'notifications', label: '通知' },
  { key: 'read-events', label: '我的读取记录' },
  { key: 'audit', label: '全局审计' },
]

export default function App() {
  const { user, loading, logout } = useAuth()
  const { route, go } = useRouter()
  const toast = useToast()
  const cal = useAsync(() => endpoints.calendar(), [user?.id])

  if (loading) return <div className="layout"><p className="muted">加载中…</p></div>
  if (!user) return <LoginPage />

  const advance = async (days: number) => {
    try {
      const r = await endpoints.advance(days)
      cal.setData({ current_day: r.current_day })
      toast(`逻辑日历已推进到第 ${r.current_day} 日`)
    } catch (e) { toast((e as Error).message, 'err') }
  }

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <span className="brand">邻里兴趣社区 · 共享稿</span>
          <nav className="nav">
            {NAV.filter((n) => n.key !== 'audit' || user.is_platform_admin).map((n) => (
              <button key={n.key}
                className={route.name === n.key ? 'active' : ''}
                onClick={() => go({ name: n.key } as Route)}>{n.label}</button>
            ))}
          </nav>
          <a className="console-entry" href="/console" title="171-4 甲/乙区复核台：独立投稿限制 P/Q/R 与裁定原文按需加载">
            甲乙复核台
          </a>
          <span className="spacer" />
          <span className="calendar-pill">逻辑日 第 {cal.data?.current_day ?? '?'} 日</span>
          <button className="small" onClick={() => advance(1)}>推进 1 日</button>
          <button className="small" onClick={() => advance(2)}>推进 2 日</button>
          <span className="small-text muted">{user.display_name}</span>
          <button className="small" onClick={() => void logout()}>退出</button>
        </div>
      </header>
      <main className="layout">
        {route.name === 'communities' && <CommunitiesPage />}
        {route.name === 'community' && <CommunityPage communityId={route.id} initialTab={route.tab ?? 'shares'} />}
        {route.name === 'share' && <SharePage shareId={route.id} />}
        {route.name === 'my-posts' && <MyPostsPage />}
        {route.name === 'search' && <SearchPage />}
        {route.name === 'notifications' && <NotificationsPage />}
        {route.name === 'read-events' && <ReadEventsPage />}
        {route.name === 'audit' && user.is_platform_admin && <AuditPage />}
      </main>
    </>
  )
}
