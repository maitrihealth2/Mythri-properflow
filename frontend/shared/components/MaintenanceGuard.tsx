'use client'

import React, { useEffect, useState, useMemo } from 'react'
import { usePathname } from 'next/navigation'
import { getMaintenanceStatus, MaintenanceStatus } from '@/core/api'
import { fetchWithSWR, getCached } from '@/core/moduleCache'

const MAINTENANCE_CACHE_KEY = 'maintenance:status'
const MAINTENANCE_TTL_MS = 30_000

interface TimeLeft {
  days: number
  hours: number
  minutes: number
  seconds: number
  totalSeconds: number
}

export function MaintenanceGuard({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const [maintenance, setMaintenance] = useState<MaintenanceStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [now, setNow] = useState<number>(Date.now())

  // Always allow admin route to manage settings
  const isAdminRoute = pathname?.startsWith('/admin')

  const fetchStatus = async (forceRefresh = false) => {
    try {
      const status = await fetchWithSWR<MaintenanceStatus>(
        MAINTENANCE_CACHE_KEY,
        getMaintenanceStatus,
        MAINTENANCE_TTL_MS,
        forceRefresh ? { forceRefresh: true } : undefined
      )
      setMaintenance(status)
    } catch {
      // Silent failover during server restart or temporary offline
    } finally {
      setLoading(false)
    }
  }

  // Immediate cache hydration + silent background refresh + periodic polling
  useEffect(() => {
    const cached = getCached<MaintenanceStatus>(MAINTENANCE_CACHE_KEY, MAINTENANCE_TTL_MS)
    if (cached !== null) {
      setMaintenance(cached)
      setLoading(false)
    }

    void fetchStatus(cached !== null)
    const interval = setInterval(() => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') {
        void fetchStatus(true)
      }
    }, 120_000) // Poll every 120s when tab is visible
    return () => clearInterval(interval)
  }, [])

  // 1-second interval for smooth countdown calculation
  useEffect(() => {
    if (!maintenance?.enabled) return
    const timer = setInterval(() => {
      setNow(Date.now())
    }, 1000)
    return () => clearInterval(timer)
  }, [maintenance?.enabled])

  // Calculate remaining time
  const timeLeft: TimeLeft = useMemo(() => {
    if (!maintenance?.enabled || !maintenance.ends_at) {
      return { days: 0, hours: 0, minutes: 0, seconds: 0, totalSeconds: 0 }
    }

    const endTime = new Date(maintenance.ends_at).getTime()
    const diff = Math.max(0, Math.floor((endTime - now) / 1000))

    const days = Math.floor(diff / (24 * 3600))
    const hours = Math.floor((diff % (24 * 3600)) / 3600)
    const minutes = Math.floor((diff % 3600) / 60)
    const seconds = diff % 60

    return { days, hours, minutes, seconds, totalSeconds: diff }
  }, [maintenance, now])

  // If timer ended while viewing, refresh status immediately
  useEffect(() => {
    if (maintenance?.enabled && maintenance.ends_at && timeLeft.totalSeconds <= 0 && !loading) {
      void fetchStatus(true)
    }
  }, [timeLeft.totalSeconds, maintenance?.enabled, maintenance?.ends_at, loading])

  // If on admin route, allow access to admin panel
  if (isAdminRoute) {
    return <>{children}</>
  }

  // If maintenance is enabled and active, lock EVERY non-admin route completely
  if (maintenance?.enabled && (!maintenance.ends_at || timeLeft.totalSeconds > 0)) {
    return (
      <div className="min-h-screen w-full bg-[#F3EDE3] text-[#382820] flex flex-col justify-between items-center px-4 py-8 relative overflow-hidden selection:bg-[#80523B] selection:text-white font-body-md select-none">
        {/* Background ambient lighting */}
        <div className="fixed top-[-15%] left-[-10%] w-[60vw] h-[60vw] rounded-full bg-[#D6BEA4]/30 blur-3xl pointer-events-none -z-10 animate-pulse" style={{ animationDuration: '6s' }} />
        <div className="fixed bottom-[-15%] right-[-10%] w-[65vw] h-[65vw] rounded-full bg-[#EAE0D2]/50 blur-3xl pointer-events-none -z-10 animate-pulse" style={{ animationDuration: '8s' }} />

        {/* Top Header / Brand */}
        <header className="w-full max-w-4xl flex items-center justify-between z-10">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-[#80523B] to-[#A07050] flex items-center justify-center text-white font-bold shadow-md shadow-[#80523B]/20">
              M
            </div>
            <span className="font-headline-lg text-xl tracking-tight text-[#382820] font-serif">
              Mythri
            </span>
          </div>

          <div className="flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-amber-500/10 border border-amber-500/20 text-amber-700 text-xs font-semibold tracking-wide">
            <span className="w-2 h-2 rounded-full bg-amber-500 animate-ping inline-block" />
            <span>Scheduled Maintenance</span>
          </div>
        </header>

        {/* Main Content Area - Pure Clock */}
        <main className="w-full max-w-2xl my-auto py-12 flex flex-col items-center text-center z-10">
          {/* Animated Lock Badge */}
          <div className="relative mb-8">
            <div className="absolute inset-0 rounded-3xl bg-[#80523B]/15 blur-xl pointer-events-none" />
            <div className="relative w-24 h-24 rounded-3xl bg-white/80 backdrop-blur-md border border-[#D6BEA4] shadow-xl flex items-center justify-center text-[#80523B]">
              <span className="material-symbols-outlined text-4xl" style={{ fontVariationSettings: "'FILL' 1, 'wght' 300" }}>
                lock_clock
              </span>
            </div>
          </div>

          <h1 className="font-headline-lg text-3xl sm:text-4xl md:text-5xl font-serif text-[#382820] tracking-tight mb-4 leading-tight">
            We are tending to the sanctuary
          </h1>

          <p className="text-base sm:text-lg text-[#514347] max-w-lg mb-10 leading-relaxed font-normal">
            {maintenance.message || "We're making updates to ensure your space for reflection and healing is the best it can be. We'll be back shortly."}
          </p>

          {/* Pure Countdown Display */}
          {maintenance.ends_at && timeLeft.totalSeconds > 0 ? (
            <div className="w-full max-w-md bg-white/70 backdrop-blur-md rounded-3xl p-6 border border-[#D6BEA4] shadow-lg shadow-[#80523B]/5 mb-4">
              <p className="text-xs uppercase tracking-widest text-[#80523B] font-bold mb-4">
                Estimated Time Remaining
              </p>
              
              <div className="grid grid-cols-4 gap-2 sm:gap-3">
                {/* Days */}
                <div className="flex flex-col items-center p-3 bg-[#f7f2fa] rounded-2xl border border-[#ece6f0]">
                  <span className="font-serif text-2xl sm:text-3xl font-bold text-[#382820]">
                    {String(timeLeft.days).padStart(2, '0')}
                  </span>
                  <span className="text-[11px] font-medium text-[#80523B] uppercase mt-1">
                    Days
                  </span>
                </div>

                {/* Hours */}
                <div className="flex flex-col items-center p-3 bg-[#f7f2fa] rounded-2xl border border-[#ece6f0]">
                  <span className="font-serif text-2xl sm:text-3xl font-bold text-[#382820]">
                    {String(timeLeft.hours).padStart(2, '0')}
                  </span>
                  <span className="text-[11px] font-medium text-[#80523B] uppercase mt-1">
                    Hours
                  </span>
                </div>

                {/* Minutes */}
                <div className="flex flex-col items-center p-3 bg-[#f7f2fa] rounded-2xl border border-[#ece6f0]">
                  <span className="font-serif text-2xl sm:text-3xl font-bold text-[#382820]">
                    {String(timeLeft.minutes).padStart(2, '0')}
                  </span>
                  <span className="text-[11px] font-medium text-[#80523B] uppercase mt-1">
                    Mins
                  </span>
                </div>

                {/* Seconds */}
                <div className="flex flex-col items-center p-3 bg-[#80523B] text-white rounded-2xl shadow-sm">
                  <span className="font-serif text-2xl sm:text-3xl font-bold">
                    {String(timeLeft.seconds).padStart(2, '0')}
                  </span>
                  <span className="text-[11px] font-medium text-[#ffd8e4] uppercase mt-1">
                    Secs
                  </span>
                </div>
              </div>

              <div className="mt-4 flex items-center justify-center gap-2 text-xs text-[#79747e]">
                <span className="inline-block w-1.5 h-1.5 rounded-full bg-emerald-500 animate-ping" />
                <span>The website will automatically reopen when the timer completes</span>
              </div>
            </div>
          ) : (
            <div className="flex items-center gap-2 text-sm text-[#80523B] bg-white/60 px-5 py-2.5 rounded-full border border-[#D6BEA4] shadow-sm mb-4">
              <span className="material-symbols-outlined text-base animate-spin">refresh</span>
              <span>Maintenance in progress. We will be back shortly.</span>
            </div>
          )}
        </main>

        {/* Footer (Clean copyright only, no links) */}
        <footer className="w-full max-w-4xl flex items-center justify-center text-xs text-[#79747e] border-t border-[#cac4d0]/30 pt-6 z-10">
          <p>© {new Date().getFullYear()} Affyne Labs. All rights reserved.</p>
        </footer>
      </div>
    )
  }

  return <>{children}</>
}
