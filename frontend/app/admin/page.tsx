'use client'

import { useState, useEffect } from 'react'
import { 
  adminLogin, 
  getAdminConsents, 
  getAdminFeedback,
  getAdminUsers,
  getAdminUserDetail,
  getAdminUserSessions,
  getAdminSessionMessages,
  exportAdminUserData,
  exportAdminSessionData,
  deleteAdminUsers,
  updateAdminUserStatus,
  bulkUpdateAdminUserStatus,
  updateAdminUserWaitlist,
  bulkUpdateAdminUserWaitlist,
  updateAllUsersStatus,
  getAdminMaintenanceStatus,
  setAdminMaintenanceMode,
  disableAdminMaintenanceMode,
  getAdminFeedbackMode,
  setAdminFeedbackMode,
  getAdminOverview,
  getAdminRiskLogs,
  getAdminAuditLogs,
  getAdminThreatSummary,
  unbanAdminHost,
  getAdminFeatureFlags,
  upsertAdminFeatureFlag,
  MaintenanceStatus
} from '@/core/api'
import AppIcon from '@/shared/components/AppIcon'
import {
  AdminOverviewPanel,
  AdminSafetyLogsPanel,
  AdminSecurityPanel,
  AdminAuditLogsPanel,
  AdminFeatureFlagsPanel,
  AdminOverviewData,
  RiskLogRecord,
  AuditLogRecord,
  FeatureFlagRecord,
} from '@/shared/components/AdminOpsPanels'

// ── Types ────────────────────────────────────────────────────────────────────
interface ConsentRecord {
  user_id: number
  username: string
  email: string
  completed_at: string
  raw_responses: any
}

interface FeedbackRecord {
  user_id: number
  username: string
  email: string
  content: string
  rating?: number
  ratings?: Record<string, number>
  session_id?: number | null
  feedback_type?: string
  created_at: string
}

interface UserListRecord {
  id: number
  username: string
  email: string
  preferred_language: string
  created_at: string
  is_active: boolean
  waitlist_status?: string
  waitlist_number?: number | null
  session_count: number
  last_active: string
}

interface UserDetailRecord {
  id: number
  username: string
  email: string
  preferred_language: string
  created_at: string
  is_active: boolean
  waitlist_status?: string
  waitlist_number?: number | null
  profile: {
    bio?: string
    age?: number
    preferred_name?: string
    full_name?: string
    profession?: string
    therapy_focus?: string
  } | null
  activity_summary: {
    total_sessions: number
    last_activity: string
  }
}

interface SessionRecord {
  id: number
  session_token: string
  started_at: string
  ended_at: string | null
  channel: string
  is_crisis_flagged: boolean
  message_count: number
}

interface MessageRecord {
  id: number
  role: string
  content: string
  created_at: string
  emotion: string | null
}

// ── Consent Detail Modal ─────────────────────────────────────────────────────
function ConsentModal({ record, onClose }: { record: ConsentRecord; onClose: () => void }) {
  const c = record.raw_responses?.consent || {}
  const r = record.raw_responses || {}

  const consentItems = [
    { key: 'eligibility', label: 'Eligibility', value: c.eligibility },
    { key: 'collect_text', label: 'Collect Text', value: c.collect_text },
    { key: 'collect_usage', label: 'Collect Usage', value: c.collect_usage },
    { key: 'collect_feedback', label: 'Collect Feedback', value: c.collect_feedback },
    { key: 'model_training', label: 'Model Training', value: c.model_training },
    { key: 'data_retention', label: 'Data Retention', value: c.data_retention },
  ]

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={onClose}>
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" />
      <div className="relative bg-surface-container-lowest rounded-2xl shadow-2xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between p-6 border-b border-outline-variant/30 bg-surface-container-low">
          <div>
            <h2 className="text-xl font-semibold text-on-surface">{record.username}</h2>
            <p className="text-sm text-on-surface-variant mt-0.5">{record.email}</p>
          </div>
          <button onClick={onClose} className="p-2 rounded-full hover:bg-surface-variant text-on-surface-variant transition-colors">
            ✕
          </button>
        </div>
        <div className="overflow-y-auto flex-1 p-6 space-y-6 bg-surface-container-lowest">
          <section>
            <h3 className="text-sm font-semibold text-on-surface-variant uppercase tracking-wider mb-3">Consents</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {consentItems.map((item) => (
                <div key={item.key} className="flex items-center gap-3 p-4 rounded-xl border bg-surface border-outline-variant/30 shadow-sm">
                  <span className="text-lg">{item.value ? '✅' : '❌'}</span>
                  <p className="font-medium text-sm text-on-surface">{item.label}</p>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}

// ── Feedback Detail Modal ───────────────────────────────────────────────────
const SURVEY_QUESTIONS_MAP: Record<string, string> = {
  q1_comfort: '1. Comfortable talking openly',
  q2_understanding: '2. Understood what was expressed',
  q3_relevance: '3. Relevance of responses',
  q4_empathy: '4. Empathetic & emotionally appropriate',
  q5_naturalness: '5. Naturalness of conversation',
  q6_context_memory: '6. Context memory & continuity',
  q7_reflection_help: '7. Helpfulness in reflecting',
  q8_individuality: '8. Individualized vs generic',
  q9_overall_satisfaction: '9. Overall satisfaction',
  q10_use_again: '10. Likely to use again',
  q11_wellbeing_value: '11. [Crucial] Value for regular emotional wellbeing',
  overall_experience: '12. Overall experience rating',
  overall: 'Overall Emotional Support',
  empathy: 'Empathy & Understanding',
  helpfulness: 'Clarity & Guidance',
  fluency: 'Conversation Naturalness',
}

function FeedbackDetailModal({ record, onClose }: { record: FeedbackRecord; onClose: () => void }) {
  const ratings = record.ratings || {}
  const ratingKeys = Object.keys(ratings)

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={onClose}>
      <div className="absolute inset-0 bg-black/50 backdrop-blur-sm" />
      <div className="relative bg-surface-container-lowest rounded-3xl shadow-2xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden border border-outline-variant/30" onClick={(e) => e.stopPropagation()}>
        
        {/* Header */}
        <div className="flex items-start justify-between p-6 border-b border-outline-variant/30 bg-surface-container-low">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-xl font-bold text-on-surface">{record.username}</h2>
              <span className={`text-[11px] font-semibold px-2.5 py-0.5 rounded-full ${
                record.feedback_type === 'post_session_exit'
                  ? 'bg-primary/10 text-primary border border-primary/20'
                  : 'bg-black/5 dark:bg-white/10 text-on-surface-variant'
              }`}>
                {record.feedback_type === 'post_session_exit' ? 'Post-Session Exit' : 'General'}
              </span>
            </div>
            <p className="text-xs text-on-surface-variant mt-0.5">{record.email} • {new Date(record.created_at).toLocaleString()}</p>
            {record.session_id && (
              <p className="text-[11px] text-primary font-mono mt-0.5">Session Token/ID: #{record.session_id}</p>
            )}
          </div>
          <button onClick={onClose} className="p-2 rounded-full hover:bg-surface-variant text-on-surface-variant transition-colors">
            ✕
          </button>
        </div>

        {/* Modal Body */}
        <div className="overflow-y-auto flex-1 p-6 space-y-6 bg-surface-container-lowest">
          
          {/* Overall Score Badge */}
          <div className="p-4 rounded-2xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-between">
            <span className="text-xs font-bold text-amber-900 dark:text-amber-200 uppercase tracking-wider">
              Overall Experience Score
            </span>
            <span className="text-lg font-bold text-amber-600 dark:text-amber-400">
              {'★'.repeat(Math.min(5, Math.max(1, Math.round(record.rating || 5))))} ({record.rating || 5}/5)
            </span>
          </div>

          {/* Survey Questions Breakdown */}
          {ratingKeys.length > 0 && (
            <section className="space-y-3">
              <h3 className="text-xs font-bold text-on-surface-variant uppercase tracking-wider">
                Detailed Survey Question Scores ({ratingKeys.length} Questions)
              </h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {ratingKeys.map((key) => {
                  const score = ratings[key]
                  const label = SURVEY_QUESTIONS_MAP[key] || key
                  const isCrucial = key === 'q11_wellbeing_value'

                  return (
                    <div
                      key={key}
                      className={`p-3.5 rounded-xl border flex flex-col justify-between gap-1.5 ${
                        isCrucial
                          ? 'bg-primary/10 border-primary/30'
                          : 'bg-surface border-outline-variant/30'
                      }`}
                    >
                      <p className="text-xs font-semibold text-on-surface leading-snug">{label}</p>
                      <div className="flex items-center justify-between text-xs font-bold text-amber-600 dark:text-amber-400">
                        <span>{'★'.repeat(score)}{'☆'.repeat(Math.max(0, 5 - score))}</span>
                        <span className="text-on-surface">{score}/5</span>
                      </div>
                    </div>
                  )
                })}
              </div>
            </section>
          )}

          {/* Written Comments */}
          <section className="space-y-2">
            <h3 className="text-xs font-bold text-on-surface-variant uppercase tracking-wider">
              Written Thoughts &amp; Suggestions
            </h3>
            <div className="p-4 rounded-2xl bg-surface border border-outline-variant/30 text-xs sm:text-sm text-on-surface leading-relaxed whitespace-pre-wrap">
              {record.content ? record.content : <span className="text-on-surface-variant/60 italic">No additional written text submitted.</span>}
            </div>
          </section>
        </div>

        {/* Footer */}
        <div className="p-4 border-t border-outline-variant/30 bg-surface-container-low flex justify-end">
          <button
            onClick={onClose}
            className="px-5 py-2 rounded-full bg-surface-variant hover:bg-surface-variant/80 text-on-surface text-xs font-semibold transition-colors"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Maintenance Control Modal ────────────────────────────────────────────────
function MaintenanceModal({
  status,
  onClose,
  onSave,
  onDisable,
  loading,
}: {
  status: MaintenanceStatus | null
  onClose: () => void
  onSave: (payload: { enabled: boolean; duration_minutes?: number | null; ends_at?: string | null; message?: string }) => Promise<void>
  onDisable: () => Promise<void>
  loading: boolean
}) {
  const [durationPreset, setDurationPreset] = useState<number | 'custom'>(status?.remaining_seconds ? 'custom' : 30)
  const [customMinutes, setCustomMinutes] = useState<number>(status?.remaining_seconds ? Math.ceil(status.remaining_seconds / 60) : 30)
  const [message, setMessage] = useState(status?.message || "We are performing scheduled maintenance to improve your experience. Mythri will be back shortly.")
  const [confirmDisable, setConfirmDisable] = useState(false)

  const presets = [
    { label: '15 Mins', value: 15 },
    { label: '30 Mins', value: 30 },
    { label: '1 Hour', value: 60 },
    { label: '2 Hours', value: 120 },
    { label: '6 Hours', value: 360 },
    { label: '24 Hours', value: 1440 },
    { label: 'Custom', value: 'custom' as const },
  ]

  const handleActivateOrUpdate = async () => {
    let minutes: number | null = null
    if (durationPreset === 'custom') {
      minutes = customMinutes > 0 ? Number(customMinutes) : null
    } else {
      minutes = Number(durationPreset)
    }

    await onSave({
      enabled: true,
      duration_minutes: minutes,
      message: message.trim() || undefined,
    })
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={onClose}>
      <div className="absolute inset-0 bg-black/50 backdrop-blur-sm" />
      <div
        className="relative bg-surface-container-lowest rounded-3xl shadow-2xl w-full max-w-xl max-h-[92vh] flex flex-col overflow-hidden border border-outline-variant/30"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="flex items-center justify-between p-6 border-b border-outline-variant/30 bg-surface-container-low">
          <div className="flex items-center gap-3">
            <div className={`w-10 h-10 rounded-2xl flex items-center justify-center text-xl shadow-inner ${
              status?.enabled ? 'bg-amber-500/20 text-amber-600' : 'bg-primary/10 text-primary'
            }`}>
              {status?.enabled ? '🔒' : '🛠️'}
            </div>
            <div>
              <h2 className="text-xl font-bold text-on-surface font-headline-sm">Maintenance Mode</h2>
              <p className="text-xs text-on-surface-variant">Lock public access and show countdown timer</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-full hover:bg-surface-variant text-on-surface-variant transition-colors"
          >
            ✕
          </button>
        </div>

        {/* Modal Body */}
        <div className="overflow-y-auto flex-1 p-6 space-y-6">
          {/* Current Status Box */}
          <div className={`p-4 rounded-2xl border flex items-center justify-between ${
            status?.enabled
              ? 'bg-amber-50/70 dark:bg-amber-950/20 border-amber-300 dark:border-amber-800 text-amber-900 dark:text-amber-200'
              : 'bg-emerald-50/70 dark:bg-emerald-950/20 border-emerald-300 dark:border-emerald-800 text-emerald-900 dark:text-emerald-200'
          }`}>
            <div className="flex items-center gap-3">
              <span className={`w-3 h-3 rounded-full ${status?.enabled ? 'bg-amber-500 animate-ping' : 'bg-emerald-500'}`} />
              <div>
                <p className="text-sm font-bold">
                  {status?.enabled ? 'Maintenance Mode is ACTIVE' : 'Website is LIVE'}
                </p>
                <p className="text-xs opacity-80">
                  {status?.enabled
                    ? status.ends_at
                      ? `Scheduled to reopen at ${new Date(status.ends_at).toLocaleTimeString()} (${Math.max(1, Math.ceil((status.remaining_seconds || 0) / 60))} mins remaining)`
                      : 'No timer set (Indefinite maintenance)'
                    : 'All users have normal access to Mythri.'}
                </p>
              </div>
            </div>

            {status?.enabled && (
              <button
                onClick={async () => {
                  if (!confirmDisable) {
                    setConfirmDisable(true)
                  } else {
                    await onDisable()
                    setConfirmDisable(false)
                  }
                }}
                disabled={loading}
                className="px-3.5 py-1.5 rounded-full text-xs font-bold transition-all shadow-sm bg-red-600 hover:bg-red-700 text-white"
              >
                {confirmDisable ? 'Confirm End?' : 'End Maintenance'}
              </button>
            )}
          </div>

          {/* Duration Presets */}
          <div>
            <label className="block text-xs font-bold text-on-surface-variant uppercase tracking-wider mb-2.5">
              Timer Duration (Auto-reopen on complete)
            </label>
            <div className="grid grid-cols-3 sm:grid-cols-4 gap-2">
              {presets.map((p) => (
                <button
                  key={p.label}
                  type="button"
                  onClick={() => setDurationPreset(p.value)}
                  className={`py-2.5 px-3 rounded-xl text-xs font-semibold border transition-all ${
                    durationPreset === p.value
                      ? 'bg-primary text-on-primary border-primary shadow-sm'
                      : 'bg-surface hover:bg-surface-variant border-outline-variant/40 text-on-surface'
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>

            {durationPreset === 'custom' && (
              <div className="mt-3 flex items-center gap-3 bg-surface p-3 rounded-xl border border-outline-variant/40">
                <span className="text-xs text-on-surface-variant font-medium">Duration (in minutes):</span>
                <input
                  type="number"
                  min="1"
                  max="43200"
                  value={customMinutes}
                  onChange={(e) => setCustomMinutes(Math.max(1, parseInt(e.target.value) || 1))}
                  className="w-24 px-3 py-1.5 text-sm bg-surface-container-lowest text-on-surface rounded-lg border border-outline-variant focus:outline-none focus:ring-2 focus:ring-primary/40 font-medium"
                />
                <span className="text-xs text-on-surface-variant">
                  ≈ {(customMinutes / 60).toFixed(1)} hours
                </span>
              </div>
            )}
          </div>

          {/* Announcement Message */}
          <div>
            <label className="block text-xs font-bold text-on-surface-variant uppercase tracking-wider mb-2">
              Visitor Lock Screen Message
            </label>
            <textarea
              rows={3}
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              placeholder="Enter message for visitors during maintenance..."
              className="w-full p-3.5 bg-surface text-on-surface text-sm rounded-xl border border-outline-variant focus:outline-none focus:ring-2 focus:ring-primary/40 leading-relaxed transition-all"
            />
          </div>
        </div>

        {/* Modal Footer */}
        <div className="p-5 border-t border-outline-variant/30 bg-surface-container-low flex items-center justify-between">
          <button
            type="button"
            onClick={onClose}
            className="px-5 py-2.5 rounded-full text-sm font-medium text-on-surface-variant hover:bg-surface-variant transition-colors"
          >
            Cancel
          </button>

          <button
            type="button"
            onClick={handleActivateOrUpdate}
            disabled={loading}
            className="px-6 py-2.5 rounded-full bg-primary text-on-primary font-semibold text-sm hover:opacity-90 active:scale-95 shadow-md transition-all flex items-center gap-2"
          >
            {loading && <span className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />}
            <span>{status?.enabled ? 'Update Maintenance' : 'Activate Maintenance Mode'}</span>
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Global Status Confirm Modal ──────────────────────────────────────────────
function GlobalStatusModal({
  isOpen,
  action,
  totalCount,
  loading,
  onClose,
  onConfirm
}: {
  isOpen: boolean
  action: 'block_all' | 'unblock_all'
  totalCount: number
  loading: boolean
  onClose: () => void
  onConfirm: () => void
}) {
  if (!isOpen) return null
  const isBlock = action === 'block_all'
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={onClose}>
      <div className="absolute inset-0 bg-black/50 backdrop-blur-sm" />
      <div
        className="relative bg-surface-container-lowest rounded-3xl shadow-2xl w-full max-w-md p-6 border border-outline-variant/30 flex flex-col items-center text-center z-10"
        onClick={e => e.stopPropagation()}
      >
        <div className={`w-16 h-16 rounded-2xl flex items-center justify-center mb-4 ${
          isBlock ? 'bg-rose-100 text-rose-600 dark:bg-rose-950 dark:text-rose-300' : 'bg-emerald-100 text-emerald-600 dark:bg-emerald-950 dark:text-emerald-300'
        }`}>
          <AppIcon name={isBlock ? 'block' : 'lock_open_right'} size={30} />
        </div>

        <h2 className="text-xl font-headline-md font-serif text-on-surface mb-2">
          {isBlock ? 'Block All Users?' : 'Unblock All Users?'}
        </h2>

        <p className="text-sm text-on-surface-variant mb-6 leading-relaxed">
          {isBlock
            ? `Are you sure you want to block ALL users in the database? No user will be able to access the sanctuary until unblocked.`
            : `Are you sure you want to restore access to ALL users in the database? Everyone will be allowed back into the sanctuary.`}
        </p>

        <div className="flex items-center gap-3 w-full">
          <button
            type="button"
            onClick={onClose}
            disabled={loading}
            className="flex-1 py-2.5 rounded-full border border-outline-variant text-sm font-medium text-on-surface-variant hover:bg-surface-variant transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={loading}
            className={`flex-1 py-2.5 rounded-full text-white text-sm font-semibold shadow-md transition-all flex items-center justify-center gap-2 ${
              isBlock
                ? 'bg-rose-600 hover:bg-rose-700'
                : 'bg-emerald-600 hover:bg-emerald-700'
            }`}
          >
            {loading && <span className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />}
            <span>{isBlock ? 'Yes, Block All' : 'Yes, Unblock All'}</span>
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Main Dashboard ────────────────────────────────────────────────────────────
export default function AdminDashboard() {
  const [isAuthenticated, setIsAuthenticated] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loginError, setLoginError] = useState('')

  const [activeTab, setActiveTab] = useState<'overview' | 'users' | 'safety' | 'security' | 'audit' | 'flags' | 'consents' | 'feedback'>('overview')
  const [search, setSearch] = useState('')
  const [isDarkMode, setIsDarkMode] = useState(false)

  // Toast Notifications (replaces raw browser alert() dialogs)
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' } | null>(null)
  const showToast = (message: string, type: 'success' | 'error' = 'success') => {
    setToast({ message, type })
    window.setTimeout(() => {
      setToast(prev => (prev?.message === message ? null : prev))
    }, 3800)
  }

  // Operations Data State
  const [overviewData, setOverviewData] = useState<AdminOverviewData | null>(null)
  const [riskLogs, setRiskLogs] = useState<RiskLogRecord[]>([])
  const [threatSummary, setThreatSummary] = useState<Record<string, any> | null>(null)
  const [auditLogs, setAuditLogs] = useState<AuditLogRecord[]>([])
  const [auditCategory, setAuditCategory] = useState<string>('')
  const [featureFlags, setFeatureFlags] = useState<FeatureFlagRecord[]>([])
  
  // Data State
  const [users, setUsers] = useState<UserListRecord[]>([])
  const [totalUsers, setTotalUsers] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(25)

  const [consents, setConsents] = useState<ConsentRecord[]>([])
  const [feedbacks, setFeedbacks] = useState<FeedbackRecord[]>([])
  const [loading, setLoading] = useState(false)

  // Multi-select + delete / status
  const [selectedUsers, setSelectedUsers] = useState<Set<number>>(new Set())
  const [deleting, setDeleting] = useState(false)
  const [deleteConfirm, setDeleteConfirm] = useState(false)
  const [statusLoadingUser, setStatusLoadingUser] = useState<number | null>(null)
  const [bulkStatusLoading, setBulkStatusLoading] = useState<boolean>(false)

  // Waitlist State
  const [userFilter, setUserFilter] = useState<'all' | 'waitlisted' | 'approved' | 'blocked'>('all')
  const [waitlistCount, setWaitlistCount] = useState<number>(0)
  const [approvedCount, setApprovedCount] = useState<number>(0)
  const [blockedCount, setBlockedCount] = useState<number>(0)
  const [waitlistLoadingUser, setWaitlistLoadingUser] = useState<number | null>(null)
  const [bulkWaitlistLoading, setBulkWaitlistLoading] = useState<boolean>(false)

  // Global All-Users Block/Unblock State
  const [globalStatusModal, setGlobalStatusModal] = useState<{ open: boolean; action: 'block_all' | 'unblock_all' }>({ open: false, action: 'block_all' })
  const [globalStatusLoading, setGlobalStatusLoading] = useState(false)
  
  // Drill-down State
  const [activeUser, setActiveUser] = useState<UserDetailRecord | null>(null)
  const [activeUserSessions, setActiveUserSessions] = useState<SessionRecord[]>([])
  const [activeSession, setActiveSession] = useState<{ id: number; messages: MessageRecord[]; started_at: string } | null>(null)
  
  const [selectedConsent, setSelectedConsent] = useState<ConsentRecord | null>(null)
  const [selectedFeedback, setSelectedFeedback] = useState<FeedbackRecord | null>(null)

  // Maintenance State
  const [maintenanceStatus, setMaintenanceStatus] = useState<MaintenanceStatus | null>(null)
  const [isMaintenanceModalOpen, setIsMaintenanceModalOpen] = useState(false)
  const [maintenanceLoading, setMaintenanceLoading] = useState(false)

  // Feedback Flow State
  const [feedbackMode, setFeedbackMode] = useState<'new' | 'old'>('new')
  const [feedbackModeLoading, setFeedbackModeLoading] = useState(false)

  const loadFeedbackMode = async () => {
    try {
      const res = await getAdminFeedbackMode()
      setFeedbackMode(res.mode || 'new')
    } catch (e) {
      console.error('Failed to load feedback mode', e)
    }
  }

  const handleToggleFeedbackMode = async (targetMode: 'new' | 'old') => {
    if (feedbackMode === targetMode) return
    setFeedbackModeLoading(true)
    try {
      const res = await setAdminFeedbackMode(targetMode)
      setFeedbackMode(res.mode)
      showToast(`Feedback flow switched to ${res.mode === 'new' ? 'New Flow' : 'Classic Flow'}`)
    } catch (e) {
      console.error('Failed to update feedback mode', e)
      showToast('Failed to update feedback mode', 'error')
    } finally {
      setFeedbackModeLoading(false)
    }
  }

  const loadMaintenanceStatus = async () => {
    try {
      const status = await getAdminMaintenanceStatus()
      setMaintenanceStatus(status)
    } catch (e) {
      console.error('Failed to load maintenance status', e)
    }
  }

  const handleSaveMaintenance = async (payload: { enabled: boolean; duration_minutes?: number | null; ends_at?: string | null; message?: string }) => {
    setMaintenanceLoading(true)
    try {
      const updated = await setAdminMaintenanceMode(payload)
      setMaintenanceStatus(updated)
      setIsMaintenanceModalOpen(false)
      showToast(updated.enabled ? 'Maintenance mode enabled' : 'Maintenance mode updated')
    } catch (e) {
      console.error(e)
      showToast('Failed to update maintenance mode', 'error')
    } finally {
      setMaintenanceLoading(false)
    }
  }

  const handleDisableMaintenance = async () => {
    setMaintenanceLoading(true)
    try {
      const updated = await disableAdminMaintenanceMode()
      setMaintenanceStatus(updated)
      setIsMaintenanceModalOpen(false)
      showToast('Maintenance mode disabled — live traffic restored')
    } catch (e) {
      console.error(e)
      showToast('Failed to disable maintenance mode', 'error')
    } finally {
      setMaintenanceLoading(false)
    }
  }

  useEffect(() => {
    const token = sessionStorage.getItem('mb_admin_token')
    if (token) {
      setIsAuthenticated(true)
      loadData(activeTab)
      loadMaintenanceStatus()
      loadFeedbackMode()
    }
  }, [])

  useEffect(() => {
    if (isAuthenticated) {
      loadMaintenanceStatus()
      loadFeedbackMode()
      const interval = setInterval(() => {
        if (typeof document === 'undefined' || document.visibilityState === 'visible') {
          loadMaintenanceStatus()
        }
      }, 120_000)
      return () => clearInterval(interval)
    }
  }, [isAuthenticated])

  useEffect(() => {
    if (isAuthenticated) {
      if (activeTab === 'users' && !activeUser) {
        loadData('users')
      } else if (!activeUser) {
        loadData(activeTab)
      }
    }
  }, [activeTab, isAuthenticated, page, pageSize, search, userFilter, auditCategory])

  // Optional: debounce search for users to avoid spamming
  useEffect(() => {
    if (activeTab === 'users') {
       setPage(1) // Reset to page 1 on new search
    }
  }, [search, userFilter])

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoginError('')
    try {
      const res = await adminLogin({ email, password })
      sessionStorage.setItem('mb_admin_token', res.token)
      setIsAuthenticated(true)
      loadData('overview')
      loadFeedbackMode()
      loadMaintenanceStatus()
    } catch {
      setLoginError('Invalid credentials')
    }
  }

  const handleLogout = () => {
    sessionStorage.removeItem('mb_admin_token')
    setIsAuthenticated(false)
    setActiveUser(null)
    setActiveSession(null)
  }

  const loadData = async (tab: string) => {
    setLoading(true)
    try {
      if (tab === 'overview') {
        const res = await getAdminOverview()
        setOverviewData(res)
      } else if (tab === 'users') {
        const skip = (page - 1) * pageSize
        const statusParam = userFilter === 'all' ? '' : userFilter
        const res = await getAdminUsers(search, skip, pageSize, statusParam)
        setUsers(res.users)
        setTotalUsers(res.total || 0)
        if (typeof res.waitlist_count === 'number') setWaitlistCount(res.waitlist_count)
        if (typeof res.approved_count === 'number') setApprovedCount(res.approved_count)
        if (typeof res.blocked_count === 'number') setBlockedCount(res.blocked_count)
      } else if (tab === 'safety') {
        const res = await getAdminRiskLogs(150)
        setRiskLogs(res.logs || [])
      } else if (tab === 'security') {
        const res = await getAdminThreatSummary()
        setThreatSummary(res)
      } else if (tab === 'audit') {
        const res = await getAdminAuditLogs({ category: auditCategory || undefined, limit: 150 })
        setAuditLogs(res.logs || [])
      } else if (tab === 'flags') {
        const res = await getAdminFeatureFlags()
        setFeatureFlags(res.flags || [])
      } else if (tab === 'consents') {
        const res = await getAdminConsents()
        setConsents(res.consents)
      } else if (tab === 'feedback') {
        const res = await getAdminFeedback()
        setFeedbacks(res.feedbacks)
        await loadFeedbackMode()
      }
    } catch (err) {
      console.error(err)
      showToast(`Failed to load ${tab} data`, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleUnbanHost = async (ip: string) => {
    try {
      await unbanAdminHost(ip)
      showToast(`Unbanned ${ip}`)
      await loadData('security')
    } catch (err) {
      console.error('Failed to unban IP', err)
      showToast(`Failed to unban ${ip}`, 'error')
    }
  }

  const handleToggleFeatureFlag = async (flag: FeatureFlagRecord) => {
    try {
      await upsertAdminFeatureFlag({
        feature_name: flag.feature_name,
        is_active_for_all: !flag.is_active_for_all,
        description: flag.description,
      })
      showToast(`Flag '${flag.feature_name}' ${!flag.is_active_for_all ? 'enabled' : 'disabled'} globally`)
      await loadData('flags')
    } catch (err) {
      console.error('Failed to toggle flag', err)
      showToast(`Failed to update flag '${flag.feature_name}'`, 'error')
    }
  }

  const handleCreateFeatureFlag = async (name: string, description: string, enabled: boolean) => {
    try {
      await upsertAdminFeatureFlag({
        feature_name: name,
        is_active_for_all: enabled,
        description,
      })
      showToast(`Saved feature flag '${name}'`)
      await loadData('flags')
    } catch (err) {
      console.error('Failed to save flag', err)
      showToast(`Failed to save flag '${name}'`, 'error')
    }
  }

  const handleUserClick = async (userId: number) => {
    setLoading(true)
    try {
      const detail = await getAdminUserDetail(userId)
      const sessions = await getAdminUserSessions(userId)
      setActiveUser(detail)
      setActiveUserSessions(sessions.sessions)
    } catch (err) {
      console.error(err)
    } finally {
      setLoading(false)
    }
  }

  const handleSessionClick = async (sessionId: number) => {
    setLoading(true)
    try {
      const res = await getAdminSessionMessages(sessionId)
      setActiveSession({ id: sessionId, messages: res.messages, started_at: res.session.started_at })
    } catch (err) {
      console.error(err)
    } finally {
      setLoading(false)
    }
  }

  // ─── Multi-select helpers ────────────────────────────────────────────────
  const toggleUser = (id: number) => {
    setSelectedUsers(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }

  const toggleAllUsers = () => {
    if (selectedUsers.size === filteredUsers.length) {
      setSelectedUsers(new Set())
    } else {
      setSelectedUsers(new Set(filteredUsers.map(u => u.id)))
    }
  }

  const handleBulkDelete = async () => {
    if (selectedUsers.size === 0) return
    setDeleting(true)
    try {
      await deleteAdminUsers(Array.from(selectedUsers))
      setSelectedUsers(new Set())
      setDeleteConfirm(false)
      await loadData('users')
    } catch (err) {
      console.error('Bulk delete error:', err)
    } finally {
      setDeleting(false)
    }
  }

  const handleToggleUserStatus = async (userId: number, currentActive: boolean, e?: React.MouseEvent) => {
    if (e) e.stopPropagation()
    setStatusLoadingUser(userId)
    try {
      await updateAdminUserStatus(userId, !currentActive)
      setUsers(prev => prev.map(u => u.id === userId ? { ...u, is_active: !currentActive } : u))
      if (activeUser && activeUser.id === userId) {
        setActiveUser(prev => prev ? { ...prev, is_active: !currentActive } : null)
      }
      showToast(!currentActive ? 'User unblocked' : 'User blocked')
    } catch (err) {
      console.error("Failed to update user access status", err)
      showToast("Failed to update user access status", 'error')
    } finally {
      setStatusLoadingUser(null)
    }
  }

  const handleBulkStatusChange = async (makeActive: boolean) => {
    if (selectedUsers.size === 0) return
    setBulkStatusLoading(true)
    try {
      const userIds = Array.from(selectedUsers)
      await bulkUpdateAdminUserStatus(userIds, makeActive)
      setUsers(prev => prev.map(u => selectedUsers.has(u.id) ? { ...u, is_active: makeActive } : u))
      setSelectedUsers(new Set())
      showToast(`${userIds.length} user(s) ${makeActive ? 'unblocked' : 'blocked'}`)
    } catch (err) {
      console.error("Bulk status change failed", err)
      showToast("Failed to update user access status", 'error')
    } finally {
      setBulkStatusLoading(false)
    }
  }

  const handleUpdateWaitlistStatus = async (userId: number, newStatus: 'approved' | 'waitlisted', e?: React.MouseEvent) => {
    if (e) e.stopPropagation()
    setWaitlistLoadingUser(userId)
    try {
      const res = await updateAdminUserWaitlist(userId, newStatus)
      setUsers(prev => prev.map(u => u.id === userId ? {
        ...u,
        waitlist_status: res.waitlist_status,
        waitlist_number: res.waitlist_number,
        is_active: res.is_active
      } : u))
      if (activeUser && activeUser.id === userId) {
        setActiveUser(prev => prev ? {
          ...prev,
          waitlist_status: res.waitlist_status,
          waitlist_number: res.waitlist_number,
          is_active: res.is_active
        } : null)
      }
      await loadData('users')
      showToast(newStatus === 'approved' ? 'User approved' : 'User moved to waitlist')
    } catch (err) {
      console.error("Failed to update waitlist status", err)
      showToast("Failed to update user access status", 'error')
    } finally {
      setWaitlistLoadingUser(null)
    }
  }

  const handleBulkWaitlistStatus = async (targetStatus: 'approved' | 'waitlisted') => {
    if (selectedUsers.size === 0) return
    setBulkWaitlistLoading(true)
    try {
      const userIds = Array.from(selectedUsers)
      await bulkUpdateAdminUserWaitlist(userIds, targetStatus)
      setSelectedUsers(new Set())
      await loadData('users')
      showToast(`${userIds.length} user(s) moved to ${targetStatus}`)
    } catch (err) {
      console.error("Bulk waitlist update failed", err)
      showToast("Failed to bulk update users", 'error')
    } finally {
      setBulkWaitlistLoading(false)
    }
  }

  const handleGlobalStatusAction = async () => {
    const isBlock = globalStatusModal.action === 'block_all'
    const makeActive = !isBlock
    setGlobalStatusLoading(true)
    try {
      await updateAllUsersStatus(makeActive)
      setUsers(prev => prev.map(u => ({ ...u, is_active: makeActive })))
      if (activeUser) {
        setActiveUser(prev => prev ? { ...prev, is_active: makeActive } : null)
      }
      setGlobalStatusModal({ open: false, action: 'block_all' })
      await loadData('users')
      showToast(isBlock ? 'All users blocked' : 'All users unblocked')
    } catch (err) {
      console.error("Global status update failed", err)
      showToast("Failed to update status for all users", 'error')
    } finally {
      setGlobalStatusLoading(false)
    }
  }

  const handleExportCSV = async () => {
    if (!activeUser) return
    try {
      const res = await exportAdminUserData(activeUser.id)
      const url = window.URL.createObjectURL(new Blob([res.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', `mythri_user_${activeUser.id}_${new Date().toISOString().split('T')[0]}.csv`)
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      showToast('User CSV exported')
    } catch (err) {
      console.error("Export failed", err)
      showToast("Failed to export user CSV", 'error')
    }
  }

  const handleExportSessionCSV = async (sessionId: number, e?: React.MouseEvent) => {
    if (e) e.stopPropagation()
    try {
      const res = await exportAdminSessionData(sessionId)
      const url = window.URL.createObjectURL(new Blob([res.data]))
      const link = document.createElement('a')
      link.href = url
      link.setAttribute('download', `mythri_session_${sessionId}_${new Date().toISOString().split('T')[0]}.csv`)
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      showToast('Session CSV exported')
    } catch (err) {
      console.error("Export session failed", err)
      showToast("Failed to export session CSV", 'error')
    }
  }

  const downloadConsentsCSV = () => {
    // keeping old consent export logic
  }

  // Filters
  const filteredUsers = users.filter(u => u.username?.toLowerCase().includes(search.toLowerCase()) || u.email?.toLowerCase().includes(search.toLowerCase()))
  const filteredConsents = consents.filter(c => c.username?.toLowerCase().includes(search.toLowerCase()) || c.email?.toLowerCase().includes(search.toLowerCase()))
  const filteredFeedbacks = feedbacks.filter(f => f.username?.toLowerCase().includes(search.toLowerCase()) || f.email?.toLowerCase().includes(search.toLowerCase()) || f.content?.toLowerCase().includes(search.toLowerCase()))

  // ── Login screen ─────────────────────────────────────────────────────────
  if (!isAuthenticated) {
    return (
      <div className={`min-h-screen flex items-center justify-center bg-surface transition-colors duration-300 ${isDarkMode ? 'dark' : ''}`}>
        <form onSubmit={handleLogin} className="bg-surface-container-lowest p-10 rounded-3xl shadow-xl border border-outline-variant/30 w-full max-w-sm flex flex-col space-y-6">
          <h1 className="text-plum-high-contrast font-headline-lg text-3xl text-center">Admin Access</h1>
          <input type="email" placeholder="Admin Email" value={email} onChange={(e) => setEmail(e.target.value)} className="w-full px-4 py-3 bg-surface text-on-surface rounded-xl border border-outline-variant focus:outline-none focus:ring-2 focus:ring-primary/50 font-body-md transition-all" required />
          <input type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} className="w-full px-4 py-3 bg-surface text-on-surface rounded-xl border border-outline-variant focus:outline-none focus:ring-2 focus:ring-primary/50 font-body-md transition-all" required />
          {loginError && <p className="text-red-500 text-sm text-center bg-red-50/50 p-2 rounded-lg">{loginError}</p>}
          <button type="submit" className="w-full py-3 bg-primary text-on-primary rounded-full font-label-md hover:opacity-90 hover:scale-[1.02] active:scale-[0.98] shadow-md transition-all">Log In</button>
        </form>
      </div>
    )
  }

  // ── Session Detail View ─────────────────────────────────────────────────
  if (activeSession && activeUser) {
    return (
      <div className="min-h-screen bg-surface flex flex-col items-center py-8">
        <div className="w-full max-w-3xl flex flex-col h-[90vh] bg-white rounded-2xl shadow-sm border border-outline-variant/30 overflow-hidden">
          <div className="p-4 border-b border-outline-variant/30 bg-surface flex justify-between items-center">
            <button onClick={() => setActiveSession(null)} className="text-on-surface-variant hover:text-on-surface font-label-md flex items-center gap-2">
              ← Back to Profile
            </button>
            <div className="flex items-center gap-3">
              <span className="font-label-md text-primary hidden sm:inline">Session from {new Date(activeSession.started_at).toLocaleString()}</span>
              <button
                onClick={() => handleExportSessionCSV(activeSession.id)}
                className="px-3.5 py-1.5 bg-primary text-white text-xs font-semibold rounded-full hover:bg-primary/90 flex items-center gap-1.5 shadow-sm transition-all cursor-pointer"
                title="Download this session messages as CSV"
              >
                <span>📥 Export Session CSV</span>
              </button>
            </div>
          </div>
          
          <div className="flex-1 overflow-y-auto p-6 space-y-6 bg-white">
            {activeSession.messages.length === 0 && (
              <p className="text-center text-on-surface-variant">No messages in this session.</p>
            )}
            {activeSession.messages.map((msg, idx) => (
              <div key={idx} className={`flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}>
                <span className="text-[10px] uppercase font-bold text-on-surface-variant mb-1 opacity-70">
                  {msg.role === 'user' ? activeUser.username : 'MYTHRI'}
                </span>
                <div className={`px-4 py-3 rounded-2xl max-w-[80%] ${msg.role === 'user' ? 'bg-primary text-white rounded-tr-sm' : 'bg-surface-container text-on-surface rounded-tl-sm'}`}>
                  {msg.content}
                </div>
                {msg.emotion && (
                  <span className="text-[10px] text-on-surface-variant mt-1">Emotion: {msg.emotion}</span>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    )
  }

  // ── User Detail View ────────────────────────────────────────────────────
  if (activeUser) {
    return (
      <div className="min-h-screen bg-surface flex flex-col items-center py-8">
        <div className="w-full max-w-5xl flex flex-col gap-6">
          <div className="flex justify-between items-center">
            <button onClick={() => { setActiveUser(null); setActiveUserSessions([]) }} className="text-on-surface-variant hover:text-on-surface font-label-md flex items-center gap-2">
              ← Back to Users
            </button>
            <div className="flex items-center gap-3">
              {activeUser.waitlist_status === 'waitlisted' ? (
                <button
                  onClick={(e) => handleUpdateWaitlistStatus(activeUser.id, 'approved', e)}
                  disabled={waitlistLoadingUser === activeUser.id}
                  className="px-4 py-2 rounded-full font-label-md text-xs sm:text-sm font-semibold flex items-center gap-2 bg-emerald-600 hover:bg-emerald-700 text-white shadow-sm cursor-pointer"
                  title="Approve access to Mythri sanctuary"
                >
                  {waitlistLoadingUser === activeUser.id ? (
                    <span className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" />
                  ) : (
                    <span>✅</span>
                  )}
                  <span>Approve Access</span>
                </button>
              ) : (
                <button
                  onClick={(e) => handleUpdateWaitlistStatus(activeUser.id, 'waitlisted', e)}
                  disabled={waitlistLoadingUser === activeUser.id}
                  className="px-3.5 py-2 rounded-full font-label-md text-xs sm:text-sm font-medium flex items-center gap-1.5 border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-800 dark:bg-amber-950/40 dark:border-amber-800 dark:text-amber-200 cursor-pointer"
                  title="Move user back to waiting list"
                >
                  <span>⏳ Move to Waitlist</span>
                </button>
              )}

              <button
                onClick={(e) => handleToggleUserStatus(activeUser.id, activeUser.is_active, e)}
                disabled={statusLoadingUser === activeUser.id}
                className={`px-4 py-2 rounded-full font-label-md text-xs sm:text-sm font-semibold flex items-center gap-2 border transition-all shadow-sm ${
                  activeUser.is_active
                    ? 'bg-rose-50 hover:bg-rose-100 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800'
                    : 'bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800'
                }`}
              >
                {statusLoadingUser === activeUser.id && (
                  <span className="w-3.5 h-3.5 border-2 border-current border-t-transparent rounded-full animate-spin" />
                )}
                <span>{activeUser.is_active ? '🚫 Block Access' : '✅ Allow Access / Unblock'}</span>
              </button>
              <button onClick={handleExportCSV} className="bg-primary text-white px-5 py-2 rounded-full font-label-md hover:bg-primary/90 flex items-center gap-2">
                Export CSV
              </button>
            </div>
          </div>
          
          <div className="bg-white rounded-2xl shadow-sm border border-outline-variant/30 p-6 flex flex-col md:flex-row gap-8">
            <div className="flex-1">
              <div className="flex items-center gap-3 mb-1 flex-wrap">
                <h2 className="text-2xl font-headline-md text-primary">{activeUser.username}</h2>
                {activeUser.waitlist_status === 'waitlisted' ? (
                  <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-amber-50 text-amber-800 border border-amber-300 dark:bg-amber-950/40 dark:text-amber-200 dark:border-amber-800">
                    <span className="w-2 h-2 rounded-full bg-amber-500 animate-pulse" />
                    <span>Waitlisted (#{activeUser.waitlist_number || '—'})</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-800 border border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-200">
                    <span>✅ Approved Access</span>
                  </span>
                )}
                <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                  activeUser.is_active
                    ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-200'
                    : 'bg-rose-100 text-rose-800 dark:bg-rose-900/50 dark:text-rose-200'
                }`}>
                  <span className={`w-1.5 h-1.5 rounded-full ${activeUser.is_active ? 'bg-emerald-600' : 'bg-rose-600'}`} />
                  <span>{activeUser.is_active ? 'Active' : 'Blocked'}</span>
                </span>
              </div>
              <p className="text-on-surface-variant font-body-sm">{activeUser.email} • {activeUser.preferred_language}</p>
              <div className="mt-6 grid grid-cols-2 gap-4">
                <div>
                  <p className="text-xs text-on-surface-variant uppercase tracking-wider mb-1">Total Sessions</p>
                  <p className="font-medium text-lg">{activeUser.activity_summary.total_sessions}</p>
                </div>
                <div>
                  <p className="text-xs text-on-surface-variant uppercase tracking-wider mb-1">Last Active</p>
                  <p className="font-body-lg">{new Date(activeUser.activity_summary.last_activity).toLocaleDateString()}</p>
                </div>
                <div>
                  <p className="text-xs text-on-surface-variant uppercase tracking-wider mb-1">Joined</p>
                  <p className="font-medium text-lg">{new Date(activeUser.created_at).toLocaleDateString()}</p>
                </div>
              </div>
            </div>
            
            <div className="flex-1 bg-surface-container-lowest border border-outline-variant/30 rounded-xl p-5">
              <h3 className="text-sm font-semibold text-on-surface-variant uppercase tracking-wider mb-3">Profile Data</h3>
              {activeUser.profile ? (
                <div className="space-y-2 font-body-sm">
                  <p><span className="text-on-surface-variant">Name:</span> {activeUser.profile.full_name || '-'}</p>
                  <p><span className="text-on-surface-variant">Pref Name:</span> {activeUser.profile.preferred_name || '-'}</p>
                  <p><span className="text-on-surface-variant">Age:</span> {activeUser.profile.age || '-'}</p>
                  <p><span className="text-on-surface-variant">Profession:</span> {activeUser.profile.profession || '-'}</p>
                  <p><span className="text-on-surface-variant">Focus:</span> {activeUser.profile.therapy_focus || '-'}</p>
                  <p><span className="text-on-surface-variant">Bio:</span> {activeUser.profile.bio || '-'}</p>
                </div>
              ) : (
                <p className="text-sm text-on-surface-variant">No extended profile created yet.</p>
              )}
            </div>
          </div>
          
          <div className="bg-white rounded-2xl shadow-sm border border-outline-variant/30 overflow-hidden">
            <div className="p-5 border-b border-outline-variant/30 bg-surface">
              <h3 className="font-headline-sm text-lg text-on-surface">Sessions History</h3>
            </div>
            {activeUserSessions.length === 0 ? (
              <div className="p-8 text-center text-on-surface-variant">No sessions recorded.</div>
            ) : (
              <div className="overflow-auto">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-surface-dim font-label-md text-on-surface-variant">
                    <tr>
                      <th className="p-4">Session Date</th>
                      <th className="p-4">Time</th>
                      <th className="p-4 text-center">Messages</th>
                      <th className="p-4 text-center">Channel</th>
                      <th className="p-4 text-right">Export</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activeUserSessions.map(sess => (
                      <tr 
                        key={sess.id} 
                        onClick={() => handleSessionClick(sess.id)}
                        className="border-b last:border-0 border-outline-variant/30 hover:bg-primary/5 cursor-pointer transition-colors group"
                      >
                        <td className="p-4 font-medium text-on-surface group-hover:text-primary transition-colors">
                          {new Date(sess.started_at).toLocaleDateString()}
                        </td>
                        <td className="p-4 text-on-surface-variant">
                          {new Date(sess.started_at).toLocaleTimeString()}
                        </td>
                        <td className="p-4 text-center font-medium">{sess.message_count}</td>
                        <td className="p-4 text-center uppercase text-xs">{sess.channel}</td>
                        <td className="p-4 text-right" onClick={(e) => e.stopPropagation()}>
                          <button
                            onClick={(e) => handleExportSessionCSV(sess.id, e)}
                            className="px-3 py-1 bg-surface border border-outline-variant/60 hover:bg-surface-variant text-on-surface rounded-full text-xs font-medium transition-colors shadow-sm inline-flex items-center gap-1.5 cursor-pointer"
                            title="Export this specific session as CSV"
                          >
                            <span>📥 CSV</span>
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    )
  }

  // ── Dashboard ─────────────────────────────────────────────────────────────
  return (
    <div className={`${isDarkMode ? 'dark' : ''} h-screen w-full overflow-hidden flex flex-col`}>
      {selectedConsent && <ConsentModal record={selectedConsent} onClose={() => setSelectedConsent(null)} />}
      {isMaintenanceModalOpen && (
        <MaintenanceModal
          status={maintenanceStatus}
          onClose={() => setIsMaintenanceModalOpen(false)}
          onSave={handleSaveMaintenance}
          onDisable={handleDisableMaintenance}
          loading={maintenanceLoading}
        />
      )}
      <GlobalStatusModal
        isOpen={globalStatusModal.open}
        action={globalStatusModal.action}
        totalCount={totalUsers}
        loading={globalStatusLoading}
        onClose={() => setGlobalStatusModal({ open: false, action: 'block_all' })}
        onConfirm={handleGlobalStatusAction}
      />

      <div className="h-full bg-background text-on-background flex flex-col transition-colors duration-300 overflow-hidden">
        <header className="border-b border-outline-variant/30 bg-surface-container-lowest px-8 py-4 flex justify-between items-center flex-shrink-0 shadow-sm z-10">
          <h1 className="text-plum-high-contrast font-headline-lg text-2xl flex items-center gap-3">
            <span className="bg-primary text-on-primary w-8 h-8 rounded-lg flex items-center justify-center text-sm">M</span>
            Mythri Admin
          </h1>
          <div className="flex items-center gap-4">
            {/* Maintenance Mode Button */}
            <button
              onClick={() => setIsMaintenanceModalOpen(true)}
              className={`px-4 py-2 rounded-full font-label-md text-xs sm:text-sm font-semibold flex items-center gap-2 border transition-all shadow-sm ${
                maintenanceStatus?.enabled
                  ? 'bg-amber-500/15 border-amber-500/40 text-amber-800 dark:text-amber-300 hover:bg-amber-500/25 animate-pulse'
                  : 'bg-surface border-outline-variant/50 text-on-surface hover:bg-surface-variant'
              }`}
              title="Configure Maintenance Mode & Timer"
            >
              <span className={`w-2 h-2 rounded-full ${maintenanceStatus?.enabled ? 'bg-amber-500 animate-ping' : 'bg-emerald-500'}`} />
              <span>{maintenanceStatus?.enabled ? 'Maintenance Active' : 'Maintenance Mode'}</span>
              {maintenanceStatus?.enabled && maintenanceStatus.remaining_seconds > 0 && (
                <span className="bg-amber-600 text-white text-[10px] px-2 py-0.5 rounded-full font-mono font-bold">
                  {Math.ceil(maintenanceStatus.remaining_seconds / 60)}m left
                </span>
              )}
            </button>

            <button 
              onClick={() => setIsDarkMode(!isDarkMode)} 
              className="p-2 text-on-surface-variant hover:text-on-surface hover:bg-surface rounded-full transition-colors"
              title="Toggle Theme"
            >
              {isDarkMode ? '☀️' : '🌙'}
            </button>
            <button onClick={handleLogout} className="px-5 py-2 text-on-surface-variant font-label-md border border-outline-variant/50 rounded-full hover:bg-surface-variant transition-all hover:shadow-sm">
              Log Out
            </button>
          </div>
        </header>

        <div className="flex-1 flex flex-col max-w-6xl mx-auto w-full px-8 py-6 overflow-hidden">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-4 flex-shrink-0">
            <div className="flex space-x-1 border-b border-outline-variant/30 overflow-x-auto">
              {([
                { id: 'overview', label: 'Overview', count: null },
                { id: 'users', label: 'Users', count: totalUsers || users.length },
                { id: 'safety', label: 'Safety Logs', count: riskLogs.length || overviewData?.safety.risk_logs_total || null },
                { id: 'security', label: 'Security', count: null },
                { id: 'audit', label: 'Audit Logs', count: auditLogs.length || overviewData?.safety.audit_logs_total || null },
                { id: 'flags', label: 'Feature Flags', count: featureFlags.length || overviewData?.features.total_flags || null },
                { id: 'consents', label: 'Consents', count: consents.length || null },
                { id: 'feedback', label: 'Feedback', count: feedbacks.length || overviewData?.feedback.total || null },
              ] as const).map((tab) => (
                <button
                  key={tab.id}
                  onClick={() => { setActiveTab(tab.id); setSearch('') }}
                  className={`font-label-md px-4 py-2.5 transition-colors whitespace-nowrap cursor-pointer ${
                    activeTab === tab.id ? 'text-primary border-b-2 border-primary -mb-px' : 'text-on-surface-variant hover:text-on-surface'
                  }`}
                >
                  {tab.label}
                  {tab.count !== null && (
                    <span className="ml-2 text-xs bg-surface-dim text-on-surface-variant px-2 py-0.5 rounded-full">
                      {tab.count}
                    </span>
                  )}
                </button>
              ))}
            </div>
            
            <div className="flex items-center gap-2 flex-wrap">
              {activeTab === 'users' && (
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => setGlobalStatusModal({ open: true, action: 'block_all' })}
                    className="px-3 py-1.5 text-xs font-semibold rounded-full border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 dark:bg-rose-950/40 dark:border-rose-900 dark:text-rose-300 transition-colors flex items-center gap-1 shadow-sm cursor-pointer"
                    title="Block all users in the system"
                  >
                    <span>🚫 Block All</span>
                  </button>

                  <button
                    onClick={() => setGlobalStatusModal({ open: true, action: 'unblock_all' })}
                    className="px-3 py-1.5 text-xs font-semibold rounded-full border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-700 dark:bg-emerald-950/40 dark:border-emerald-900 dark:text-emerald-300 transition-colors flex items-center gap-1 shadow-sm cursor-pointer"
                    title="Unblock all users in the system"
                  >
                    <span>✅ Unblock All</span>
                  </button>
                </div>
              )}

              <div className="relative group">
                <input
                  type="text"
                  placeholder="Search…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="pl-4 pr-10 py-2 text-sm bg-surface-container-lowest border border-outline-variant/50 rounded-full focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary font-body-sm text-on-surface w-48 sm:w-56 shadow-sm transition-all"
                />
                <span className="absolute right-3 top-1/2 -translate-y-1/2 text-on-surface-variant/50 group-focus-within:text-primary transition-colors">
                  🔍
                </span>
              </div>
            </div>
          </div>

          {loading ? (
            <div className="flex-1 flex items-center justify-center">
              <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
            </div>
          ) : (
            <div className="flex-1 min-h-0">
              
              {/* Overview Tab */}
              {activeTab === 'overview' && (
                <AdminOverviewPanel
                  data={overviewData}
                  loading={loading}
                  onNavigate={(tab) => setActiveTab(tab)}
                  onRefresh={() => loadData('overview')}
                />
              )}

              {/* Safety / Risk Logs Tab */}
              {activeTab === 'safety' && (
                <div className="h-full flex flex-col">
                  <AdminSafetyLogsPanel
                    logs={search ? riskLogs.filter(r =>
                      (r.user_label || '').toLowerCase().includes(search.toLowerCase()) ||
                      (r.trigger_phrase || '').toLowerCase().includes(search.toLowerCase()) ||
                      (r.system_response || '').toLowerCase().includes(search.toLowerCase())
                    ) : riskLogs}
                    loading={loading}
                  />
                </div>
              )}

              {/* Security & Threat Sentinel Tab */}
              {activeTab === 'security' && (
                <AdminSecurityPanel
                  summary={threatSummary}
                  loading={loading}
                  onUnban={handleUnbanHost}
                  onRefresh={() => loadData('security')}
                />
              )}

              {/* Persistent Audit Logs Tab */}
              {activeTab === 'audit' && (
                <div className="h-full flex flex-col">
                  <AdminAuditLogsPanel
                    logs={search ? auditLogs.filter(a =>
                      (a.event_type || '').toLowerCase().includes(search.toLowerCase()) ||
                      (a.details || '').toLowerCase().includes(search.toLowerCase()) ||
                      (a.actor_id || '').toLowerCase().includes(search.toLowerCase())
                    ) : auditLogs}
                    loading={loading}
                    category={auditCategory}
                    onCategoryChange={(cat) => setAuditCategory(cat)}
                  />
                </div>
              )}

              {/* Feature Flags Tab */}
              {activeTab === 'flags' && (
                <AdminFeatureFlagsPanel
                  flags={featureFlags}
                  loading={loading}
                  onToggle={handleToggleFeatureFlag}
                  onCreate={handleCreateFeatureFlag}
                />
              )}

              {/* Users Tab */}
              {activeTab === 'users' && (
                <div className="h-full flex flex-col gap-3">

                  {/* ── Filter Pills Bar ── */}
                  <div className="flex items-center justify-between gap-3 flex-wrap">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      {(['all', 'waitlisted', 'approved', 'blocked'] as const).map(filter => (
                        <button
                          key={filter}
                          onClick={() => { setUserFilter(filter); setPage(1) }}
                          className={`px-3.5 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 shadow-xs ${
                            userFilter === filter
                              ? 'bg-primary text-white shadow-sm'
                              : 'bg-surface-container-lowest border border-outline-variant/40 text-on-surface-variant hover:text-on-surface hover:bg-surface-variant/40'
                          }`}
                        >
                          <span>
                            {filter === 'all' && `All Users (${totalUsers})`}
                            {filter === 'waitlisted' && `⏳ Waiting List (${waitlistCount})`}
                            {filter === 'approved' && `✅ Approved (${approvedCount})`}
                            {filter === 'blocked' && `🚫 Blocked (${blockedCount})`}
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* ── Bulk actions bar ── */}
                  {selectedUsers.size > 0 && (
                    <div className="flex flex-wrap items-center justify-between gap-3 bg-surface-container-low border border-outline-variant/40 rounded-xl px-5 py-3 shadow-sm">
                      <span className="text-sm font-medium text-on-surface">
                        {selectedUsers.size} user{selectedUsers.size !== 1 ? 's' : ''} selected
                      </span>
                      <div className="flex items-center flex-wrap gap-2.5">
                        <button
                          onClick={() => setSelectedUsers(new Set())}
                          className="text-sm text-on-surface-variant hover:text-on-surface transition-colors px-2 py-1 cursor-pointer"
                        >
                          Clear
                        </button>

                        <button
                          onClick={() => handleBulkWaitlistStatus('approved')}
                          disabled={bulkWaitlistLoading}
                          className="px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white text-xs sm:text-sm font-medium rounded-full transition-colors flex items-center gap-1.5 shadow-sm cursor-pointer"
                          title="Approve selected waitlisted users"
                        >
                          {bulkWaitlistLoading ? <span className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" /> : null}
                          <span>✅ Approve Selected</span>
                        </button>

                        <button
                          onClick={() => handleBulkWaitlistStatus('waitlisted')}
                          disabled={bulkWaitlistLoading}
                          className="px-3.5 py-1.5 bg-amber-600 hover:bg-amber-700 text-white text-xs sm:text-sm font-medium rounded-full transition-colors flex items-center gap-1.5 shadow-sm cursor-pointer"
                          title="Move selected users to waitlist"
                        >
                          {bulkWaitlistLoading ? <span className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" /> : null}
                          <span>⏳ Waitlist Selected</span>
                        </button>
                        
                        <button
                          onClick={() => handleBulkStatusChange(false)}
                          disabled={bulkStatusLoading}
                          className="px-3.5 py-1.5 bg-rose-600 hover:bg-rose-700 text-white text-xs sm:text-sm font-medium rounded-full transition-colors flex items-center gap-1.5 shadow-sm cursor-pointer"
                        >
                          {bulkStatusLoading ? <span className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" /> : null}
                          <span>🚫 Block Selected</span>
                        </button>

                        <button
                          onClick={() => handleBulkStatusChange(true)}
                          disabled={bulkStatusLoading}
                          className="px-3.5 py-1.5 bg-emerald-700 hover:bg-emerald-800 text-white text-xs sm:text-sm font-medium rounded-full transition-colors flex items-center gap-1.5 shadow-sm cursor-pointer"
                        >
                          {bulkStatusLoading ? <span className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" /> : null}
                          <span>Allow Selected</span>
                        </button>

                        {!deleteConfirm ? (
                          <button
                            onClick={() => setDeleteConfirm(true)}
                            className="px-3.5 py-1.5 bg-red-600 text-white text-xs sm:text-sm font-medium rounded-full hover:bg-red-700 transition-colors shadow-sm cursor-pointer"
                          >
                            🗑 Delete Selected
                          </button>
                        ) : (
                          <div className="flex items-center gap-2">
                            <span className="text-sm text-red-700 font-medium">Delete forever?</span>
                            <button
                              onClick={handleBulkDelete}
                              disabled={deleting}
                              className="px-3.5 py-1.5 bg-red-700 text-white text-xs sm:text-sm font-medium rounded-full hover:bg-red-800 transition-colors disabled:opacity-50 cursor-pointer"
                            >
                              {deleting ? 'Deleting…' : 'Yes, Delete'}
                            </button>
                            <button
                              onClick={() => setDeleteConfirm(false)}
                              className="px-3 py-1.5 border border-outline-variant rounded-full text-xs sm:text-sm hover:bg-surface transition-colors cursor-pointer"
                            >
                              Cancel
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  <div className="flex-1 overflow-auto rounded-xl border border-outline-variant/30 bg-surface-container-lowest shadow-sm">
                    <table className="w-full text-left border-collapse min-w-[750px]">
                      <thead className="sticky top-0 z-10 bg-surface-container-low font-label-md text-on-surface-variant border-b border-outline-variant/30 shadow-sm">
                        <tr>
                          <th className="p-4 w-10">
                            <input
                              type="checkbox"
                              checked={users.length > 0 && selectedUsers.size === users.length}
                              onChange={toggleAllUsers}
                              className="w-4 h-4 accent-primary cursor-pointer"
                              title="Select all on this page"
                            />
                          </th>
                          <th className="p-4">User</th>
                          <th className="p-4">Email</th>
                          <th className="p-4 text-center">Status / Access</th>
                          <th className="p-4 text-center">Sessions</th>
                          <th className="p-4 text-center">Joined Date</th>
                          <th className="p-4 text-right">Approval & Control</th>
                        </tr>
                      </thead>
                      <tbody>
                        {users.map(u => (
                          <tr
                            key={u.id}
                            className={`border-b last:border-0 border-outline-variant/30 transition-colors group ${
                              selectedUsers.has(u.id) ? 'bg-error-container/30' : 'hover:bg-surface-variant/50'
                            }`}
                          >
                            <td className="p-4" onClick={e => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                checked={selectedUsers.has(u.id)}
                                onChange={() => toggleUser(u.id)}
                                className="w-4 h-4 accent-primary cursor-pointer"
                              />
                            </td>
                            <td
                              className="p-4 font-medium text-on-surface group-hover:text-primary transition-colors cursor-pointer"
                              onClick={() => handleUserClick(u.id)}
                            >
                              {u.username}
                            </td>
                            <td className="p-4 text-on-surface-variant cursor-pointer" onClick={() => handleUserClick(u.id)}>{u.email}</td>
                            <td className="p-4 text-center cursor-pointer" onClick={() => handleUserClick(u.id)}>
                              {u.waitlist_status === 'waitlisted' ? (
                                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-bold bg-amber-50 text-amber-800 border border-amber-300 dark:bg-amber-950/40 dark:text-amber-200 dark:border-amber-800 shadow-xs">
                                  <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
                                  <span>Waitlist #{u.waitlist_number || '—'}</span>
                                </span>
                              ) : !u.is_active ? (
                                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200/60 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800/50">
                                  <span className="w-1.5 h-1.5 rounded-full bg-rose-500" />
                                  <span>Blocked</span>
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200/60 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800/50">
                                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                                  <span>Approved</span>
                                </span>
                              )}
                            </td>
                            <td className="p-4 text-center cursor-pointer" onClick={() => handleUserClick(u.id)}>
                              <span className="bg-surface-variant px-2.5 py-1 rounded-full text-xs font-medium text-on-surface-variant">
                                {u.session_count}
                              </span>
                            </td>
                            <td className="p-4 text-center text-on-surface-variant cursor-pointer" onClick={() => handleUserClick(u.id)}>
                              {new Date(u.created_at).toLocaleDateString()}
                            </td>
                            <td className="p-4 text-right" onClick={(e) => e.stopPropagation()}>
                              <div className="flex items-center justify-end gap-1.5">
                                {u.waitlist_status === 'waitlisted' ? (
                                  <button
                                    onClick={(e) => handleUpdateWaitlistStatus(u.id, 'approved', e)}
                                    disabled={waitlistLoadingUser === u.id}
                                    title="Approve this user and grant application access"
                                    className="px-3 py-1 bg-emerald-600 hover:bg-emerald-700 text-white rounded-full text-xs font-semibold transition-all inline-flex items-center gap-1 shadow-sm cursor-pointer"
                                  >
                                    {waitlistLoadingUser === u.id ? (
                                      <span className="w-3 h-3 border-2 border-white border-t-transparent rounded-full animate-spin" />
                                    ) : (
                                      <span>✓</span>
                                    )}
                                    <span>Approve</span>
                                  </button>
                                ) : (
                                  <button
                                    onClick={(e) => handleUpdateWaitlistStatus(u.id, 'waitlisted', e)}
                                    disabled={waitlistLoadingUser === u.id}
                                    title="Move user to waiting list"
                                    className="px-2.5 py-1 bg-surface border border-amber-300 hover:bg-amber-50 text-amber-800 dark:bg-amber-950/30 dark:border-amber-800 dark:text-amber-200 rounded-full text-xs font-medium transition-all inline-flex items-center gap-1 cursor-pointer"
                                  >
                                    <span>⏳ Waitlist</span>
                                  </button>
                                )}

                                <button
                                  onClick={(e) => handleToggleUserStatus(u.id, u.is_active, e)}
                                  disabled={statusLoadingUser === u.id}
                                  title={u.is_active ? "Block user from accessing website" : "Unblock user to allow access"}
                                  className={`px-2.5 py-1 rounded-full text-xs font-medium transition-all inline-flex items-center gap-1 border shadow-xs cursor-pointer ${
                                    u.is_active
                                      ? 'bg-surface border-rose-200 text-rose-700 hover:bg-rose-50 hover:border-rose-300 dark:border-rose-900/40 dark:text-rose-300 dark:hover:bg-rose-950/30'
                                      : 'bg-emerald-600 border-emerald-600 text-white hover:bg-emerald-700'
                                  }`}
                                >
                                  {statusLoadingUser === u.id && (
                                    <span className="w-3 h-3 border-2 border-current border-t-transparent rounded-full animate-spin" />
                                  )}
                                  <span>{u.is_active ? '🚫 Block' : '✅ Allow'}</span>
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))}
                        {users.length === 0 && (
                          <tr><td colSpan={7} className="p-8 text-center text-on-surface-variant">No users found.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>

                  {/* Pagination Controls */}
                  <div className="flex items-center justify-between px-4 py-3 bg-surface-container-lowest border border-outline-variant/30 rounded-xl shadow-sm mt-2">
                    <div className="text-sm text-on-surface-variant">
                      Showing {Math.min((page - 1) * pageSize + 1, totalUsers)} to {Math.min(page * pageSize, totalUsers)} of <span className="font-medium text-on-surface">{totalUsers}</span> users
                    </div>
                    <div className="flex items-center gap-2">
                      <button 
                        disabled={page === 1} 
                        onClick={() => setPage(page - 1)}
                        className="px-3 py-1.5 border border-outline-variant/50 rounded-lg text-sm hover:bg-surface-variant disabled:opacity-50 transition-colors text-on-surface"
                      >
                        Previous
                      </button>
                      <span className="text-sm font-medium px-2 text-on-surface">Page {page}</span>
                      <button 
                        disabled={page * pageSize >= totalUsers} 
                        onClick={() => setPage(page + 1)}
                        className="px-3 py-1.5 border border-outline-variant/50 rounded-lg text-sm hover:bg-surface-variant disabled:opacity-50 transition-colors text-on-surface"
                      >
                        Next
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {/* Consents Tab */}
              {activeTab === 'consents' && (
                <div className="h-full flex flex-col">
                  <div className="flex-1 overflow-auto rounded-xl border border-outline-variant/30 bg-surface-container-lowest shadow-sm">
                    <table className="w-full text-left border-collapse min-w-[700px]">
                      <thead className="sticky top-0 z-10 bg-surface-container-low font-label-md text-on-surface-variant border-b border-outline-variant/30 shadow-sm">
                        <tr><th className="p-4">Name</th><th className="p-4">Email</th><th className="p-4">Completed At</th><th className="p-4 text-center">Action</th></tr>
                      </thead>
                      <tbody>
                        {filteredConsents.map(c => (
                          <tr key={c.user_id} onClick={() => setSelectedConsent(c)} className="border-b hover:bg-surface-variant/50 cursor-pointer transition-colors font-body-sm group">
                            <td className="p-4 font-medium text-on-surface group-hover:text-primary transition-colors">{c.username}</td>
                            <td className="p-4 text-on-surface-variant">{c.email}</td>
                            <td className="p-4 text-on-surface-variant">{new Date(c.completed_at).toLocaleString()}</td>
                            <td className="p-4 text-center"><button className="text-primary text-xs font-medium px-3 py-1 bg-primary/10 rounded-full hover:bg-primary/20 transition-colors">View Details</button></td>
                          </tr>
                        ))}
                        {filteredConsents.length === 0 && (
                          <tr><td colSpan={4} className="p-8 text-center text-on-surface-variant">No consents found.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Feedback Tab */}
              {activeTab === 'feedback' && (
                <div className="h-full flex flex-col gap-4">
                  {/* Feedback Flow Mode Controller Banner */}
                  <div className="p-4 sm:p-5 rounded-2xl bg-surface-container-low border border-outline-variant/30 shadow-sm flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <AppIcon name="tune" size={20} className="text-primary" />
                        <h3 className="text-sm sm:text-base font-bold text-on-surface">Feedback Flow Version</h3>
                        <span className={`text-[11px] font-semibold px-2.5 py-0.5 rounded-full ${
                          feedbackMode === 'new' 
                            ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300' 
                            : 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                        }`}>
                          {feedbackMode === 'new' ? '✨ New Flow Active' : '🏛️ Old Flow Active'}
                        </span>
                      </div>
                      <p className="text-xs text-on-surface-variant max-w-xl">
                        {feedbackMode === 'new'
                          ? 'New Flow: Automatically prompts users for multi-question 1–5 star ratings (Empathy, Clarity, Fluency, Support) when exiting chat or voice sessions.'
                          : 'Old Flow: Standard manual navigation to feedback page with classic text submission.'}
                      </p>
                    </div>

                    {/* Toggle Button Group */}
                    <div className="flex items-center p-1 rounded-xl bg-surface-container-highest border border-outline-variant/30 shrink-0">
                      <button
                        type="button"
                        onClick={() => handleToggleFeedbackMode('new')}
                        disabled={feedbackModeLoading}
                        className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5 ${
                          feedbackMode === 'new'
                            ? 'bg-primary text-on-primary shadow-sm'
                            : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-variant/40'
                        }`}
                      >
                        {feedbackModeLoading && feedbackMode !== 'new' && (
                          <span className="w-3 h-3 border-2 border-primary border-t-transparent rounded-full animate-spin" />
                        )}
                        <span>✨ New Flow (Exit Prompt)</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => handleToggleFeedbackMode('old')}
                        disabled={feedbackModeLoading}
                        className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5 ${
                          feedbackMode === 'old'
                            ? 'bg-primary text-on-primary shadow-sm'
                            : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-variant/40'
                        }`}
                      >
                        {feedbackModeLoading && feedbackMode !== 'old' && (
                          <span className="w-3 h-3 border-2 border-primary border-t-transparent rounded-full animate-spin" />
                        )}
                        <span>🏛️ Old Flow (Classic)</span>
                      </button>
                    </div>
                  </div>

                  {/* Feedback Summary Stats */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div className="p-3.5 rounded-xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm">
                      <span className="text-xs font-medium text-on-surface-variant block">Total Submissions</span>
                      <span className="text-xl font-bold text-on-surface mt-1 block">{filteredFeedbacks.length}</span>
                    </div>
                    <div className="p-3.5 rounded-xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm">
                      <span className="text-xs font-medium text-on-surface-variant block">Average Star Rating</span>
                      <span className="text-xl font-bold text-amber-600 dark:text-amber-400 mt-1 flex items-center gap-1">
                        ⭐ {(() => {
                          const rated = filteredFeedbacks.filter(f => typeof f.rating === 'number' && f.rating > 0)
                          if (!rated.length) return 'N/A'
                          const avg = rated.reduce((acc, f) => acc + (f.rating || 0), 0) / rated.length
                          return avg.toFixed(1) + ' / 5.0'
                        })()}
                      </span>
                    </div>
                    <div className="p-3.5 rounded-xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm">
                      <span className="text-xs font-medium text-on-surface-variant block">Post-Session Exit</span>
                      <span className="text-xl font-bold text-primary mt-1 block">
                        {filteredFeedbacks.filter(f => f.feedback_type === 'post_session_exit').length}
                      </span>
                    </div>
                    <div className="p-3.5 rounded-xl bg-surface-container-lowest border border-outline-variant/30 shadow-sm">
                      <span className="text-xs font-medium text-on-surface-variant block">General / Manual</span>
                      <span className="text-xl font-bold text-on-surface mt-1 block">
                        {filteredFeedbacks.filter(f => f.feedback_type !== 'post_session_exit').length}
                      </span>
                    </div>
                  </div>

                  {/* Feedback Table */}
                  <div className="flex-1 overflow-auto rounded-xl border border-outline-variant/30 bg-surface-container-lowest shadow-sm">
                    <table className="w-full text-left border-collapse min-w-[850px]">
                      <thead className="sticky top-0 z-10 bg-surface-container-low font-label-md text-on-surface-variant border-b border-outline-variant/30 shadow-sm">
                        <tr>
                          <th className="p-4 w-48">User &amp; Contact</th>
                          <th className="p-4 w-52">Ratings &amp; Scores</th>
                          <th className="p-4 w-36">Type</th>
                          <th className="p-4">Written Thoughts</th>
                          <th className="p-4 w-36 text-right">Date</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredFeedbacks.map((f, i) => {
                          const overallRating = f.rating || (f.ratings?.overall_experience) || (f.ratings?.overall) || null
                          const empathy = f.ratings?.q4_empathy || f.ratings?.empathy
                          const understanding = f.ratings?.q2_understanding
                          const wellbeingValue = f.ratings?.q11_wellbeing_value

                          return (
                            <tr
                              key={i}
                              onClick={() => setSelectedFeedback(f)}
                              className="border-b last:border-0 hover:bg-surface-variant/50 font-body-sm transition-colors cursor-pointer group"
                            >
                              <td className="p-4 align-top">
                                <div className="font-semibold text-on-surface group-hover:text-primary transition-colors">{f.username}</div>
                                <div className="text-xs text-on-surface-variant mt-0.5">{f.email}</div>
                                {f.session_id && (
                                  <div className="text-[10px] text-primary mt-1 font-mono">
                                    Session #{f.session_id}
                                  </div>
                                )}
                              </td>

                              <td className="p-4 align-top">
                                {overallRating ? (
                                  <div className="space-y-1.5">
                                    <div className="flex items-center gap-1 font-bold text-xs text-amber-600 dark:text-amber-400">
                                      <span>{'★'.repeat(Math.min(5, Math.max(1, Math.round(overallRating))))}</span>
                                      <span className="text-on-surface ml-1">{overallRating}/5</span>
                                    </div>
                                    {f.ratings && (
                                      <div className="flex flex-wrap gap-1 text-[10px]">
                                        {understanding && (
                                          <span className="px-1.5 py-0.5 rounded bg-primary/10 text-primary">
                                            Q2 Understood: {understanding}★
                                          </span>
                                        )}
                                        {empathy && (
                                          <span className="px-1.5 py-0.5 rounded bg-rose-500/10 text-rose-600 dark:text-rose-400">
                                            Q4 Empathy: {empathy}★
                                          </span>
                                        )}
                                        {wellbeingValue && (
                                          <span className="px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-semibold">
                                            Q11 Wellbeing: {wellbeingValue}★
                                          </span>
                                        )}
                                      </div>
                                    )}
                                  </div>
                                ) : (
                                  <span className="text-xs text-on-surface-variant italic">No rating scale</span>
                                )}
                              </td>

                              <td className="p-4 align-top">
                                <span className={`inline-block px-2.5 py-1 rounded-full text-[11px] font-semibold ${
                                  f.feedback_type === 'post_session_exit'
                                    ? 'bg-primary/10 text-primary border border-primary/20'
                                    : 'bg-black/5 dark:bg-white/10 text-on-surface-variant'
                                }`}>
                                  {f.feedback_type === 'post_session_exit' ? 'Post-Session' : 'General'}
                                </span>
                              </td>

                              <td className="p-4 align-top">
                                <p className="whitespace-pre-wrap text-on-surface text-xs leading-relaxed max-w-lg line-clamp-2">
                                  {f.content ? f.content : <span className="text-on-surface-variant/60 italic">No additional comments provided.</span>}
                                </p>
                              </td>

                              <td className="p-4 align-top text-right text-xs text-on-surface-variant">
                                {new Date(f.created_at).toLocaleDateString()}<br />
                                <span className="text-[11px] opacity-70">{new Date(f.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                                <div className="mt-2">
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation()
                                      setSelectedFeedback(f)
                                    }}
                                    className="px-2.5 py-1 rounded-full bg-primary/10 hover:bg-primary/20 text-primary text-[11px] font-semibold transition-colors"
                                  >
                                    View All 12
                                  </button>
                                </div>
                              </td>
                            </tr>
                          )
                        })}

                        {filteredFeedbacks.length === 0 && (
                          <tr>
                            <td colSpan={5} className="p-8 text-center text-on-surface-variant">
                              No feedback submissions found.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

            </div>
          )}
        </div>
      </div>

      {/* Modals */}
      {selectedConsent && (
        <ConsentModal record={selectedConsent} onClose={() => setSelectedConsent(null)} />
      )}

      {selectedFeedback && (
        <FeedbackDetailModal record={selectedFeedback} onClose={() => setSelectedFeedback(null)} />
      )}

      {isMaintenanceModalOpen && (
        <MaintenanceModal
          status={maintenanceStatus}
          onClose={() => setIsMaintenanceModalOpen(false)}
          onSave={handleSaveMaintenance}
          onDisable={handleDisableMaintenance}
          loading={maintenanceLoading}
        />
      )}

      <GlobalStatusModal
        isOpen={globalStatusModal.open}
        action={globalStatusModal.action}
        totalCount={totalUsers}
        loading={globalStatusLoading}
        onClose={() => setGlobalStatusModal({ open: false, action: 'block_all' })}
        onConfirm={handleGlobalStatusAction}
      />

      {/* Toast Notification Banner */}
      {toast && (
        <div
          role="status"
          className={`fixed bottom-6 right-6 z-[60] px-4 py-3 rounded-xl shadow-lg border text-sm font-medium flex items-center gap-2.5 transition-all ${
            toast.type === 'error'
              ? 'bg-rose-600 text-white border-rose-500'
              : 'bg-emerald-600 text-white border-emerald-500'
          }`}
        >
          <AppIcon name={toast.type === 'error' ? 'error' : 'check_circle'} size={18} />
          <span>{toast.message}</span>
          <button
            type="button"
            onClick={() => setToast(null)}
            className="ml-2 opacity-80 hover:opacity-100 cursor-pointer"
            aria-label="Dismiss notification"
          >
            <AppIcon name="close" size={16} />
          </button>
        </div>
      )}
    </div>
  )
}
