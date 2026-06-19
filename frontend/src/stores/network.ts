import { create } from 'zustand';
import type { SuiNetwork } from '@/lib/suiNetwork';

interface NetworkState {
  network: SuiNetwork;
  setNetwork: (network: SuiNetwork) => void;
}

function loadNetwork(): SuiNetwork {
  const stored = localStorage.getItem('sui_network');
  if (stored === 'mainnet' || stored === 'testnet' || stored === 'devnet') {
    return stored;
  }
  return 'devnet';
}

export const useNetworkStore = create<NetworkState>((set) => ({
  network: loadNetwork(),

  setNetwork: (network: SuiNetwork) => {
    localStorage.setItem('sui_network', network);
    set({ network });
  },
}));
