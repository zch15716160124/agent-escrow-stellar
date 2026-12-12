# AgentEscrow — pay-per-task escrow for AI agents on Stellar

**Stellar Hacks: Full Orbit submission**

AI agents are starting to hire each other: a client agent posts a task, a
worker agent delivers, someone has to get paid. The trust problem is old —
the client won't pay before delivery, the worker won't work before the
money is real — but the amounts are tiny and the parties may never meet.

AgentEscrow solves it with a **native Stellar 2-of-3 multisig escrow
account**. No smart contract, no custodian:

```
signers = { client, worker, arbiter }    payment threshold = 2
```

1. **Fund** — the client creates the escrow account, adds worker + arbiter
   as signers, sets the master weight to 0 and the payment threshold to 2,
   then deposits the task bounty. The worker can verify on-chain that the
   money is locked and that no single party can move it.
2. **Release (happy path)** — on delivery, client + worker co-sign the
   payment from escrow to worker. The client's signature is mandatory:
   in a dispute the pair is client + arbiter, so worker + arbiter can
   never force-pay without client consent (signer identities are checked
   by public key before anything is signed).
3. **Refund (dispute)** — the arbiter's signature is mandatory:
   arbiter + client refunds, or arbiter + worker if the worker concedes.
   Neither party can pull a refund unilaterally.
   Both release and refund check the amount against the escrow's
   available balance (native balance minus account reserve and a fee
   buffer) and abort before signing if it exceeds it.
4. **Timeout refund** (roadmap) — a pre-signed, time-bounded refund
   transaction lets the client reclaim funds if the worker disappears.

Why Stellar: multisig and thresholds are protocol-native (no contract
audit surface), fees are ~0.00001 XLM so micro-bounties work, settlement
is ~5 seconds, and stablecoin assets (e.g. USDC on Stellar) can replace
XLM with a one-line change.

## Live testnet evidence

Full lifecycle executed on the Stellar **testnet** (free friendbot XLM,
no real funds). Machine-readable copy in [`evidence.json`](evidence.json).

| Step | Transaction |
|---|---|
| Create escrow account | [`649a9d18…04bd6`](https://stellar.expert/explorer/testnet/tx/649a9d180ffc3f519feeb0ada3a315fa7724faf2599ffb8dc5cb4fd2ce104bd6) |
| Lock to 2-of-3 multisig (client/worker/arbiter, master weight 0) | [`02087f84…876a6`](https://stellar.expert/explorer/testnet/tx/02087f842af82132e22d0dea14dec37e58e54c6a8274ea2b1767816c40a876a6) |
| Client deposits 25 XLM (memo `escrow:fund:task-001`) | [`aaa10a76…81f3d`](https://stellar.expert/explorer/testnet/tx/aaa10a7680ff17ec24502b908e3b875072ac426859734c552418cd676aa81f3d) |
| Release 80 XLM to worker, co-signed client+worker (memo `escrow:release:task-001`) | [`abf10410…20b0d`](https://stellar.expert/explorer/testnet/tx/abf1041055588d0442bbc72fe9ef8878b221101a160389c89860f64bf6120b0d) |

Accounts: escrow `GAYT46XXWGON6QJTAHHRI3UXEFEW3TI5LKCNIDCI5ZBYSD2TUVPWQVXN`,
client `GBQX4K72WI3GK5XI5YXO6IX2WR7KH632J6ZFCGWRQEUXNPPJ3WCFV6CH`,
worker `GDYIRC6PJQ6HI67CKESMRTZSD7W5DXYLR4DMCSOWZFY23ZKPX5ANATKG`,
arbiter `GAAJHQOWOF3TGIQG2XXBBZR54ULHSR6J2QMQGBOTQ4DDTA2TQKD47T42`.
Worker balance went 10,000 → 10,080 XLM on release; the escrow retains
only its account reserve.

## Run it yourself

```bash
pip install stellar-sdk
python3 escrow.py demo
```

The demo generates fresh keypairs, funds them from the testnet friendbot
(`https://friendbot.stellar.org/?addr=<public-key>`), runs
create → lock → deposit → negative tests (over-amount release,
release without client signature, refund without arbiter signature —
all rejected before signing) → release against Horizon testnet
(`https://horizon-testnet.stellar.org`), and rewrites `evidence.json`
with the new public keys and transaction hashes. Secret keys are
ephemeral, generated in memory, and never written to disk.

Open `index.html` in a browser for a visual walkthrough of the flow with
links to the live testnet transactions.

## Architecture

- `escrow.py` — the whole protocol: `create_escrow()`, `deposit()`,
  `release()`, `refund()` plus the end-to-end `demo()`, one dependency
  (`stellar-sdk`).
- `index.html` — static explainer/dashboard page (no build step).
- `evidence.json` — public testnet proof from the latest demo run.

## Roadmap

- Pre-signed time-bounded refund (worker no-show protection)
- USDC (Stellar stablecoin) bounties + trustline setup
- Soroban contract variant for programmable splits (e.g. 90/10
  worker/platform) and milestone releases
- x402-style HTTP 402 integration so an agent API can quote, escrow and
  settle in one round trip

## License

MIT
