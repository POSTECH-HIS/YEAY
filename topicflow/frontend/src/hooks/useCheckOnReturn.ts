// Runs a check now and again whenever the page comes back to the foreground or the browser goes back online
// (useActiveSession, useMobileSession: which session to show).

import { useEffect } from 'react'

export function useCheckOnReturn(check: () => Promise<void>) {
  useEffect(() => {
    void check() // eslint-disable-line react-hooks/set-state-in-effect -- fetch result, not derived state
    const onBack = () => {
      if (document.visibilityState === 'visible') void check()
    }
    document.addEventListener('visibilitychange', onBack)
    window.addEventListener('online', onBack)
    return () => {
      document.removeEventListener('visibilitychange', onBack)
      window.removeEventListener('online', onBack)
    }
  }, [check])
}
