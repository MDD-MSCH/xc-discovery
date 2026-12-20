"""X COLLECTOR 0.2.1. Fixed-target, anonymous Solana Mainnet discovery."""
import http.client
import json
import re
import sys
import uuid

HOST = "x-collector.goldenhourlabs.tech"
ROOT = "/api/v1/"
MAX_BYTES = 4194304
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
DEMO_ADDR = "Dr8J13qoNdwNKH9cATwrG4Wyy6k3UnJQ8pgMQp6BSUZP"
DEMO_ACCOUNT = "CFea3zCs8DN8ZJy6puLRA8A7JokmN3fNc6xYWKjbzCtN"


class Stop(Exception):
    pass


def check(yes, reason="unexpected_response"):
    if not yes:
        raise Stop(reason)


def address(s):
    if not isinstance(s, str) or not 32 <= len(s) <= 44:
        return False
    value = 0
    for ch in s:
        if ch not in ALPHABET:
            return False
        value = value * 58 + ALPHABET.index(ch)
    return (len(s) - len(s.lstrip("1"))) + (value.bit_length() + 7) // 8 == 32


def count(n):
    check(type(n) is int and n >= 0)
    return n


def amount(s):
    check(isinstance(s, str) and re.fullmatch(r"[0-9]{1,20}", s))
    return int(s)


def unique(pairs):
    obj = dict(pairs)
    check(len(pairs) == len(obj))
    return obj


def request(path, wallet=None):
    scan = path == "discoveries"
    check((scan and address(wallet)) or
          (path in ("usage", "pricing", "capabilities", "health") and wallet is None),
          "invalid_request")
    headers = {"Accept": "application/json", "User-Agent": "XCollector-Hermes/0.2.1"}
    body = None
    if scan:
        headers.update({"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())})
        body = json.dumps(dict(blockchain="solana", network="mainnet", wallet=wallet))
    client = http.client.HTTPSConnection(HOST, timeout=12)
    try:
        client.request("POST" if scan else "GET", ROOT + path, body=body, headers=headers)
        response = client.getresponse()
        status = response.status
        if status == 429:
            raise Stop("rate_limit_or_cooldown")
        check(status == 200, "http_" + str(int(status)))
        check(response.getheader("Content-Type", "").split(";")[0].strip().lower() == "application/json")
        data = response.read(MAX_BYTES + 1)
        check(len(data) <= MAX_BYTES, "response_too_large")
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
        check(isinstance(obj, dict) and obj.get("ok") is True and obj.get("network") == "mainnet")
        check(path == "usage" or obj.get("blockchain") == "solana")
        return obj
    finally:
        client.close()


def summarize(obj, wallet):
    check(obj["ok"] is True and obj["blockchain"] == "solana" and obj["network"] == "mainnet")
    check(obj["wallet"] == wallet and obj["authorization"] == "read_only" and obj["nftDiscovery"] is False)
    check(isinstance(obj["accounts"], list))
    groups = {op: {"accounts": 0, "lamports": 0} for op in ("close_account", "excess_rent")}
    seen = set()
    skipped = 0
    for row in obj["accounts"]:
        acct = row["account"]
        check(address(acct) and acct not in seen and type(row["eligible"]) is bool)
        seen.add(acct)
        n = amount(row["recoverableLamports"])
        if not row["eligible"]:
            skipped += 1
            continue
        op = row["operation"]
        check(op in groups and row["restriction"] is None and 0 < n <= amount(row["lamports"]))
        if op == "close_account":
            check(amount(row["tokenAmount"]) == 0)
        else:
            check(n + amount(row["rentExemptMinimum"]) <= amount(row["lamports"]))
        groups[op]["accounts"] += 1
        groups[op]["lamports"] += n
    total = sum(g["lamports"] for g in groups.values())
    for group in groups.values():
        group["lamports"] = str(group["lamports"])
    sol, frac = divmod(total, 10**9)
    return dict(ok=True, source="anonymous_discovery",
                network="mainnet", operations=groups, excluded=skipped,
                grossLamports=str(total), grossSOL=f"{sol}.{frac:09d}",
                beforeFees=True, transactionCreated=False, review="https://" + HOST + "/")


def discover(wallet):
    """Called only after the owner approves this exact address."""
    return summarize(request("discoveries", wallet), wallet)


def owner_scan():
    # Never accept approval from flags, the environment, or redirected stdin.
    # This is a local operator workflow, not a sandbox for an untrusted shell.
    check(sys.stdin.isatty() and sys.stderr.isatty(), "interactive_terminal_required")
    print("Enter one PUBLIC Solana address only. Never enter a secret.", file=sys.stderr)
    wallet = input()
    check(address(wallet), "invalid_public_address")
    challenge = "SCAN " + wallet[-8:]
    print(f"Send {wallet} to https://{HOST} for one read-only Mainnet scan?\n"
          "This uses one anonymous scan on this host's IP (default 2 per 24 h). "
          "No signing or transactions.\n"
          f"Type {challenge} to proceed, anything else to cancel.", file=sys.stderr)
    check(input() == challenge, "cancelled")
    return discover(wallet)


def run(args):
    if args == ["demo"]:
        # Minimal projection of the API 1.4.2 synthetic discovery example.
        sample = dict(ok=True, blockchain="solana", network="mainnet", wallet=DEMO_ADDR,
                      authorization="read_only", nftDiscovery=False,
                      accounts=[dict(account=DEMO_ACCOUNT, eligible=True, restriction=None,
                                     operation="close_account", tokenAmount="0",
                                     lamports="2039280", recoverableLamports="2039280")])
        result = summarize(sample, DEMO_ADDR)
        return dict(ok=True, source="synthetic", grossSOL=result["grossSOL"],
                    message=f"Offline example only. One empty account could release "
                            f"{result['grossSOL']} SOL before fees. No excess rent. "
                            "No wallet was scanned, no account was closed and no SOL moved.")
    if args == ["health"]:
        h = request("health")
        return dict(ok=True, network="mainnet", ready=h["durableStore"] == h["recoveryLedger"] == "ready")
    if args == ["info"]:
        cap, use, price = (request(k) for k in ("capabilities", "usage", "pricing"))
        check(price["atomicUnit"] == "lamports" and "wallet" not in use)
        available = sorted({c["operation"] for c in cap["categories"]
                            if c["available"] is True and c["operation"] in ("close_account", "excess_rent")})
        return dict(ok=True, network="mainnet", availableOperations=available,
                    anonymousLimit=count(use["anonymousDiscoveryLimit"]),
                    verifiedLimit=count(use["verifiedDiscoveryLimit"]),
                    cooldownSeconds=count(use["discoveryCooldownSeconds"]),
                    serviceFeeBps=count(price["serviceFeeBps"]), remainingKnown=False)
    if args == ["owner-scan"]:
        return owner_scan()
    if args[:1] == ["preview"]:
        check(len(args) == 2, "preview_accepts_one_address_only")
        check(address(args[1]), "invalid_public_address")
        return dict(ok=True, source="offline_preview", network="mainnet",
                    addressFormatValid=True, scanPerformed=False, ownerActionRequired=True,
                    message="The address format is valid. No wallet was scanned. "
                            "Use the X COLLECTOR app for a live check.")
    raise Stop("expected_demo_info_health_preview_or_owner_scan")


def main(args):
    try:
        result = run(args)
    except (EOFError, KeyboardInterrupt):
        result = dict(ok=False, error="interrupted_outcome_unknown", retry=False)
    except Stop as err:
        result = dict(ok=False, error=str(err), retry=False)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        result = dict(ok=False, error="unexpected_response", retry=False)
    except (OSError, http.client.HTTPException):
        result = dict(ok=False, error="connection_failed_or_outcome_unknown", retry=False)
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
