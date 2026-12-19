'use client'

import { useTheme } from 'next-themes'
import { useEffect, useState } from 'react'
import { Moon, Sun } from 'lucide-react'

export default function ThemeToggle() {
  const [mounted, setMounted] = useState(false)
  const { theme, setTheme } = useTheme()

  useEffect(() => {
    setMounted(true)
  }, [])

  if (!mounted) {
    return (
      <button
        type="button"
        aria-label="Toggle theme"
        className="w-8 h-8 sm:w-9 sm:h-9 shrink-0 flex items-center justify-center text-primary bg-white/85 backdrop-blur-md border border-[#E3D8CC]/80 rounded-full shadow-xs dark:bg-[#1E1B22]/85 dark:border-white/10"
      >
        <Sun size={17} strokeWidth={1.9} />
      </button>
    )
  }

  const isDark = theme === 'dark'

  return (
    <button
      type="button"
      onClick={() => setTheme(isDark ? 'light' : 'dark')}
      className="w-8 h-8 sm:w-9 sm:h-9 shrink-0 flex items-center justify-center text-primary dark:text-white/90 bg-white/85 backdrop-blur-md border border-[#E3D8CC]/80 shadow-xs hover:bg-white transition-all duration-150 active:scale-[0.97] hover:scale-105 rounded-full dark:bg-[#1E1B22]/85 dark:border-white/10 dark:hover:bg-[#1E1B22] cursor-pointer"
      title={isDark ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
      aria-label={isDark ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
    >
      {isDark ? <Sun size={17} strokeWidth={1.9} /> : <Moon size={17} strokeWidth={1.9} />}
    </button>
  )
}
