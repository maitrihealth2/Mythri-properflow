'use client'



import { useState, useEffect } from 'react'

import { useRouter } from 'next/navigation'

import Link from 'next/link'
import { motion } from 'framer-motion'
import { ArrowRight, Mic } from 'lucide-react'
import { getProfile } from '@/core/api'

import { fetchWithSWR, getCached } from '@/core/moduleCache'

import { useAuth } from '@/shared/components/contexts/AuthContext'

import SanctuaryNavRail from '@/shared/components/SanctuaryNavRail'
import LiquidGlassCard from '@/shared/components/LiquidGlassCard'



export default function DashboardPage() {

  const router = useRouter()

  const { token, user, loading: authLoading } = useAuth()

  const [username, setUsername] = useState('Friend')

  // profile link handles navigation directly

  const [greeting, setGreeting] = useState('Good evening')

  const [navigatingTo, setNavigatingTo] = useState<'text' | 'voice' | null>(null)
  const [profileSyncing, setProfileSyncing] = useState(false)



  useEffect(() => {

    if (authLoading) return

    if (!token) {

      router.replace('/login')

      return

    }



    router.prefetch('/text-chat')
    router.prefetch('/voice-chat')
    router.prefetch('/profile')
    router.prefetch('/exercises')
    router.prefetch('/history')



    const applyProfile = (p: any) => {

      if (p?.preferred_name) {

        setUsername(p.preferred_name)

        localStorage.setItem('mb_username', p.preferred_name)

      } else if (p?.username && !user?.preferred_name) {

        setUsername(p.username)

        localStorage.setItem('mb_username', p.username)

      }

    }



    // Set custom username from auth user, local storage or cached profile immediately

    if (user?.preferred_name) {

      setUsername(user.preferred_name)

      localStorage.setItem('mb_username', user.preferred_name)

    } else if (user?.username) {

      setUsername(user.username)

      localStorage.setItem('mb_username', user.username)

    } else {

      const cachedProfile = getCached<any>('profile', Number.MAX_SAFE_INTEGER)

      if (cachedProfile) {

        applyProfile(cachedProfile)

      } else {

        const storedName = localStorage.getItem('mb_username')

        if (storedName) setUsername(storedName)

      }

    }



    // SWR profile check for preferred_name with silent background refresh
    setProfileSyncing(true)
    fetchWithSWR('profile', getProfile, 60_000, {
      onUpdate: (p) => {
        applyProfile(p)
        setProfileSyncing(false)
      },
    })
      .then(applyProfile)
      .catch(() => {})
      .finally(() => setProfileSyncing(false))



    // Determine greeting from current hour

    const hour = new Date().getHours()

    if (hour < 12) setGreeting('Good morning')

    else if (hour < 18) setGreeting('Good afternoon')

    else setGreeting('Good evening')

  }, [router, authLoading, token, user])



  return (

    <>

      <style suppressHydrationWarning dangerouslySetInnerHTML={{ __html: `
        /* Mobile greeting text shadow for sunset sky legibility */
        .sanctuary-mobile-glow {
          text-shadow: 0 2px 14px rgba(0, 0, 0, 0.55), 0 4px 24px rgba(0, 0, 0, 0.35);
        }

        .sanctuary-subtle-glow {
          text-shadow: 0 1px 6px rgba(0, 0, 0, 0.4);
        }

        /* Natural, dignified wall typography for desktop - embedded in plaster */
        .sanctuary-wall-typography {
          text-shadow: 0 2px 10px rgba(35, 20, 10, 0.45), 0 6px 22px rgba(25, 12, 6, 0.28);
          letter-spacing: -0.015em;
        }

        .sanctuary-wall-subtitle {
          text-shadow: 0 1px 6px rgba(35, 20, 10, 0.4);
        }
      `}} />

      {/* Main Full-Bleed Sanctuary Container */}
      <div className="relative w-full h-[100dvh] overflow-hidden select-none flex flex-col justify-between font-sans antialiased bg-[#2A1D18]">
        
        {/* Background Image: Responsive Switch */}
        {/* Mobile: sanctuary-mobile.png | Desktop (md+): sanctuary-desktop.png */}
        <div 
          className="absolute inset-0 bg-cover bg-no-repeat pointer-events-none z-0 bg-center bg-[url('/assets/sanctuary/sanctuary-mobile.png')] md:bg-[url('/assets/sanctuary/sanctuary-desktop.png')] md:bg-[center_55%]"
          aria-hidden="true"
        />

        {/* Ambient Warmth & Contrast Overlay */}
        <div 
          className="pointer-events-none absolute inset-0 z-[1] bg-gradient-to-b from-black/35 via-transparent to-black/40 md:bg-gradient-to-r md:from-black/30 md:via-transparent md:to-transparent"
          aria-hidden="true" 
        />

        {/* ========================================================================= */}
        {/* TOP BAR                                                                   */}
        {/* ========================================================================= */}
        <header className="relative z-30 flex items-center justify-between w-full px-5 pt-6 sm:px-8 sm:pt-7">
          {/* Brand Name */}
          <Link href="/home" className="flex items-center group">
            <span className="font-serif text-[1.6rem] sm:text-[1.75rem] tracking-wide text-[#f4eee6] font-normal drop-shadow-md">
              Mythri
            </span>
          </Link>

          {/* User Profile Avatar Top Right (direct link to Profile) */}
          <div className="relative flex items-center">
            <Link
              href="/profile"
              onMouseEnter={() => router.prefetch('/profile')}
              aria-label="User profile settings"
              className="relative w-11 h-11 sm:w-12 sm:h-12 rounded-full ring-2 ring-white/70 hover:ring-white transition-all duration-150 shadow-lg overflow-hidden focus:outline-none focus:ring-amber-200 active:scale-[0.97] flex items-center justify-center bg-[#baa696]"
            >
              <span className="font-serif text-white font-semibold text-base sm:text-lg uppercase">
                {username ? username.charAt(0) : 'M'}
              </span>
            </Link>
          </div>
        </header>



        {/* ========================================================================= */}

        {/* LEFT FLOATING NAVIGATION RAIL                                             */}

        {/* ========================================================================= */}

        <SanctuaryNavRail variant="overlay" />



        {/* ========================================================================= */}

        {/* CENTER / GREETING SECTION                                                 */}

        {/* Desktop: EXACTLY INSIDE THE USER'S CIRCLE ON THE LEFT WALL (19% to 50%)   */}

        {/* Mobile: Centered headline in the sky above the sphere                     */}

        {/* ========================================================================= */}

        <main className="relative z-20 flex-1 flex flex-col justify-center px-6 select-text">

          

          {/* Mobile Layout: Placed in the upper sky above the sphere */}
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}
            className="md:hidden w-full max-w-lg text-center mx-auto -translate-y-4"
          >

            <h1 

              className="font-serif text-3xl xs:text-4xl sm:text-5xl font-medium leading-[1.18] tracking-tight text-[#FAF6F0] sanctuary-mobile-glow"

              suppressHydrationWarning

            >

              {greeting}, {username}.

            </h1>

            <p 

              className="mt-3 font-serif text-base sm:text-lg font-normal leading-relaxed text-[#F4ECE1] sanctuary-subtle-glow"

              suppressHydrationWarning

            >

              You're not alone here.
            </p>
          </motion.div>

          {/* Desktop Layout: EXACTLY positioned inside the marked wall circle */}

          {/* Confined strictly between the left column (x >= 20%) and the archway (x <= 49%) */}

          <motion.div
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
            className="hidden md:block absolute left-[21%] lg:left-[22%] xl:left-[23%] top-[25%] lg:top-[28%] xl:top-[30%] w-[27vw] max-w-[430px] xl:max-w-[460px] text-left"
          >

            <h1 

              className="font-serif text-3xl md:text-[2.25rem] lg:text-[2.65rem] xl:text-[3rem] font-medium leading-[1.18] text-[#FAF6F0] sanctuary-wall-typography"

              suppressHydrationWarning

            >

              {greeting}, {username}.

            </h1>

            <p 

              className="mt-3.5 font-serif text-sm md:text-base lg:text-[1.05rem] font-normal leading-relaxed text-[#F2EAE0] sanctuary-wall-subtitle max-w-[360px]"

              suppressHydrationWarning

            >

              Step into a calmer space. Take your time here.
            </p>
          </motion.div>
        </main>



        {/* ========================================================================= */}

        {/* BOTTOM COMPANION CARD (Floating Glass Sanctuary Card)                     */}

        {/* ========================================================================= */}

        <footer className="relative z-30 px-5 pb-7 sm:px-10 sm:pb-11 flex justify-center sm:justify-start">
          <motion.div
            initial={{ opacity: 0, y: 18, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ type: 'spring', stiffness: 260, damping: 24, delay: 0.08 }}
            className="w-full max-w-[380px]"
          >
            <LiquidGlassCard
              ariaLabel="Conversational Prompt Card"
              borderRadius={26}
              refractionScale={44}
              className="p-5 sm:p-6 w-full text-[#3b271e] dark:text-[#f5efe8] shadow-2xl"
            >
              {/* Companion Identifier Header */}
              <div className="mb-2">
                <span className="font-sans font-semibold text-[1rem] tracking-tight text-white sanctuary-subtle-glow">
                  Mythri
                </span>
              </div>

              {/* Empathetic invitation copy */}
              <p className="font-sans text-[0.885rem] leading-[1.48] text-white/95 dark:text-[#f4eee6]/90 font-normal mb-5 pl-0.5 sanctuary-subtle-glow">
                I'm here with you. Whenever you're ready, we can talk about what's on your mind.
              </p>

              {/* Action Buttons */}
              <div className="flex items-center gap-3">
                {/* Primary Action Button: Text Conversation */}
                <button
                  onClick={() => {
                    if (navigatingTo) return
                    setNavigatingTo('text')
                    router.push('/text-chat')
                  }}
                  onMouseEnter={() => router.prefetch('/text-chat')}
                  disabled={navigatingTo !== null}
                  className="relative overflow-hidden flex-1 flex items-center justify-center space-x-2 py-3 px-5 rounded-full bg-[#271a13]/95 dark:bg-white/90 hover:bg-[#1a110c] dark:hover:bg-white text-[#fbf8f2] dark:text-[#1d140f] text-[0.86rem] font-medium tracking-wide shadow-[0_8px_20px_-4px_rgba(20,12,8,0.45),inset_0_1px_0.5px_rgba(255,255,255,0.28)] active:scale-[0.97] transition-all duration-150 border border-white/20 dark:border-white/60 group focus:outline-none focus:ring-2 focus:ring-amber-200 disabled:opacity-75 disabled:pointer-events-none"
                  type="button"
                >
                  <span>{navigatingTo === 'text' ? 'Opening...' : 'Start a conversation'}</span>
                  <ArrowRight className="w-4 h-4 transition-transform duration-200 group-hover:translate-x-1" />
                </button>

                {/* Voice Chat Quick Action */}
                <button
                  onClick={() => {
                    if (navigatingTo) return
                    setNavigatingTo('voice')
                    router.push('/voice-chat')
                  }}
                  onMouseEnter={() => router.prefetch('/voice-chat')}
                  disabled={navigatingTo !== null}
                  title="Speak with Mythri (Voice)"
                  aria-label="Voice conversation"
                  className="w-12 h-12 sm:w-13 sm:h-13 flex-shrink-0 flex items-center justify-center rounded-full bg-white/25 dark:bg-white/12 hover:bg-white/40 dark:hover:bg-white/22 backdrop-blur-md border border-white/55 dark:border-white/25 text-white transition-all duration-150 active:scale-[0.97] shadow-[0_6px_16px_rgba(0,0,0,0.2),inset_0_1px_1px_rgba(255,255,255,0.65)] focus:outline-none focus:ring-2 focus:ring-amber-200 disabled:opacity-75 disabled:pointer-events-none"
                  type="button"
                >
                  <Mic className="w-5 h-5" />
                </button>
              </div>
            </LiquidGlassCard>
          </motion.div>
        </footer>



      </div>

    </>

  )

}

