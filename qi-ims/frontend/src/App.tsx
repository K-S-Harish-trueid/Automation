import { useEffect, useState, type FormEvent } from 'react'
import { BrowserRouter, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import {
  BarChart3, Camera, ClipboardList, Cpu, FilePlus2, FileText, GitCompare, History, LayoutDashboard, Menu, Package,
  ScrollText, ShieldOff, Store, Tags, ThumbsDown, User, Users, X,
} from 'lucide-react'
import { getUser, setUser } from './api'
import { Modal } from './ui'
import Overview from './pages/Overview'
import NewDelivery from './pages/NewDelivery'
import Receive from './pages/Receive'
import Comparison, { ComparisonIndex } from './pages/Comparison'
import GrnPage, { GrnList } from './pages/Grn'
import { Audit, Catalogue, DeliveryHistory, Inventory, Rejected, UsersPage, Vendors } from './pages/Simple'
import Reports from './pages/Reports'
import AiSettings from './pages/AiSettings'

const NAV: { to: string; label: string; icon: typeof Menu; end?: boolean; group?: string }[] = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true, group: 'Receiving' },
  { to: '/new', label: 'New delivery', icon: FilePlus2, end: true },
  { to: '/new?mode=no_receipt', label: 'Receive without a receipt', icon: Camera },
  { to: '/new?mode=receipt', label: 'Receive with a receipt', icon: FileText },
  { to: '/comparison', label: 'Receipt comparison', icon: GitCompare },
  { to: '/grns', label: 'Goods received notes', icon: ClipboardList },
  { to: '/inventory', label: 'Current inventory', icon: Package, group: 'Records' },
  { to: '/history', label: 'Delivery history', icon: History },
  { to: '/rejected', label: 'Rejected goods', icon: ThumbsDown },
  { to: '/reports', label: 'Reports and analytics', icon: BarChart3 },
  { to: '/vendors', label: 'Vendors', icon: Store, group: 'Setup' },
  { to: '/catalogue', label: 'Product catalogue', icon: Tags },
  { to: '/ai', label: 'AI model settings', icon: Cpu },
  { to: '/audit', label: 'Audit log', icon: ScrollText },
  { to: '/users', label: 'Users', icon: Users },
]

function NameDialog({ onDone, initial }: { onDone: () => void; initial: string }) {
  const [name, setName] = useState(initial)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return
    setUser(name)
    onDone()
  }
  return (
    <Modal title="Who is receiving?" onClose={() => (getUser() ? onDone() : undefined)}>
      <form onSubmit={submit} className="stackform">
        <p className="mute">
          Login is switched off for now. Type your name once; it is saved on this device and written to the audit log with
          everything you do.
        </p>
        <label>
          Your name
          <input autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={60} autoComplete="name" required />
        </label>
        <button className="btn primary" disabled={!name.trim()}>
          Continue
        </button>
      </form>
    </Modal>
  )
}

function Shell() {
  const [open, setOpen] = useState(false)
  const [user, setU] = useState(getUser())
  const [asking, setAsking] = useState(!getUser())
  const loc = useLocation()
  useEffect(() => setOpen(false), [loc.pathname, loc.search])
  useEffect(() => {
    const f = () => setU(getUser())
    window.addEventListener('qi-user', f)
    return () => window.removeEventListener('qi-user', f)
  }, [])
  const isActive = (to: string, end?: boolean) => {
    const [p, q] = to.split('?')
    if (q) return loc.pathname === p && loc.search === `?${q}`
    if (end) return loc.pathname === p && !loc.search
    return loc.pathname === p || loc.pathname.startsWith(p + '/')
  }
  return (
    <div className={`shell ${open ? 'drawer-open' : ''}`}>
      <header className="topbar">
        <button className="icon-btn menu" onClick={() => setOpen(!open)} aria-label={open ? 'Close menu' : 'Open menu'}>
          {open ? <X size={22} /> : <Menu size={22} />}
        </button>
        <NavLink to="/" className="brand">
          <span className="logo">Qi</span>
          <span className="brand-text">
            <b>Inventory Management System</b>
            <small>powered by Qi</small>
          </span>
        </NavLink>
        <button className="user" onClick={() => setAsking(true)} title="Change the name written to the audit log">
          <User size={16} />
          <span className="user-name">{user || 'Set your name'}</span>
        </button>
      </header>
      <nav className="sidebar" aria-label="Main">
        {NAV.map((n) => (
          <div key={n.to}>
            {n.group && <div className="navgroup">{n.group}</div>}
            <NavLink to={n.to} className={() => `navlink ${isActive(n.to, n.end) ? 'active' : ''}`} end={n.end}>
              <n.icon size={18} />
              {n.label}
            </NavLink>
          </div>
        ))}
        <div className="navfoot">
          <ShieldOff size={14} /> Login off · local use only
        </div>
      </nav>
      <div className="scrim" onClick={() => setOpen(false)} />
      <main className="main">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/new" element={<NewDelivery />} />
          <Route path="/deliveries/:id" element={<Receive />} />
          <Route path="/deliveries/:id/comparison" element={<Comparison />} />
          <Route path="/comparison" element={<ComparisonIndex />} />
          <Route path="/grns" element={<GrnList />} />
          <Route path="/grns/:no" element={<GrnPage />} />
          <Route path="/inventory" element={<Inventory />} />
          <Route path="/history" element={<DeliveryHistory />} />
          <Route path="/rejected" element={<Rejected />} />
          <Route path="/reports" element={<Reports />} />
          <Route path="/vendors" element={<Vendors />} />
          <Route path="/catalogue" element={<Catalogue />} />
          <Route path="/ai" element={<AiSettings />} />
          <Route path="/audit" element={<Audit />} />
          <Route path="/users" element={<UsersPage />} />
          <Route path="*" element={<div className="card">Page not found.</div>} />
        </Routes>
      </main>
      {asking && <NameDialog initial={user} onDone={() => setAsking(false)} />}
    </div>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Shell />
    </BrowserRouter>
  )
}
