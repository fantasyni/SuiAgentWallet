import { useAuthStore } from '@/stores/auth';

export function useAuthReady(): boolean {
  return !useAuthStore((s) => s.isHydratingAuth);
}
