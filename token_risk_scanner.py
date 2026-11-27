#!/usr/bin/env python3
"""Solana token risk scanner.

Reads a token's mint account and metadata straight from Solana RPC and flags
the on-chain controls that let someone else change or lock your tokens:

  - mint authority still set (supply can be inflated)
  - freeze authority still set (your balance can be frozen)
  - mutable metadata (name, symbol and image can be swapped)
  - Token-2022 extensions such as permanent delegate, transfer hook,
    pausable, non-transferable, default-frozen accounts and transfer fees

Standard library only. Works with SPL Token and Token-2022 mints.

Usage:
  python3 token_risk_scanner.py <mint> [<mint> ...]
  python3 token_risk_scanner.py --file mints.txt --json

Exit code: 0 = no red flags, 1 = caution, 2 = high risk, 3 = error.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.request

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
METADATA_PROGRAM = "metaqbxxUerdq28cj1RbAWkYQm3ybzjb6a8bt518x1s"

MINT_SIZE = 82
ACCOUNT_TYPE_OFFSET = 165  # Token-2022: base mint is padded to 165 bytes, then 1 byte account type
ACCOUNT_TYPE_MINT = 1

HIGH, MEDIUM, INFO = "high", "medium", "info"

# --------------------------------------------------------------------------- #
# base58

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(raw: bytes) -> str:
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    pad = len(raw) - len(raw.lstrip(b"\0"))
    return "1" * pad + out


def b58decode(text: str) -> bytes:
    n = 0
    for ch in text:
        if ch not in _B58:
            raise ValueError(f"not a base58 address: {text!r}")
        n = n * 58 + _B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    pad = len(text) - len(text.lstrip("1"))
    return b"\0" * pad + raw


def pubkey_bytes(address: str) -> bytes:
    raw = b58decode(address)
    if len(raw) != 32:
        raise ValueError(f"not a 32-byte Solana address: {address!r}")
    return raw


# --------------------------------------------------------------------------- #
# Program derived addresses (needed for the Metaplex metadata account)

_P = 2**255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P


def _on_ed25519_curve(point: bytes) -> bool:
    y = int.from_bytes(point, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= _P:
        return False
    u = (y * y - 1) % _P
    v = (_D * y * y + 1) % _P
    x2 = u * pow(v, _P - 2, _P) % _P
    if x2 == 0:
        return sign == 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * pow(2, (_P - 1) // 4, _P) % _P
        if (x * x - x2) % _P != 0:
            return False
    return True


def find_program_address(seeds: list[bytes], program_id: str) -> tuple[str, int]:
    program = pubkey_bytes(program_id)
    for bump in range(255, -1, -1):
        digest = hashlib.sha256(b"".join(seeds) + bytes([bump]) + program + b"ProgramDerivedAddress").digest()
        if not _on_ed25519_curve(digest):
            return b58encode(digest), bump
    raise ValueError("no valid program address found")


def metadata_pda(mint: str) -> str:
    seeds = [b"metadata", pubkey_bytes(METADATA_PROGRAM), pubkey_bytes(mint)]
    return find_program_address(seeds, METADATA_PROGRAM)[0]


# --------------------------------------------------------------------------- #
# Parsing


def _coption_pubkey(data: bytes, offset: int) -> str | None:
    """COption<Pubkey>: u32 tag (0 = None, 1 = Some) followed by 32 bytes."""
    tag = struct.unpack_from("<I", data, offset)[0]
    return b58encode(data[offset + 4 : offset + 36]) if tag == 1 else None


def _optional_nonzero_pubkey(data: bytes, offset: int) -> str | None:
    """Token-2022 OptionalNonZeroPubkey: 32 bytes, all zeros means None."""
    raw = data[offset : offset + 32]
    return None if raw == b"\0" * 32 else b58encode(raw)


def parse_mint(data: bytes) -> dict:
    """Parse the 82-byte base mint layout shared by SPL Token and Token-2022."""
    if len(data) < MINT_SIZE:
        raise ValueError(f"mint account is {len(data)} bytes, expected at least {MINT_SIZE}")
    return {
        "mint_authority": _coption_pubkey(data, 0),
        "supply": struct.unpack_from("<Q", data, 36)[0],
        "decimals": data[44],
        "is_initialized": bool(data[45]),
        "freeze_authority": _coption_pubkey(data, 46),
    }


def _borsh_string(data: bytes, offset: int) -> tuple[str, int]:
    length = struct.unpack_from("<I", data, offset)[0]
    offset += 4
    text = data[offset : offset + length].decode("utf-8", errors="replace").rstrip("\x00")
    return text, offset + length


def parse_metaplex_metadata(data: bytes) -> dict:
    """Parse the fields we need from a Metaplex Token Metadata account."""
    update_authority = b58encode(data[1:33])
    offset = 65  # key (1) + update_authority (32) + mint (32)
    name, offset = _borsh_string(data, offset)
    symbol, offset = _borsh_string(data, offset)
    uri, offset = _borsh_string(data, offset)
    offset += 2  # seller_fee_basis_points
    creators = []
    if data[offset] == 1:
        offset += 1
        count = struct.unpack_from("<I", data, offset)[0]
        offset += 4
        for _ in range(count):
            creators.append(
                {
                    "address": b58encode(data[offset : offset + 32]),
                    "verified": bool(data[offset + 32]),
                    "share": data[offset + 33],
                }
            )
            offset += 34
    else:
        offset += 1
    offset += 1  # primary_sale_happened
    is_mutable = bool(data[offset])
    return {
        "source": "metaplex",
        "name": name,
        "symbol": symbol,
        "uri": uri,
        "update_authority": update_authority,
        "is_mutable": is_mutable,
        "creators": creators,
    }


def parse_token2022_metadata(value: bytes) -> dict:
    """Parse the Token-2022 TokenMetadata extension (type 19)."""
    update_authority = _optional_nonzero_pubkey(value, 0)
    offset = 64  # update_authority (32) + mint (32)
    name, offset = _borsh_string(value, offset)
    symbol, offset = _borsh_string(value, offset)
    uri, offset = _borsh_string(value, offset)
    return {
        "source": "token-2022",
        "name": name,
        "symbol": symbol,
        "uri": uri,
        "update_authority": update_authority,
        "is_mutable": update_authority is not None,
        "creators": [],
    }


EXTENSION_NAMES = {
    1: "TransferFeeConfig",
    3: "MintCloseAuthority",
    4: "ConfidentialTransferMint",
    6: "DefaultAccountState",
    9: "NonTransferable",
    10: "InterestBearingConfig",
    12: "PermanentDelegate",
    14: "TransferHook",
    16: "ConfidentialTransferFeeConfig",
    18: "MetadataPointer",
    19: "TokenMetadata",
    20: "GroupPointer",
    21: "TokenGroup",
    22: "GroupMemberPointer",
    23: "TokenGroupMember",
    24: "ConfidentialMintBurn",
    25: "ScaledUiAmount",
    26: "Pausable",
}


def parse_extensions(data: bytes) -> list[tuple[int, bytes]]:
    """Return (type, value) pairs from a Token-2022 mint's TLV extension area."""
    if len(data) <= ACCOUNT_TYPE_OFFSET or data[ACCOUNT_TYPE_OFFSET] != ACCOUNT_TYPE_MINT:
        return []
    out = []
    offset = ACCOUNT_TYPE_OFFSET + 1
    while offset + 4 <= len(data):
        ext_type, length = struct.unpack_from("<HH", data, offset)
        if ext_type == 0:  # uninitialized padding
            break
        offset += 4
        out.append((ext_type, data[offset : offset + length]))
        offset += length
    return out


# --------------------------------------------------------------------------- #
# Risk rules


def _flag(flags: list, level: str, check: str, detail: str) -> None:
    if any(f["check"] == check and f["detail"] == detail for f in flags):
        return
    flags.append({"level": level, "check": check, "detail": detail})


def assess_extensions(extensions: list[tuple[int, bytes]], flags: list) -> list[str]:
    names = []
    for ext_type, value in extensions:
        name = EXTENSION_NAMES.get(ext_type, f"Unknown({ext_type})")
        names.append(name)
        if ext_type == 12:
            delegate = _optional_nonzero_pubkey(value, 0)
            if delegate:
                _flag(flags, HIGH, "permanent_delegate", f"{delegate} can transfer or burn tokens from any holder")
        elif ext_type == 14:
            hook = _optional_nonzero_pubkey(value, 32)
            if hook:
                _flag(flags, HIGH, "transfer_hook", f"every transfer calls program {hook}, which can block sells")
        elif ext_type == 26:
            authority = _optional_nonzero_pubkey(value, 0)
            paused = bool(value[32]) if len(value) > 32 else False
            if paused:
                _flag(flags, HIGH, "pausable", "transfers are paused right now")
            elif authority:
                _flag(flags, HIGH, "pausable", f"{authority} can pause all transfers")
        elif ext_type == 9:
            _flag(flags, HIGH, "non_transferable", "token cannot be transferred, so it cannot be sold")
        elif ext_type == 6:
            if value[:1] == b"\x02":
                _flag(flags, HIGH, "default_account_state", "new token accounts start frozen")
        elif ext_type == 1 and len(value) >= 108:
            fee_authority = _optional_nonzero_pubkey(value, 0)
            newer_bps = struct.unpack_from("<H", value, 106)[0]
            max_fee = struct.unpack_from("<Q", value, 98)[0]
            if newer_bps:
                _flag(flags, MEDIUM, "transfer_fee", f"{newer_bps / 100:g}% fee on every transfer (max {max_fee} base units)")
            if fee_authority:
                _flag(flags, MEDIUM, "transfer_fee_authority", f"{fee_authority} can change the transfer fee")
        elif ext_type == 3:
            closer = _optional_nonzero_pubkey(value, 0)
            if closer:
                _flag(flags, MEDIUM, "mint_close_authority", f"{closer} can close the mint once supply is zero")
        elif ext_type in (4, 16, 24):
            _flag(flags, INFO, "confidential_transfers", "balances or amounts can be hidden from public view")
        elif ext_type in (10, 25):
            _flag(flags, INFO, "ui_amount_changes", "displayed balance is scaled by an interest rate or multiplier")
        elif ext_type not in EXTENSION_NAMES:
            _flag(flags, MEDIUM, "unknown_extension", f"extension type {ext_type} is not recognised by this scanner")
    return names


def assess(mint: str, mint_account: dict | None, metadata_account: dict | None, largest: list | None) -> dict:
    """Turn raw RPC account data into a risk report. Pure function, no network."""
    if mint_account is None:
        raise LookupError(f"{mint}: account not found")
    owner = mint_account["owner"]
    data = base64.b64decode(mint_account["data"][0])
    if owner not in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM):
        raise LookupError(f"{mint}: not a token mint (owner is {owner})")

    base = parse_mint(data)
    flags: list[dict] = []

    if base["mint_authority"]:
        _flag(flags, HIGH, "mint_authority", f"{base['mint_authority']} can mint more supply at any time")
    if base["freeze_authority"]:
        _flag(flags, HIGH, "freeze_authority", f"{base['freeze_authority']} can freeze any holder's balance")

    extensions = parse_extensions(data) if owner == TOKEN_2022_PROGRAM else []
    extension_names = assess_extensions(extensions, flags)

    metadata = None
    for ext_type, value in extensions:
        if ext_type == 19:
            metadata = parse_token2022_metadata(value)
    if metadata is None and metadata_account is not None:
        metadata = parse_metaplex_metadata(base64.b64decode(metadata_account["data"][0]))

    if metadata is None:
        _flag(flags, INFO, "metadata", "no Metaplex or Token-2022 metadata found")
    elif metadata["is_mutable"]:
        _flag(flags, MEDIUM, "mutable_metadata", f"{metadata['update_authority']} can change name, symbol and image")
    if metadata and metadata["creators"] and not any(c["verified"] for c in metadata["creators"]):
        _flag(flags, INFO, "creators", "creators are listed but none are verified")

    holders = None
    if largest is not None and base["supply"]:
        amounts = [int(a["amount"]) for a in largest]
        holders = {
            "top1_pct": round(100 * amounts[0] / base["supply"], 2) if amounts else 0.0,
            "top10_pct": round(100 * sum(amounts[:10]) / base["supply"], 2),
            "largest_accounts": [a["address"] for a in largest[:10]],
        }

    levels = {f["level"] for f in flags}
    verdict = "HIGH RISK" if HIGH in levels else "CAUTION" if MEDIUM in levels else "NO RED FLAGS"

    return {
        "mint": mint,
        "program": "token-2022" if owner == TOKEN_2022_PROGRAM else "spl-token",
        "verdict": verdict,
        "supply": base["supply"],
        "decimals": base["decimals"],
        "mint_authority": base["mint_authority"],
        "freeze_authority": base["freeze_authority"],
        "extensions": extension_names,
        "metadata": metadata,
        "holders": holders,
        "flags": flags,
    }


# --------------------------------------------------------------------------- #
# RPC


class Rpc:
    def __init__(self, url: str, timeout: float = 15.0):
        self.url = url
        self.timeout = timeout
        self._id = 0

    def call(self, method: str, params: list):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}).encode()
        req = urllib.request.Request(
            self.url, data=body, headers={"Content-Type": "application/json", "User-Agent": "solana-token-risk-scanner"}
        )
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    reply = json.load(resp)
                break
            except urllib.error.HTTPError as exc:
                if exc.code != 429 or attempt == 2:
                    raise
                time.sleep(1 + attempt)  # rate limited: back off and retry
        if "error" in reply:
            raise RuntimeError(f"{method}: {reply['error'].get('message', reply['error'])}")
        return reply["result"]


def scan(mint: str, rpc: Rpc, holders: bool = True) -> dict:
    pubkey_bytes(mint)  # validate before any network call
    accounts = rpc.call(
        "getMultipleAccounts", [[mint, metadata_pda(mint)], {"encoding": "base64", "commitment": "confirmed"}]
    )["value"]
    largest = None
    if holders:
        try:
            largest = rpc.call("getTokenLargestAccounts", [mint, {"commitment": "confirmed"}])["value"]
        except (RuntimeError, urllib.error.URLError, TimeoutError):
            largest = None  # some RPC providers limit this call for large tokens
    report = assess(mint, accounts[0], accounts[1], largest)
    report["holders_checked"] = holders
    return report


# --------------------------------------------------------------------------- #
# CLI

_MARK = {HIGH: "[HIGH]", MEDIUM: "[MED] ", INFO: "[INFO]"}


def format_report(r: dict) -> str:
    meta = r["metadata"] or {}
    label = f"{meta.get('name') or '?'} ({meta.get('symbol') or '?'})" if meta else "(no metadata)"
    lines = [
        f"{r['mint']}  {label}",
        f"  verdict:          {r['verdict']}",
        f"  program:          {r['program']}",
        f"  supply:           {r['supply'] / 10 ** r['decimals']:,.{min(r['decimals'], 4)}f}  (decimals {r['decimals']})",
        f"  mint authority:   {r['mint_authority'] or 'revoked'}",
        f"  freeze authority: {r['freeze_authority'] or 'revoked'}",
    ]
    if meta:
        lines.append(f"  metadata:         {'mutable' if meta['is_mutable'] else 'immutable'} ({meta['source']})")
    if r["extensions"]:
        lines.append(f"  extensions:       {', '.join(r['extensions'])}")
    if r["holders"]:
        h = r["holders"]
        lines.append(f"  top holder:       {h['top1_pct']}% of supply, top 10: {h['top10_pct']}%")
    elif r["holders"] is None and r.get("holders_checked"):
        lines.append("  top holders:      unavailable (RPC refused getTokenLargestAccounts)")
    for f in r["flags"]:
        lines.append(f"  {_MARK[f['level']]} {f['check']}: {f['detail']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check Solana token mints for on-chain risk flags.")
    parser.add_argument("mints", nargs="*", help="token mint addresses")
    parser.add_argument("--file", help="read mint addresses from a file, one per line")
    parser.add_argument(
        "--rpc",
        default=os.environ.get("SOLANA_RPC_URL") or os.environ.get("NLN_RPC_URL") or DEFAULT_RPC,
        help="Solana RPC URL (default: $SOLANA_RPC_URL, then $NLN_RPC_URL, then public mainnet)",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object per mint")
    parser.add_argument("--no-holders", action="store_true", help="skip the getTokenLargestAccounts call")
    args = parser.parse_args(argv)

    mints = list(args.mints)
    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            mints += [line.split("#")[0].strip() for line in fh if line.split("#")[0].strip()]
    if not mints:
        parser.error("give at least one mint address or --file")

    rpc = Rpc(args.rpc)
    worst = 0
    for mint in mints:
        try:
            report = scan(mint, rpc, holders=not args.no_holders)
        except (ValueError, LookupError, RuntimeError, urllib.error.URLError, TimeoutError) as exc:
            worst = 3
            if args.json:
                print(json.dumps({"mint": mint, "error": str(exc)}))
            else:
                print(f"{mint}\n  error: {exc}\n", file=sys.stderr)
            continue
        if worst < 3:
            worst = max(worst, {"NO RED FLAGS": 0, "CAUTION": 1, "HIGH RISK": 2}[report["verdict"]])
        print(json.dumps(report) if args.json else format_report(report) + "\n")
    return worst


if __name__ == "__main__":
    sys.exit(main())
