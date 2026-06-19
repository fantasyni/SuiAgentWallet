import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowUp, Loader2, X } from 'lucide-react';
import Decimal from 'decimal.js';
import { Ed25519Keypair } from '@mysten/sui/keypairs/ed25519';
import { getZkLoginSignature } from '@mysten/sui/zklogin';
import { Transaction } from '@mysten/sui/transactions';
import { SuiJsonRpcClient } from '@mysten/sui/jsonRpc';
import { useAuthStore } from '@/stores/auth';
import { useNetworkStore } from '@/stores/network';
import { getNetworkConfig } from '@/lib/suiNetwork';
import { ensureValidSession } from '@/lib/zklogin';
import { useToast } from '@/components/ui/Toaster';

interface SendDialogProps {
  open: boolean;
  onClose: () => void;
  onSent: () => void;
  balances: Array<{ coinType: string; symbol: string; decimals: number; totalBalance: string }>;
}

export function SendDialog({ open, onClose, onSent, balances }: SendDialogProps) {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const { toast } = useToast();
  const network = useNetworkStore((s) => s.network);

  const [recipient, setRecipient] = useState('');
  const [amount, setAmount] = useState('');
  const [selectedToken, setSelectedToken] = useState('0x2::sui::SUI');
  const [sending, setSending] = useState(false);

  const selectedBalance = balances.find((b) => b.coinType === selectedToken);
  const { upstreamRpcUrl } = getNetworkConfig(network);

  if (!open) return null;

  async function handleSend() {
    if (!recipient || !amount || !user?.suiAddress || !selectedBalance) return;

    // Ensure zkLogin session is valid (silently refresh if possible)
    const sessionValid = await ensureValidSession(network);
    if (!sessionValid) {
      toast({ variant: 'error', title: t('wallet.pleaseRelogin') });
      return;
    }

    const jwt = localStorage.getItem('zklogin:jwt');
    const ephemeralSecretKey = localStorage.getItem('zklogin:ephemeralSecretKey');
    const randomness = localStorage.getItem('zklogin:randomness');
    const maxEpoch = localStorage.getItem('zklogin:maxEpoch');
    const cachedProofStr = localStorage.getItem('zklogin:proofData');
    const addressSeed = localStorage.getItem('zklogin:addressSeed');
    if (!jwt || !ephemeralSecretKey || !randomness || !maxEpoch || !cachedProofStr || !addressSeed) {
      toast({ variant: 'error', title: t('wallet.pleaseRelogin') });
      return;
    }

    setSending(true);
    try {
      const proofData = JSON.parse(cachedProofStr);
      const amountMist = BigInt(new Decimal(amount).mul(new Decimal(10).pow(selectedBalance.decimals)).floor().toString());
      const ephemeralKeyPair = Ed25519Keypair.fromSecretKey(ephemeralSecretKey);

      const suiClient = new SuiJsonRpcClient({
        network,
        url: upstreamRpcUrl,
      });

      const tx = new Transaction();
      tx.setSender(user.suiAddress);

      const isSui = selectedToken === '0x2::sui::SUI';

      // SUI: use tx.gas (SDK manages gas reserve from the same coin).
      // Non-SUI: fetch & merge coins of that type, gas comes from SUI separately.
      let sourceCoin = tx.gas;
      if (!isSui) {
        const coinsResult = await suiClient.getCoins({
          owner: user.suiAddress,
          coinType: selectedToken,
          limit: 50,
        });
        if (!coinsResult.data.length) {
          throw new Error(`No ${selectedBalance.symbol} coin found`);
        }
        const [primary, ...rest] = coinsResult.data;
        const primaryRef = tx.object(primary.coinObjectId);
        if (rest.length > 0) {
          tx.mergeCoins(
            primaryRef,
            rest.map((c) => tx.object(c.coinObjectId)),
          );
        }
        sourceCoin = primaryRef;
      }

      const [coin] = tx.splitCoins(sourceCoin, [amountMist]);
      tx.transferObjects([coin], recipient);
      tx.setGasBudget(5000000n);

      const { bytes, signature: userSignature } = await tx.sign({
        client: suiClient,
        signer: ephemeralKeyPair,
      });

      const zkLoginSig = getZkLoginSignature({
        inputs: {
          ...proofData,
          addressSeed,
        },
        maxEpoch: Number(maxEpoch),
        userSignature,
      });

      await suiClient.executeTransactionBlock({
        transactionBlock: bytes,
        signature: zkLoginSig,
      });

      toast({ variant: 'success', title: t('wallet.transactionSubmitted') });
      onClose();
      onSent();
      setRecipient('');
      setAmount('');
    } catch (e) {
      toast({ variant: 'error', title: `${t('wallet.sendFailed')}: ${(e as Error).message}` });
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" onClick={onClose} />
      <div className="relative bg-surface dark:bg-surface-elevated rounded-2xl shadow-xl border border-border w-full max-w-md mx-4 p-6">
        <div className="flex items-center justify-between mb-6">
          <h2 className="text-lg font-bold text-foreground">{t('wallet.sendToken')}</h2>
          <button onClick={onClose} className="p-1 rounded-lg hover:bg-surface-sunken dark:hover:bg-surface-elevated transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">{t('wallet.token')}</label>
            <select
              value={selectedToken}
              onChange={(e) => setSelectedToken(e.target.value)}
              className="w-full rounded-lg border border-border bg-surface-sunken dark:bg-surface-elevated px-3 py-2.5 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary-500"
            >
              {balances.map((b) => (
                <option key={b.coinType} value={b.coinType}>
                  {b.symbol}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">{t('wallet.recipientAddress')}</label>
            <input
              type="text"
              value={recipient}
              onChange={(e) => setRecipient(e.target.value)}
              placeholder={t('wallet.recipientPlaceholder')}
              className="w-full rounded-lg border border-border bg-surface-sunken dark:bg-surface-elevated px-3 py-2.5 text-sm font-mono text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary-500"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              {selectedBalance
                ? t('wallet.amountWithBalance', {
                    balance: (Number(selectedBalance.totalBalance) / 10 ** selectedBalance.decimals).toFixed(4),
                    symbol: selectedBalance.symbol,
                  })
                : t('wallet.amount')}
            </label>
            <div className="flex gap-2">
              <input
                type="number"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                placeholder="0.00"
                step="any"
                className="flex-1 rounded-lg border border-border bg-surface-sunken dark:bg-surface-elevated px-3 py-2.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary-500"
              />
              <button
                type="button"
                onClick={() => {
                  if (selectedBalance) {
                    setAmount(new Decimal(selectedBalance.totalBalance).div(new Decimal(10).pow(selectedBalance.decimals)).toString());
                  }
                }}
                className="px-3 py-2.5 text-sm font-medium text-primary-600 dark:text-primary-400 hover:bg-primary-50 dark:hover:bg-primary-900/20 rounded-lg transition-colors"
              >
                {t('wallet.max')}
              </button>
            </div>
          </div>

          <button
            type="button"
            onClick={handleSend}
            disabled={sending || !recipient || !amount}
            className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-primary-500 hover:bg-primary-600 disabled:opacity-50 text-white font-semibold text-sm transition-colors"
          >
            {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowUp className="w-4 h-4" />}
            {sending ? t('wallet.sending') : t('wallet.send')}
          </button>
        </div>
      </div>
    </div>
  );
}
