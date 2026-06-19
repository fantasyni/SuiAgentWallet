/**
 * Unit test: verify buildTransactionFromPtb handles the v1 instruction format
 * produced by the updated deepbook_trade.py.
 */
import { describe, it, expect } from 'vitest';
import { buildTransactionFromPtb } from '@/lib/suiPtb';
import type { PtbInstructionsV0, PtbInstructionsV1 } from '@/lib/suiPtb';

const DEEPBOOK_PACKAGE_ID = '0x22be4cade64bf2d02412c7e8d0e8beea2f78828b948118d46735315409371a3c';
const DELEGATION_PACKAGE_ID = '0x0212038ebd99f7941fadb5b1c5cb69bb95e3015d8be3e99f7831e3ca2fa8b89d';
const SUI_TYPE = '0x2::sui::SUI';
const DBUSDC_TYPE = '0xf7152c05930480cd740d7311b5b8b45c6f488e3a53a11c3f74a6fac36a52e0d7::DBUSDC::DBUSDC';

const SENDER = '0xf3cc2c9d3a27ae02745d296fce2b458fa06a51da11f3962eae2c2b400c20e9b5';

describe('buildTransactionFromPtb v1 format', () => {
  it('handles delegation::spend + BM new + deposit + proof + place_limit_order + share', () => {
    const ptb: PtbInstructionsV1 = {
      _schema: '1.0',
      instructions: [
        // 0. delegation::spend
        {
          kind: 'moveCall',
          label: 'delegation_spend',
          target: `${DELEGATION_PACKAGE_ID}::delegation::spend`,
          typeArguments: [SUI_TYPE],
          arguments: [
            { kind: 'object', id: '0xd32a89b0897ab8d127364a933f341d8716ef8992c73a6c746e11bb78b5e18949', object_kind: 'shared' },
            { kind: 'pure', type: 'u64', value: '980000000' },
            { kind: 'pure', type: 'address', value: DEEPBOOK_PACKAGE_ID },
            { kind: 'object', id: '0x6', object_kind: 'shared' },
          ],
        },
        // 1. wallet supplement (splitCoins)
        {
          kind: 'splitCoins',
          label: 'wallet_supplement',
          arguments: [
            { kind: 'gasCoin' },
            { kind: 'pure', type: 'u64', value: '500000000' },
          ],
        },
        // 2. balance_manager::new
        {
          kind: 'moveCall',
          label: 'create_balance_manager',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::new`,
          arguments: [],
        },
        // 3. deposit delegation coin
        {
          kind: 'moveCall',
          label: 'deposit_delegation',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::deposit`,
          typeArguments: [SUI_TYPE],
          arguments: [
            { kind: 'result', index: 2 },   // BM
            { kind: 'result', index: 0 },   // deleg coin
          ],
        },
        // 4. deposit wallet supplement
        {
          kind: 'moveCall',
          label: 'deposit_wallet',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::deposit`,
          typeArguments: [SUI_TYPE],
          arguments: [
            { kind: 'result', index: 2 },   // BM
            { kind: 'result', index: 1 },   // wallet coin
          ],
        },
        // 5. generate_proof_as_owner
        {
          kind: 'moveCall',
          label: 'generate_proof_grid_0',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::generate_proof_as_owner`,
          arguments: [{ kind: 'result', index: 2 }],
        },
        // 6. place_limit_order
        {
          kind: 'moveCall',
          label: 'place_order_grid_0',
          target: `${DEEPBOOK_PACKAGE_ID}::pool::place_limit_order`,
          typeArguments: [SUI_TYPE, DBUSDC_TYPE],
          arguments: [
            { kind: 'object', id: '0x1c19362ca52b8ffd7a33cee805a67d40f31e6ba303753fd3a4cfdfacea7163a5' },
            { kind: 'result', index: 2 },   // BM
            { kind: 'result', index: 5 },   // trade proof
            { kind: 'pure', type: 'u64', value: '1779633039816' },
            { kind: 'pure', type: 'u8', value: '0' },
            { kind: 'pure', type: 'u8', value: '0' },
            { kind: 'pure', type: 'u64', value: '1041000' },
            { kind: 'pure', type: 'u64', value: '1000000000' },
            { kind: 'pure', type: 'bool', value: 'false' },
            { kind: 'pure', type: 'bool', value: 'false' },
            { kind: 'pure', type: 'u64', value: '1844674407370955161' },
            { kind: 'object', id: '0x6', object_kind: 'shared' },
          ],
        },
        // 7. share BM
        {
          kind: 'moveCall',
          label: 'share_balance_manager',
          target: '0x2::transfer::public_share_object',
          typeArguments: [`${DEEPBOOK_PACKAGE_ID}::balance_manager::BalanceManager`],
          arguments: [{ kind: 'result', index: 2 }],
        },
      ],
    };

    const tx = buildTransactionFromPtb(ptb, SENDER);
    expect(tx).toBeDefined();

    // The transaction should have the sender set
    // (we can't easily introspect the internal commands, but no-throw = success)
  });

  it('handles legacy v0 format (backward compat)', () => {
    const ptb = {
      sequence: [
        {
          cmd: 'moveCall' as const,
          target: `${DEEPBOOK_PACKAGE_ID}::pool::place_limit_order`,
          type_arguments: [SUI_TYPE, DBUSDC_TYPE],
          arguments: [
            { kind: 'object' as const, id: '0xPOOL', object_kind: 'imm_or_owned' as const },
            { kind: 'object' as const, id: '0xBM', object_kind: 'imm_or_owned' as const },
            { kind: 'pure' as const, type: 'u64', value: '123' },
            { kind: 'pure' as const, type: 'u8', value: '0' },
            { kind: 'pure' as const, type: 'u8', value: '0' },
            { kind: 'pure' as const, type: 'u64', value: '1041000' },
            { kind: 'pure' as const, type: 'u64', value: '1000000000' },
            { kind: 'pure' as const, type: 'bool', value: 'false' },
            { kind: 'pure' as const, type: 'bool', value: 'false' },
            { kind: 'pure' as const, type: 'u64', value: '1844674407370955161' },
            { kind: 'object' as const, id: '0x6', object_kind: 'shared' as const },
          ],
        },
      ],
    } satisfies PtbInstructionsV0;

    const tx = buildTransactionFromPtb(ptb, SENDER);
    expect(tx).toBeDefined();
  });

  it('handles multi-order grid (2 orders)', () => {
    const ptb: PtbInstructionsV1 = {
      _schema: '1.0',
      instructions: [
        // 0. delegation::spend
        {
          kind: 'moveCall',
          label: 'delegation_spend',
          target: `${DELEGATION_PACKAGE_ID}::delegation::spend`,
          typeArguments: [SUI_TYPE],
          arguments: [
            { kind: 'object', id: '0xDELEG', object_kind: 'shared' },
            { kind: 'pure', type: 'u64', value: '500000000' },
            { kind: 'pure', type: 'address', value: DEEPBOOK_PACKAGE_ID },
            { kind: 'object', id: '0x6', object_kind: 'shared' },
          ],
        },
        // 1. splitCoins
        {
          kind: 'splitCoins',
          label: 'wallet_supplement',
          arguments: [
            { kind: 'gasCoin' },
            { kind: 'pure', type: 'u64', value: '500000000' },
          ],
        },
        // 2. BM new
        {
          kind: 'moveCall',
          label: 'create_bm',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::new`,
          arguments: [],
        },
        // 3. deposit deleg
        {
          kind: 'moveCall',
          label: 'deposit_deleg',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::deposit`,
          typeArguments: [SUI_TYPE],
          arguments: [
            { kind: 'result', index: 2 },
            { kind: 'result', index: 0 },
          ],
        },
        // 4. deposit wallet
        {
          kind: 'moveCall',
          label: 'deposit_wallet',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::deposit`,
          typeArguments: [SUI_TYPE],
          arguments: [
            { kind: 'result', index: 2 },
            { kind: 'result', index: 1 },
          ],
        },
        // 5. proof for order 0
        {
          kind: 'moveCall',
          label: 'proof_order_0',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::generate_proof_as_owner`,
          arguments: [{ kind: 'result', index: 2 }],
        },
        // 6. order 0
        {
          kind: 'moveCall',
          label: 'place_order_0',
          target: `${DEEPBOOK_PACKAGE_ID}::pool::place_limit_order`,
          typeArguments: [SUI_TYPE, DBUSDC_TYPE],
          arguments: [
            { kind: 'object', id: '0xPOOL' },
            { kind: 'result', index: 2 },
            { kind: 'result', index: 5 },
            { kind: 'pure', type: 'u64', value: '1' },
            { kind: 'pure', type: 'u8', value: '0' },
            { kind: 'pure', type: 'u8', value: '0' },
            { kind: 'pure', type: 'u64', value: '1000000' },
            { kind: 'pure', type: 'u64', value: '500000000' },
            { kind: 'pure', type: 'bool', value: 'false' },
            { kind: 'pure', type: 'bool', value: 'false' },
            { kind: 'pure', type: 'u64', value: '1844674407370955161' },
            { kind: 'object', id: '0x6', object_kind: 'shared' },
          ],
        },
        // 7. proof for order 1
        {
          kind: 'moveCall',
          label: 'proof_order_1',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::generate_proof_as_owner`,
          arguments: [{ kind: 'result', index: 2 }],
        },
        // 8. order 1
        {
          kind: 'moveCall',
          label: 'place_order_1',
          target: `${DEEPBOOK_PACKAGE_ID}::pool::place_limit_order`,
          typeArguments: [SUI_TYPE, DBUSDC_TYPE],
          arguments: [
            { kind: 'object', id: '0xPOOL' },
            { kind: 'result', index: 2 },
            { kind: 'result', index: 7 },
            { kind: 'pure', type: 'u64', value: '2' },
            { kind: 'pure', type: 'u8', value: '0' },
            { kind: 'pure', type: 'u8', value: '0' },
            { kind: 'pure', type: 'u64', value: '1100000' },
            { kind: 'pure', type: 'u64', value: '500000000' },
            { kind: 'pure', type: 'bool', value: 'false' },
            { kind: 'pure', type: 'bool', value: 'false' },
            { kind: 'pure', type: 'u64', value: '1844674407370955161' },
            { kind: 'object', id: '0x6', object_kind: 'shared' },
          ],
        },
        // 9. share BM
        {
          kind: 'moveCall',
          label: 'share_bm',
          target: '0x2::transfer::public_share_object',
          typeArguments: [`${DEEPBOOK_PACKAGE_ID}::balance_manager::BalanceManager`],
          arguments: [{ kind: 'result', index: 2 }],
        },
      ],
    };

    const tx = buildTransactionFromPtb(ptb, SENDER);
    expect(tx).toBeDefined();
  });

  it('handles cancel_order with generate_proof + cancel', () => {
    const ptb: PtbInstructionsV1 = {
      _schema: '1.0',
      instructions: [
        // 0. generate_proof_as_owner
        {
          kind: 'moveCall',
          label: 'generate_proof',
          target: `${DEEPBOOK_PACKAGE_ID}::balance_manager::generate_proof_as_owner`,
          arguments: [
            { kind: 'object', id: '0xBM' },
          ],
        },
        // 1. cancel_order
        {
          kind: 'moveCall',
          label: 'cancel_order',
          target: `${DEEPBOOK_PACKAGE_ID}::pool::cancel_order`,
          typeArguments: [SUI_TYPE, DBUSDC_TYPE],
          arguments: [
            { kind: 'object', id: '0xPOOL' },
            { kind: 'object', id: '0xBM' },
            { kind: 'result', index: 0 },   // trade proof
            { kind: 'pure', type: 'u128', value: '170141183460488434792268035359116774101' },
            { kind: 'object', id: '0x6', object_kind: 'shared' },
          ],
        },
      ],
    };

    const tx = buildTransactionFromPtb(ptb, SENDER);
    expect(tx).toBeDefined();
  });

  it('resolves $sender placeholder in create_delegation PTB', () => {
    const ptb: PtbInstructionsV1 = {
      _schema: '1.0',
      instructions: [
        {
          kind: 'splitCoins',
          label: 'split_initial_balance',
          arguments: [
            { kind: 'gasCoin' },
            { kind: 'pure', type: 'u64', value: '100000000000' },
          ],
        },
        {
          kind: 'moveCall',
          label: 'create_delegation',
          target: `${DELEGATION_PACKAGE_ID}::delegation::create`,
          typeArguments: [SUI_TYPE],
          arguments: [
            { kind: 'pure', type: 'address', value: '$sender' },
            { kind: 'result', index: 0 },
            { kind: 'pure', type: 'u64', value: '500000000000' },
            { kind: 'pure', type: 'u64', value: '1717200000000' },
            { kind: 'object', id: '0x6', object_kind: 'shared' },
          ],
        },
      ],
    };

    const tx = buildTransactionFromPtb(ptb, SENDER);
    expect(tx).toBeDefined();
    // The $sender should have been resolved to the actual sender address
    // (we can't introspect the internal tx.pure.address call, but no throw = success)
  });
});
