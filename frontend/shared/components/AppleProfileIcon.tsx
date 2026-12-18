'use client'

import React, { useId } from 'react'

export interface AppleProfileIconProps {
  /** Optional CSS classes for sizing/positioning (defaults to 44px/48px responsive orb) */
  className?: string
  /** Optional accessible label when rendered standalone */
  ariaLabel?: string
}

/**
 * Apple-style Liquid Glass / SF-Symbols-inspired 3D user profile orb.
 * Features a translucent glass sphere, crisp specular rim, subtle depth shadow,
 * and a layered pearl-glass user silhouette tuned to Mythri's warm sanctuary palette.
 */
export default function AppleProfileIcon({
  className = 'w-11 h-11 sm:w-12 sm:h-12',
  ariaLabel,
}: AppleProfileIconProps) {
  const uid = useId().replace(/:/g, '')
  const orbBgId = `apple-orb-bg-${uid}`
  const rimGradId = `apple-orb-rim-${uid}`
  const domeSheenId = `apple-orb-sheen-${uid}`
  const figureGradId = `apple-figure-grad-${uid}`
  const figureRimId = `apple-figure-rim-${uid}`
  const clipOrbId = `apple-orb-clip-${uid}`
  const figureShadowId = `apple-figure-shadow-${uid}`

  return (
    <span
      role={ariaLabel ? 'img' : undefined}
      aria-label={ariaLabel}
      aria-hidden={ariaLabel ? undefined : true}
      className={`relative inline-flex items-center justify-center rounded-full select-none transition-transform duration-200 ease-out group-hover:scale-[1.04] group-active:scale-[0.96] ${className}`}
      style={{
        backdropFilter: 'blur(14px) saturate(160%)',
        WebkitBackdropFilter: 'blur(14px) saturate(160%)',
        boxShadow:
          '0 8px 20px -4px rgba(20, 11, 6, 0.48), 0 2px 6px rgba(20, 11, 6, 0.28), inset 0 1px 1.5px rgba(255, 250, 244, 0.65), inset 0 -2px 5px rgba(42, 24, 14, 0.35)',
      }}
    >
      {/* Subtle warm outer aura on hover */}
      <span
        className="pointer-events-none absolute -inset-0.5 rounded-full opacity-0 transition-opacity duration-200 group-hover:opacity-100"
        style={{
          background:
            'radial-gradient(circle at 30% 25%, rgba(255, 236, 210, 0.32), rgba(212, 169, 125, 0.08) 65%, transparent 75%)',
        }}
      />

      <svg
        viewBox="0 0 48 48"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="relative w-full h-full overflow-visible"
      >
        <defs>
          {/* Translucent warm coffee/sanctuary glass sphere fill */}
          <radialGradient
            id={orbBgId}
            cx="34%"
            cy="28%"
            r="74%"
            fx="30%"
            fy="24%"
          >
            <stop offset="0%" stopColor="#FFF7ED" stopOpacity="0.34" />
            <stop offset="42%" stopColor="#C8A98E" stopOpacity="0.22" />
            <stop offset="82%" stopColor="#6D4C37" stopOpacity="0.32" />
            <stop offset="100%" stopColor="#3B2519" stopOpacity="0.46" />
          </radialGradient>

          {/* Crisp Liquid Glass specular rim */}
          <linearGradient
            id={rimGradId}
            x1="8"
            y1="4"
            x2="40"
            y2="44"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.92" />
            <stop offset="28%" stopColor="#FFF4E6" stopOpacity="0.52" />
            <stop offset="58%" stopColor="#A68265" stopOpacity="0.18" />
            <stop offset="85%" stopColor="#F5D6B2" stopOpacity="0.42" />
            <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0.68" />
          </linearGradient>

          {/* Top-hemisphere curved glass dome sheen */}
          <linearGradient
            id={domeSheenId}
            x1="24"
            y1="3"
            x2="24"
            y2="24"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.52" />
            <stop offset="55%" stopColor="#FFF7ED" stopOpacity="0.14" />
            <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0" />
          </linearGradient>

          {/* Layered pearl-glass 3D user silhouette fill */}
          <linearGradient
            id={figureGradId}
            x1="18"
            y1="12"
            x2="32"
            y2="44"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stopColor="#FFFDF9" stopOpacity="0.96" />
            <stop offset="52%" stopColor="#F5E6D3" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#D8BA9A" stopOpacity="0.86" />
          </linearGradient>

          {/* Specular edge on the user silhouette */}
          <linearGradient
            id={figureRimId}
            x1="14"
            y1="12"
            x2="34"
            y2="42"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.9" />
            <stop offset="60%" stopColor="#FFF3E0" stopOpacity="0.35" />
            <stop offset="100%" stopColor="#B89270" stopOpacity="0.25" />
          </linearGradient>

          {/* Subtle depth shadow behind silhouette inside the glass orb */}
          <filter
            id={figureShadowId}
            x="-20%"
            y="-20%"
            width="140%"
            height="140%"
          >
            <feDropShadow
              dx="0"
              dy="1.5"
              stdDeviation="1.4"
              floodColor="#241309"
              floodOpacity="0.36"
            />
          </filter>

          {/* Clip inner elements cleanly to the orb interior */}
          <clipPath id={clipOrbId}>
            <circle cx="24" cy="24" r="22" />
          </clipPath>
        </defs>

        {/* Base translucent glass sphere */}
        <circle cx="24" cy="24" r="22.5" fill={`url(#${orbBgId})`} />

        {/* Clipped interior: user silhouette + glass dome reflection */}
        <g clipPath={`url(#${clipOrbId})`}>
          {/* Refined SF-Symbols-inspired layered 3D user silhouette */}
          <g filter={`url(#${figureShadowId})`}>
            {/* Head */}
            <circle
              cx="24"
              cy="18.2"
              r="6.2"
              fill={`url(#${figureGradId})`}
              stroke={`url(#${figureRimId})`}
              strokeWidth="0.75"
            />

            {/* Shoulders / Bust */}
            <path
              d="M10.5 41.2C10.5 33.4 16.4 28.2 24 28.2C31.6 28.2 37.5 33.4 37.5 41.2C37.5 43.2 36.2 44.8 34.2 45.4C31.1 46.3 27.6 46.8 24 46.8C20.4 46.8 16.9 46.3 13.8 45.4C11.8 44.8 10.5 43.2 10.5 41.2Z"
              fill={`url(#${figureGradId})`}
              stroke={`url(#${figureRimId})`}
              strokeWidth="0.75"
            />
          </g>

          {/* Curved top-hemisphere specular glass sheen */}
          <ellipse
            cx="24"
            cy="12.5"
            rx="16.5"
            ry="9.5"
            fill={`url(#${domeSheenId})`}
          />

          {/* Subtle bottom-right warm bounce reflection */}
          <path
            d="M14 41.5C19 44.5 29 44.5 35.5 39.5"
            stroke="#FFE6C7"
            strokeOpacity="0.28"
            strokeWidth="1.2"
            strokeLinecap="round"
          />
        </g>

        {/* Crisp outer Liquid Glass specular rim */}
        <circle
          cx="24"
          cy="24"
          r="22.4"
          stroke={`url(#${rimGradId})`}
          strokeWidth="1.25"
        />
      </svg>
    </span>
  )
}
