/**
 * Typed in-memory + sessionStorage Stale-While-Revalidate (SWR) cache
 * with explicit TTLs and in-flight request deduplication.
 */

const STORAGE_PREFIX = 'mythri:mc:'
export const DEFAULT_TTL_MS = 30_000

interface CacheEntry<T> {
  data: T
  timestamp: number
}

export interface FetchSWROptions<T> {
  /** Called when a background revalidation completes with fresh data. */
  onUpdate?: (data: T) => void
  /** Bypass fresh cache check and force a network fetch (still deduplicated). */
  forceRefresh?: boolean
}

const memoryCache = new Map<string, CacheEntry<unknown>>()
const inFlightRequests = new Map<string, Promise<unknown>>()

function getStorageKey(key: string): string {
  return `${STORAGE_PREFIX}${key}`
}

function readRawEntry<T>(key: string): CacheEntry<T> | null {
  const memEntry = memoryCache.get(key) as CacheEntry<T> | undefined
  if (memEntry !== undefined) {
    return memEntry
  }

  if (typeof window === 'undefined') {
    return null
  }

  try {
    const raw = window.sessionStorage.getItem(getStorageKey(key))
    if (!raw) return null
    const parsed = JSON.parse(raw) as CacheEntry<T>
    if (
      parsed &&
      typeof parsed === 'object' &&
      typeof parsed.timestamp === 'number' &&
      'data' in parsed
    ) {
      memoryCache.set(key, parsed as CacheEntry<unknown>)
      return parsed
    }
  } catch {
    // Ignore storage read / JSON parse errors
  }

  return null
}

/**
 * Retrieve a cached value if it exists and has not exceeded `ttlMs`.
 * Returns `null` if missing or expired.
 */
export function getCached<T>(key: string, ttlMs: number = DEFAULT_TTL_MS): T | null {
  const entry = readRawEntry<T>(key)
  if (!entry) return null

  if (ttlMs <= 0 || Date.now() - entry.timestamp > ttlMs) {
    return null
  }

  return entry.data
}

/**
 * Store a value in both in-memory cache and sessionStorage with the current timestamp.
 */
export function setCached<T>(key: string, data: T): void {
  const entry: CacheEntry<T> = {
    data,
    timestamp: Date.now(),
  }

  memoryCache.set(key, entry as CacheEntry<unknown>)

  if (typeof window === 'undefined') return

  try {
    window.sessionStorage.setItem(getStorageKey(key), JSON.stringify(entry))
  } catch {
    // Ignore storage quota / private mode errors
  }
}

/**
 * Remove a single key from in-memory cache, sessionStorage, and in-flight tracking.
 */
export function invalidateCached(key: string): void {
  memoryCache.delete(key)
  inFlightRequests.delete(key)

  if (typeof window === 'undefined') return

  try {
    window.sessionStorage.removeItem(getStorageKey(key))
  } catch {
    // Ignore storage errors
  }
}

/**
 * Clear all module cache entries from memory, in-flight tracking, and sessionStorage.
 */
export function clearModuleCache(): void {
  memoryCache.clear()
  inFlightRequests.clear()

  if (typeof window === 'undefined') return

  try {
    const keysToRemove: string[] = []
    for (let i = 0; i < window.sessionStorage.length; i++) {
      const storageKey = window.sessionStorage.key(i)
      if (storageKey && storageKey.startsWith(STORAGE_PREFIX)) {
        keysToRemove.push(storageKey)
      }
    }
    for (const storageKey of keysToRemove) {
      window.sessionStorage.removeItem(storageKey)
    }
  } catch {
    // Ignore storage errors
  }
}

function runDeduplicatedFetch<T>(
  key: string,
  fetcher: () => Promise<T>,
  onUpdate?: (data: T) => void
): Promise<T> {
  const existing = inFlightRequests.get(key) as Promise<T> | undefined
  if (existing) {
    return existing
  }

  const promise = fetcher()
    .then((data) => {
      setCached(key, data)
      if (onUpdate) {
        onUpdate(data)
      }
      return data
    })
    .finally(() => {
      inFlightRequests.delete(key)
    })

  inFlightRequests.set(key, promise as Promise<unknown>)
  return promise
}

/**
 * Fetch data using Stale-While-Revalidate semantics with in-flight request deduplication.
 *
 * - If a fresh entry exists (within `ttlMs`) and `forceRefresh` is not set, returns it immediately.
 * - If a stale entry exists and `options.onUpdate` is provided, returns the stale data immediately
 *   and triggers a deduplicated background refresh that invokes `options.onUpdate` on completion.
 * - Otherwise awaits the deduplicated `fetcher()` promise and caches the result.
 */
export async function fetchWithSWR<T>(
  key: string,
  fetcher: () => Promise<T>,
  ttlMs: number = DEFAULT_TTL_MS,
  options?: FetchSWROptions<T>
): Promise<T> {
  if (!options?.forceRefresh) {
    const fresh = getCached<T>(key, ttlMs)
    if (fresh !== null) {
      return fresh
    }

    if (options?.onUpdate) {
      const staleEntry = readRawEntry<T>(key)
      if (staleEntry !== null) {
        void runDeduplicatedFetch(key, fetcher, options.onUpdate).catch(() => {})
        return staleEntry.data
      }
    }
  }

  return runDeduplicatedFetch(key, fetcher, options?.onUpdate)
}
