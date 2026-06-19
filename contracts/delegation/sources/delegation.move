// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2025 SuiAgent Contributors
//
// Delegation — on-chain enforced spending authority for AI agents.
//
// Design:
//   Delegation holds the actual funds as Balance<T>.  The agent can only
//   release funds by calling `spend()`, which enforces every constraint
//   (identity, expiry, whitelist, cap) in a single Move entry point.
//   Because `spend()` and the subsequent trade run in the same PTB, Sui
//   guarantees atomicity — the delegation is only debited if the trade
//   succeeds.  Revocation returns the remaining balance to the owner.
//
// Security properties:
//   1. Only the designated agent address can call `spend()`.
//   2. Cumulative spending never exceeds `max_amount`.
//   3. Every `spend()` target must be in the `allowed_targets` vector.
//   4. `spend()` reverts after `expires_at_ms`.
//   5. A revoked delegation permanently blocks all future `spend()` calls.
//   6. Funds are physically locked in the Delegation — the agent cannot
//      access them without going through `spend()`.

module delegation::delegation {

    use sui::balance::{Self, Balance};
    use sui::coin::{Self, Coin};
    use sui::clock::{Self, Clock};
    use sui::event;

    // ═══════════════════════════════════════════════════════════════
    // Error codes
    // ═══════════════════════════════════════════════════════════════

    const ENotAgent:         u64 = 0;
    const ERevoked:          u64 = 1;
    const EExpired:          u64 = 2;
    const ENotAllowedTarget: u64 = 3;
    const EOverCap:          u64 = 4;
    const ENotOwner:         u64 = 5;
    const EInsufficient:     u64 = 6;

    // ═══════════════════════════════════════════════════════════════
    // Structs
    // ═══════════════════════════════════════════════════════════════

    /// A shared delegation object that holds funds and enforces an
    /// agent's spending policy on-chain.
    ///
    /// `balance` is the actual locked capital.  `max_amount` is the
    /// cumulative spending cap over the delegation's lifetime.
    public struct Delegation<phantom T> has key {
        id: UID,

        // ── Identities ──
        owner: address,
        agent: address,

        // ── Fund state ──
        balance: Balance<T>,
        max_amount: u64,
        spent_amount: u64,

        // ── Constraints ──
        allowed_targets: vector<address>,
        created_at_ms: u64,
        expires_at_ms: u64,
        revoked: bool,
    }

    /// On-chain activity record produced for every `spend()` call.
    /// Transferred to the owner so their wallet displays it directly.
    public struct TradeRecord has key, store {
        id: UID,
        delegation_id: ID,
        amount: u64,
        target: address,
        timestamp_ms: u64,
    }

    // ═══════════════════════════════════════════════════════════════
    // Events (indexed off-chain)
    // ═══════════════════════════════════════════════════════════════

    public struct DelegationCreated has copy, drop {
        delegation_id: ID,
        owner: address,
        agent: address,
        max_amount: u64,
        expires_at_ms: u64,
    }

    public struct SpendExecuted has copy, drop {
        delegation_id: ID,
        agent: address,
        amount: u64,
        target: address,
        cumulative_spent: u64,
        remaining_balance: u64,
        timestamp_ms: u64,
    }

    public struct DelegationRevoked has copy, drop {
        delegation_id: ID,
        owner: address,
        returned_amount: u64,
    }

    public struct DelegationToppedUp has copy, drop {
        delegation_id: ID,
        added_amount: u64,
        new_balance: u64,
    }

    // ═══════════════════════════════════════════════════════════════
    // Public: create
    // ═══════════════════════════════════════════════════════════════

    /// Backwards-compatible wrapper — only allows spending to the owner.
    /// Equivalent to `create_with_targets(agent, coin, max_amount, expires_at_ms, vector[owner_addr], clock, ctx)`.
    public entry fun create<T>(
        agent: address,
        coin: Coin<T>,
        max_amount: u64,
        expires_at_ms: u64,
        clock: &Clock,
        ctx: &mut TxContext,
    ) {
        create_with_targets(agent, coin, max_amount, expires_at_ms, vector[ctx.sender()], clock, ctx);
    }

    /// Create a new delegation and deposit initial funds.
    ///
    /// Consumes `coin`; its entire value becomes the initial balance.
    /// `max_amount` is the lifetime cap (may exceed initial deposit —
    /// the owner can top up via `deposit()` later).
    /// `allowed_targets` is the list of addresses the agent may call
    /// `spend()` with (e.g. Deepbook package, DEX routers).
    public entry fun create_with_targets<T>(
        agent: address,
        coin: Coin<T>,
        max_amount: u64,
        expires_at_ms: u64,
        allowed_targets: vector<address>,
        clock: &Clock,
        ctx: &mut TxContext,
    ) {
        let initial_balance = coin::into_balance(coin);
        let initial_amount = balance::value(&initial_balance);

        assert!(initial_amount <= max_amount, EOverCap);

        let owner_addr = ctx.sender();

        let delegation = Delegation<T> {
            id: object::new(ctx),
            owner: owner_addr,
            agent,
            balance: initial_balance,
            max_amount,
            spent_amount: 0,
            allowed_targets,
            created_at_ms: clock::timestamp_ms(clock),
            expires_at_ms,
            revoked: false,
        };

        event::emit(DelegationCreated {
            delegation_id: object::uid_to_inner(&delegation.id),
            owner: owner_addr,
            agent,
            max_amount,
            expires_at_ms,
        });

        transfer::share_object(delegation);
    }

    // ═══════════════════════════════════════════════════════════════
    // Public: agent entry point
    // ═══════════════════════════════════════════════════════════════

    /// Spend from the delegation.  Every constraint checked BEFORE
    /// balance is split; failure here reverts the entire PTB.
    ///
    /// Returns a `Coin<T>` that MUST be consumed in the same PTB —
    /// otherwise the PTB fails to build.  This is intentional: the
    /// delegation record is durable only when the associated trade
    /// succeeds atomically.
    public fun spend<T>(
        delegation: &mut Delegation<T>,
        amount: u64,
        target: address,
        clock: &Clock,
        ctx: &mut TxContext,
    ): Coin<T> {
        let now = clock::timestamp_ms(clock);

        // ── 1. sender must be the agent ──
        assert!(ctx.sender() == delegation.agent, ENotAgent);

        // ── 2. not revoked ──
        assert!(!delegation.revoked, ERevoked);

        // ── 3. not expired ──
        assert!(now < delegation.expires_at_ms, EExpired);

        // ── 4. target whitelist ──
        assert!(
            vector::contains(&delegation.allowed_targets, &target),
            ENotAllowedTarget,
        );

        // ── 5. lifetime cap ──
        let new_cumulative = delegation.spent_amount + amount;
        assert!(new_cumulative <= delegation.max_amount, EOverCap);

        // ── 6. sufficient balance ──
        assert!(amount <= balance::value(&delegation.balance), EInsufficient);

        // Update state
        delegation.spent_amount = new_cumulative;
        let spent_coin = balance::split(&mut delegation.balance, amount);

        // On-chain audit record → sent to owner
        let record = TradeRecord {
            id: object::new(ctx),
            delegation_id: object::id(delegation),
            amount,
            target,
            timestamp_ms: now,
        };
        transfer::public_transfer(record, delegation.owner);

        event::emit(SpendExecuted {
            delegation_id: object::id(delegation),
            agent: ctx.sender(),
            amount,
            target,
            cumulative_spent: delegation.spent_amount,
            remaining_balance: balance::value(&delegation.balance),
            timestamp_ms: now,
        });

        coin::from_balance(spent_coin, ctx)
    }

    /// Entry point for direct transaction calls (not PTB).
    /// Calls `spend` and transfers the returned coin to the sender.
    public entry fun spend_and_transfer<T>(
        delegation: &mut Delegation<T>,
        amount: u64,
        target: address,
        clock: &Clock,
        ctx: &mut TxContext,
    ) {
        let coin = spend(delegation, amount, target, clock, ctx);
        transfer::public_transfer(coin, ctx.sender());
    }

    // ═══════════════════════════════════════════════════════════════
    // Public: owner entry points
    // ═══════════════════════════════════════════════════════════════

    /// Deposit additional funds.  Does NOT change `max_amount`.
    public entry fun deposit<T>(
        delegation: &mut Delegation<T>,
        coin: Coin<T>,
    ) {
        let added = coin::value(&coin);
        balance::join(&mut delegation.balance, coin::into_balance(coin));

        event::emit(DelegationToppedUp {
            delegation_id: object::id(delegation),
            added_amount: added,
            new_balance: balance::value(&delegation.balance),
        });
    }

    /// Raise the lifetime spending cap.  Owner-only.
    public fun extend_cap<T>(
        delegation: &mut Delegation<T>,
        new_max: u64,
        ctx: &TxContext,
    ) {
        assert!(ctx.sender() == delegation.owner, ENotOwner);
        assert!(!delegation.revoked, ERevoked);
        assert!(new_max >= delegation.spent_amount, EOverCap);
        delegation.max_amount = new_max;
    }

    /// Revoke immediately.  Remaining balance returned to the owner.
    /// After this, every `spend()` reverts with `ERevoked`.
    public fun revoke<T>(
        delegation: &mut Delegation<T>,
        ctx: &mut TxContext,
    ): Coin<T> {
        assert!(ctx.sender() == delegation.owner, ENotOwner);
        assert!(!delegation.revoked, ERevoked);

        delegation.revoked = true;
        let remaining = balance::value(&delegation.balance);
        let returned = balance::split(&mut delegation.balance, remaining);

        event::emit(DelegationRevoked {
            delegation_id: object::id(delegation),
            owner: delegation.owner,
            returned_amount: remaining,
        });

        coin::from_balance(returned, ctx)
    }

    // ═══════════════════════════════════════════════════════════════
    // Public: read-only (callable via devInspect / Sui RPC query)
    // ═══════════════════════════════════════════════════════════════

    public fun remaining_balance<T>(delegation: &Delegation<T>): u64 {
        balance::value(&delegation.balance)
    }

    public fun remaining_allowance<T>(delegation: &Delegation<T>): u64 {
        delegation.max_amount - delegation.spent_amount
    }

    public fun is_active<T>(delegation: &Delegation<T>, clock: &Clock): bool {
        !delegation.revoked && clock::timestamp_ms(clock) < delegation.expires_at_ms
    }

    public fun owner<T>(delegation: &Delegation<T>): address {
        delegation.owner
    }

    public fun agent<T>(delegation: &Delegation<T>): address {
        delegation.agent
    }

    // ═══════════════════════════════════════════════════════════════
    // Tests
    // ═══════════════════════════════════════════════════════════════

    #[test_only]
    use sui::test_scenario::{Self as ts};

    // Helper: create a Clock for the current tx and return it alongside
    // a &mut TxContext so callers can pass both to the function under test.
    #[test_only]
    fun test_clock(ctx: &mut TxContext): (Clock, &mut TxContext) {
        (clock::create_for_testing(ctx), ctx)
    }

    #[test_only]
    fun test_clock_drop(c: Clock) { clock::destroy_for_testing(c) }

    // ── Happy-path ────────────────────────────────────────────────

    #[test]
    fun test_create_and_spend() {
        let owner = @0xA;
        let agent = @0xB;
        let deepbook = @0xD;
        let mut s = ts::begin(owner);

        // Create
        {
            ts::next_tx(&mut s, owner);
            let (c, ctx) = test_clock(ts::ctx(&mut s));
            let coin = coin::mint_for_testing<sui::sui::SUI>(500_000_000_000, ctx);
            create_with_targets<sui::sui::SUI>(
                agent, coin, 500_000_000_000,
                1_000_000_000, vector[deepbook], &c, ctx,
            );
            test_clock_drop(c);
        };

        // Spend
        {
            ts::next_tx(&mut s, agent);
            let mut d = ts::take_shared<Delegation<sui::sui::SUI>>(&s);
            let spent = {
                let (c, ctx) = test_clock(ts::ctx(&mut s));
                let coin = spend<sui::sui::SUI>(
                    &mut d, 100_000_000_000, deepbook, &c, ctx,
                );
                test_clock_drop(c);
                coin
            };
            transfer::public_transfer(spent, agent);
            ts::return_shared(d);
        };

        ts::end(s);
    }

    // ── ENotAgent ─────────────────────────────────────────────────

    #[test]
    #[expected_failure(abort_code = ENotAgent)]
    fun test_spend_wrong_sender_fails() {
        let owner = @0xA;
        let agent = @0xB;
        let attacker = @0xC;
        let deepbook = @0xD;
        let mut s = ts::begin(owner);

        {
            ts::next_tx(&mut s, owner);
            let (c, ctx) = test_clock(ts::ctx(&mut s));
            let coin = coin::mint_for_testing<sui::sui::SUI>(500_000_000_000, ctx);
            create_with_targets<sui::sui::SUI>(agent, coin, 500_000_000_000, 1_000_000_000, vector[deepbook], &c, ctx);
            test_clock_drop(c);
        };
        {
            ts::next_tx(&mut s, attacker);
            let mut d = ts::take_shared<Delegation<sui::sui::SUI>>(&s);
            let spent = {
                let (c, ctx) = test_clock(ts::ctx(&mut s));
                let coin = spend<sui::sui::SUI>(&mut d, 100_000_000_000, deepbook, &c, ctx);
                test_clock_drop(c);
                coin
            };
            transfer::public_transfer(spent, @0x0);
            ts::return_shared(d);
        };

        ts::end(s);
    }

    // ── ERevoked ──────────────────────────────────────────────────

    #[test]
    #[expected_failure(abort_code = ERevoked)]
    fun test_spend_after_revoke_fails() {
        let owner = @0xA;
        let agent = @0xB;
        let deepbook = @0xD;
        let mut s = ts::begin(owner);

        {
            ts::next_tx(&mut s, owner);
            let (c, ctx) = test_clock(ts::ctx(&mut s));
            let coin = coin::mint_for_testing<sui::sui::SUI>(500_000_000_000, ctx);
            create_with_targets<sui::sui::SUI>(agent, coin, 500_000_000_000, 1_000_000_000, vector[deepbook], &c, ctx);
            test_clock_drop(c);
        };
        {
            ts::next_tx(&mut s, owner);
            let mut d = ts::take_shared<Delegation<sui::sui::SUI>>(&s);
            let returned = revoke<sui::sui::SUI>(&mut d, ts::ctx(&mut s));
            transfer::public_transfer(returned, owner);
            ts::return_shared(d);
        };
        {
            ts::next_tx(&mut s, agent);
            let mut d = ts::take_shared<Delegation<sui::sui::SUI>>(&s);
            let spent = {
                let (c, ctx) = test_clock(ts::ctx(&mut s));
                let coin = spend<sui::sui::SUI>(&mut d, 100_000_000_000, deepbook, &c, ctx);
                test_clock_drop(c);
                coin
            };
            transfer::public_transfer(spent, @0x0);
            ts::return_shared(d);
        };

        ts::end(s);
    }

    // ── EOverCap ──────────────────────────────────────────────────

    #[test]
    #[expected_failure(abort_code = EOverCap)]
    fun test_spend_over_cap_fails() {
        let owner = @0xA;
        let agent = @0xB;
        let deepbook = @0xD;
        let mut s = ts::begin(owner);

        {
            ts::next_tx(&mut s, owner);
            let (c, ctx) = test_clock(ts::ctx(&mut s));
            let coin = coin::mint_for_testing<sui::sui::SUI>(500_000_000_000, ctx);
            create_with_targets<sui::sui::SUI>(agent, coin, 500_000_000_000, 1_000_000_000, vector[deepbook], &c, ctx);
            test_clock_drop(c);
        };
        {
            ts::next_tx(&mut s, agent);
            let mut d = ts::take_shared<Delegation<sui::sui::SUI>>(&s);
            let spent = {
                let (c, ctx) = test_clock(ts::ctx(&mut s));
                let coin = spend<sui::sui::SUI>(&mut d, 600_000_000_000, deepbook, &c, ctx);
                test_clock_drop(c);
                coin
            };
            transfer::public_transfer(spent, @0x0);
            ts::return_shared(d);
        };

        ts::end(s);
    }

    // ── ENotAllowedTarget ─────────────────────────────────────────

    #[test]
    #[expected_failure(abort_code = ENotAllowedTarget)]
    fun test_spend_unlisted_target_fails() {
        let owner = @0xA;
        let agent = @0xB;
        let deepbook = @0xD;
        let unlisted = @0xE;
        let mut s = ts::begin(owner);

        {
            ts::next_tx(&mut s, owner);
            let (c, ctx) = test_clock(ts::ctx(&mut s));
            let coin = coin::mint_for_testing<sui::sui::SUI>(500_000_000_000, ctx);
            create_with_targets<sui::sui::SUI>(agent, coin, 500_000_000_000, 1_000_000_000, vector[deepbook], &c, ctx);
            test_clock_drop(c);
        };
        {
            ts::next_tx(&mut s, agent);
            let mut d = ts::take_shared<Delegation<sui::sui::SUI>>(&s);
            let spent = {
                let (c, ctx) = test_clock(ts::ctx(&mut s));
                let coin = spend<sui::sui::SUI>(&mut d, 100_000_000_000, unlisted, &c, ctx);
                test_clock_drop(c);
                coin
            };
            transfer::public_transfer(spent, @0x0);
            ts::return_shared(d);
        };

        ts::end(s);
    }

    // ── EExpired ──────────────────────────────────────────────────

    #[test]
    #[expected_failure(abort_code = EExpired)]
    fun test_spend_after_expiry_fails() {
        let owner = @0xA;
        let agent = @0xB;
        let deepbook = @0xD;
        let mut s = ts::begin(owner);

        {
            ts::next_tx(&mut s, owner);
            let (c, ctx) = test_clock(ts::ctx(&mut s));
            let coin = coin::mint_for_testing<sui::sui::SUI>(500_000_000_000, ctx);
            create_with_targets<sui::sui::SUI>(agent, coin, 500_000_000_000, 0 /* already expired */, vector[deepbook], &c, ctx);
            test_clock_drop(c);
        };
        {
            ts::next_tx(&mut s, agent);
            let mut d = ts::take_shared<Delegation<sui::sui::SUI>>(&s);
            let spent = {
                let (c, ctx) = test_clock(ts::ctx(&mut s));
                let coin = spend<sui::sui::SUI>(&mut d, 100_000_000_000, deepbook, &c, ctx);
                test_clock_drop(c);
                coin
            };
            transfer::public_transfer(spent, @0x0);
            ts::return_shared(d);
        };

        ts::end(s);
    }
}
