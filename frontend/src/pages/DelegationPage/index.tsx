import { useEffect, useState, useCallback } from 'react';
import { RefreshCw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/stores/auth';
import { PageShell } from '@/components/layout/PageShell';
import { DelegationList, type DelegationRecord } from '@/pages/WalletPage/DelegationList';

export default function DelegationPage() {
  const { t } = useTranslation();
  const user = useAuthStore((s) => s.user);
  const [delegations, setDelegations] = useState<DelegationRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const load = useCallback(async () => {
    const address = user?.suiAddress;
    if (!address) return;
    setLoading(true);
    try {
      const resp = await fetch(`/api/v1/sui/delegations?owner_address=${encodeURIComponent(address)}`);
      if (resp.ok) {
        setDelegations(await resp.json());
      }
    } catch {
      // non-critical
    } finally {
      setLoading(false);
      setRefreshKey((k) => k + 1);
    }
  }, [user?.suiAddress]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <PageShell
      title={t('nav.delegations')}
      actions={
        <button
          type="button"
          onClick={load}
          disabled={loading}
          className="flex items-center gap-2 px-3 py-2 rounded-lg bg-surface-sunken dark:bg-surface-elevated hover:bg-surface-elevated dark:hover:bg-surface-hover text-sm font-medium text-foreground transition-colors"
        >
          <RefreshCw className={cn('w-4 h-4', loading && 'animate-spin')} />
          {t('common.refresh', 'Refresh')}
        </button>
      }
    >
      {user?.suiAddress ? (
        <DelegationList ownerAddress={user.suiAddress} delegations={delegations} loading={loading} refreshKey={refreshKey} />
      ) : (
        <div className="flex h-64 items-center justify-center">
          <p className="text-muted-foreground text-sm">Connect a wallet to view delegations.</p>
        </div>
      )}
    </PageShell>
  );
}
