import { useEffect, useState, useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowDown, ArrowUp, Check, CheckCircle2, ChevronLeft, ChevronRight, Clock, Copy, Coins, ExternalLink, RefreshCw, XCircle } from 'lucide-react';
import Decimal from 'decimal.js';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/stores/auth';
import { useNetworkStore } from '@/stores/network';
import { suiRpcCall } from '@/lib/suiNetwork';
import type { SuiNetwork } from '@/lib/suiNetwork';
import { NetworkSelector } from '@/components/layout/NetworkSelector';
import { PageLoader } from '@/components/common/PageLoader';
import { ReceiveDialog } from './ReceiveDialog';
import { SendDialog } from './SendDialog';

const KNOWN_ICONS: Record<string, string> = {
  '0x2::sui::SUI': 'https://s2.coinmarketcap.com/static/img/coins/64x64/20947.png',
};

interface TokenChange {
  amount: string;
  symbol: string;
  coinType: string;
  /** Positive = received, negative = sent */
  isPositive: boolean;
}

interface TransactionRecord {
  digest: string;
  type: 'sent' | 'received' | 'failed';
  amount: string;
  symbol: string;
  tokenChanges: TokenChange[];
  counterparty: string;
  timestampMs: string | null;
  status: 'success' | 'failure';
}

function formatTxAmount(d: Decimal): string {
  return d.toFixed();
}

function getExplorerUrl(network: SuiNetwork, digest: string): string {
  return `https://explorer.sui.io/txblock/${digest}?network=${network}`;
}

function getRelativeTime(tsMs: string): string {
  const now = Date.now();
  const diff = now - Number(tsMs);
  const seconds = Math.floor(diff / 1000);
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(Number(tsMs)).toLocaleDateString();
}

async function fetchTransactions(
  address: string,
  network: SuiNetwork,
): Promise<TransactionRecord[]> {
  type RawTx = {
    digest: string;
    timestampMs?: string;
    effects?: { status?: { status?: string } };
    balanceChanges?: Array<{
      owner: { AddressOwner?: string; ObjectOwner?: string };
      coinType: string;
      amount: string;
    }>;
    transaction?: {
      data?: {
        sender?: string;
        transaction?: {
          kind?: string;
          inputs?: unknown[];
          transactions?: Array<{ TransferObjects?: Array<{ recipient: string }> }>;
        };
      };
    };
  };

  const options = {
    showInput: true,
    showEffects: true,
    showBalanceChanges: true,
    showEvents: false,
    showObjectChanges: false,
  };

  const [fromResult, toResult] = await Promise.all([
    suiRpcCall(network, 'suix_queryTransactionBlocks', [
      { filter: { FromAddress: address }, options },
      null,
      20,
      true,
    ]) as Promise<{ data?: RawTx[] }>,
    suiRpcCall(network, 'suix_queryTransactionBlocks', [
      { filter: { ToAddress: address }, options },
      null,
      20,
      true,
    ]) as Promise<{ data?: RawTx[] }>,
  ]);

  const fromTxs = fromResult?.data || [];
  const toTxs = toResult?.data || [];

  const seen = new Set<string>();
  const allTxs: Array<RawTx & { _source: 'from' | 'to' }> = [];

  for (const tx of fromTxs) {
    if (!seen.has(tx.digest)) {
      seen.add(tx.digest);
      allTxs.push({ ...tx, _source: 'from' as const });
    }
  }
  for (const tx of toTxs) {
    if (!seen.has(tx.digest)) {
      seen.add(tx.digest);
      allTxs.push({ ...tx, _source: 'to' as const });
    }
  }

  allTxs.sort((a, b) => Number(b.timestampMs || 0) - Number(a.timestampMs || 0));
  const recent = allTxs.slice(0, 20);

  // Collect unique coin types and fetch their metadata for correct decimals
  const coinTypes = new Set<string>();
  for (const tx of recent) {
    for (const change of tx.balanceChanges || []) {
      coinTypes.add(change.coinType);
    }
  }

  const metadataMap = new Map<string, { symbol: string; decimals: number }>();
  await Promise.all(
    [...coinTypes].map(async (ct) => {
      try {
        const meta = await suiRpcCall(network, 'suix_getCoinMetadata', [ct]) as {
          symbol?: string;
          decimals?: number;
        } | null;
        metadataMap.set(
          ct,
          meta?.symbol && meta?.decimals != null
            ? { symbol: meta.symbol, decimals: meta.decimals }
            : parseCoinType(ct),
        );
      } catch {
        metadataMap.set(ct, parseCoinType(ct));
      }
    }),
  );

  return recent.map((tx) => {
    const status = tx.effects?.status?.status === 'success' ? 'success' : 'failure';
    const changes = tx.balanceChanges || [];

    // Collect ALL of the user's balance changes
    const myChanges = changes.filter(
      (c) => c.owner.AddressOwner === address,
    );

    // Build token changes list (preserve sign: + received, - sent)
    const tokenChanges: TokenChange[] = myChanges.map((c) => {
      const meta = metadataMap.get(c.coinType) || parseCoinType(c.coinType);
      const rawAmount = new Decimal(c.amount);
      const amountD = rawAmount.abs().div(new Decimal(10).pow(meta.decimals));
      return {
        amount: formatTxAmount(amountD),
        symbol: meta.symbol,
        coinType: c.coinType,
        isPositive: !rawAmount.isNegative(),
      };
    });

    // Primary display: most significant non-SUI change, or largest SUI change
    const nonSui = myChanges.filter((c) => c.coinType !== '0x2::sui::SUI');
    const primaryChange = (nonSui.length > 0 ? nonSui : myChanges).reduce((best, c) =>
      new Decimal(c.amount).abs().gt(new Decimal(best.amount).abs()) ? c : best,
    );
    const primaryMeta = metadataMap.get(primaryChange.coinType) || parseCoinType(primaryChange.coinType);
    const primaryAmountD = new Decimal(primaryChange.amount).abs().div(new Decimal(10).pow(primaryMeta.decimals));
    const absAmount = formatTxAmount(primaryAmountD);

    // Find counterparty
    let counterpartyAddress = '';
    if (tx._source === 'to') {
      counterpartyAddress = tx.transaction?.data?.sender || '';
    } else {
      const counterpartyChange = changes.find(
        (c) => c.owner.AddressOwner != null && c.owner.AddressOwner !== address,
      );
      counterpartyAddress = counterpartyChange?.owner.AddressOwner || '';
    }

    let type: TransactionRecord['type'];
    if (status === 'failure') {
      type = 'failed';
    } else if (tx._source === 'from') {
      type = 'sent';
    } else {
      type = 'received';
    }

    return {
      digest: tx.digest,
      type,
      amount: absAmount,
      symbol: primaryMeta.symbol,
      tokenChanges,
      counterparty: counterpartyAddress,
      timestampMs: tx.timestampMs || null,
      status,
    };
  });
}

interface TokenBalance {
  coinType: string;
  totalBalance: string;
  symbol: string;
  decimals: number;
  iconUrl: string | null;
}

function parseCoinType(coinType: string): CoinMetadata {
  if (coinType === '0x2::sui::SUI') {
    return { symbol: 'SUI', decimals: 9, iconUrl: null };
  }
  const parts = coinType.split('::');
  const rawSymbol = parts[parts.length - 1] || coinType;
  return { symbol: rawSymbol, decimals: 9, iconUrl: null };
}

function formatCoinType(coinType: string): string {
  const idx = coinType.indexOf('::');
  if (idx === -1 || idx <= 10) return coinType;
  const addr = coinType.slice(0, idx);
  const suffix = coinType.slice(idx);
  return `${addr.slice(0, 6)}...${addr.slice(-4)}${suffix}`;
}

function formatBalance(balance: string, decimals: number): string {
  // console.log(`formatBalance ${balance} ${decimals}`)
  const d = new Decimal(balance).div(new Decimal(10).pow(decimals));
  return d.toFixed();
}

interface CoinMetadata {
  symbol: string;
  decimals: number;
  iconUrl: string | null;
}

async function fetchCoinMetadata(coinType: string, network: SuiNetwork): Promise<CoinMetadata | null> {
  const known = KNOWN_ICONS[coinType];
  if (coinType === '0x2::sui::SUI') return { symbol: 'SUI', decimals: 9, iconUrl: known ?? null };

  try {
    const result = await suiRpcCall(network, 'suix_getCoinMetadata', [coinType]) as {
      symbol?: string;
      decimals?: number;
      iconUrl?: string | null;
    } | null;
    if (result?.symbol && result?.decimals != null) {
      return {
        symbol: result.symbol,
        decimals: result.decimals,
        iconUrl: result.iconUrl ?? null,
      };
    }
  } catch {
    // fall through to parseCoinType
  }
  const fallback = parseCoinType(coinType);
  return { symbol: fallback.symbol, decimals: fallback.decimals, iconUrl: null };
}

async function fetchAllBalances(address: string, network: SuiNetwork): Promise<TokenBalance[]> {
  const result = await suiRpcCall(network, 'suix_getAllBalances', [address]) as Array<{
    coinType: string;
    totalBalance: string;
  }>;
  if (!result) return [];

  const coinTypes: string[] = result.map((item) => item.coinType);

  const metadataMap = new Map<string, CoinMetadata>();
  await Promise.all(
    coinTypes.map(async (ct) => {
      const meta = await fetchCoinMetadata(ct, network);
      if (meta) metadataMap.set(ct, meta);
    })
  );

  return result.map((item) => {
    const meta = metadataMap.get(item.coinType) ?? parseCoinType(item.coinType);
    return {
      coinType: item.coinType,
      totalBalance: item.totalBalance,
      symbol: meta.symbol,
      decimals: meta.decimals,
      iconUrl: meta.iconUrl,
    };
  });
}

function TokenIcon({ token }: { token: TokenBalance }) {
  const [imgError, setImgError] = useState(false);

  if (token.iconUrl && !imgError) {
    return (
      <img
        src={token.iconUrl}
        alt={token.symbol}
        className="w-10 h-10 rounded-full object-cover flex-shrink-0"
        onError={() => setImgError(true)}
      />
    );
  }

  return (
    <div className="flex-shrink-0 w-10 h-10 rounded-full bg-primary-100 dark:bg-primary-900/30 flex items-center justify-center">
      <span className="text-sm font-bold text-primary-600 dark:text-primary-400">
        {token.symbol.charAt(0).toUpperCase()}
      </span>
    </div>
  );
}

export default function WalletPage() {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const network = useNetworkStore((s) => s.network);
  const [balances, setBalances] = useState<TokenBalance[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [receiveOpen, setReceiveOpen] = useState(false);
  const [sendOpen, setSendOpen] = useState(false);
  const [transactions, setTransactions] = useState<TransactionRecord[]>([]);
  const [txLoading, setTxLoading] = useState(false);
  const [txPage, setTxPage] = useState(0);
  const [txRefreshKey, setTxRefreshKey] = useState(0);
  const [txCopiedDigest, setTxCopiedDigest] = useState<string | null>(null);
  const [tokenCopiedCoinType, setTokenCopiedCoinType] = useState<string | null>(null);
  const TX_PAGE_SIZE = 10;

  const loadBalances = useCallback(async () => {
    if (!user?.suiAddress) return;
    setLoading(true);
    setError(null);
    try {
      const result = await fetchAllBalances(user.suiAddress, network);
      setBalances(result);
    } catch {
      setError(t('wallet.failed'));
    } finally {
      setLoading(false);
    }
  }, [user?.suiAddress, network, t]);

  useEffect(() => {
    loadBalances();
  }, [loadBalances]);

  useEffect(() => {
    if (!user?.suiAddress) return;
    setTxLoading(true);
    setTxPage(0);
    fetchTransactions(user.suiAddress, network)
      .then(setTransactions)
      .catch(() => setTransactions([]))
      .finally(() => setTxLoading(false));
  }, [user?.suiAddress, network, txRefreshKey]);

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="max-w-2xl mx-auto">
        <div className="flex items-center justify-between mb-6">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-primary-100 dark:bg-primary-900/30 flex items-center justify-center">
              <Coins className="w-5 h-5 text-primary-600 dark:text-primary-400" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-foreground">{t('wallet.title')}</h1>
              <div className="flex items-center gap-1.5">
                <p className="text-sm text-muted-foreground font-mono">
                  {user?.suiAddress ? `${user.suiAddress.slice(0, 10)}...${user.suiAddress.slice(-6)}` : ''}
                </p>
                {user?.suiAddress && (
                  <button
                    type="button"
                    onClick={async () => {
                      await navigator.clipboard.writeText(user.suiAddress!);
                      setCopied(true);
                      setTimeout(() => setCopied(false), 2000);
                    }}
                    className="flex-shrink-0 p-0.5 rounded hover:bg-surface-sunken dark:hover:bg-surface-elevated text-muted-foreground hover:text-foreground transition-colors"
                    aria-label="Copy address"
                  >
                    {copied ? <Check className="w-3 h-3 text-green-500" /> : <Copy className="w-3 h-3" />}
                  </button>
                )}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <NetworkSelector />
            <button
              type="button"
              onClick={() => { loadBalances(); setTxRefreshKey((k) => k + 1); }}
              disabled={loading}
              className="flex items-center gap-2 px-3 py-2 rounded-lg bg-surface-sunken dark:bg-surface-elevated hover:bg-surface-elevated dark:hover:bg-surface-hover text-sm font-medium text-foreground transition-colors"
            >
              <RefreshCw className={cn('w-4 h-4', loading && 'animate-spin')} />
              {t('common.refresh', 'Refresh')}
            </button>
          </div>
        </div>

        {!loading && balances.length > 0 && (
          <div className="flex gap-3 mb-6">
            <button
              type="button"
              onClick={() => setSendOpen(true)}
              className="flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-primary-500 hover:bg-primary-600 text-white font-semibold text-sm transition-colors"
            >
              <ArrowUp className="w-4 h-4" />
              {t('wallet.send')}
            </button>
            <button
              type="button"
              onClick={() => setReceiveOpen(true)}
              className="flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-surface-sunken dark:bg-surface-elevated hover:bg-surface dark:hover:bg-surface-hover text-foreground font-semibold text-sm transition-colors border border-border-subtle"
            >
              <ArrowDown className="w-4 h-4" />
              {t('wallet.receive')}
            </button>
          </div>
        )}

        {error && (
          <div className="rounded-lg border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-950/20 px-4 py-3 text-sm text-red-600 dark:text-red-400 mb-4 break-all">
            {error}
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-16">
            <PageLoader size="md" />
          </div>
        ) : balances.length === 0 ? (
          <div className="rounded-xl border border-border-subtle bg-surface-sunken/50 dark:bg-surface-elevated/30 px-4 py-16 text-center">
            <Coins className="w-12 h-12 mx-auto text-muted-foreground-tertiary mb-3" />
            <p className="text-muted-foreground">{t('wallet.noTokens')}</p>
          </div>
        ) : (
          <div className="rounded-xl border border-border-subtle bg-surface dark:bg-surface-elevated/10 overflow-hidden">
            {balances.map((token, i) => (
              <div
                key={token.coinType}
                className={cn(
                  'flex items-center gap-4 px-5 py-4 transition-colors hover:bg-surface-sunken/50 dark:hover:bg-surface-elevated/30',
                  i < balances.length - 1 && 'border-b border-border-subtle'
                )}
              >
                <TokenIcon token={token} />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-foreground">{token.symbol}</p>
                  <div className="flex items-center gap-1">
                    <p className="text-xs text-muted-foreground font-mono truncate">
                      {formatCoinType(token.coinType)}
                    </p>
                    <button
                      type="button"
                      onClick={async () => {
                        await navigator.clipboard.writeText(token.coinType);
                        setTokenCopiedCoinType(token.coinType);
                        setTimeout(() => setTokenCopiedCoinType(null), 2000);
                      }}
                      className="flex-shrink-0 p-0.5 rounded hover:bg-surface-sunken dark:hover:bg-surface-elevated transition-colors"
                      title="Copy coin type"
                    >
                      {tokenCopiedCoinType === token.coinType
                        ? <Check className="w-3 h-3 text-green-500" />
                        : <Copy className="w-3 h-3 text-muted-foreground-tertiary" />
                      }
                    </button>
                  </div>
                </div>
                <div className="text-right flex-shrink-0">
                  <p className="text-lg font-semibold text-foreground tabular-nums">
                    {formatBalance(token.totalBalance, token.decimals)}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {token.symbol}
                  </p>
                </div>
              </div>
            ))}
          </div>
        )}

        {!loading && (
          <div className="mt-8">
            <h2 className="text-sm font-semibold text-foreground mb-3">{t('wallet.recentTransactions')}</h2>
            {txLoading ? (
              <div className="flex items-center justify-center py-8">
                <PageLoader size="sm" />
              </div>
            ) : transactions.length === 0 ? (
              <div className="rounded-xl border border-border-subtle bg-surface-sunken/50 dark:bg-surface-elevated/30 px-4 py-12 text-center">
                <Clock className="w-10 h-10 mx-auto text-muted-foreground-tertiary mb-3" />
                <p className="text-sm text-muted-foreground">{t('wallet.noTransactions')}</p>
              </div>
            ) : (() => {
              const pageCount = Math.ceil(transactions.length / TX_PAGE_SIZE);
              const pageTxs = transactions.slice(txPage * TX_PAGE_SIZE, (txPage + 1) * TX_PAGE_SIZE);
              return (
                <>
                  <div className="rounded-xl border border-border-subtle bg-surface dark:bg-surface-elevated/10 overflow-hidden">
                    {pageTxs.map((tx, i) => (
                      <a
                        key={tx.digest}
                        href={getExplorerUrl(network, tx.digest)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className={cn(
                          'flex items-center gap-3 px-5 py-3.5 transition-colors hover:bg-surface-sunken/50 dark:hover:bg-surface-elevated/30 group',
                          i < pageTxs.length - 1 && 'border-b border-border-subtle',
                        )}
                      >
                        <div className="flex-shrink-0">
                          {tx.status === 'success'
                            ? <CheckCircle2 className="w-5 h-5 text-green-500" />
                            : <XCircle className="w-5 h-5 text-red-500" />
                          }
                        </div>
                        <div className="min-w-0 flex-1">
                          {/* Token changes */}
                          <div className="flex flex-col gap-0.5">
                            {tx.tokenChanges && tx.tokenChanges.length > 0
                              ? tx.tokenChanges.map((tc, j) => (
                                  <p key={j} className="text-sm font-medium text-foreground">
                                    <span
                                      className={cn(
                                        'tabular-nums',
                                        tc.isPositive ? 'text-green-600 dark:text-green-400' : 'text-red-600 dark:text-red-400',
                                      )}
                                    >
                                      {tc.isPositive ? '+' : '-'}{tc.amount} {tc.symbol}
                                    </span>
                                  </p>
                                ))
                              : (
                                <p className="text-sm font-medium text-foreground">
                                  <span className="font-semibold">{tx.amount} {tx.symbol}</span>
                                </p>
                              )}
                          </div>
                          {tx.counterparty && (
                            <div className="flex items-center gap-1">
                              <p className="text-xs text-muted-foreground font-mono">
                                {tx.counterparty.slice(0, 10)}...{tx.counterparty.slice(-6)}
                              </p>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.preventDefault();
                                  e.stopPropagation();
                                  navigator.clipboard.writeText(tx.counterparty);
                                  setTxCopiedDigest(tx.digest);
                                  setTimeout(() => setTxCopiedDigest(null), 2000);
                                }}
                                className="p-0.5 rounded opacity-0 group-hover:opacity-100 transition-opacity hover:bg-surface-sunken dark:hover:bg-surface-elevated"
                                title="Copy address"
                              >
                                {txCopiedDigest === tx.digest
                                  ? <Check className="w-3 h-3 text-green-500" />
                                  : <Copy className="w-3 h-3 text-muted-foreground" />
                                }
                              </button>
                            </div>
                          )}
                        </div>
                        <div className="flex items-center gap-2 flex-shrink-0">
                          <span className="text-xs font-mono text-primary-600 dark:text-primary-400">
                            {tx.digest.slice(0, 6)}...{tx.digest.slice(-4)}
                          </span>
                          {tx.timestampMs && (
                            <span className="text-xs text-muted-foreground tabular-nums">{getRelativeTime(tx.timestampMs)}</span>
                          )}
                        </div>
                      </a>
                    ))}
                  </div>
                  {pageCount > 1 && (
                    <div className="flex items-center justify-center gap-3 mt-3">
                      <button
                        type="button"
                        onClick={() => setTxPage((p) => Math.max(0, p - 1))}
                        disabled={txPage === 0}
                        className="p-1.5 rounded-lg hover:bg-surface-sunken dark:hover:bg-surface-elevated disabled:opacity-30 disabled:cursor-not-allowed text-muted-foreground transition-colors"
                      >
                        <ChevronLeft className="w-4 h-4" />
                      </button>
                      <span className="text-xs text-muted-foreground tabular-nums">
                        {txPage + 1} / {pageCount}
                      </span>
                      <button
                        type="button"
                        onClick={() => setTxPage((p) => Math.min(pageCount - 1, p + 1))}
                        disabled={txPage >= pageCount - 1}
                        className="p-1.5 rounded-lg hover:bg-surface-sunken dark:hover:bg-surface-elevated disabled:opacity-30 disabled:cursor-not-allowed text-muted-foreground transition-colors"
                      >
                        <ChevronRight className="w-4 h-4" />
                      </button>
                    </div>
                  )}
                </>
              );
            })()}
          </div>
        )}

        <ReceiveDialog open={receiveOpen} onClose={() => setReceiveOpen(false)} />
        <SendDialog
          open={sendOpen}
          onClose={() => setSendOpen(false)}
          onSent={loadBalances}
          balances={balances}
        />
      </div>
    </div>
  );
}
