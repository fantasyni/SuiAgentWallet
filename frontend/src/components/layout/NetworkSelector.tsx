import { Check, Globe } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useNetworkStore } from '@/stores/network';
import type { SuiNetwork } from '@/lib/suiNetwork';
import { NETWORK_LABELS } from '@/lib/suiNetwork';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/DropdownMenu';

const NETWORK_COLORS: Record<SuiNetwork, string> = {
  mainnet: 'bg-blue-500',
  testnet: 'bg-amber-500',
  devnet: 'bg-purple-500',
};

const NETWORKS: SuiNetwork[] = ['mainnet', 'testnet', 'devnet'];

export function NetworkSelector() {
  const network = useNetworkStore((s) => s.network);
  const setNetwork = useNetworkStore((s) => s.setNetwork);

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium
                   bg-surface-sunken dark:bg-surface-elevated hover:bg-surface-elevated
                   dark:hover:bg-surface-hover text-foreground transition-colors border border-border-subtle"
      >
        <span className={cn('w-2 h-2 rounded-full', NETWORK_COLORS[network])} />
        {NETWORK_LABELS[network]}
        <Globe className="w-3 h-3 text-muted-foreground" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={6} className="w-40">
        {NETWORKS.map((n) => (
          <DropdownMenuItem
            key={n}
            onClick={() => setNetwork(n)}
            className="flex items-center gap-2"
          >
            <span className={cn('w-2 h-2 rounded-full flex-shrink-0', NETWORK_COLORS[n])} />
            <span className="flex-1 text-left">{NETWORK_LABELS[n]}</span>
            <span className="w-4 flex-shrink-0 flex justify-center">
              {network === n && <Check className="w-3.5 h-3.5 text-primary-500" />}
            </span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
