const STORAGE_KEY = 'suiagent-machine-fingerprint-v1';

/**
 * Stable per-browser identifier.
 */
export function getMachineFingerprint(): string {
  if (typeof window !== 'undefined') {
    try {
      const fromSession = sessionStorage.getItem('suiagent-machine-fingerprint-resolved');
      if (fromSession && fromSession.length >= 8) {
        return fromSession;
      }
    } catch {
      /* ignore */
    }
  }
  try {
    let v = localStorage.getItem(STORAGE_KEY);
    if (!v || v.length < 8) {
      v = crypto.randomUUID();
      localStorage.setItem(STORAGE_KEY, v);
    }
    return v;
  } catch {
    return `web-${Math.random().toString(36).slice(2, 18)}`;
  }
}
