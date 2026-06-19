// Full delegation flow: delegation::spend + wallet supplement → place_limit_order
// Extra deposit to cover maker_fees
import { SuiJsonRpcClient } from '@mysten/sui/jsonRpc';
import { Transaction } from '@mysten/sui/transactions';
import { Ed25519Keypair } from '@mysten/sui/keypairs/ed25519';

const AGENT_PRIVATE_KEY = 'a9ba1ae312f6296000caf1a481394e16e4a7e385e256905c9eecc3acf76fb08c';
const DELEGATION_PACKAGE_ID = '0x0212038ebd99f7941fadb5b1c5cb69bb95e3015d8be3e99f7831e3ca2fa8b89d';
const DEEPBOOK_PACKAGE_ID = '0x22be4cade64bf2d02412c7e8d0e8beea2f78828b948118d46735315409371a3c';
const DELEGATION_OBJECT_ID = '0xd32a89b0897ab8d127364a933f341d8716ef8992c73a6c746e11bb78b5e18949';
const SUI_DBUSDC_POOL_ID = '0x1c19362ca52b8ffd7a33cee805a67d40f31e6ba303753fd3a4cfdfacea7163a5';
const SUI_TYPE = '0x2::sui::SUI';
const DBUSDC_TYPE = '0xf7152c05930480cd740d7311b5b8b45c6f488e3a53a11c3f74a6fac36a52e0d7::DBUSDC::DBUSDC';

const QUANTITY = 1_000_000_000n;   // 1 SUI order
const PRICE = 1_041_000n;
const MAX_TIMESTAMP = 1844674407370955161n;

const DELEGATION_AMOUNT = 980_000_000n;
const WALLET_SUPPLEMENT = 500_000_000n;  // extra to cover fees + buffer
const TOTAL_DEPOSIT = DELEGATION_AMOUNT + WALLET_SUPPLEMENT;

async function main() {
  const keyBytes = Uint8Array.from(Buffer.from(AGENT_PRIVATE_KEY, 'hex'));
  const keypair = Ed25519Keypair.fromSecretKey(keyBytes);
  const address = keypair.toSuiAddress();
  console.log('Agent:', address);
  const client = new SuiJsonRpcClient({ url: 'https://fullnode.testnet.sui.io' });

  const suiBal = await client.getBalance({ owner: address });
  console.log('Agent SUI:', suiBal.totalBalance, 'MIST');

  const tx = new Transaction();

  // delegation::spend → 980M SUI
  const delegSui = tx.moveCall({
    target: `${DELEGATION_PACKAGE_ID}::delegation::spend`,
    typeArguments: [SUI_TYPE],
    arguments: [
      tx.object(DELEGATION_OBJECT_ID),
      tx.pure.u64(DELEGATION_AMOUNT),
      tx.pure.address(DEEPBOOK_PACKAGE_ID),
      tx.object('0x6'),
    ],
  });

  // wallet supplement
  const [walletSui] = tx.splitCoins(tx.gas, [tx.pure.u64(WALLET_SUPPLEMENT)]);

  const balanceManager = tx.moveCall({
    target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::new`,
  });

  // Two separate deposits
  tx.moveCall({
    target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::deposit`,
    typeArguments: [SUI_TYPE],
    arguments: [balanceManager, delegSui],
  });

  tx.moveCall({
    target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::deposit`,
    typeArguments: [SUI_TYPE],
    arguments: [balanceManager, walletSui],
  });

  const tradeProof = tx.moveCall({
    target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::generate_proof_as_owner`,
    arguments: [balanceManager],
  });

  console.log('Deposit:', TOTAL_DEPOSIT.toString(), 'Order Qty:', QUANTITY.toString(), 'payWithDeep: false');

  tx.moveCall({
    target: `${DEEPBOOK_PACKAGE_ID}::pool::place_limit_order`,
    typeArguments: [SUI_TYPE, DBUSDC_TYPE],
    arguments: [
      tx.object(SUI_DBUSDC_POOL_ID),
      balanceManager,
      tradeProof,
      tx.pure.u64(BigInt(Date.now())),
      tx.pure.u8(0),
      tx.pure.u8(0),
      tx.pure.u64(PRICE),
      tx.pure.u64(QUANTITY),
      tx.pure.bool(false),          // ASK
      tx.pure.bool(false),          // payWithDeep=false
      tx.pure.u64(MAX_TIMESTAMP),
      tx.object('0x6'),
    ],
  });

  tx.moveCall({
    target: '0x2::transfer::public_share_object',
    arguments: [balanceManager],
    typeArguments: [`${DEEPBOOK_PACKAGE_ID}::balance_manager::BalanceManager`],
  });

  tx.setSender(address);
  tx.setGasBudget(100_000_000);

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
