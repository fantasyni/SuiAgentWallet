import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Activity, TrendingUp, BarChart3,
  ExternalLink,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { suiRpcCall } from '@/lib/suiNetwork';
import { useNetworkStore } from '@/stores/network';
import type { SuiNetwork } from '@/lib/suiNetwork';
import { PageLoader } from '@/components/common/PageLoader';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface TradeRecord {
  object_id: string;
  delegation_id: string;
  amount: number;
  target: string;
  timestamp_ms: number;
}

interface AgentActivityPanelProps {
  ownerAddress: string;
  delegationId?: string;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatUsdc(mist: number): string {
  return (mist / 1_000_000).toFixed(2);
}

function getRelativeTime(tsMs: number): string {
  const now = Date.now();
  const diff = now - tsMs;
  if (diff < 0) return 'future';
  const sec = Math.floor(diff / 1000);
  if (sec < 60) return `${sec}s ago`;
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const d = Math.floor(hr / 24);
  return `${d}d ago`;
}

function getExplorerUrlObject(network: SuiNetwork, objectId: string): string {
  return `https://explorer.sui.io/object/${objectId}?network=${network}`;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function AgentActivityPanel({ ownerAddress, delegationId }: AgentActivityPanelProps) {
  const { t } = useTranslation();
  const network = useNetworkStore((s) => s.network);

  const [trades, setTrades] = useState<TradeRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!ownerAddress) return;
    setLoading(true);
    setError(null);

    async function load() {
      try {
        // Query TradeRecord objects owned by the address
        const result = await suiRpcCall(network, 'suix_getOwnedObjects', [
          ownerAddress,
          {
            filter: { MatchNone: [{ StructType: '0x2::coin::Coin' }] },
            options: { showType: true, showContent: true },
          },
          null, // cursor
          50,   // limit
        ]) as { data?: Array<{
          data?: {
            objectId?: string;
            type?: string;
            content?: {
              fields?: {
                delegation_id?: string;
                amount?: string;
                target?: string;
                timestamp_ms?: string;
              };
            };
          };
        }> };

        const rawObjects = result?.data ?? [];

        // Filter TradeRecord objects
        const tradeRecords: TradeRecord[] = [];
        for (const obj of rawObjects) {
          const objType = obj.data?.type ?? '';
          const fields = obj.data?.content?.fields ?? {};

          if (!objType.toLowerCase().includes('trade_record')) continue;

          const recDelegationId = fields.delegation_id ?? '';
          if (delegationId && recDelegationId !== delegationId) continue;

          tradeRecords.push({
            object_id: obj.data?.objectId ?? '',
            delegation_id: String(recDelegationId),
            amount: Number(fields.amount ?? 0),
            target: String(fields.target ?? ''),
            timestamp_ms: Number(fields.timestamp_ms ?? 0),
          });
        }

        tradeRecords.sort((a, b) => b.timestamp_ms - a.timestamp_ms);
        setTrades(tradeRecords);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setLoading(false);
      }
    }

    load();
  }, [ownerAddress, delegationId, network]);

  // Stats
  const totalTrades = trades.length;
  const totalAmount = trades.reduce((sum, t) => sum + t.amount, 0);

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-center gap-2">
        <BarChart3 className="w-5 h-5 text-primary-500" />
        <h2 className="text-sm font-semibold text-foreground">
          {t('wallet.agentActivity', 'Agent Activity')}
        </h2>
      </div>

      {loading ? (
        <div className="flex justify-center py-8">
          <PageLoader size="sm" />
        </div>
      ) : error ? (
        <div className="rounded-lg border border-border-subtle bg-surface-sunken/50 dark:bg-surface-elevated/30 px-4 py-8 text-center">
          <Activity className="w-8 h-8 mx-auto text-muted-foreground-tertiary mb-2" />
          <p className="text-sm text-muted-foreground">{error}</p>
        </div>
      ) : totalTrades === 0 ? (
        <div className="rounded-lg border border-border-subtle bg-surface-sunken/50 dark:bg-surface-elevated/30 px-4 py-8 text-center">
          <Activity className="w-8 h-8 mx-auto text-muted-foreground-tertiary mb-2" />
          <p className="text-sm text-muted-foreground">
            {t('wallet.noAgentActivity', 'No trade activity yet. Start a delegation to enable autonomous trading.')}
          </p>
        </div>
      ) : (
        <>
          {/* Stats row */}
          <div className="grid grid-cols-3 gap-3">
            <div className="rounded-lg border border-border bg-surface-sunken/50 dark:bg-surface-elevated/10 px-3 py-2.5 text-center">
              <p className="text-xs text-muted-foreground">{t('wallet.totalTrades', 'Trades')}</p>
              <p className="text-lg font-bold text-foreground tabular-nums">{totalTrades}</p>
            </div>
            <div className="rounded-lg border border-border bg-surface-sunken/50 dark:bg-surface-elevated/10 px-3 py-2.5 text-center">
              <p className="text-xs text-muted-foreground">{t('wallet.totalVolume', 'Volume')}</p>
              <p className="text-lg font-bold text-foreground tabular-nums">
                ${formatUsdc(totalAmount)}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-surface-sunken/50 dark:bg-surface-elevated/10 px-3 py-2.5 text-center">
              <p className="text-xs text-muted-foreground">{t('wallet.network', 'Network')}</p>
              <p className="text-sm font-bold text-foreground">{network}</p>
            </div>
          </div>

          {/* Trade list */}
          <div className="rounded-lg border border-border overflow-hidden">
            <div className="px-3 py-2 bg-surface-sunken/50 dark:bg-surface-elevated/20 border-b border-border-subtle">
              <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
                {t('wallet.recentTrades', 'Recent Trades')}
              </p>
            </div>
            {trades.slice(0, 10).map((trade, i) => (
              <a
                key={trade.object_id}
                href={getExplorerUrlObject(network, trade.object_id)}
                target="_blank"
                rel="noopener noreferrer"
                className={cn(
                  'flex items-center gap-3 px-3 py-2.5 transition-colors hover:bg-surface-sunken/50 dark:hover:bg-surface-elevated/30 group',
                  i < Math.min(trades.length, 10) - 1 && 'border-b border-border-subtle',
                )}
              >
                <div className="flex-shrink-0 w-7 h-7 rounded-full bg-primary-100 dark:bg-primary-900/20 flex items-center justify-center">
                  <TrendingUp className="w-3.5 h-3.5 text-primary-600 dark:text-primary-400" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-foreground">
                    ${formatUsdc(trade.amount)} USDC
                  </p>
                  <p className="text-xs text-muted-foreground font-mono truncate">
                    {trade.target.slice(0, 10)}...{trade.target.slice(-6)}
                  </p>
                </div>
                <div className="flex items-center gap-1.5 flex-shrink-0">
                  {trade.timestamp_ms > 0 && (
                    <span className="text-xs text-muted-foreground text-right tabular-nums">
                      {getRelativeTime(trade.timestamp_ms)}
                    </span>
                  )}
                  <ExternalLink className="w-3 h-3 text-muted-foreground-tertiary opacity-0 group-hover:opacity-100 transition-opacity" />
                </div>
              </a>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
