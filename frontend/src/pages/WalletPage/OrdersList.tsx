import { useEffect, useState, useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import { ExternalLink, RefreshCw, ListOrdered, CheckCircle2, AlertTriangle, Clock } from 'lucide-react';
import { useNetworkStore } from '@/stores/network';
import { useDelegationChainInteractions } from '@/hooks/useTasks';
import type { ChainInteraction } from '@/types/admin';
import { cn } from '@/lib/utils';
import type { SuiNetwork } from '@/lib/suiNetwork';

// ── Types ──

interface DelegationRecord {
  id: string;
  delegation_object_id: string;
  token_type: string;
  label: string | null;
  is_revoked: boolean | null;
  is_expired: boolean | null;
}

interface OrderRow {
  delegationLabel: string;
  delegationObjectId: string;
  tokenType: string;
  interaction: ChainInteraction;
}

// ── Helpers ──

function shortAddr(addr: string): string {
  return `${addr.slice(0, 6)}...${addr.slice(-4)}`;
}

function getExplorerUrl(network: string, digest: string): string {
  return `https://explorer.sui.io/txblock/${digest}?network=${network}`;
}

function shortTokenType(t: string): string {
  const parts = t.split('::');
  return parts[parts.length - 1] || t;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString();
}

// ── Sub-component per delegation ──

interface DelegationOrdersProps {
  delegation: DelegationRecord;
}

function DelegationOrders({ delegation: d }: DelegationOrdersProps) {
  const { t } = useTranslation();
  const network = useNetworkStore((s) => s.network) as SuiNetwork;
  const { data: interactions } = useDelegationChainInteractions(d.delegation_object_id);

  if (!interactions || interactions.length === 0) return null;

  return (
    <div className="mb-4">
      <div className="flex items-center gap-2 mb-2">
        <span className="text-sm font-medium text-foreground">
          {d.label || shortAddr(d.delegation_object_id)}
        </span>
        <span className="text-xs text-muted-foreground">
          {shortTokenType(d.token_type)}
        </span>
      </div>
      <div className="rounded-lg border border-border overflow-hidden">
        {interactions.map((ci) => (
          <div
            key={ci.id}
            className={cn(
              'flex items-center gap-3 px-3 py-2.5 text-xs',
              ci.tx_digest && !ci.chain_error
                ? 'hover:bg-green-50/50 dark:hover:bg-green-950/10'
                : 'hover:bg-red-50/50 dark:hover:bg-red-950/10',
            )}
          >
            {/* Status icon */}
            {ci.tx_digest && !ci.chain_error ? (
              <CheckCircle2 className="w-3.5 h-3.5 text-green-500 flex-shrink-0" />
            ) : (
              <AlertTriangle className="w-3.5 h-3.5 text-red-500 flex-shrink-0" />
            )}

            {/* Tool name */}
            <span className="font-medium text-foreground min-w-[120px]">
              {ci.tool_name}
            </span>

            {/* TX digest or error */}
            <div className="flex-1 min-w-0">
              {ci.tx_digest && !ci.chain_error ? (
                <a
                  href={getExplorerUrl(network, ci.tx_digest)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 font-mono text-primary-600 dark:text-primary-400 hover:underline"
                >
                  {ci.tx_digest.slice(0, 10)}...{ci.tx_digest.slice(-6)}
                  <ExternalLink className="w-3 h-3" />
                </a>
              ) : ci.chain_error ? (
                <span className="text-red-600 dark:text-red-400 truncate block">
                  {ci.chain_error}
                </span>
              ) : null}
            </div>

            {/* Time */}
            <span className="text-muted-foreground tabular-nums flex-shrink-0">
              {ci.created_at ? formatTime(ci.created_at) : ''}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── Main component ──

export function OrdersList() {
  const { t } = useTranslation();
  const [delegations, setDelegations] = useState<DelegationRecord[]>([]);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const resp = await fetch('/api/v1/sui/delegations');
      if (resp.ok) {
        const data = await resp.json();
        setDelegations(data as DelegationRecord[]);
      }
    } catch {
      // non-critical
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="mt-8">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <ListOrdered className="w-4 h-4 text-primary-500" />
          <h2 className="text-sm font-semibold text-foreground">
            {t('wallet.orders', 'Orders')}
          </h2>
        </div>
        <button
          type="button"
          onClick={load}
          disabled={loading}
          className="p-1.5 rounded-lg hover:bg-surface-sunken dark:hover:bg-surface-elevated transition-colors text-muted-foreground"
        >
          <RefreshCw className={cn('w-4 h-4', loading && 'animate-spin')} />
        </button>
      </div>

      {loading ? (
        <div className="rounded-xl border border-border-subtle bg-surface-sunken/50 dark:bg-surface-elevated/30 px-4 py-8 text-center">
          <RefreshCw className="w-8 h-8 mx-auto text-muted-foreground-tertiary mb-2 animate-spin" />
          <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
        </div>
      ) : delegations.length === 0 ? (
        <div className="rounded-xl border border-border-subtle bg-surface-sunken/50 dark:bg-surface-elevated/30 px-4 py-8 text-center">
          <ListOrdered className="w-10 h-10 mx-auto text-muted-foreground-tertiary mb-3" />
          <p className="text-sm text-muted-foreground">
            {t('wallet.noOrders', 'No orders yet. Create a delegation and place orders to see them here.')}
          </p>
        </div>
      ) : (
        <div>
          {delegations.map((d) => (
            <DelegationOrders key={d.id} delegation={d} />
          ))}
        </div>
      )}
    </div>
  );
}
