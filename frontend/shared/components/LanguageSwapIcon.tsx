'use client'

import React, { useId } from 'react'

export interface LanguageSwapIconProps {
  size?: number
  className?: string
}

/**
 * Tactile, layered language-swap icon inspired by dual-tile translation glyphs
 * with warm sanctuary depth, inner bevel highlights, and soft elevation shadows.
 */
export default function LanguageSwapIcon({ size = 18, className = '' }: LanguageSwapIconProps) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '')

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className={`shrink-0 ${className}`}
    >
      <defs>
        {/* Top-left warm amber/honey tile gradient */}
        <linearGradient id={`${uid}-tileA`} x1="2" y1="2" x2="17" y2="17" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#F8C864" />
          <stop offset="55%" stopColor="#E4A237" />
          <stop offset="100%" stopColor="#C47E1E" />
        </linearGradient>

        {/* Bottom-right sage/emerald-teal tile gradient */}
        <linearGradient id={`${uid}-tileB`} x1="14" y1="14" x2="30" y2="30" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#58C4A0" />
          <stop offset="55%" stopColor="#359F7E" />
          <stop offset="100%" stopColor="#21795E" />
        </linearGradient>

        {/* Subtle 3D elevation shadow */}
        <filter id={`${uid}-shadow`} x="-18%" y="-18%" width="140%" height="145%">
          <feDropShadow dx="0" dy="1.3" stdDeviation="1.1" floodColor="#2A180E" floodOpacity="0.28" />
        </filter>
      </defs>

      {/* Top-right curved swap arrow */}
      <path
        d="M21.5 6.8C24.4 7.4 26.2 9.4 26.4 12.2M21.5 6.8L23.5 5M21.5 6.8L23.3 8.9"
        stroke="currentColor"
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
        opacity="0.88"
      />

      {/* Bottom-left curved swap arrow */}
      <path
        d="M10.5 25.2C7.6 24.6 5.8 22.6 5.6 19.8M10.5 25.2L8.5 27M10.5 25.2L8.7 23.1"
        stroke="currentColor"
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
        opacity="0.88"
      />

      {/* Back tile (Top-Left: 文) with 3D rim + shadow */}
      <g filter={`url(#${uid}-shadow)`}>
        <rect
          x="3"
          y="3"
          width="14.5"
          height="14.5"
          rx="4"
          fill={`url(#${uid}-tileA)`}
        />
        {/* Inner top bevel highlight */}
        <rect
          x="3.6"
          y="3.6"
          width="13.3"
          height="13.3"
          rx="3.4"
          stroke="#FFF5DA"
          strokeOpacity="0.55"
          strokeWidth="0.9"
        />
        {/* Outer crisp frame */}
        <rect
          x="3"
          y="3"
          width="14.5"
          height="14.5"
          rx="4"
          stroke="#5E3818"
          strokeOpacity="0.55"
          strokeWidth="1.15"
        />
        {/* 文 Glyph */}
        <path
          d="M10.25 6.2V7.8M6.3 8.1H14.2M12.6 8.2C12 10.6 10.4 12.6 7.3 13.8M8.2 9.2C9.2 11.1 11 12.7 13.6 13.8"
          stroke="#3B2110"
          strokeWidth="1.55"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>

      {/* Front tile (Bottom-Right: A) overlapping with deeper elevation */}
      <g filter={`url(#${uid}-shadow)`}>
        <rect
          x="14.5"
          y="14.5"
          width="14.5"
          height="14.5"
          rx="4"
          fill={`url(#${uid}-tileB)`}
        />
        {/* Inner top bevel highlight */}
        <rect
          x="15.1"
          y="15.1"
          width="13.3"
          height="13.3"
          rx="3.4"
          stroke="#E4FFF5"
          strokeOpacity="0.55"
          strokeWidth="0.9"
        />
        {/* Outer crisp frame */}
        <rect
          x="14.5"
          y="14.5"
          width="14.5"
          height="14.5"
          rx="4"
          stroke="#154D3C"
          strokeOpacity="0.6"
          strokeWidth="1.15"
        />
        {/* A Glyph */}
        <path
          d="M18.6 25.4L21.75 17.8L24.9 25.4M19.7 23.1H23.8"
          stroke="#FAFDFB"
          strokeWidth="1.7"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
    </svg>
  )
}
