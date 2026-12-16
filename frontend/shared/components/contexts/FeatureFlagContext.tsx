'use client'
import React, { createContext, useContext, useEffect, useState } from 'react'
import { fetchWithFailover } from '@/core/api'
import { fetchWithSWR, getCached } from '@/core/moduleCache'
import { useAuth } from './AuthContext'

const FEATURE_FLAGS_CACHE_KEY = 'features:my-flags'
const FEATURE_FLAGS_TTL_MS = 30_000

interface FeatureFlagContextType {
  features: string[]
  hasFeature: (featureName: string) => boolean
  loading: boolean
}

const FeatureFlagContext = createContext<FeatureFlagContextType>({
  features: [],
  hasFeature: () => false,
  loading: true
})

export function FeatureFlagProvider({ children }: { children: React.ReactNode }) {
  const [features, setFeatures] = useState<string[]>([])
  const [loading, setLoading] = useState(true)
  const { token, loading: authLoading } = useAuth()

  useEffect(() => {
    if (authLoading) return
    if (!token) {
      setFeatures([])
      setLoading(false)
      return
    }

    let cancelled = false
    const cached = getCached<string[]>(FEATURE_FLAGS_CACHE_KEY, FEATURE_FLAGS_TTL_MS)
    if (cached !== null) {
      setFeatures(cached)
      setLoading(false)
    }

    const fetchFeatures = async () => {
      try {
        const nextFeatures = await fetchWithSWR<string[]>(
          FEATURE_FLAGS_CACHE_KEY,
          async () => {
            const res = await fetchWithFailover('/api/features/my-flags', {
              headers: { Authorization: `Bearer ${token}` }
            })
            if (!res || !res.ok) {
              throw new Error('Failed to fetch feature flags')
            }
            const data = await res.json()
            return data.features || []
          },
          FEATURE_FLAGS_TTL_MS,
          cached !== null ? { forceRefresh: true } : undefined
        )
        if (!cancelled) {
          setFeatures(nextFeatures)
        }
      } catch (err) {
        console.warn("Feature flags unavailable:", err)
        if (!cancelled && cached === null) {
          setFeatures([])
        }
      } finally {
        if (!cancelled) {
          setLoading(false)
        }
      }
    }
    void fetchFeatures()

    return () => {
      cancelled = true
    }
  }, [token, authLoading])

  const hasFeature = (featureName: string) => features.includes(featureName)

  return (
    <FeatureFlagContext.Provider value={{ features, hasFeature, loading }}>
      {children}
    </FeatureFlagContext.Provider>
  )
}

export const useFeatureFlags = () => useContext(FeatureFlagContext)
