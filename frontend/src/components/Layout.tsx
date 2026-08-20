import { NavLink, Outlet } from "react-router-dom";
import {
  Activity,
  Boxes,
  FileText,
  MessagesSquare,
  ShieldCheck,
  LayoutDashboard,
  LineChart,
  TrendingUp,
} from "lucide-react";

const links = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/strategy", label: "Strategy Lab", icon: LineChart },
  { to: "/trading", label: "Trading Summary", icon: TrendingUp },
  { to: "/evidence", label: "Evidence", icon: FileText },
  { to: "/catalog", label: "Catalog", icon: Boxes },
  { to: "/agent-logs", label: "Agent Logs", icon: MessagesSquare },
  { to: "/artifacts", label: "Artifacts", icon: Activity },
  { to: "/safety", label: "Safety", icon: ShieldCheck },
];

export function Layout() {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">Quant · Research Control Plane</div>
        <nav className="nav">
          {links.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "active" : undefined)}>
              <Icon size={16} />
              {label}
            </NavLink>
          ))}
        </nav>
        <p className="muted" style={{ margin: "18px 8px 0", fontSize: 12, lineHeight: 1.4 }}>
          Loopback-only GitHub-style research console. Codex/agent sessions are logged locally. No broker
          submission path.
        </p>
      </aside>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
