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
   payment from escrow to worker.
3. **Dispute** — the arbiter co-signs with either side: arbiter + worker
   releases, arbiter + client refunds.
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
| Create escrow account | [`17bccff1…301a6`](https://stellar.expert/explorer/testnet/tx/17bccff1ad09ed6ddd7d2b293c0e2ae71dd2a5efbd3215886feb562a506301a6) |
| Lock to 2-of-3 multisig (client/worker/arbiter, master weight 0) | [`89119713…37b80`](https://stellar.expert/explorer/testnet/tx/89119713a1525c7148f26ba51509ebe8444c5e05c4a86efdcdb2fb3dc1a37b80) |
| Client deposits 25 XLM (memo `escrow:fund:task-001`) | [`231fee10…5ba01`](https://stellar.expert/explorer/testnet/tx/231fee102f6905ddbdf6bf2f63a35045fef600b4e1a8d3be0630e6687435ba01) |
| Release 80 XLM to worker, co-signed client+worker (memo `escrow:release:task-001`) | [`0d26cc59…73b3a`](https://stellar.expert/explorer/testnet/tx/0d26cc599dd4d6bc5495a841e2279599d3cf7a2ea5a12ed9b8a969ef90a73b3a) |

Accounts: escrow `GACQPCQ3CNNJTQWEZFSNWEFVPJALN634X46UFVYK6YL4WVSIW452SBRS`,
client `GCKVQFUUZZSLWRNMZW4RFPEAWDKM2QUMLSUJJ4BH5FSFP6JC7XNC3HFA`,
worker `GAKJGPUI3JDKM4KMPD4MCN2KJDQYDI46FQJAASW4AA4ACO7QSNBGLM4Q`,
arbiter `GAO2YYMSGT2YAAXCGHFQBEVUUEISR4IMXHT7ZHJ3ZC26QRCUFBS523QE`.
Worker balance went 10,000 → 10,080 XLM on release; the escrow retains
only its account reserve.

## Run it yourself

```bash
pip install stellar-sdk
python3 escrow.py demo
```

The demo generates fresh keypairs, funds them from the testnet friendbot
(`https://friendbot.stellar.org/?addr=<public-key>`), runs
create → lock → deposit → release against Horizon testnet
(`https://horizon-testnet.stellar.org`), and rewrites `evidence.json`
with the new public keys and transaction hashes. Secret keys are
ephemeral, generated in memory, and never written to disk.

Open `index.html` in a browser for a visual walkthrough of the flow with
links to the live testnet transactions.

## Architecture

- `escrow.py` — the whole protocol: `create_escrow()`, `deposit()`,
  `release()` plus the end-to-end `demo()`. ~180 lines, one dependency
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
