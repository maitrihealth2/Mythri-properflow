'use client'

import { useState, useEffect, useRef } from 'react'
import { useRouter } from 'next/navigation'
import Link from 'next/link'
import { motion } from 'framer-motion'

import { getProfile, updateProfile, safeLogError } from '@/core/api'
import { fetchWithSWR, getCached, invalidateCached, setCached } from '@/core/moduleCache'
import { useAuth } from '@/shared/components/contexts/AuthContext'
import ThemeToggle from '@/shared/components/ThemeToggle'
import SanctuaryNavRail from '@/shared/components/SanctuaryNavRail'
import { usePWAContext } from '@/shared/components/PWAProvider'

// ── Ambient Background Component ──────────────────────────────────────────────
const AmbientBackground = () => (
  <div className="fixed inset-0 overflow-hidden pointer-events-none z-0 bg-[#FFFDF9] dark:bg-[#0D0B10]">
    <div
      className="absolute inset-0 bg-cover bg-center bg-no-repeat bg-[url('/images/profile-sanctuary-bg.png')] opacity-35 dark:opacity-25 transition-opacity duration-1000"
    />
    <div className="absolute inset-0 bg-[#FFFDF9]/65 dark:bg-[#0D0B10]/70" />
    <div className="absolute inset-0 bg-gradient-to-br from-[#FFFDF9]/70 via-[#FDF5F2]/55 to-[#F5E6E1]/70 dark:from-[#120F16]/60 dark:via-transparent dark:to-[#1F1722]/70" />
    
    {/* Swirling Layer 1 - Muted Plum */}
    <motion.div
      className="absolute top-[-15%] left-[-10%] w-[70vw] h-[70vw] rounded-[40%_60%_70%_30%] blur-[120px] opacity-[0.12] dark:opacity-[0.08]"
      style={{ background: 'radial-gradient(circle, #7A4A5F 0%, transparent 70%)' }}
      animate={{ rotate: [0, 180, 360] }}
      transition={{ duration: 45, repeat: Infinity, ease: 'linear' }}
    />
    
    {/* Swirling Layer 2 - Dusty Mocha */}
    <motion.div
      className="absolute bottom-[-15%] right-[-10%] w-[70vw] h-[70vw] rounded-[60%_40%_30%_70%] blur-[130px] opacity-[0.10] dark:opacity-[0.07]"
      style={{ background: 'radial-gradient(circle, #9A7B88 0%, transparent 70%)' }}
      animate={{ rotate: [360, 180, 0] }}
      transition={{ duration: 40, repeat: Infinity, ease: 'linear' }}
    />
  </div>
)

export default function ProfilePage() {
  const router = useRouter()
  const { token, loading: authLoading } = useAuth()
  const { isInstallable, isInstalled, isStandalone, promptInstall } = usePWAContext()
  const [mounted, setMounted] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [successToast, setSuccessToast] = useState<string | null>(null)
  
  // Profile Data
  const [profile, setProfile] = useState({
    username: '',
    email: '',
    full_name: '',
    preferred_name: '',
    age: '',
    profession: '',
    preferred_language: 'en-IN',
    setup_percentage: 0,
    member_since: '',
    onboarding_summary: '',
    onboarding_goals: [] as string[],
    onboarding_reasons: [] as string[]
  })
  const [form, setForm] = useState(profile)
  
  // Edit Modes for different sections
  const [editMode, setEditMode] = useState<Record<string, boolean>>({
    personal: false,
    regional: false
  })

  const [activeSection, setActiveSection] = useState('personal')
  const [isRefreshing, setIsRefreshing] = useState(false)
  const editModeRef = useRef(editMode)
  editModeRef.current = editMode

  const mapProfileData = (data: any) => ({
    username: data?.username || '',
    email: data?.email || '',
    full_name: data?.full_name || '',
    preferred_name: data?.preferred_name || '',
    age: data?.age?.toString() || '',
    profession: data?.profession || '',
    preferred_language: data?.preferred_language || 'en-IN',
    setup_percentage: data?.setup_percentage || 0,
    member_since: data?.member_since ? new Date(data.member_since).getFullYear().toString() : '2024',
    onboarding_summary: data?.onboarding_summary || '',
    onboarding_goals: data?.onboarding_goals || [],
    onboarding_reasons: data?.onboarding_reasons || []
  })

  const loadProfileData = async (forceRefresh = false) => {
    setError(null)
    if (forceRefresh) setIsRefreshing(true)
    const cached = getCached<any>('profile', Number.MAX_SAFE_INTEGER)
    try {
      const data = await fetchWithSWR('profile', getProfile, 60_000, {
        forceRefresh,
        onUpdate: (fresh) => {
          const mapped = mapProfileData(fresh)
          setProfile(mapped)
          if (!editModeRef.current.personal && !editModeRef.current.regional) {
            setForm(mapped)
          }
          setIsRefreshing(false)
        }
      })
      const mapped = mapProfileData(data)
      setProfile(mapped)
      if (!editModeRef.current.personal && !editModeRef.current.regional) {
        setForm(mapped)
      }
    } catch (err) {
      safeLogError("Failed to load profile", err)
      if (!cached || forceRefresh) {
        setError("Failed to load profile. Please try again.")
      }
    } finally {
      setLoading(false)
      setIsRefreshing(false)
    }
  }

  useEffect(() => {
    setMounted(true)
    if (authLoading) return
    if (!token) {
      router.replace('/login')
      return
    }

    const cached = getCached<any>('profile', Number.MAX_SAFE_INTEGER)
    if (cached) {
      const mapped = mapProfileData(cached)
      setProfile(mapped)
      setForm(mapped)
      setLoading(false)
    }

    void loadProfileData(false)
  }, [router, authLoading, token])

  const toggleEdit = (section: string) => {
    if (editMode[section]) {
      setForm(profile)
    }
    setEditMode(prev => ({ ...prev, [section]: !prev[section] }))
    setError(null)
  }

  const handleSave = async (section: string) => {
    setSaving(section)
    setError(null)
    try {
      const updatePayload = {
        full_name: form.full_name || null,
        preferred_name: form.preferred_name || null,
        age: form.age ? parseInt(form.age) : null,
        profession: form.profession || null,
        preferred_language: form.preferred_language
      }
      
      const data = await updateProfile(updatePayload)
      invalidateCached('profile')
      setCached('profile', data)
      if (data?.preferred_name && typeof window !== 'undefined') {
        localStorage.setItem('mb_username', data.preferred_name)
      }
      const mapped = mapProfileData(data)
      setProfile(mapped)
      setForm(mapped)
      setEditMode(prev => ({ ...prev, [section]: false }))
      setSuccessToast("Sanctuary profile updated")
      setTimeout(() => setSuccessToast(null), 2500)
    } catch (err) {
      safeLogError("Save profile failed", err)
      setError("Failed to save changes. Please try again.")
    } finally {
      setSaving(null)
    }
  }

  const scrollToSection = (id: string) => {
    setActiveSection(id)
    const element = document.getElementById(id)
    if (element) {
      element.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }

  if (!mounted) return null

  return (
    <div className="relative min-h-[100dvh] w-full flex flex-col font-body-md text-[#2C2724] dark:text-[#FAF6EE] overflow-x-hidden">
      <AmbientBackground />

      {/* ── Left Sidebar Navigation Rail ── */}
      <SanctuaryNavRail variant="adaptive" />

      {/* ── Feedback / Success Toast ── */}
      <div
        className={`fixed top-16 left-1/2 -translate-x-1/2 z-50 pointer-events-none transition-all duration-300 ${
          successToast
            ? 'opacity-100 translate-y-0 scale-100'
            : 'opacity-0 -translate-y-2 scale-95 pointer-events-none'
        }`}
      >
        <div className="bg-[#322119] dark:bg-[#1E1B22] text-[#FAF6F0] px-4 py-2 rounded-full shadow-lg flex items-center gap-2 border border-[#E3D8CC]/30 text-[12.5px] font-medium backdrop-blur-md">
          <span className="material-symbols-outlined text-[17px] text-[#78B39B]">check_circle</span>
          <span>{successToast}</span>
        </div>
      </div>

      {/* ── Top-Left Floating Controls ── */}
      <div className="fixed top-3.5 sm:top-5 left-3 sm:left-6 z-40 flex items-center gap-2.5 pointer-events-auto">
        <Link
          href="/home"
          className="w-8 h-8 sm:w-9 sm:h-9 rounded-full flex items-center justify-center bg-white/85 dark:bg-[#1E1B22]/85 backdrop-blur-md shadow-xs border border-[#E3D8CC]/80 dark:border-white/10 text-[#322119] dark:text-white/90 hover:scale-105 active:scale-[0.97] transition-all duration-150"
          title="Return to Sanctuary"
        >
          <span className="material-symbols-outlined text-[18px]">arrow_back</span>
        </Link>
        <span className="font-serif text-[17px] sm:text-[18px] font-medium tracking-tight text-[#322119] dark:text-white/95 select-none">
          Mythri
        </span>
      </div>

      {/* ── Top-Right Floating Controls ── */}
      <div className="fixed top-3.5 sm:top-5 right-3 sm:right-6 z-40 flex items-center gap-1.5 sm:gap-2 pointer-events-auto">
        <button
          type="button"
          onClick={() => void loadProfileData(true)}
          disabled={isRefreshing}
          className="w-8 h-8 sm:w-9 sm:h-9 rounded-full flex items-center justify-center bg-white/85 dark:bg-[#1E1B22]/85 backdrop-blur-md shadow-xs border border-[#E3D8CC]/80 dark:border-white/10 text-[#322119] dark:text-white/90 hover:scale-105 active:scale-[0.97] transition-all duration-150 disabled:opacity-60"
          title="Refresh Profile"
          aria-label="Refresh profile"
        >
          <span className={`material-symbols-outlined text-[17px] ${isRefreshing ? 'animate-spin' : ''}`}>refresh</span>
        </button>
        <ThemeToggle />
      </div>

      {/* ── Main Layout ── */}
      <main className="relative z-10 w-full max-w-[1300px] mx-auto px-4 md:px-8 pl-14 sm:pl-16 md:pl-24 pt-20 pb-16 flex flex-col md:flex-row gap-8 min-h-[calc(100dvh-5rem)]">
        
        {/* Left Sidebar: Profile Card & Navigation */}
        <aside className="w-full md:w-[320px] lg:w-[360px] flex flex-col gap-5 shrink-0">
          
          {/* User Profile Overview Card */}
          <div className="w-full rounded-3xl bg-white/85 dark:bg-[#1E1B22]/85 backdrop-blur-xl border border-[#E3D8CC]/80 dark:border-white/10 p-7 flex flex-col items-center relative shadow-[0_12px_36px_-6px_rgba(45,30,20,0.08)]">
            <div className="relative mb-5">
              <div className="w-24 h-24 rounded-full bg-[#F1E6D7]/80 dark:bg-white/10 border-4 border-white dark:border-[#2C2724] shadow-md flex items-center justify-center relative z-10 overflow-hidden">
                <span className="material-symbols-outlined text-[54px] text-[#8B6250] dark:text-zinc-200">
                  person
                </span>
              </div>
            </div>
            
            <div className="text-center space-y-1 mb-5 relative z-10">
              <h1 className="font-serif text-[22px] font-medium text-[#322119] dark:text-[#FAF6EE] tracking-tight">
                {profile.preferred_name || profile.full_name || profile.username || 'Sanctuary Traveler'}
              </h1>
              <p className="text-[13px] text-[#8B6250] dark:text-[#CBAF91] italic">
                {profile.profession || 'Explorer of the Mind'}
              </p>
            </div>

            {/* Metrics */}
            <div className="w-full space-y-3 pt-3 border-t border-[#E3D8CC]/60 dark:border-white/10">
              <div className="flex justify-between items-center text-xs text-[#756A62] dark:text-[#A89D96]">
                <span className="uppercase tracking-wider font-semibold text-[10px]">Sanctuary Setup</span>
                <span className="font-bold text-[#322119] dark:text-white">{profile.setup_percentage}%</span>
              </div>
              <div className="w-full h-1.5 bg-[#F1E6D7] dark:bg-white/10 rounded-full overflow-hidden">
                <motion.div
                  className="h-full bg-gradient-to-r from-[#8B6250] to-[#322119] dark:from-[#CBAF91] dark:to-[#FAF6EE] rounded-full"
                  initial={{ width: 0 }}
                  animate={{ width: `${profile.setup_percentage}%` }}
                  transition={{ type: 'spring', stiffness: 120, damping: 20 }}
                />
              </div>
              <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-[#756A62] dark:text-[#A89D96]">
                <span className="material-symbols-outlined text-[13px] text-[#8B6250]">auto_awesome</span>
                <span>Member since {profile.member_since}</span>
              </div>
            </div>
          </div>

          {/* Section Navigation Pills */}
          <nav className="flex flex-col gap-1.5 w-full">
            {[
              { id: 'personal', label: 'Personal Information', icon: 'person' },
              { id: 'contact', label: 'Contact', icon: 'mail' },
              { id: 'regional', label: 'Regional & Language', icon: 'language' },
              { id: 'onboarding', label: 'Onboarding Insights', icon: 'psychology' },
            ].map(item => {
              const isActive = activeSection === item.id
              return (
                <button
                  key={item.id}
                  onClick={() => scrollToSection(item.id)}
                  className={`relative w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-[13.5px] font-medium transition-colors duration-150 active:scale-[0.97] ${
                    isActive
                      ? 'text-[#FAF6F0] dark:text-[#322119]'
                      : 'bg-white/60 dark:bg-[#1E1B22]/60 hover:bg-white/90 dark:hover:bg-[#1E1B22]/90 text-[#49362D] dark:text-zinc-200 border border-[#E3D8CC]/60 dark:border-white/10'
                  }`}
                >
                  {isActive && (
                    <motion.span
                      layoutId="profile-nav-pill"
                      transition={{ type: 'spring', stiffness: 360, damping: 28 }}
                      className="absolute inset-0 rounded-2xl bg-[#322119] dark:bg-[#FAF6EE] shadow-sm"
                    />
                  )}
                  <span className="material-symbols-outlined text-[19px] relative z-10">{item.icon}</span>
                  <span className="relative z-10">{item.label}</span>
                </button>
              )
            })}
          </nav>
        </aside>

        {/* Right Content Area: Sections */}
        <section className="flex-1 space-y-6 pb-20">
          
          <div className="px-1 mb-2">
            <h2 className="font-serif text-[26px] font-medium text-[#322119] dark:text-[#FAF6EE] tracking-tight">
              Your Profile
            </h2>
            <p className="text-[13px] text-[#756A62] dark:text-[#A89D96]">
              Manage your personal details and sanctuary preferences.
            </p>
            {error && (
              <div className="mt-3 py-2 px-4 bg-error-container/80 text-on-error-container rounded-xl text-xs font-medium flex items-center justify-between gap-2">
                <span>{error}</span>
                <button
                  type="button"
                  onClick={() => void loadProfileData(true)}
                  className="underline underline-offset-2 font-semibold active:scale-[0.97]"
                >
                  Retry
                </button>
              </div>
            )}
          </div>
          
          {loading && (
            <div className="space-y-6 animate-pulse" aria-label="Loading profile">
              <div className="rounded-3xl bg-white/60 dark:bg-[#1E1B22]/60 border border-[#E3D8CC]/60 dark:border-white/10 p-6 lg:p-8 space-y-5">
                <div className="h-5 w-44 rounded-full bg-[#E8DFD5]/80 dark:bg-white/10" />
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  <div className="h-10 rounded-xl bg-[#E8DFD5]/60 dark:bg-white/10" />
                  <div className="h-10 rounded-xl bg-[#E8DFD5]/60 dark:bg-white/10" />
                </div>
              </div>
              <div className="rounded-3xl bg-white/60 dark:bg-[#1E1B22]/60 border border-[#E3D8CC]/60 dark:border-white/10 p-6 lg:p-8 space-y-4">
                <div className="h-5 w-36 rounded-full bg-[#E8DFD5]/80 dark:bg-white/10" />
                <div className="h-10 w-1/2 rounded-xl bg-[#E8DFD5]/60 dark:bg-white/10" />
              </div>
            </div>
          )}

          {!loading && (
            <>
              {/* Personal Information Panel */}
              <div
                id="personal"
                className="rounded-3xl bg-white/85 dark:bg-[#1E1B22]/85 backdrop-blur-xl border border-[#E3D8CC]/80 dark:border-white/10 p-6 lg:p-8 shadow-[0_12px_36px_-6px_rgba(45,30,20,0.06)]"
              >
                <div className="flex justify-between items-center mb-6">
                  <div>
                    <h3 className="font-serif text-[18px] font-medium text-[#322119] dark:text-[#FAF6EE]">
                      Personal Information
                    </h3>
                    <p className="text-[11px] text-[#756A62] dark:text-[#A89D96] uppercase tracking-wider mt-0.5">
                      The essence of you
                    </p>
                  </div>
                  <button
                    onClick={() => toggleEdit('personal')}
                    className="flex items-center gap-1.5 px-4 py-1.5 rounded-full border border-[#E3D8CC] dark:border-white/20 text-[12.5px] font-medium text-[#322119] dark:text-white hover:bg-[#F1E6D7]/60 active:scale-[0.97] transition-all duration-150"
                  >
                    <span className="material-symbols-outlined text-[16px]">
                      {editMode.personal ? 'close' : 'edit'}
                    </span>
                    <span>{editMode.personal ? 'Cancel' : 'Edit'}</span>
                  </button>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  <div className="space-y-1.5">
                    <label className="text-[10px] uppercase tracking-wider font-semibold text-[#756A62] dark:text-[#A89D96] pl-0.5">
                      Full Name
                    </label>
                    {editMode.personal ? (
                      <input
                        type="text"
                        className="w-full px-4 py-2.5 rounded-xl bg-white/90 dark:bg-black/20 border border-[#E3D8CC] dark:border-white/15 focus:border-[#8B6250] text-[14.5px] text-[#322119] dark:text-white outline-none"
                        value={form.full_name}
                        onChange={e => setForm({ ...form, full_name: e.target.value })}
                        placeholder="Your full name"
                      />
                    ) : (
                      <p className={`text-[15px] font-medium ${profile.full_name ? 'text-[#322119] dark:text-zinc-100' : 'text-[#756A62]/60 italic'}`}>
                        {profile.full_name || 'Not provided'}
                      </p>
                    )}
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-[10px] uppercase tracking-wider font-semibold text-[#756A62] dark:text-[#A89D96] pl-0.5">
                      Preferred Name / Alias
                    </label>
                    {editMode.personal ? (
                      <input
                        type="text"
                        className="w-full px-4 py-2.5 rounded-xl bg-white/90 dark:bg-black/20 border border-[#E3D8CC] dark:border-white/15 focus:border-[#8B6250] text-[14.5px] text-[#322119] dark:text-white outline-none"
                        value={form.preferred_name}
                        onChange={e => setForm({ ...form, preferred_name: e.target.value })}
                        placeholder="What Mythri should call you"
                      />
                    ) : (
                      <p className={`text-[15px] font-medium ${profile.preferred_name ? 'text-[#322119] dark:text-zinc-100' : 'text-[#756A62]/60 italic'}`}>
                        {profile.preferred_name || 'Not provided'}
                      </p>
                    )}
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-[10px] uppercase tracking-wider font-semibold text-[#756A62] dark:text-[#A89D96] pl-0.5">
                      Age
                    </label>
                    {editMode.personal ? (
                      <input
                        type="number"
                        className="w-full px-4 py-2.5 rounded-xl bg-white/90 dark:bg-black/20 border border-[#E3D8CC] dark:border-white/15 focus:border-[#8B6250] text-[14.5px] text-[#322119] dark:text-white outline-none"
                        value={form.age}
                        onChange={e => setForm({ ...form, age: e.target.value })}
                        placeholder="Your age"
                      />
                    ) : (
                      <p className={`text-[15px] font-medium ${profile.age ? 'text-[#322119] dark:text-zinc-100' : 'text-[#756A62]/60 italic'}`}>
                        {profile.age || 'Not provided'}
                      </p>
                    )}
                  </div>

                  <div className="space-y-1.5">
                    <label className="text-[10px] uppercase tracking-wider font-semibold text-[#756A62] dark:text-[#A89D96] pl-0.5">
                      Profession
                    </label>
                    {editMode.personal ? (
                      <input
                        type="text"
                        className="w-full px-4 py-2.5 rounded-xl bg-white/90 dark:bg-black/20 border border-[#E3D8CC] dark:border-white/15 focus:border-[#8B6250] text-[14.5px] text-[#322119] dark:text-white outline-none"
                        value={form.profession}
                        onChange={e => setForm({ ...form, profession: e.target.value })}
                        placeholder="Your occupation or focus"
                      />
                    ) : (
                      <p className={`text-[15px] font-medium ${profile.profession ? 'text-[#322119] dark:text-zinc-100' : 'text-[#756A62]/60 italic'}`}>
                        {profile.profession || 'Not provided'}
                      </p>
                    )}
                  </div>
                </div>
                
                {editMode.personal && (
                  <div className="mt-6 flex justify-end">
                    <button
                      className="px-6 py-2.5 rounded-full bg-[#322119] dark:bg-white text-white dark:text-[#322119] text-[13px] font-medium hover:scale-105 active:scale-[0.97] shadow-sm transition-all duration-150 disabled:opacity-50 disabled:pointer-events-none flex items-center justify-center min-w-[140px]"
                      onClick={() => handleSave('personal')}
                      disabled={saving !== null}
                    >
                      {saving === 'personal' ? (
                        <span className="material-symbols-outlined animate-spin text-[18px]">refresh</span>
                      ) : (
                        'Save Personal Info'
                      )}
                    </button>
                  </div>
                )}
              </div>

              {/* Contact Information Panel */}
              <div
                id="contact"
                className="rounded-3xl bg-white/85 dark:bg-[#1E1B22]/85 backdrop-blur-xl border border-[#E3D8CC]/80 dark:border-white/10 p-6 lg:p-8 shadow-[0_12px_36px_-6px_rgba(45,30,20,0.06)]"
              >
                <div className="flex justify-between items-center mb-6">
                  <div>
                    <h3 className="font-serif text-[18px] font-medium text-[#322119] dark:text-[#FAF6EE]">
                      Contact Information
                    </h3>
                    <p className="text-[11px] text-[#756A62] dark:text-[#A89D96] uppercase tracking-wider mt-0.5">
                      How we reach you
                    </p>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label className="text-[10px] uppercase tracking-wider font-semibold text-[#756A62] dark:text-[#A89D96] pl-0.5">
                    Email Address
                  </label>
                  <p className="text-[15px] font-medium text-[#322119] dark:text-zinc-200">
                    {profile.email || 'Not provided'}
                  </p>
                </div>
              </div>

              {/* Regional & Language Panel */}
              <div
                id="regional"
                className="rounded-3xl bg-white/85 dark:bg-[#1E1B22]/85 backdrop-blur-xl border border-[#E3D8CC]/80 dark:border-white/10 p-6 lg:p-8 shadow-[0_12px_36px_-6px_rgba(45,30,20,0.06)]"
              >
                <div className="flex justify-between items-center mb-6">
                  <div>
                    <h3 className="font-serif text-[18px] font-medium text-[#322119] dark:text-[#FAF6EE]">
                      Regional & Language
                    </h3>
                    <p className="text-[11px] text-[#756A62] dark:text-[#A89D96] uppercase tracking-wider mt-0.5">
                      Tailor your experience
                    </p>
                  </div>
                  <button
                    onClick={() => toggleEdit('regional')}
                    className="flex items-center gap-1.5 px-4 py-1.5 rounded-full border border-[#E3D8CC] dark:border-white/20 text-[12.5px] font-medium text-[#322119] dark:text-white hover:bg-[#F1E6D7]/60 active:scale-[0.97] transition-all duration-150"
                  >
                    <span className="material-symbols-outlined text-[16px]">
                      {editMode.regional ? 'close' : 'edit'}
                    </span>
                    <span>{editMode.regional ? 'Cancel' : 'Edit'}</span>
                  </button>
                </div>

                <div className="space-y-1.5">
                  <label className="text-[10px] uppercase tracking-wider font-semibold text-[#756A62] dark:text-[#A89D96] pl-0.5">
                    Primary Language
                  </label>
                  {editMode.regional ? (
                    <div className="relative max-w-sm">
                      <select
                        className="w-full px-4 py-2.5 rounded-xl bg-white/90 dark:bg-black/20 border border-[#E3D8CC] dark:border-white/15 focus:border-[#8B6250] text-[14.5px] text-[#322119] dark:text-white outline-none appearance-none cursor-pointer pr-10"
                        value={form.preferred_language}
                        onChange={e => setForm({ ...form, preferred_language: e.target.value })}
                      >
                        <option value="en-IN">English</option>
                        <option value="hi-IN">हिंदी (Hindi)</option>
                        <option value="te-IN">తెలుగు (Telugu)</option>
                        <option value="ta-IN">தமிழ் (Tamil)</option>
                      </select>
                      <span className="material-symbols-outlined absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none text-[#8B6250]">
                        expand_more
                      </span>
                    </div>
                  ) : (
                    <div className="flex items-center gap-2.5">
                      <span className="w-7 h-7 rounded-lg bg-[#F1E6D7] dark:bg-white/10 flex items-center justify-center text-[#8B6250] dark:text-zinc-200 text-xs font-bold">
                        {profile.preferred_language.split('-')[0].toUpperCase()}
                      </span>
                      <p className="text-[15px] font-medium text-[#322119] dark:text-zinc-100">
                        {profile.preferred_language === 'en-IN' ? 'English' : 
                         profile.preferred_language === 'hi-IN' ? 'हिंदी (Hindi)' :
                         profile.preferred_language === 'te-IN' ? 'తెలుగు (Telugu)' : 'தமிழ் (Tamil)'}
                      </p>
                    </div>
                  )}
                </div>

                {editMode.regional && (
                  <div className="mt-6 flex justify-end">
                    <button
                      className="px-6 py-2.5 rounded-full bg-[#322119] dark:bg-white text-white dark:text-[#322119] text-[13px] font-medium hover:scale-105 active:scale-[0.97] shadow-sm transition-all duration-150 disabled:opacity-50 disabled:pointer-events-none flex items-center justify-center min-w-[140px]"
                      onClick={() => handleSave('regional')}
                      disabled={saving !== null}
                    >
                      {saving === 'regional' ? (
                        <span className="material-symbols-outlined animate-spin text-[18px]">refresh</span>
                      ) : (
                        'Save Preferences'
                      )}
                    </button>
                  </div>
                )}
              </div>

              {/* Onboarding Insights Panel */}
              <div
                id="onboarding"
                className="rounded-3xl bg-white/85 dark:bg-[#1E1B22]/85 backdrop-blur-xl border border-[#E3D8CC]/80 dark:border-white/10 p-6 lg:p-8 shadow-[0_12px_36px_-6px_rgba(45,30,20,0.06)]"
              >
                <div className="mb-6">
                  <h3 className="font-serif text-[18px] font-medium text-[#322119] dark:text-[#FAF6EE]">
                    Onboarding Insights
                  </h3>
                  <p className="text-[11px] text-[#756A62] dark:text-[#A89D96] uppercase tracking-wider mt-0.5">
                    Your Sanctuary Blueprint
                  </p>
                </div>

                <div className="space-y-5">
                  <div className="p-4 rounded-2xl bg-[#F1E6D7]/40 dark:bg-black/20 border border-[#E3D8CC]/80 dark:border-white/10">
                    <h4 className="text-[12.5px] font-semibold text-[#322119] dark:text-white mb-1.5">
                      Sanctuary Summary
                    </h4>
                    <p className="text-[13.5px] text-[#49362D] dark:text-zinc-300 leading-relaxed">
                      {profile.onboarding_summary || 'Your personalized summary will appear here once onboarding is complete.'}
                    </p>
                  </div>
                  
                  {profile.onboarding_goals && profile.onboarding_goals.length > 0 && (
                    <div>
                      <h4 className="text-[10px] uppercase tracking-wider font-semibold text-[#756A62] dark:text-[#A89D96] pl-0.5 mb-2">
                        Primary Goals
                      </h4>
                      <div className="flex flex-wrap gap-2">
                        {profile.onboarding_goals.map((goal, i) => (
                          <span
                            key={i}
                            className="px-3 py-1 rounded-full bg-[#F1E6D7] text-[#322119] text-xs font-medium border border-[#E3D8CC]/80 dark:bg-white/10 dark:text-zinc-200"
                          >
                            {goal}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {profile.onboarding_reasons && profile.onboarding_reasons.length > 0 && (
                    <div>
                      <h4 className="text-[10px] uppercase tracking-wider font-semibold text-[#756A62] dark:text-[#A89D96] pl-0.5 mb-2">
                        Motivations
                      </h4>
                      <div className="flex flex-wrap gap-2">
                        {profile.onboarding_reasons.map((reason, i) => (
                          <span
                            key={i}
                            className="px-3 py-1 rounded-full bg-white/70 dark:bg-white/10 text-[#8B6250] dark:text-[#CBAF91] text-xs font-medium border border-[#E3D8CC]/60 dark:border-white/10"
                          >
                            {reason}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {/* PWA / App Installation Panel */}
              {(isInstallable || isStandalone || isInstalled) && (
                <div className="rounded-3xl bg-white/85 dark:bg-[#1E1B22]/85 backdrop-blur-xl border border-[#E3D8CC]/80 dark:border-white/10 p-6 lg:p-8 shadow-[0_12px_36px_-6px_rgba(45,30,20,0.06)]">
                  <div className="flex flex-col sm:flex-row justify-between sm:items-center gap-4">
                    <div className="flex items-start gap-3.5">
                      <div className="w-10 h-10 rounded-xl bg-[#F1E6D7] dark:bg-white/10 flex items-center justify-center text-[#8B6250] shrink-0">
                        <span className="material-symbols-outlined text-[22px]">install_mobile</span>
                      </div>
                      <div>
                        <h4 className="text-[15px] font-semibold text-[#322119] dark:text-white">
                          {isStandalone || isInstalled ? 'Application Installed' : 'Install Mythri Sanctuary'}
                        </h4>
                        <p className="text-[12.5px] text-[#756A62] dark:text-zinc-400 mt-0.5 leading-relaxed">
                          {isStandalone || isInstalled
                            ? 'You are running the official standalone Mythri Sanctuary app with offline caching enabled.'
                            : 'Install Mythri on your desktop or mobile device for quick launch and offline access.'}
                        </p>
                      </div>
                    </div>
                    <div>
                      {isStandalone || isInstalled ? (
                        <span className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-full bg-[#78B39B]/20 text-[#2C6B50] dark:text-[#78B39B] text-xs font-medium">
                          <span className="material-symbols-outlined text-[15px]">check_circle</span>
                          <span>Installed</span>
                        </span>
                      ) : (
                        <button
                          onClick={() => promptInstall()}
                          className="px-5 py-2.5 rounded-full bg-[#322119] dark:bg-white text-white dark:text-[#322119] text-xs font-medium hover:scale-105 active:scale-[0.97] transition-all duration-150 shadow-sm flex items-center gap-1.5"
                        >
                          <span className="material-symbols-outlined text-[16px]">download</span>
                          <span>Install App</span>
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </section>
      </main>
    </div>
  )
}
