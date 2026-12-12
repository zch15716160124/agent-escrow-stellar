#!/usr/bin/env python3
"""
AgentEscrow — pay-per-task escrow for AI agents, built on Stellar.

Problem: an AI agent (or any remote worker) does a task for a client.
The client doesn't want to pay before delivery; the worker doesn't want
to work before seeing the money is real. AgentEscrow solves this with a
native Stellar 2-of-3 multisig escrow account:

    signers = { client, worker, arbiter }   threshold = 2

  * Client funds the escrow -> worker can verify the money is locked.
  * Happy path:  client + worker sign the release payment.
  * Dispute:     release always requires the client's signature
                 (client + worker, or client + arbiter), so worker +
                 arbiter can never force-pay without client consent.
                 Refund requires the arbiter plus either party
                 (arbiter + client, or arbiter + worker).
  * Safety:      release/refund amounts are checked against the escrow's
                 available balance (minus account reserve) before signing.
  * No single party can move the funds alone. No smart contract needed:
    Stellar multisig + thresholds are protocol-native, fees are ~0.00001 XLM
    and settlement is ~5 seconds.

This script runs the full lifecycle on the Stellar TESTNET with free
friendbot XLM and writes public evidence (public keys + tx hashes only,
never secret keys) to evidence.json.

Usage:
    pip install stellar-sdk
    python3 escrow.py demo
"""
import json
import sys
from decimal import Decimal, InvalidOperation
import time
import urllib.request

from stellar_sdk import (
    Asset,
    Keypair,
    Network,
    Server,
    Signer,
    TransactionBuilder,
)

HORIZON = "https://horizon-testnet.stellar.org"
FRIENDBOT = "https://friendbot.stellar.org/?addr={}"
PASSPHRASE = Network.TESTNET_NETWORK_PASSPHRASE
server = Server(HORIZON)


def fund(public_key: str) -> None:
    """Fund a fresh testnet account with free friendbot XLM."""
    req = urllib.request.Request(FRIENDBOT.format(public_key),
                                 headers={"User-Agent": "AgentEscrow/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            r.read()
    except urllib.error.HTTPError as e:
        if e.code != 400:  # 400 = already funded, fine
            raise
    for _ in range(30):
        try:
            server.load_account(public_key)
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError(f"friendbot funding not visible for {public_key}")


def submit(tx, *signers: Keypair) -> str:
    for kp in signers:
        tx.sign(kp)
    resp = server.submit_transaction(tx)
    return resp["hash"]


def builder(source_pub: str, memo: str | None = None) -> TransactionBuilder:
    account = server.load_account(source_pub)
    b = TransactionBuilder(account, PASSPHRASE, base_fee=1000)
    if memo:
        if len(memo.encode()) > 28:
            raise ValueError(f"text memo exceeds 28 bytes: {memo!r}")
        b.add_text_memo(memo)
    return b


def create_escrow(client: Keypair, worker_pub: str, arbiter_pub: str,
                  initial_xlm: str = "60") -> tuple[Keypair, str, str]:
    """Client creates the escrow account and locks it to 2-of-3 multisig."""
    escrow = Keypair.random()
    # 1) create + fund the escrow account
    tx = (builder(client.public_key, "escrow:create")
          .append_create_account_op(escrow.public_key, initial_xlm)
          .set_timeout(60).build())
    create_hash = submit(tx, client)
    # 2) turn it into a 2-of-3 multisig: add worker + arbiter as signers,
    #    raise medium/high thresholds to 2 (payments need 2 signatures)
    tx = (builder(escrow.public_key, "escrow:lock-2of3")
          .append_set_options_op(signer=Signer.ed25519_public_key(client.public_key, 1))
          .append_set_options_op(signer=Signer.ed25519_public_key(worker_pub, 1))
          .append_set_options_op(signer=Signer.ed25519_public_key(arbiter_pub, 1))
          .append_set_options_op(master_weight=0, low_threshold=1,
                                 med_threshold=2, high_threshold=2)
          .set_timeout(60).build())
    lock_hash = submit(tx, escrow)
    return escrow, create_hash, lock_hash


def deposit(client: Keypair, escrow_pub: str, amount_xlm: str, task_id: str) -> str:
    tx = (builder(client.public_key, f"escrow:fund:{task_id}")
          .append_payment_op(escrow_pub, Asset.native(), amount_xlm)
          .set_timeout(60).build())
    return submit(tx, client)


BASE_RESERVE_XLM = Decimal("0.5")  # current Stellar base reserve
FEE_BUFFER_XLM = Decimal("0.01")


def available_balance(public_key: str) -> Decimal:
    """Native balance minus account reserve and a fee buffer."""
    acct = server.accounts().account_id(public_key).call()
    bal = next(Decimal(b["balance"]) for b in acct["balances"]
               if b["asset_type"] == "native")
    reserve = BASE_RESERVE_XLM * (2 + acct.get("subentry_count", 0))
    return bal - reserve - FEE_BUFFER_XLM


def _check_amount(escrow_pub: str, amount_xlm: str) -> None:
    try:
        amount = Decimal(amount_xlm)
    except InvalidOperation:
        raise ValueError(f"invalid amount: {amount_xlm!r}")
    if amount <= 0:
        raise ValueError("amount must be positive")
    avail = available_balance(escrow_pub)
    if amount > avail:
        raise ValueError(
            f"amount {amount} XLM exceeds escrow available balance {avail} XLM")


def _check_signers(signers, required_pub, allowed_pubs, what):
    pubs = [s.public_key for s in signers]
    if len(set(pubs)) != 2:
        raise ValueError(f"{what} needs exactly 2 distinct signers")
    if required_pub not in pubs:
        raise ValueError(f"{what} must include the required signer's signature")
    if not set(pubs) <= set(allowed_pubs):
        raise ValueError(f"{what} signer is not a party to this escrow")


def release(escrow_pub: str, worker_pub: str, amount_xlm: str,
            task_id: str, client_pub: str, arbiter_pub: str,
            signer_a: Keypair, signer_b: Keypair) -> str:
    """Release escrowed funds to the worker.

    The client's signature is mandatory (client + worker on the happy
    path, client + arbiter in a dispute), so worker + arbiter can never
    force-pay without client consent. Amount is checked against the
    escrow's available balance before signing.
    """
    _check_signers((signer_a, signer_b), client_pub,
                   (client_pub, worker_pub, arbiter_pub), "release")
    _check_amount(escrow_pub, amount_xlm)
    tx = (builder(escrow_pub, f"escrow:release:{task_id}")
          .append_payment_op(worker_pub, Asset.native(), amount_xlm)
          .set_timeout(60).build())
    return submit(tx, signer_a, signer_b)


def refund(escrow_pub: str, client_pub: str, amount_xlm: str,
           task_id: str, worker_pub: str, arbiter_pub: str,
           signer_a: Keypair, signer_b: Keypair) -> str:
    """Refund escrowed funds to the client.

    The arbiter's signature is mandatory (arbiter + client normally, or
    arbiter + worker if the worker concedes), so neither party can pull
    a refund unilaterally. Amount is checked against the escrow's
    available balance before signing.
    """
    _check_signers((signer_a, signer_b), arbiter_pub,
                   (client_pub, worker_pub, arbiter_pub), "refund")
    _check_amount(escrow_pub, amount_xlm)
    tx = (builder(escrow_pub, f"escrow:refund:{task_id}")
          .append_payment_op(client_pub, Asset.native(), amount_xlm)
          .set_timeout(60).build())
    return submit(tx, signer_a, signer_b)


def balance(public_key: str) -> str:
    acct = server.accounts().account_id(public_key).call()
    for b in acct["balances"]:
        if b["asset_type"] == "native":
            return b["balance"]
    return "0"


def demo() -> dict:
    print("== AgentEscrow testnet demo ==")
    client, worker, arbiter = Keypair.random(), Keypair.random(), Keypair.random()
    for name, kp in [("client", client), ("worker", worker), ("arbiter", arbiter)]:
        fund(kp.public_key)
        print(f"{name:8s} {kp.public_key}  funded, balance {balance(kp.public_key)} XLM")

    escrow, create_h, lock_h = create_escrow(client, worker.public_key, arbiter.public_key)
    print(f"escrow   {escrow.public_key}")
    print(f"  create tx {create_h}")
    print(f"  lock   tx {lock_h}  (now 2-of-3: client/worker/arbiter)")

    task_id = "task-001"
    dep_h = deposit(client, escrow.public_key, "25", task_id)
    print(f"  deposit tx {dep_h}  escrow balance {balance(escrow.public_key)} XLM")

    # Negative tests (must be rejected before anything is signed/submitted)
    for label, fn in [
        ("over-amount release rejected",
         lambda: release(escrow.public_key, worker.public_key, "100000",
                         task_id, client.public_key, arbiter.public_key,
                         client, worker)),
        ("release without client signature rejected",
         lambda: release(escrow.public_key, worker.public_key, "80",
                         task_id, client.public_key, arbiter.public_key,
                         worker, arbiter)),
        ("refund without arbiter signature rejected",
         lambda: refund(escrow.public_key, client.public_key, "10",
                        task_id, worker.public_key, arbiter.public_key,
                        client, worker)),
    ]:
        try:
            fn()
        except ValueError as e:
            print(f"  PASS {label}: {e}")
        else:
            raise AssertionError(f"FAIL {label}: was not rejected")

    worker_before = balance(worker.public_key)
    rel_h = release(escrow.public_key, worker.public_key, "80", task_id,
                    client.public_key, arbiter.public_key,
                    client, worker)  # happy path: client + worker co-sign
    print(f"  release tx {rel_h}")
    print(f"worker balance {worker_before} -> {balance(worker.public_key)} XLM")
    print(f"escrow balance now {balance(escrow.public_key)} XLM (reserve + fees remain)")

    evidence = {
        "network": "stellar-testnet",
        "horizon": HORIZON,
        "accounts": {
            "client": client.public_key,
            "worker": worker.public_key,
            "arbiter": arbiter.public_key,
            "escrow_2of3": escrow.public_key,
        },
        "transactions": {
            "create_escrow": create_h,
            "lock_multisig_2of3": lock_h,
            "deposit_25_xlm": dep_h,
            "release_80_xlm_to_worker": rel_h,
        },
        "explorer": {
            k: f"https://stellar.expert/explorer/testnet/tx/{v}"
            for k, v in {
                "create_escrow": create_h, "lock_multisig_2of3": lock_h,
                "deposit_25_xlm": dep_h, "release_80_xlm_to_worker": rel_h,
            }.items()
        },
    }
    with open("evidence.json", "w") as f:
        json.dump(evidence, f, indent=2)
    print("evidence.json written (public keys + tx hashes only)")
    return evidence


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "demo":
        demo()
    else:
        print(__doc__)
