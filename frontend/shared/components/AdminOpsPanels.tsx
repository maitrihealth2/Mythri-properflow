'use client'

import React, { useState } from 'react'
import {
  Users,
  MessageSquare,
  ShieldAlert,
  ShieldCheck,
  Activity,
  Flag,
  Star,
  Plus,
  RefreshCw,
  Unlock,
  CheckCircle2,
  AlertTriangle,
  ScrollText,
} from 'lucide-react'

export interface AdminOverviewData {
  users: { total: number; approved: number; waitlisted: number; blocked: number }
  conversations: { total_sessions: number; total_messages: number; crisis_sessions: number }
  feedback: { total: number; average_rating: number | null; active_mode: string }
  safety: { risk_logs_total: number; audit_logs_total: number }
  features: { total_flags: number; active_global_flags: number }
  maintenance_enabled: boolean
  system_health: Record<string, string>
}

export interface RiskLogRecord {
  id: number
  session_id: number | null
  message_id: number | null
  user_id: number | null
  user_label: string
  user_email_masked: string
  trigger_phrase: string | null
  system_response: string | null
  helpline_shown: boolean
  created_at: string
}

export interface AuditLogRecord {
  id: number
  event_type: string
  category: string
  severity: string
  actor_type: string
  actor_id: string | null
  target_type: string | null
  target_id: string | null
  details: string | null
  created_at: string
}

export interface FeatureFlagRecord {
  id: number
  feature_name: string
  description: string
  is_active_for_all: boolean
  beta_user_count: number
}

export function AdminOverviewPanel({
  data,
  loading,
  onNavigate,
  onRefresh,
}: {
  data: AdminOverviewData | null
  loading: boolean
  onNavigate: (tab: 'users' | 'safety' | 'security' | 'audit' | 'flags' | 'feedback') => void
  onRefresh: () => void
}) {
  if (loading && !data) {
    return (
      <div className="flex items-center justify-center h-64 text-on-surface-variant gap-2">
        <RefreshCw size={18} className="animate-spin" />
        <span className="text-sm">Loading live overview metrics...</span>
      </div>
    )
  }
  if (!data) {
    return (
      <div className="p-8 rounded-2xl border border-outline-variant/30 bg-surface-container-lowest text-center">
        <p className="text-sm text-on-surface-variant mb-3">Overview metrics are currently unavailable.</p>
        <button onClick={onRefresh} className="px-4 py-2 rounded-full bg-primary text-on-primary text-xs font-semibold cursor-pointer">
          Retry
        </button>
      </div>
    )
  }

  const cards = [
    { label: 'Total Users', value: data.users.total, sub: `${data.users.approved} approved • ${data.users.waitlisted} waitlisted • ${data.users.blocked} blocked`, icon: Users, tab: 'users' as const },
    { label: 'Conversations', value: data.conversations.total_sessions, sub: `${data.conversations.total_messages.toLocaleString()} messages • ${data.conversations.crisis_sessions} crisis flagged`, icon: MessageSquare, tab: 'safety' as const },
    { label: 'Safety / Risk Logs', value: data.safety.risk_logs_total, sub: `${data.safety.audit_logs_total} persistent audit entries`, icon: ShieldAlert, tab: 'safety' as const },
    { label: 'Feedback Rating', value: data.feedback.average_rating !== null ? `${data.feedback.average_rating.toFixed(1)} / 5` : 'N/A', sub: `${data.feedback.total} submissions • ${data.feedback.active_mode} flow`, icon: Star, tab: 'feedback' as const },
    { label: 'Feature Flags', value: `${data.features.active_global_flags} / ${data.features.total_flags}`, sub: 'Active global rollouts', icon: Flag, tab: 'flags' as const },
    { label: 'Maintenance State', value: data.maintenance_enabled ? 'ACTIVE' : 'ONLINE', sub: data.maintenance_enabled ? 'Users see maintenance banner' : 'Normal live operation', icon: Activity, tab: 'security' as const },
  ]

  const healthEntries = Object.entries(data.system_health || {})

  return (
    <div className="flex flex-col gap-5 overflow-auto pr-1 pb-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {cards.map((c) => {
          const Icon = c.icon
          return (
            <button
              key={c.label}
              onClick={() => onNavigate(c.tab)}
              className="text-left p-5 rounded-2xl bg-surface-container-lowest border border-outline-variant/30 hover:border-primary/40 shadow-sm hover:shadow-md transition-all cursor-pointer"
            >
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-semibold uppercase tracking-wider text-on-surface-variant">{c.label}</span>
                <Icon size={18} className="text-primary" />
              </div>
              <div className="text-2xl font-bold text-on-surface">{c.value}</div>
              <p className="text-xs text-on-surface-variant mt-1">{c.sub}</p>
            </button>
          )
        })}
      </div>

      <div className="p-5 rounded-2xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-bold text-on-surface flex items-center gap-2">
            <ShieldCheck size={17} className="text-primary" /> Live Component Health
          </h3>
          <button
            onClick={onRefresh}
            className="text-xs font-semibold px-3 py-1 rounded-full border border-outline-variant/40 hover:bg-surface-variant/40 flex items-center gap-1.5 cursor-pointer"
          >
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} /> Refresh
          </button>
        </div>
        {healthEntries.length === 0 ? (
          <p className="text-xs text-on-surface-variant">No live component health probes recorded yet.</p>
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 gap-3">
            {healthEntries.map(([name, status]) => {
              const ok = String(status).toLowerCase().includes('healthy') || String(status).toLowerCase().includes('ok')
              return (
                <div key={name} className="p-3 rounded-xl border border-outline-variant/30 bg-surface-container-low/50">
                  <div className="text-[11px] font-semibold text-on-surface-variant">{name}</div>
                  <div className={`text-xs font-bold mt-1 flex items-center gap-1 ${ok ? 'text-emerald-700 dark:text-emerald-400' : 'text-amber-700 dark:text-amber-400'}`}>
                    {ok ? <CheckCircle2 size={13} /> : <AlertTriangle size={13} />}
                    <span>{status}</span>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}

export function AdminSafetyLogsPanel({ logs, loading }: { logs: RiskLogRecord[]; loading: boolean }) {
  if (loading && logs.length === 0) {
    return <div className="flex items-center justify-center h-64 text-sm text-on-surface-variant gap-2"><RefreshCw size={16} className="animate-spin" /> Loading safety & crisis logs...</div>
  }
  return (
    <div className="flex-1 overflow-auto rounded-xl border border-outline-variant/30 bg-surface-container-lowest shadow-sm">
      <table className="w-full text-left border-collapse min-w-[820px]">
        <thead className="sticky top-0 z-10 bg-surface-container-low text-xs font-semibold text-on-surface-variant border-b border-outline-variant/30">
          <tr>
            <th className="p-3.5 w-36">User (Masked)</th>
            <th className="p-3.5 w-24">Session</th>
            <th className="p-3.5 w-64">Trigger / Reason</th>
            <th className="p-3.5">System Action</th>
            <th className="p-3.5 w-28">Helpline</th>
            <th className="p-3.5 w-36 text-right">Time</th>
          </tr>
        </thead>
        <tbody>
          {logs.length === 0 ? (
            <tr><td colSpan={6} className="p-8 text-center text-sm text-on-surface-variant">No risk or crisis events recorded.</td></tr>
          ) : logs.map((r) => (
            <tr key={r.id} className="border-b border-outline-variant/20 hover:bg-surface-variant/20 text-xs">
              <td className="p-3.5 font-medium text-on-surface">{r.user_label}<div className="text-[11px] text-on-surface-variant">{r.user_email_masked}</div></td>
              <td className="p-3.5 text-on-surface-variant">#{r.session_id ?? '—'}</td>
              <td className="p-3.5 text-rose-700 dark:text-rose-300 font-medium break-words">{r.trigger_phrase || '—'}</td>
              <td className="p-3.5 text-on-surface-variant break-words">{r.system_response || '—'}</td>
              <td className="p-3.5">
                <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${r.helpline_shown ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300' : 'bg-surface-dim text-on-surface-variant'}`}>
                  {r.helpline_shown ? 'Shown' : 'Not Shown'}
                </span>
              </td>
              <td className="p-3.5 text-right text-on-surface-variant whitespace-nowrap">{r.created_at ? new Date(r.created_at).toLocaleString() : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function AdminSecurityPanel({
  summary,
  loading,
  onUnban,
  onRefresh,
}: {
  summary: Record<string, any> | null
  loading: boolean
  onUnban: (ip: string) => void
  onRefresh: () => void
}) {
  const [manualIp, setManualIp] = useState('')
  const quarantined: Array<{ ip?: string; remaining_seconds?: number; reason?: string }> =
    Array.isArray(summary?.quarantined_hosts) ? summary!.quarantined_hosts :
    Array.isArray(summary?.active_quarantines) ? summary!.active_quarantines : []

  const elevated: Array<Record<string, any>> =
    Array.isArray(summary?.high_risk_hosts) ? summary!.high_risk_hosts :
    Array.isArray(summary?.elevated_risk_hosts) ? summary!.elevated_risk_hosts : []

  return (
    <div className="flex flex-col gap-4 overflow-auto pb-6">
      <div className="p-5 rounded-2xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h3 className="text-sm font-bold text-on-surface flex items-center gap-2">
            <ShieldCheck size={17} className="text-primary" /> Threat Sentinel & IP Quarantine Controls
          </h3>
          <p className="text-xs text-on-surface-variant mt-0.5">
            Inspect active quarantines, elevated-risk hosts, and manually lift IP bans.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={manualIp}
            onChange={(e) => setManualIp(e.target.value)}
            placeholder="IP to unban..."
            className="px-3 py-1.5 rounded-lg border border-outline-variant/50 bg-surface text-xs text-on-surface focus:outline-none focus:border-primary"
          />
          <button
            onClick={() => { if (manualIp.trim()) { onUnban(manualIp.trim()); setManualIp('') } }}
            disabled={!manualIp.trim()}
            className="px-3.5 py-1.5 rounded-lg bg-primary text-on-primary text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
          >
            <Unlock size={13} /> Unban IP
          </button>
          <button
            onClick={onRefresh}
            className="p-1.5 rounded-lg border border-outline-variant/40 hover:bg-surface-variant/40 cursor-pointer"
            title="Refresh Threat Summary"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="p-4 rounded-xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm">
          <h4 className="text-xs font-bold uppercase tracking-wider text-on-surface-variant mb-3">Active Quarantines ({quarantined.length})</h4>
          {quarantined.length === 0 ? (
            <p className="text-xs text-on-surface-variant">No IPs are currently quarantined.</p>
          ) : (
            <div className="space-y-2">
              {quarantined.map((q, idx) => (
                <div key={idx} className="flex items-center justify-between p-2.5 rounded-lg bg-rose-50/60 dark:bg-rose-950/30 border border-rose-200/60 dark:border-rose-900/40 text-xs">
                  <div>
                    <span className="font-mono font-semibold text-rose-800 dark:text-rose-200">{q.ip || 'unknown'}</span>
                    {q.reason && <div className="text-[11px] text-rose-700/80 dark:text-rose-300/80">{q.reason}</div>}
                  </div>
                  {q.ip && (
                    <button onClick={() => onUnban(q.ip!)} className="px-2.5 py-1 rounded-md bg-white dark:bg-rose-900/40 text-rose-700 dark:text-rose-200 text-[11px] font-semibold cursor-pointer">
                      Lift Ban
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="p-4 rounded-xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm">
          <h4 className="text-xs font-bold uppercase tracking-wider text-on-surface-variant mb-3">Elevated-Risk Hosts ({elevated.length})</h4>
          {elevated.length === 0 ? (
            <p className="text-xs text-on-surface-variant">No elevated-risk hosts detected.</p>
          ) : (
            <div className="space-y-2 max-h-64 overflow-auto">
              {elevated.map((h, idx) => (
                <div key={idx} className="p-2.5 rounded-lg bg-surface-container-low border border-outline-variant/30 text-xs flex justify-between items-center">
                  <span className="font-mono text-on-surface">{h.ip || JSON.stringify(h)}</span>
                  <span className="text-amber-700 dark:text-amber-400 font-semibold">Score: {h.score ?? h.risk_score ?? '—'}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {summary && (
        <details className="p-4 rounded-xl bg-surface-container-lowest border border-outline-variant/30 text-xs">
          <summary className="cursor-pointer font-semibold text-on-surface-variant">Raw Sentinel Snapshot</summary>
          <pre className="mt-2 p-3 rounded-lg bg-surface-container-low overflow-auto max-h-60 text-[11px] text-on-surface">{JSON.stringify(summary, null, 2)}</pre>
        </details>
      )}
    </div>
  )
}

export function AdminAuditLogsPanel({
  logs,
  loading,
  category,
  onCategoryChange,
}: {
  logs: AuditLogRecord[]
  loading: boolean
  category: string
  onCategoryChange: (c: string) => void
}) {
  return (
    <div className="flex flex-col gap-3 flex-1 overflow-hidden">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-1.5 flex-wrap">
          {['', 'admin', 'waitlist', 'safety', 'security', 'auth'].map((cat) => (
            <button
              key={cat || 'all'}
              onClick={() => onCategoryChange(cat)}
              className={`px-3 py-1 rounded-full text-xs font-semibold capitalize transition-colors cursor-pointer ${
                category === cat
                  ? 'bg-primary text-on-primary'
                  : 'bg-surface-container-lowest border border-outline-variant/40 text-on-surface-variant hover:text-on-surface'
              }`}
            >
              {cat || 'All'}
            </button>
          ))}
        </div>
        <span className="text-xs text-on-surface-variant flex items-center gap-1">
          <ScrollText size={13} /> {logs.length} entries
        </span>
      </div>

      <div className="flex-1 overflow-auto rounded-xl border border-outline-variant/30 bg-surface-container-lowest shadow-sm">
        {loading && logs.length === 0 ? (
          <div className="flex items-center justify-center h-48 text-sm text-on-surface-variant gap-2"><RefreshCw size={16} className="animate-spin" /> Loading audit trail...</div>
        ) : (
          <table className="w-full text-left border-collapse min-w-[820px]">
            <thead className="sticky top-0 z-10 bg-surface-container-low text-xs font-semibold text-on-surface-variant border-b border-outline-variant/30">
              <tr>
                <th className="p-3.5 w-44">Event</th>
                <th className="p-3.5 w-24">Category</th>
                <th className="p-3.5 w-24">Severity</th>
                <th className="p-3.5 w-40">Actor</th>
                <th className="p-3.5">Details</th>
                <th className="p-3.5 w-36 text-right">Timestamp</th>
              </tr>
            </thead>
            <tbody>
              {logs.length === 0 ? (
                <tr><td colSpan={6} className="p-8 text-center text-sm text-on-surface-variant">No audit logs found for this filter.</td></tr>
              ) : logs.map((entry) => (
                <tr key={entry.id} className="border-b border-outline-variant/20 hover:bg-surface-variant/20 text-xs">
                  <td className="p-3.5 font-mono font-semibold text-on-surface">{entry.event_type}</td>
                  <td className="p-3.5 capitalize text-on-surface-variant">{entry.category}</td>
                  <td className="p-3.5">
                    <span className={`px-2 py-0.5 rounded-full text-[10.5px] font-semibold uppercase ${
                      entry.severity === 'critical' ? 'bg-rose-100 text-rose-800 dark:bg-rose-950/50 dark:text-rose-300' :
                      entry.severity === 'warning' ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300' :
                      'bg-surface-dim text-on-surface-variant'
                    }`}>{entry.severity}</span>
                  </td>
                  <td className="p-3.5 text-on-surface-variant">{entry.actor_type}: {entry.actor_id || '—'}</td>
                  <td className="p-3.5 text-on-surface break-words">{entry.details || '—'}</td>
                  <td className="p-3.5 text-right text-on-surface-variant whitespace-nowrap">{entry.created_at ? new Date(entry.created_at).toLocaleString() : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}

export function AdminFeatureFlagsPanel({
  flags,
  loading,
  onToggle,
  onCreate,
}: {
  flags: FeatureFlagRecord[]
  loading: boolean
  onToggle: (flag: FeatureFlagRecord) => void
  onCreate: (name: string, description: string, enabled: boolean) => void
}) {
  const [newName, setNewName] = useState('')
  const [newDesc, setNewDesc] = useState('')
  const [newEnabled, setNewEnabled] = useState(false)

  return (
    <div className="flex flex-col gap-4 overflow-auto pb-6">
      <div className="p-5 rounded-2xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm">
        <h3 className="text-sm font-bold text-on-surface flex items-center gap-2 mb-3">
          <Flag size={16} className="text-primary" /> Add / Update Feature Flag
        </h3>
        <div className="flex flex-col sm:flex-row gap-2.5">
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="flag_name (e.g. voice_v2)"
            className="flex-1 px-3 py-2 rounded-lg border border-outline-variant/50 bg-surface text-xs text-on-surface focus:outline-none focus:border-primary"
          />
          <input
            type="text"
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            placeholder="Short description (optional)"
            className="flex-1 px-3 py-2 rounded-lg border border-outline-variant/50 bg-surface text-xs text-on-surface focus:outline-none focus:border-primary"
          />
          <label className="flex items-center gap-1.5 text-xs text-on-surface-variant px-2">
            <input type="checkbox" checked={newEnabled} onChange={(e) => setNewEnabled(e.target.checked)} />
            Enable globally
          </label>
          <button
            onClick={() => {
              if (!newName.trim()) return
              onCreate(newName.trim(), newDesc.trim(), newEnabled)
              setNewName('')
              setNewDesc('')
              setNewEnabled(false)
            }}
            className="px-4 py-2 rounded-lg bg-primary text-on-primary text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
          >
            <Plus size={14} /> Save Flag
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-outline-variant/30 bg-surface-container-lowest shadow-sm overflow-auto">
        {loading && flags.length === 0 ? (
          <div className="flex items-center justify-center h-40 text-sm text-on-surface-variant gap-2"><RefreshCw size={16} className="animate-spin" /> Loading feature flags...</div>
        ) : (
          <table className="w-full text-left border-collapse">
            <thead className="bg-surface-container-low text-xs font-semibold text-on-surface-variant border-b border-outline-variant/30">
              <tr>
                <th className="p-3.5">Flag Name</th>
                <th className="p-3.5">Description</th>
                <th className="p-3.5 w-28">Beta Users</th>
                <th className="p-3.5 w-36 text-right">Global Rollout</th>
              </tr>
            </thead>
            <tbody>
              {flags.length === 0 ? (
                <tr><td colSpan={4} className="p-8 text-center text-sm text-on-surface-variant">No feature flags configured yet. Add one above.</td></tr>
              ) : flags.map((f) => (
                <tr key={f.id} className="border-b border-outline-variant/20 hover:bg-surface-variant/20 text-xs">
                  <td className="p-3.5 font-mono font-semibold text-on-surface">{f.feature_name}</td>
                  <td className="p-3.5 text-on-surface-variant">{f.description || '—'}</td>
                  <td className="p-3.5 text-on-surface-variant">{f.beta_user_count}</td>
                  <td className="p-3.5 text-right">
                    <button
                      onClick={() => onToggle(f)}
                      className={`px-3 py-1 rounded-full text-[11px] font-semibold transition-colors cursor-pointer ${
                        f.is_active_for_all
                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300'
                          : 'bg-surface-dim text-on-surface-variant hover:bg-surface-variant'
                      }`}
                    >
                      {f.is_active_for_all ? 'Enabled (All)' : 'Off (Beta Only)'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
