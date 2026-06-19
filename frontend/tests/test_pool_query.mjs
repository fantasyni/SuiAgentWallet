// Use the DeepBook SDK client for pool queries
import { SuiJsonRpcClient } from '@mysten/sui/jsonRpc';
import { DeepBookClient } from '@mysten/deepbook-v3';

async function main() {
  const client = new SuiJsonRpcClient({ url: 'https://fullnode.testnet.sui.io' });

  const dbClient = new DeepBookClient({
    network: 'testnet',
    address: '0xf3cc2c9d3a27ae02745d296fce2b458fa06a51da11f3962eae2c2b400c20e9b5',
    client,
  });

  console.log('Fetching pool book params for SUI_DBUSDC...');
  const params = await dbClient.poolBookParams('SUI_DBUSDC');
  console.log('Pool Book Params:', JSON.stringify(params, null, 2));

  // Also try account info to see what an account (BM) has
  // This is what get_open_orders should query
}

main().catch(console.error);
