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

      // Strong convex refraction along the curved bezel, gentle dome in center
      const t = Math.max(0, Math.min(1, 1 - distFromEdge / bezel))
      const bezelCurve = t * t * (3 - 2 * t)
      const centerX = (px / halfW) * 0.14
      const centerY = (py / halfH) * 0.14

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
  refractionScale = 44,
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
      className={`relative isolate overflow-hidden transition-transform duration-300 ease-out hover:-translate-y-0.5 ${className}`}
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

      {/* Layer 1: Cross-browser crystal-clear optical base (low blur, high saturation) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit]"
        style={{
          backdropFilter: isDark
            ? 'blur(2.5px) saturate(190%) brightness(0.95)'
            : 'blur(2.5px) saturate(195%) brightness(1.04)',
          WebkitBackdropFilter: isDark
            ? 'blur(2.5px) saturate(190%) brightness(0.95)'
            : 'blur(2.5px) saturate(195%) brightness(1.04)',
        }}
      />

      {/* Layer 2: Chromium SVG refraction backdrop (visibly bends background light & edges) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit]"
        style={{
          backdropFilter: `url(#${filterId}) blur(1.5px) saturate(195%)`,
        }}
      />

      {/* Layer 3: Ultra-clear liquid glass body tint & depth shadow (no milky frost) */}
      <div
        aria-hidden="true"
        className={`pointer-events-none absolute inset-0 rounded-[inherit] transition-colors duration-300 ${
          isDark
            ? 'bg-gradient-to-br from-white/[0.08] via-black/[0.12] to-black/[0.22]'
            : 'bg-gradient-to-br from-white/[0.12] via-white/[0.03] to-transparent'
        }`}
        style={{
          boxShadow: isDark
            ? '0 24px 48px -12px rgba(0, 0, 0, 0.58), inset 0 1px 1px 0 rgba(255, 255, 255, 0.36), inset 0 -1px 2px 0 rgba(0, 0, 0, 0.42)'
            : '0 22px 44px -12px rgba(34, 20, 12, 0.28), inset 0 1px 1px 0 rgba(255, 255, 255, 0.78), inset 0 -1px 2px 0 rgba(40, 22, 12, 0.12)',
        }}
      />

      {/* Layer 4: Crisp 1px chromatic dispersion specular rim */}
      <div
        ref={rimRef}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit] p-[1px] transition-opacity duration-300"
        style={{
          background: isDark
            ? 'conic-gradient(from 135deg at var(--lg-x, 28%) var(--lg-y, 18%), rgba(255,255,255,0.62) 0deg, rgba(115,205,255,0.44) 70deg, rgba(255,255,255,0.12) 150deg, rgba(255,180,120,0.40) 235deg, rgba(190,155,255,0.34) 300deg, rgba(255,255,255,0.62) 360deg)'
            : 'conic-gradient(from 135deg at var(--lg-x, 28%) var(--lg-y, 18%), rgba(255,255,255,0.95) 0deg, rgba(135,215,255,0.58) 70deg, rgba(255,255,255,0.24) 150deg, rgba(255,195,140,0.58) 235deg, rgba(215,180,255,0.46) 300deg, rgba(255,255,255,0.95) 360deg)',
          WebkitMask:
            'linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)',
          WebkitMaskComposite: 'xor',
          mask: 'linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)',
          maskComposite: 'exclude',
        }}
      />

      {/* Layer 5: Pointer-reactive specular reflection & caustic sheen */}
      <div
        ref={specularRef}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit] transition-opacity duration-300"
        style={{
          background: isDark
            ? 'radial-gradient(240px circle at var(--lg-x, 28%) var(--lg-y, 18%), rgba(255, 255, 255, calc(0.10 + 0.12 * var(--lg-active, 0))), rgba(160, 215, 255, calc(0.03 + 0.04 * var(--lg-active, 0))) 42%, transparent 72%)'
            : 'radial-gradient(240px circle at var(--lg-x, 28%) var(--lg-y, 18%), rgba(255, 255, 255, calc(0.24 + 0.24 * var(--lg-active, 0))), rgba(255, 240, 220, calc(0.06 + 0.08 * var(--lg-active, 0))) 42%, transparent 72%)',
          mixBlendMode: 'screen',
        }}
      />

      {/* Content */}
      <div className="relative z-10">{children}</div>
    </Component>
  )
}
