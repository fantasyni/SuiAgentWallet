import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Copy, X } from 'lucide-react';
import { useAuthStore } from '@/stores/auth';

interface ReceiveDialogProps {
  open: boolean;
  onClose: () => void;
}

export function ReceiveDialog({ open, onClose }: ReceiveDialogProps) {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const [copied, setCopied] = useState(false);

  if (!open || !user?.suiAddress) return null;

  const address = user.suiAddress;

  const qrUrl = `https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=${encodeURIComponent(address)}`;

  async function handleCopy() {
    await navigator.clipboard.writeText(address);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" onClick={onClose} />
      <div className="relative bg-surface dark:bg-surface-elevated rounded-2xl shadow-xl border border-border w-full max-w-sm mx-4 p-6">
        <div className="flex items-center justify-between mb-6">
          <h2 className="text-lg font-bold text-foreground">{t('wallet.receiveToken')}</h2>
          <button onClick={onClose} className="p-1 rounded-lg hover:bg-surface-sunken dark:hover:bg-surface-elevated transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex flex-col items-center gap-4">
          <div className="rounded-xl border border-border-subtle bg-white p-3">
            <img
              src={qrUrl}
              alt="QR Code"
              className="w-44 h-44"
            />
          </div>

          <p className="text-xs text-muted-foreground text-center">
            {t('wallet.scanQRCode')}
          </p>

          <div className="w-full flex items-center gap-2 p-3 rounded-xl bg-surface-sunken dark:bg-surface-elevated border border-border-subtle">
            <span className="flex-1 text-xs font-mono text-foreground break-all select-all">
              {user.suiAddress}
            </span>
            <button
              type="button"
              onClick={handleCopy}
              className="flex-shrink-0 p-2 rounded-lg hover:bg-surface dark:hover:bg-surface-elevated text-muted-foreground hover:text-foreground transition-colors"
              aria-label="Copy address"
            >
              {copied ? <Check className="w-4 h-4 text-green-500" /> : <Copy className="w-4 h-4" />}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
