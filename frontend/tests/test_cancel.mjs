// Test: cancel a previously placed order
import { SuiJsonRpcClient } from '@mysten/sui/jsonRpc';
import { Transaction } from '@mysten/sui/transactions';
import { Ed25519Keypair } from '@mysten/sui/keypairs/ed25519';

const AGENT_PRIVATE_KEY = 'a9ba1ae312f6296000caf1a481394e16e4a7e385e256905c9eecc3acf76fb08c';
const DEEPBOOK_PACKAGE_ID = '0x22be4cade64bf2d02412c7e8d0e8beea2f78828b948118d46735315409371a3c';

// Order from test_excess.mjs (ASK 1 SUI @ 1_041_000, BM has leftover SUI)
const POOL_ID = '0x1c19362ca52b8ffd7a33cee805a67d40f31e6ba303753fd3a4cfdfacea7163a5';
const BM_ID = '0x75667924f3cc9bb268dfbab22c87ab9a1bd7601653bb50fd9798ecea17498ae9';
const ORDER_ID = '170141183460488434792268035359116774101';
const SUI_TYPE = '0x2::sui::SUI';
const DBUSDC_TYPE = '0xf7152c05930480cd740d7311b5b8b45c6f488e3a53a11c3f74a6fac36a52e0d7::DBUSDC::DBUSDC';

async function main() {
  const keyBytes = Uint8Array.from(Buffer.from(AGENT_PRIVATE_KEY, 'hex'));
  const keypair = Ed25519Keypair.fromSecretKey(keyBytes);
  const address = keypair.toSuiAddress();
  console.log('Agent:', address);
  const client = new SuiJsonRpcClient({ url: 'https://fullnode.testnet.sui.io' });

  const tx = new Transaction();

  // Step 1: generate_proof_as_owner on the existing BM
  const tradeProof = tx.moveCall({
    target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::generate_proof_as_owner`,
    arguments: [tx.object(BM_ID)],
  });

  // Step 2: cancel_order
  tx.moveCall({
    target: `${DEEPBOOK_PACKAGE_ID}::pool::cancel_order`,
    typeArguments: [SUI_TYPE, DBUSDC_TYPE],
    arguments: [
      tx.object(POOL_ID),
      tx.object(BM_ID),
      tradeProof,
      tx.pure.u128(ORDER_ID),
      tx.object('0x6'),         // Clock
    ],
  });

  tx.setSender(address);
  tx.setGasBudget(50_000_000);

  console.log('Cancelling order:', ORDER_ID);
  console.log('BM:', BM_ID);

  const result = await client.signAndExecuteTransaction({
    signer: keypair,
    transaction: tx,
    options: { showEffects: true, showEvents: true },
  });

  console.log('Digest:', result.digest);
  console.log('Status:', result.effects?.status?.status);
  if (result.effects?.status?.error) {
    console.error('Error:', result.effects.status.error);
    if (result.effects?.status?.failedAt !== undefined) {
      console.error('Failed at command:', result.effects.status.failedAt);
    }
  }
  if (result.events) {
    for (const evt of result.events) {
      console.log('Event:', evt.type.slice(0, 120));
      if (evt.parsedJson) console.log(' ', JSON.stringify(evt.parsedJson));
    }
  }
}

main().catch(console.error);
