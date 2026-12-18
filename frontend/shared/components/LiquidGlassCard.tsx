'use client'

import React, { useEffect, useId, useRef, useState } from 'react'
import { useTheme } from 'next-themes'

export interface LiquidGlassCardProps {
  children: React.ReactNode
  className?: string
  as?: 'div' | 'section' | 'article' | 'nav'
  borderRadius?: number
  refractionScale?: number
  ariaLabel?: string
}

/**
 * Generates a smooth rounded-rectangle SDF normal displacement map on an
 * offscreen canvas so SVG feDisplacementMap bends background pixels along
 * the curved glass bezel like Apple's Liquid Glass.
 */
function generateSquircleDisplacementMap(
  width: number,
  height: number,
  radius: number
): string {
  if (typeof document === 'undefined' || width <= 0 || height <= 0) return ''

  const maxDim = 220
  const scale = Math.min(1, maxDim / Math.max(width, height))
  const w = Math.max(32, Math.round(width * scale))
  const h = Math.max(32, Math.round(height * scale))
  const r = Math.min(radius * scale, Math.min(w, h) * 0.45)

  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')
  if (!ctx) return ''

  const imgData = ctx.createImageData(w, h)
  const data = imgData.data

  const halfW = w / 2
  const halfH = h / 2
  const innerW = Math.max(1, halfW - r)
  const innerH = Math.max(1, halfH - r)
  const bezel = Math.max(12, Math.min(w, h) * 0.28)

  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const px = x + 0.5 - halfW
      const py = y + 0.5 - halfH

      const qx = Math.abs(px) - innerW
      const qy = Math.abs(py) - innerH

      const outX = Math.max(qx, 0)
      const outY = Math.max(qy, 0)
      const outLen = Math.hypot(outX, outY)
      const inDist = Math.min(Math.max(qx, qy), 0)
      const sd = outLen + inDist - r // <= 0 inside rounded rect

      // Distance inward from edge
      const distFromEdge = Math.max(0, -sd)

      let nx = 0
      let ny = 0
      if (outLen > 0.0001) {
        nx = (outX / outLen) * Math.sign(px || 1)
        ny = (outY / outLen) * Math.sign(py || 1)
      } else if (qx > qy) {
        nx = Math.sign(px || 1)
        ny = 0
      } else {
        nx = 0
        ny = Math.sign(py || 1)
      }

      // Strong convex optical lens along the curved bezel, smooth dome across center
      const t = Math.max(0, Math.min(1, 1 - distFromEdge / bezel))
      const bezelCurve = Math.pow(t, 1.35)
      const centerX = (px / halfW) * 0.24
      const centerY = (py / halfH) * 0.24

      const dispX = nx * bezelCurve * 1.0 + centerX
      const dispY = ny * bezelCurve * 1.0 + centerY

      const idx = (y * w + x) * 4
      data[idx] = Math.max(0, Math.min(255, Math.round(128 + dispX * 124)))
      data[idx + 1] = Math.max(0, Math.min(255, Math.round(128 + dispY * 124)))
      data[idx + 2] = 128
      data[idx + 3] = 255
    }
  }

  ctx.putImageData(imgData, 0, 0)
  return canvas.toDataURL('image/png')
}

export default function LiquidGlassCard({
  children,
  className = '',
  as: Component = 'section',
  borderRadius = 26,
  refractionScale = 62,
  ariaLabel,
}: LiquidGlassCardProps) {
  const rawId = useId()
  const filterId = `liquid-glass-${rawId.replace(/[^a-zA-Z0-9_-]/g, '')}`

  const containerRef = useRef<HTMLDivElement>(null)
  const specularRef = useRef<HTMLDivElement>(null)
  const rimRef = useRef<HTMLDivElement>(null)
  const pointLightRef = useRef<SVGFEPointLightElement>(null)

  const { resolvedTheme } = useTheme()
  const [mounted, setMounted] = useState(false)
  const [size, setSize] = useState<{ w: number; h: number }>({ w: 360, h: 200 })
  const [displacementMapUrl, setDisplacementMapUrl] = useState<string>('')

  useEffect(() => {
    setMounted(true)
  }, [])

  // Track element dimensions and regenerate the squircle lens displacement map
  useEffect(() => {
    const el = containerRef.current
    if (!el) return

    const updateSize = () => {
      const rect = el.getBoundingClientRect()
      const w = Math.round(rect.width)
      const h = Math.round(rect.height)
      if (w > 0 && h > 0) {
        setSize((prev) => (prev.w === w && prev.h === h ? prev : { w, h }))
      }
    }

    updateSize()

    if (typeof ResizeObserver !== 'undefined') {
      const ro = new ResizeObserver(updateSize)
      ro.observe(el)
      return () => ro.disconnect()
    }
  }, [])

  useEffect(() => {
    if (size.w <= 0 || size.h <= 0) return
    const url = generateSquircleDisplacementMap(size.w, size.h, borderRadius)
    if (url) setDisplacementMapUrl(url)
  }, [size.w, size.h, borderRadius])

  // Pointer-reactive specular reflection & SVG fePointLight tracking (no React re-renders)
  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = containerRef.current
    if (!el) return
    const rect = el.getBoundingClientRect()
    const x = e.clientX - rect.left
    const y = e.clientY - rect.top
    const pctX = Math.max(0, Math.min(100, (x / rect.width) * 100))
    const pctY = Math.max(0, Math.min(100, (y / rect.height) * 100))

    if (specularRef.current) {
      specularRef.current.style.setProperty('--lg-x', `${pctX.toFixed(1)}%`)
      specularRef.current.style.setProperty('--lg-y', `${pctY.toFixed(1)}%`)
      specularRef.current.style.setProperty('--lg-active', '1')
    }
    if (rimRef.current) {
      rimRef.current.style.setProperty('--lg-x', `${pctX.toFixed(1)}%`)
      rimRef.current.style.setProperty('--lg-y', `${pctY.toFixed(1)}%`)
    }
    if (pointLightRef.current) {
      pointLightRef.current.setAttribute('x', String(Math.round(x)))
      pointLightRef.current.setAttribute('y', String(Math.round(y)))
    }
  }

  const handlePointerLeave = () => {
    if (specularRef.current) {
      specularRef.current.style.setProperty('--lg-x', '28%')
      specularRef.current.style.setProperty('--lg-y', '18%')
      specularRef.current.style.setProperty('--lg-active', '0')
    }
    if (rimRef.current) {
      rimRef.current.style.setProperty('--lg-x', '28%')
      rimRef.current.style.setProperty('--lg-y', '18%')
    }
    if (pointLightRef.current) {
      pointLightRef.current.setAttribute('x', String(Math.round(size.w * 0.28)))
      pointLightRef.current.setAttribute('y', String(Math.round(size.h * 0.18)))
    }
  }

  const isDark = mounted && resolvedTheme === 'dark'

  return (
    <Component
      ref={containerRef as React.RefObject<never>}
      aria-label={ariaLabel}
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
      style={{ borderRadius: `${borderRadius}px` }}
      className={`relative isolate overflow-hidden ${className}`}
    >
      {/* Hidden SVG Optical Refraction & Specular Lighting Filter */}
      <svg
        aria-hidden="true"
        className="pointer-events-none fixed w-0 h-0 overflow-hidden"
        width="0"
        height="0"
      >
        <defs>
          <filter
            id={filterId}
            x="-12%"
            y="-12%"
            width="124%"
            height="124%"
            colorInterpolationFilters="sRGB"
          >
            {displacementMapUrl ? (
              <>
                <feImage
                  href={displacementMapUrl}
                  x="0"
                  y="0"
                  width={size.w}
                  height={size.h}
                  preserveAspectRatio="none"
                  result="squircleMap"
                />
                <feTurbulence
                  type="fractalNoise"
                  baseFrequency="0.011 0.011"
                  numOctaves="2"
                  seed="7"
                  result="liquidRipple"
                />
                <feBlend
                  in="squircleMap"
                  in2="liquidRipple"
                  mode="soft-light"
                  result="combinedMap"
                />
                <feDisplacementMap
                  in="SourceGraphic"
                  in2="combinedMap"
                  scale={refractionScale}
                  xChannelSelector="R"
                  yChannelSelector="G"
                  result="refracted"
                />
              </>
            ) : (
              <>
                <feTurbulence
                  type="fractalNoise"
                  baseFrequency="0.014 0.014"
                  numOctaves="2"
                  seed="7"
                  result="noise"
                />
                <feGaussianBlur in="noise" stdDeviation="4" result="smoothNoise" />
                <feDisplacementMap
                  in="SourceGraphic"
                  in2="smoothNoise"
                  scale={Math.round(refractionScale * 0.75)}
                  xChannelSelector="R"
                  yChannelSelector="G"
                  result="refracted"
                />
              </>
            )}

            <feSpecularLighting
              in="refracted"
              surfaceScale="2.6"
              specularConstant={isDark ? '0.65' : '0.85'}
              specularExponent="26"
              lightingColor="#ffffff"
              result="specularLight"
            >
              <fePointLight
                ref={pointLightRef}
                x={Math.round(size.w * 0.28)}
                y={Math.round(size.h * 0.18)}
                z={150}
              />
            </feSpecularLighting>
            <feComposite
              in="specularLight"
              in2="SourceGraphic"
              operator="in"
              result="clippedSpec"
            />
            <feComposite
              in="refracted"
              in2="clippedSpec"
              operator="arithmetic"
              k1="0"
              k2="1"
              k3="0.16"
              k4="0"
              result="finalGlass"
            />
          </filter>
        </defs>
      </svg>

      {/* Layer 1: Cross-browser crystal-clear optical base (zero frost) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit]"
        style={{
          backdropFilter: isDark
            ? 'saturate(155%) contrast(1.04) brightness(0.96)'
            : 'saturate(160%) contrast(1.03) brightness(1.04)',
          WebkitBackdropFilter: isDark
            ? 'saturate(155%) contrast(1.04) brightness(0.96)'
            : 'saturate(160%) contrast(1.03) brightness(1.04)',
        }}
      />

      {/* Layer 2: Chromium SVG refraction backdrop (visibly bends background light & edges at all times) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit]"
        style={{
          backdropFilter: `url(#${filterId}) saturate(165%)`,
          WebkitBackdropFilter: `url(#${filterId}) saturate(165%)`,
        }}
      />

      {/* Layer 3: Ultra-clear liquid glass body tint & depth shadow (zero milky frost) */}
      <div
        aria-hidden="true"
        className={`pointer-events-none absolute inset-0 rounded-[inherit] transition-colors duration-300 ${
          isDark
            ? 'bg-gradient-to-br from-white/[0.04] via-transparent to-black/[0.14]'
            : 'bg-gradient-to-br from-white/[0.07] via-transparent to-white/[0.02]'
        }`}
        style={{
          boxShadow: isDark
            ? '0 26px 52px -12px rgba(0, 0, 0, 0.56), inset 0 1.5px 1.5px 0 rgba(255, 255, 255, 0.44), inset 0 -1.5px 3px 0 rgba(0, 0, 0, 0.42)'
            : '0 24px 48px -12px rgba(34, 20, 12, 0.24), inset 0 1.5px 1.5px 0 rgba(255, 255, 255, 0.85), inset 0 -1.5px 3px 0 rgba(40, 22, 12, 0.14)',
        }}
      />

      {/* Layer 4: Crisp 1.5px chromatic dispersion specular rim (always-on optical edge) */}
      <div
        ref={rimRef}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit] p-[1.5px]"
        style={{
          background: isDark
            ? 'conic-gradient(from 135deg at 22% 16%, rgba(255,255,255,0.68) 0deg, rgba(115,205,255,0.48) 70deg, rgba(255,255,255,0.14) 150deg, rgba(255,180,120,0.44) 235deg, rgba(190,155,255,0.36) 300deg, rgba(255,255,255,0.68) 360deg)'
            : 'conic-gradient(from 135deg at 22% 16%, rgba(255,255,255,0.96) 0deg, rgba(135,215,255,0.62) 70deg, rgba(255,255,255,0.28) 150deg, rgba(255,195,140,0.62) 235deg, rgba(215,180,255,0.48) 300deg, rgba(255,255,255,0.96) 360deg)',
          WebkitMask:
            'linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)',
          WebkitMaskComposite: 'xor',
          mask: 'linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)',
          maskComposite: 'exclude',
        }}
      />

      {/* Layer 5: Fixed natural ambient caustic sheen (no hover light pop) */}
      <div
        ref={specularRef}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit]"
        style={{
          background: isDark
            ? 'linear-gradient(135deg, rgba(255,255,255,0.14) 0%, rgba(160,215,255,0.04) 28%, transparent 54%, rgba(255,255,255,0.06) 100%)'
            : 'linear-gradient(135deg, rgba(255,255,255,0.26) 0%, rgba(255,245,230,0.08) 28%, transparent 54%, rgba(255,255,255,0.12) 100%)',
          mixBlendMode: 'screen',
        }}
      />

      {/* Content */}
      <div className="relative z-10">{children}</div>
    </Component>
  )
}
