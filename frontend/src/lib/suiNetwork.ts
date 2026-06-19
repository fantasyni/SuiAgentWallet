export type SuiNetwork = 'mainnet' | 'testnet' | 'devnet';

export interface NetworkConfig {
  rpcUrl: string;
  upstreamRpcUrl: string;
  faucetUrl: string | null;
  proverUrl: string;
}

function getUpstreamRpcUrl(network: SuiNetwork): string {
  const envKey = `VITE_SUI_RPC_${network.toUpperCase()}` as keyof ImportMetaEnv;
  const envUrl = import.meta.env[envKey] as string | undefined;
  if (envUrl) return envUrl;
  // Fall back to Sui public fullnodes
  return `https://fullnode.${network}.sui.io`;
}

const NETWORKS: Record<SuiNetwork, NetworkConfig> = {
  mainnet: {
    rpcUrl: '/api/v1/sui/rpc',
    upstreamRpcUrl: getUpstreamRpcUrl('mainnet'),
    faucetUrl: null,
    proverUrl: 'https://prover.mystenlabs.com/v1',
  },
  testnet: {
    rpcUrl: '/api/v1/sui/rpc',
    upstreamRpcUrl: getUpstreamRpcUrl('testnet'),
    faucetUrl: 'https://faucet.testnet.sui.io/v2/gas',
    proverUrl: 'https://prover.mystenlabs.com/v1',
  },
  devnet: {
    rpcUrl: '/api/v1/sui/rpc',
    upstreamRpcUrl: getUpstreamRpcUrl('devnet'),
    faucetUrl: 'https://faucet.devnet.sui.io/v2/gas',
    proverUrl: 'https://prover-dev.mystenlabs.com/v1',
  },
};

export function getNetworkConfig(network: SuiNetwork): NetworkConfig {
  return NETWORKS[network];
}

export async function suiRpcCall(
  network: SuiNetwork,
  method: string,
  params: unknown[],
): Promise<unknown> {
  const { rpcUrl } = getNetworkConfig(network);
  const resp = await fetch(rpcUrl, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-sui-network': network,
    },
    body: JSON.stringify({
      jsonrpc: '2.0',
      id: 1,
      method,
      params,
    }),
  });
  const data = await resp.json();
  if (data.error) {
    throw new Error(data.error.message || 'RPC error');
  }
  return data.result;
}

export const NETWORK_LABELS: Record<SuiNetwork, string> = {
  mainnet: 'Mainnet',
  testnet: 'Testnet',
  devnet: 'Devnet',
};
