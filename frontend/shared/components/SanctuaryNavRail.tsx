'use client'

import React, { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import {
  motion,
  MotionValue,
  useMotionValue,
  useReducedMotion,
  useSpring,
  useTransform,
} from 'framer-motion'
import { logout } from '@/core/api'
import { useAuth } from '@/shared/components/contexts/AuthContext'

interface SanctuaryNavRailProps {
  variant?: 'overlay' | 'adaptive'
  className?: string
}

interface DockItemProps {
  mouseY: MotionValue<number>
  enabled: boolean
  children: React.ReactNode
}

function DockItem({ mouseY, enabled, children }: DockItemProps) {
  const ref = useRef<HTMLDivElement>(null)

  const distance = useTransform(mouseY, (val) => {
    if (!enabled || val === Infinity || !ref.current) return 1000
    const bounds = ref.current.getBoundingClientRect()
    return val - (bounds.y + bounds.height / 2)
  })

  const scaleSync = useTransform(
    distance,
    [-110, -55, 0, 55, 110],
    [1, 1.16, 1.38, 1.16, 1]
  )
  const scale = useSpring(scaleSync, {
    mass: 0.12,
    stiffness: 260,
    damping: 18,
  })
  const x = useTransform(scale, [1, 1.38], [0, 5])

  return (
    <motion.div
      ref={ref}
      style={enabled ? { scale, x, willChange: 'transform' } : undefined}
      className="flex items-center justify-center origin-left"
    >
      {children}
    </motion.div>
  )
}

const NAV_ROUTES = [
  '/home',
  '/text-chat',
  '/voice-chat',
  '/exercises',
  '/history',
  '/profile',
] as const

export default function SanctuaryNavRail({
  variant = 'adaptive',
  className = '',
}: SanctuaryNavRailProps) {
  const pathname = usePathname()
  const router = useRouter()
  const { clearAuth } = useAuth()
  const mouseY = useMotionValue(Infinity)
  const prefersReducedMotion = useReducedMotion()
  const [canHover, setCanHover] = useState(false)
  const [isMobile, setIsMobile] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [isLoggingOut, setIsLoggingOut] = useState(false)
  const railRef = useRef<HTMLElement>(null)
  const toggleBtnRef = useRef<HTMLButtonElement>(null)
  const touchStartXRef = useRef<number | null>(null)

  useEffect(() => {
    NAV_ROUTES.forEach((route) => {
      router.prefetch(route)
    })
  }, [router])

  useEffect(() => {
    if (typeof window === 'undefined') return
    const hoverMq = window.matchMedia('(hover: hover) and (pointer: fine)')
    const mobileMq = window.matchMedia('(max-width: 767px)')
    setCanHover(hoverMq.matches)
    setIsMobile(mobileMq.matches)
    const onHoverChange = (e: MediaQueryListEvent) => setCanHover(e.matches)
    const onMobileChange = (e: MediaQueryListEvent) => setIsMobile(e.matches)
    hoverMq.addEventListener('change', onHoverChange)
    mobileMq.addEventListener('change', onMobileChange)
    return () => {
      hoverMq.removeEventListener('change', onHoverChange)
      mobileMq.removeEventListener('change', onMobileChange)
    }
  }, [])

  const dockEnabled = canHover && !prefersReducedMotion

  useEffect(() => {
    if (!dockEnabled) {
      mouseY.set(Infinity)
    }
  }, [dockEnabled, mouseY])

  const isHome = pathname === '/home' || pathname === '/'
  const isChat = pathname === '/text-chat' || pathname?.startsWith('/consultation')
  const isVoice = pathname === '/voice-chat' || pathname?.startsWith('/voice')
  const isExercises = pathname === '/exercises'
  const isHistory = pathname === '/history'
  const isProfile = pathname === '/profile'

  const isMobileAutoHide = isMobile && (isChat || isVoice)
  const isRailHidden = isMobileAutoHide && !mobileOpen

  // Auto-hide whenever route changes or switching into mobile chat/voice
  useEffect(() => {
    setMobileOpen(false)
  }, [pathname, isMobileAutoHide])

  // Close mobile dock when tapping outside of it
  useEffect(() => {
    if (!isMobileAutoHide || !mobileOpen) return
    const handleOutsidePointer = (e: PointerEvent | TouchEvent) => {
      const target = e.target as Node | null
      if (!target) return
      if (railRef.current?.contains(target) || toggleBtnRef.current?.contains(target)) {
        return
      }
      setMobileOpen(false)
    }
    document.addEventListener('pointerdown', handleOutsidePointer, true)
    return () => document.removeEventListener('pointerdown', handleOutsidePointer, true)
  }, [isMobileAutoHide, mobileOpen])

  const handleLogout = async () => {
    if (isLoggingOut) return
    setIsLoggingOut(true)
    try {
      await logout()
    } catch {
      // ignore network errors on logout
    } finally {
      clearAuth()
      if (typeof window !== 'undefined') {
        localStorage.clear()
        sessionStorage.removeItem('mb_session_id')
      }
      router.replace('/login')
    }
  }

  // Visual styling variants
  const isOverlay = variant === 'overlay'

  // Item base classes (44x44px min tap target on mobile for easy tapping)
  const tapTargetBase = 'min-w-[44px] min-h-[44px] sm:min-w-0 sm:min-h-0 flex items-center justify-center p-2.5'
  const getButtonClass = (isActive: boolean) => {
    if (isOverlay) {
      return isActive
        ? `group text-white ${tapTargetBase} rounded-full relative focus:outline-none transition-all duration-150 scale-105`
        : `group text-white/80 hover:text-white ${tapTargetBase} rounded-full hover:bg-white/20 relative focus:outline-none transition-all duration-150 active:scale-[0.97]`
    }

    // Adaptive theme (works smoothly across light oat / dark espresso modes)
    return isActive
      ? `group text-[#322119] dark:text-[#FAF6F0] ${tapTargetBase} rounded-full relative focus:outline-none transition-all duration-150 scale-105`
      : `group text-[#756A62] dark:text-white/70 hover:text-[#322119] dark:hover:text-[#FAF6F0] ${tapTargetBase} rounded-full hover:bg-black/5 dark:hover:bg-white/10 relative focus:outline-none transition-all duration-150 active:scale-[0.97]`
  }

  const iconClass = isOverlay
    ? 'w-6 h-6 drop-shadow-md relative z-10'
    : 'w-6 h-6 relative z-10'

  const renderActivePill = (isActive: boolean) =>
    isActive ? (
      <motion.span
        layoutId="sanctuary-rail-active"
        transition={prefersReducedMotion ? { duration: 0 } : { type: 'spring', stiffness: 380, damping: 28 }}
        className={
          isOverlay
            ? 'absolute inset-0 rounded-full bg-white/25 ring-1 ring-white/45 shadow-[0_0_16px_rgba(255,255,255,0.28)]'
            : 'absolute inset-0 rounded-full bg-[#322119]/14 dark:bg-white/20 ring-1 ring-[#322119]/30 dark:ring-white/40 shadow-sm'
        }
      />
    ) : null

  const tooltipClass =
    'pointer-events-none hidden md:flex items-center absolute left-full ml-3.5 px-2.5 py-1 rounded-full text-[11px] font-medium tracking-wide whitespace-nowrap bg-[#241A15]/90 dark:bg-white/95 text-[#FAF6F0] dark:text-[#241A15] shadow-lg backdrop-blur-md opacity-0 -translate-x-1 group-hover:opacity-100 group-hover:translate-x-0 transition-all duration-150 z-50'

  return (
    <>
      {/* Subtle top toggle button on mobile Chat / Voice pages */}
      {isMobileAutoHide && (
        <button
          ref={toggleBtnRef}
          type="button"
          onClick={() => setMobileOpen((prev) => !prev)}
          aria-label={mobileOpen ? 'Close navigation menu' : 'Open navigation menu'}
          aria-expanded={mobileOpen}
          className={
            isOverlay
              ? 'fixed left-2.5 top-3.5 z-50 md:hidden w-9 h-9 rounded-full flex items-center justify-center bg-black/25 hover:bg-black/35 text-white/90 backdrop-blur-md ring-1 ring-white/20 shadow-sm transition-all duration-150 active:scale-[0.97] focus:outline-none'
              : 'fixed left-2.5 top-3.5 z-50 md:hidden w-9 h-9 rounded-full flex items-center justify-center bg-white/75 dark:bg-[#241A15]/75 hover:bg-white/90 dark:hover:bg-[#241A15]/90 text-[#322119] dark:text-[#FAF6F0] backdrop-blur-md ring-1 ring-[#322119]/12 dark:ring-white/15 shadow-sm transition-all duration-150 active:scale-[0.97] focus:outline-none'
          }
        >
          {mobileOpen ? (
            <svg className="w-4 h-4 stroke-[2.2]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path d="M6 18L18 6M6 6l12 12" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          ) : (
            <svg className="w-4 h-4 stroke-[2.2]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path d="M4 7h16M4 12h12M4 17h16" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          )}
        </button>
      )}

      {/* Left-edge touch zone to slide the dock back out on mobile Chat / Voice */}
      {isRailHidden && (
        <div
          aria-hidden="true"
          onTouchStart={(e) => {
            if (e.touches[0]) {
              touchStartXRef.current = e.touches[0].clientX
              setMobileOpen(true)
            }
          }}
          onTouchMove={() => {
            setMobileOpen(true)
          }}
          onPointerDown={(e) => {
            if (e.pointerType === 'touch') {
              setMobileOpen(true)
            }
          }}
          className="fixed left-0 top-14 bottom-0 w-6 z-40 md:hidden touch-pan-y"
        />
      )}

      <motion.aside
        ref={railRef}
        aria-label="Sanctuary Navigation"
        aria-hidden={isRailHidden}
        initial={false}
        animate={{
          x: isRailHidden ? -84 : 0,
          opacity: isRailHidden ? 0 : 1,
        }}
        transition={
          prefersReducedMotion
            ? { duration: 0 }
            : { type: 'spring', stiffness: 340, damping: 30 }
        }
        onPointerMove={(e) => {
          if (!dockEnabled || e.pointerType === 'touch') return
          mouseY.set(e.clientY)
        }}
        onPointerLeave={() => {
          mouseY.set(Infinity)
        }}
        onTouchStart={(e) => {
          touchStartXRef.current = e.touches[0]?.clientX ?? null
        }}
        onTouchMove={(e) => {
          if (!isMobileAutoHide || !mobileOpen || touchStartXRef.current === null) return
          const currentX = e.touches[0]?.clientX ?? touchStartXRef.current
          if (currentX - touchStartXRef.current < -24) {
            setMobileOpen(false)
            touchStartXRef.current = null
          }
        }}
        className={`fixed left-2.5 sm:left-4 md:left-6 top-16 sm:top-20 md:top-24 z-40 flex flex-col items-center space-y-2.5 sm:space-y-4 select-none ${
          isRailHidden ? 'pointer-events-none' : ''
        } ${
          isMobileAutoHide && mobileOpen
            ? isOverlay
              ? 'px-1.5 py-2.5 rounded-full bg-black/30 backdrop-blur-xl ring-1 ring-white/20 shadow-lg'
              : 'px-1.5 py-2.5 rounded-full bg-white/80 dark:bg-[#241A15]/85 backdrop-blur-xl ring-1 ring-[#322119]/12 dark:ring-white/15 shadow-lg'
            : ''
        } ${className}`}
      >
      {/* New Session Button */}
      <DockItem mouseY={mouseY} enabled={dockEnabled}>
        <button
          onClick={() => router.push('/text-chat?new=true')}
          onMouseEnter={() => router.prefetch('/text-chat')}
          onFocus={() => router.prefetch('/text-chat')}
          aria-label="New Session"
          title="Start New Session"
          type="button"
          className={
            isOverlay
              ? `text-white/85 hover:text-white ${tapTargetBase} rounded-full hover:bg-white/20 focus:outline-none focus:ring-2 focus:ring-white/40 active:scale-[0.97] transition-all duration-150`
              : `text-[#756A62] dark:text-white/75 hover:text-[#322119] dark:hover:text-[#FAF6F0] ${tapTargetBase} rounded-full hover:bg-black/5 dark:hover:bg-white/10 focus:outline-none active:scale-[0.97] transition-all duration-150`
          }
        >
          <svg
            className={`${iconClass} stroke-[2.2]`}
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path d="M12 4.5v15m7.5-7.5h-15" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </DockItem>

      {/* Main Navigation Stack */}
      <nav className="flex flex-col items-center space-y-2 sm:space-y-3">
        {/* Home */}
        <DockItem mouseY={mouseY} enabled={dockEnabled}>
          <Link
            href="/home"
            onMouseEnter={() => router.prefetch('/home')}
            aria-current={isHome ? 'page' : undefined}
            aria-label="Sanctuary Home"
            title="Sanctuary Home"
            className={getButtonClass(isHome)}
          >
            {renderActivePill(isHome)}
            <svg className={`${iconClass} fill-current`} viewBox="0 0 24 24">
              <path d="M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z" />
            </svg>
            <span className={tooltipClass}>Home</span>
          </Link>
        </DockItem>

        {/* Chat Consultation */}
        <DockItem mouseY={mouseY} enabled={dockEnabled}>
          <Link
            href="/text-chat"
            onMouseEnter={() => router.prefetch('/text-chat')}
            aria-current={isChat ? 'page' : undefined}
            aria-label="Consultation"
            title="Chat Consultation"
            className={getButtonClass(isChat)}
          >
            {renderActivePill(isChat)}
            <svg className={`${iconClass} fill-current`} viewBox="0 0 24 24">
              <path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-6 9H8v-2h6v2zm3-4H7V5h10v2z" />
            </svg>
            <span className={tooltipClass}>Chat</span>
          </Link>
        </DockItem>

        {/* Voice Consultation */}
        <DockItem mouseY={mouseY} enabled={dockEnabled}>
          <Link
            href="/voice-chat"
            onMouseEnter={() => router.prefetch('/voice-chat')}
            aria-current={isVoice ? 'page' : undefined}
            aria-label="Voice Session"
            title="Voice Session"
            className={getButtonClass(isVoice)}
          >
            {renderActivePill(isVoice)}
            <svg
              className={`${iconClass} stroke-[2]`}
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
            >
              <path
                d="M12 18.75a6 6 0 006-6v-1.5m-6 7.5a6 6 0 01-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 01-3-3V4.5a3 3 0 116 0v8.25a3 3 0 01-3 3z"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span className={tooltipClass}>Voice</span>
          </Link>
        </DockItem>

        {/* Meditation / Mind Gym */}
        <DockItem mouseY={mouseY} enabled={dockEnabled}>
          <Link
            href="/exercises"
            onMouseEnter={() => router.prefetch('/exercises')}
            aria-current={isExercises ? 'page' : undefined}
            aria-label="Mind Gym"
            title="Mind Gym & Exercises"
            className={getButtonClass(isExercises)}
          >
            {renderActivePill(isExercises)}
            <svg className={`${iconClass} fill-current`} viewBox="0 0 24 24">
              <path d="M12 3c-.5 2-2 4.5-4 6 1.8.3 3.4.1 4-1.5.6 1.6 2.2 1.8 4 1.5-2-1.5-3.5-4-4-6zm-6 8c-2 0-4 1.5-4 4 2.5 0 5-1.5 6-3-0.7-.7-1.3-.9-2-1zm12 0c-.7.1-1.3.3-2 1 1 1.5 3.5 3 6 3 0-2.5-2-4-4-4zm-8.8 3.5C7.5 16 5 17 2 17c1.5 2 4.5 3 7.5 2 1-.5 1.5-1.5 1.7-2.5-.7-.4-1.4-1.2-2-2zm9.6 0c-.6.8-1.3 1.6-2 2 .2 1 .7 2 1.7 2.5 3 1 6 0 7.5-2-3 0-5.5-1-7.2-2.5zM12 11c-1.5 2-2.5 4.5-2 7.5 1.2.3 2.8.3 4 0 .5-3-.5-5.5-2-7.5z" />
            </svg>
            <span className={tooltipClass}>Exercises</span>
          </Link>
        </DockItem>

        {/* Reflections / History */}
        <DockItem mouseY={mouseY} enabled={dockEnabled}>
          <Link
            href="/history"
            onMouseEnter={() => router.prefetch('/history')}
            aria-current={isHistory ? 'page' : undefined}
            aria-label="Past Reflections"
            title="Past Reflections"
            className={getButtonClass(isHistory)}
          >
            {renderActivePill(isHistory)}
            <svg
              className={`${iconClass} stroke-[2]`}
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
            >
              <path
                d="M16.5 3.75V16.5L12 14.25 7.5 16.5V3.75m9 0H7.5m9 0a2.25 2.25 0 012.25 2.25v14.25a.75.75 0 01-1.196.606L12 16.5l-5.554 4.106A.75.75 0 015.25 20.25V6a2.25 2.25 0 012.25-2.25h9z"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span className={tooltipClass}>History</span>
          </Link>
        </DockItem>

        {/* Profile */}
        <DockItem mouseY={mouseY} enabled={dockEnabled}>
          <Link
            href="/profile"
            onMouseEnter={() => router.prefetch('/profile')}
            aria-current={isProfile ? 'page' : undefined}
            aria-label="Profile"
            title="Sanctuary Profile"
            className={getButtonClass(isProfile)}
          >
            {renderActivePill(isProfile)}
            <svg className={`${iconClass} fill-current`} viewBox="0 0 24 24">
              <path d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z" />
            </svg>
            <span className={tooltipClass}>Profile</span>
          </Link>
        </DockItem>

        {/* Subtle Divider */}
        <div
          className={
            isOverlay
              ? 'w-4 h-px bg-white/25 my-1'
              : 'w-4 h-px bg-[#E3D8CC]/80 dark:bg-white/15 my-1'
          }
        />

        {/* Sign Out / Logout */}
        <DockItem mouseY={mouseY} enabled={dockEnabled}>
          <button
            onClick={handleLogout}
            disabled={isLoggingOut}
            aria-label="Sign Out"
            title="Sign Out"
            type="button"
            className={
              isOverlay
                ? `text-white/60 hover:text-red-300 ${tapTargetBase} rounded-full hover:bg-white/15 focus:outline-none transition-all duration-150 active:scale-[0.97] disabled:opacity-50 disabled:pointer-events-none`
                : `text-[#756A62]/70 dark:text-white/50 hover:text-red-600 dark:hover:text-red-400 ${tapTargetBase} rounded-full hover:bg-red-500/10 focus:outline-none transition-all duration-150 active:scale-[0.97] disabled:opacity-50 disabled:pointer-events-none`
            }
          >
            <svg
              className={`${iconClass} stroke-[2]`}
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
            >
              <path
                d="M15.75 9V5.25A2.25 2.25 0 0013.5 3h-6a2.25 2.25 0 00-2.25 2.25v13.5A2.25 2.25 0 007.5 21h6a2.25 2.25 0 002.25-2.25V15m3 0l3-3m0 0l-3-3m3 3H9"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        </DockItem>
      </nav>
      </motion.aside>
    </>
  )
}

