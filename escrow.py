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
  * Dispute:     arbiter + either party sign (refund or release).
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
        b.add_text_memo(memo[:28])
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


def release(escrow_pub: str, worker_pub: str, amount_xlm: str,
            task_id: str, signer_a: Keypair, signer_b: Keypair) -> str:
    """Release escrowed funds to the worker. Requires any 2 of the 3 signers."""
    tx = (builder(escrow_pub, f"escrow:release:{task_id}")
          .append_payment_op(worker_pub, Asset.native(), amount_xlm)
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

    worker_before = balance(worker.public_key)
    rel_h = release(escrow.public_key, worker.public_key, "80", task_id,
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
