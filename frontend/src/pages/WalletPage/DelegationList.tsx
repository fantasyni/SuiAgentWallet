import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronDown, ChevronUp, ExternalLink, Loader2, RefreshCw, Shield, Archive, AlertTriangle, CheckCircle2 } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { useNetworkStore } from '@/stores/network';
import { suiRpcCall } from '@/lib/suiNetwork';
import { useDelegationChainInteractions } from '@/hooks/useTasks';
import type { ChainInteraction } from '@/types/admin';
import type { SuiNetwork } from '@/lib/suiNetwork';
import { cn } from '@/lib/utils';

export interface DelegationRecord {
  id: string;
  delegation_object_id: string;
  network: string;
  token_type: string;
  owner_address: string;
  agent_address: string;
  max_amount_raw: number;
  initial_balance_raw: number;
  allowed_targets_json: string | null;
  expires_at_ms: number;
  label: string | null;
  tx_digest: string;
  is_revoked: boolean | null;
  is_expired: boolean | null;
  spent_amount_raw: number | null;
  current_balance_raw: number | null;
  status_checked_at: string | null;
  is_archived: boolean;
  created_at: string;
  updated_at: string;
}

function getStatusLabel(rec: DelegationRecord): { label: string; color: string } {
  if (rec.is_revoked) return { label: 'delegationRevoked', color: 'text-red-600 bg-red-100 dark:bg-red-900/20' };
  if (rec.is_expired) return { label: 'delegationExpired', color: 'text-amber-600 bg-amber-100 dark:bg-amber-900/20' };
  return { label: 'delegationActive', color: 'text-green-600 bg-green-100 dark:bg-green-900/20' };
}

function formatRaw(amount: number, decimals = 9): string {
  const whole = amount / 10 ** decimals;
  if (whole < 0.001) return whole.toFixed(decimals);
  return whole.toFixed(decimals > 6 ? 4 : 2);
}

function getTokenDecimals(tokenType: string): number {
  const t = tokenType.toLowerCase();
  if (t.includes('::sui::')) return 9;
  if (t.includes('::deep::')) return 6;
  if (t.includes('::usdc::') || t.includes('::dbusdc::')) return 6;
  return 9;
}

function getTokenSymbol(tokenType: string): string {
  const parts = tokenType.split('::');
  return parts[parts.length - 1] || '?';
}

function shortAddr(addr: string): string {
  return `${addr.slice(0, 6)}...${addr.slice(-4)}`;
}

function getExplorerUrl(network: string, digestOrId: string, type: 'tx' | 'object' = 'tx'): string {
  if (type === 'object') return `https://explorer.sui.io/object/${digestOrId}?network=${network}`;
  return `https://explorer.sui.io/txblock/${digestOrId}?network=${network}`;
}

function formatDate(tsMs: number): string {
  if (!tsMs) return '-';
  return new Date(tsMs).toLocaleDateString();
}

interface DelegationRowProps {
  delegation: DelegationRecord;
  isLast: boolean;
  refreshKey?: number;
}

/** Fetch the delegation's live on-chain balance via remaining_balance() view. */
function useOnChainBalance(
  delegationObjectId: string,
  network: SuiNetwork,
) {
  return useQuery({
    queryKey: ['delegation-balance', delegationObjectId, network],
    queryFn: async () => {
      const obj = await suiRpcCall(network, 'sui_getObject', [
        delegationObjectId,
        { showContent: true },
      ]) as { data?: { content?: { fields?: { balance?: string } } } };
      const balanceRaw = obj?.data?.content?.fields?.balance;
      return balanceRaw != null ? parseInt(String(balanceRaw), 10) : null;
    },
    enabled: !!delegationObjectId,
    staleTime: 30_000,
  });
}

function DelegationRow({ delegation: d, isLast, refreshKey = 0 }: DelegationRowProps) {
  const { t } = useTranslation();
  const network = useNetworkStore((s) => s.network) as SuiNetwork;
  const { data: interactions } = useDelegationChainInteractions(d.delegation_object_id, refreshKey);
  const { data: onChainBalance, isLoading: balanceLoading } = useOnChainBalance(d.delegation_object_id, network);
  const status = getStatusLabel(d);
  const [showHistory, setShowHistory] = useState(false);
  const hasHistory = interactions && interactions.length > 0;

  const liveBalance = onChainBalance ?? d.current_balance_raw;
  const decimals = getTokenDecimals(d.token_type);
  const symbol = getTokenSymbol(d.token_type);

  return (
    <div
      className={cn(
        'px-5 py-3.5 transition-colors hover:bg-surface-sunken/50 dark:hover:bg-surface-elevated/30',
        !isLast && 'border-b border-border-subtle',
      )}
    >
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <Shield className="w-4 h-4 text-primary-500" />
          <span className="text-sm font-medium text-foreground">
            {d.label || shortAddr(d.delegation_object_id)}
          </span>
          <span className={cn('text-xs px-1.5 py-0.5 rounded-full font-medium', status.color)}>
            {t(`wallet.${status.label}`)}
          </span>
        </div>
        <span className="text-xs text-muted-foreground text-right tabular-nums">{formatDate(d.expires_at_ms)}</span>
      </div>

      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-muted-foreground mb-2">
        <div>
          <span className="text-muted-foreground-tertiary">{t('wallet.delegationAgent')}: </span>
          <a
            href={getExplorerUrl(network, d.agent_address, 'object')}
            target="_blank"
            rel="noopener noreferrer"
            className="font-mono hover:underline"
          >
            {shortAddr(d.agent_address)}
          </a>
        </div>
        <div>
          <span className="text-muted-foreground-tertiary">{t('wallet.delegationAllowance')}: </span>
          <span className="font-mono">
            {d.spent_amount_raw != null
              ? `${formatRaw(d.max_amount_raw - d.spent_amount_raw)} / ${formatRaw(d.max_amount_raw)}`
              : formatRaw(d.max_amount_raw)}
          </span>
        </div>
        <div>
          <span className="text-muted-foreground-tertiary">ID: </span>
          <a
            href={getExplorerUrl(network, d.delegation_object_id, 'object')}
            target="_blank"
            rel="noopener noreferrer"
            className="font-mono hover:underline"
          >
            {shortAddr(d.delegation_object_id)}
          </a>
        </div>
        <div>
          <span className="text-muted-foreground-tertiary">{t('wallet.delegationCreated')}: </span>
          <span>{d.created_at ? new Date(d.created_at).toLocaleDateString() : '-'}</span>
        </div>
      </div>

      {/* Balance — live on-chain via contract's remaining_balance */}
      <div className="text-xs text-muted-foreground mb-2">
        <span className="text-muted-foreground-tertiary">{t('wallet.delegationBalance', 'Balance')}: </span>
        <span className="font-mono text-foreground">
          {liveBalance != null
            ? `${formatRaw(liveBalance, decimals)} ${symbol}`
            : `${formatRaw(d.initial_balance_raw, decimals)} ${symbol}`}
        </span>
        {balanceLoading && <Loader2 className="w-3 h-3 animate-spin ml-1 inline text-muted-foreground-tertiary" />}
      </div>

      {/* Actions row: explorer link + details toggle */}
      <div className="flex items-center gap-2">
        {d.tx_digest && (
          <a
            href={getExplorerUrl(network, d.tx_digest, 'tx')}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-xs text-primary-600 dark:text-primary-400 hover:underline"
          >
            <ExternalLink className="w-3 h-3" />
            {t('wallet.viewOnExplorer')}
          </a>
        )}
        {d.is_archived && (
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground-tertiary">
            <Archive className="w-3 h-3" />
            Archived
          </span>
        )}
        {hasHistory && (
          <button
            type="button"
            onClick={() => setShowHistory(!showHistory)}
            className="inline-flex items-center gap-1 text-xs text-primary-600 dark:text-primary-400 hover:underline ml-auto"
          >
            {showHistory
              ? t('wallet.hideHistory', 'Hide History')
              : t('wallet.showHistory', `History (${interactions!.length})`)}
            {showHistory
              ? <ChevronUp className="w-3 h-3" />
              : <ChevronDown className="w-3 h-3" />
            }
          </button>
        )}
      </div>

      {/* Chain interaction history — collapsible */}
      {showHistory && hasHistory && (
        <div className="mt-2">
          <div className="space-y-1.5">
            {interactions!.map((ci) => (
              <div
                key={ci.id}
                className={cn(
                  'text-xs rounded px-2.5 py-2 break-all',
                  ci.tx_digest && !ci.chain_error
                    ? 'bg-green-50 dark:bg-green-950/20 text-green-700 dark:text-green-400'
                    : 'bg-red-50 dark:bg-red-950/20 text-red-600 dark:text-red-400',
                )}
              >
                <div className="flex items-center gap-1.5 mb-0.5">
                  {ci.tx_digest && !ci.chain_error ? (
                    <CheckCircle2 className="w-3 h-3 flex-shrink-0" />
                  ) : (
                    <AlertTriangle className="w-3 h-3 flex-shrink-0" />
                  )}
                  <span className="font-medium">{ci.tool_name}</span>
                  <span className="ml-auto tabular-nums opacity-70 flex-shrink-0">
                    {new Date(ci.created_at).toLocaleString()}
                  </span>
                </div>
                {ci.tx_digest && (
                  <a
                    href={getExplorerUrl(network, ci.tx_digest, 'tx')}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-0.5 font-mono text-primary-600 dark:text-primary-400 hover:underline"
                  >
                    {ci.tx_digest}
                    <ExternalLink className="w-2.5 h-2.5 flex-shrink-0" />
                  </a>
                )}
                {ci.chain_error && (
                  <p className="mt-0.5">{ci.chain_error}</p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

export function DelegationList({ delegations, loading, refreshKey = 0 }: { ownerAddress: string; delegations: DelegationRecord[]; loading: boolean; refreshKey?: number }) {
  const { t } = useTranslation();

  return (
    <div>
      {loading ? (
        <div className="rounded-xl border border-border-subtle bg-surface-sunken/50 dark:bg-surface-elevated/30 px-4 py-8 text-center">
          <RefreshCw className="w-8 h-8 mx-auto text-muted-foreground-tertiary mb-2 animate-spin" />
          <p className="text-sm text-muted-foreground">{t('wallet.delegationLoading')}</p>
        </div>
      ) : delegations.length === 0 ? (
        <div className="rounded-xl border border-border-subtle bg-surface-sunken/50 dark:bg-surface-elevated/30 px-4 py-8 text-center">
          <Shield className="w-10 h-10 mx-auto text-muted-foreground-tertiary mb-3" />
          <p className="text-sm text-muted-foreground">{t('wallet.noDelegations')}</p>
        </div>
      ) : (
        <div className="rounded-xl border border-border-subtle bg-surface dark:bg-surface-elevated/10 overflow-hidden">
          {delegations.map((d, i) => (
            <DelegationRow
              key={d.id}
              delegation={d}
              isLast={i === delegations.length - 1}
              refreshKey={refreshKey}
            />
          ))}
        </div>
      )}
    </div>
  );
}
