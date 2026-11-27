"""Offline tests: build account bytes by hand and check what the scanner reports.

Run: python3 -m unittest discover -s tests
"""

import base64
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import token_risk_scanner as t  # noqa: E402

KEY_A = bytes(range(1, 33))
KEY_B = bytes(range(101, 133))


def mint_bytes(mint_auth=None, freeze_auth=None, supply=1_000_000_000, decimals=6):
    def coption(key):
        return struct.pack("<I", 1) + key if key else struct.pack("<I", 0) + b"\0" * 32

    return coption(mint_auth) + struct.pack("<Q", supply) + bytes([decimals, 1]) + coption(freeze_auth)


def token2022_bytes(base, extensions):
    data = base + b"\0" * (t.ACCOUNT_TYPE_OFFSET - len(base)) + bytes([t.ACCOUNT_TYPE_MINT])
    for ext_type, value in extensions:
        data += struct.pack("<HH", ext_type, len(value)) + value
    return data


def borsh(s):
    raw = s.encode()
    return struct.pack("<I", len(raw)) + raw


def metaplex_bytes(update_auth, is_mutable, creators=None):
    data = b"\x04" + update_auth + b"\0" * 32 + borsh("Test") + borsh("TST") + borsh("https://x") + b"\0\0"
    if creators:
        data += b"\x01" + struct.pack("<I", len(creators))
        for key, verified in creators:
            data += key + bytes([verified, 100])
    else:
        data += b"\x00"
    return data + b"\x00" + bytes([is_mutable])


def account(owner, data):
    return {"owner": owner, "data": [base64.b64encode(data).decode(), "base64"]}


MINT = t.b58encode(bytes(32))


class Base58(unittest.TestCase):
    def test_round_trip(self):
        for raw in (KEY_A, bytes(32), b"\0\0" + KEY_B[:30]):
            self.assertEqual(t.b58decode(t.b58encode(raw)), raw)

    def test_known_value(self):
        self.assertEqual(t.b58encode(bytes(32)), "11111111111111111111111111111111")

    def test_rejects_bad_address(self):
        with self.assertRaises(ValueError):
            t.pubkey_bytes("not-an-address-0OIl")


class Pda(unittest.TestCase):
    def test_metadata_pda_is_off_curve(self):
        pda = t.metadata_pda(t.TOKEN_PROGRAM)
        self.assertFalse(t._on_ed25519_curve(t.pubkey_bytes(pda)))

    def test_ordinary_pubkey_is_on_curve(self):
        # The Token program ID is a normal ed25519 public key.
        self.assertTrue(t._on_ed25519_curve(t.pubkey_bytes(t.TOKEN_PROGRAM)))


class SplToken(unittest.TestCase):
    def test_revoked_and_immutable_is_clean(self):
        r = t.assess(MINT, account(t.TOKEN_PROGRAM, mint_bytes()), account(t.METADATA_PROGRAM, metaplex_bytes(KEY_A, 0)), None)
        self.assertEqual(r["verdict"], "NO RED FLAGS")
        self.assertIsNone(r["mint_authority"])
        self.assertEqual(r["metadata"]["name"], "Test")

    def test_mint_and_freeze_authority_are_high(self):
        r = t.assess(MINT, account(t.TOKEN_PROGRAM, mint_bytes(KEY_A, KEY_B)), None, None)
        self.assertEqual(r["verdict"], "HIGH RISK")
        self.assertEqual({f["check"] for f in r["flags"] if f["level"] == t.HIGH}, {"mint_authority", "freeze_authority"})
        self.assertEqual(r["mint_authority"], t.b58encode(KEY_A))

    def test_mutable_metadata_is_caution(self):
        r = t.assess(MINT, account(t.TOKEN_PROGRAM, mint_bytes()), account(t.METADATA_PROGRAM, metaplex_bytes(KEY_A, 1)), None)
        self.assertEqual(r["verdict"], "CAUTION")

    def test_creators_parsed(self):
        meta = metaplex_bytes(KEY_A, 0, creators=[(KEY_B, 0)])
        r = t.assess(MINT, account(t.TOKEN_PROGRAM, mint_bytes()), account(t.METADATA_PROGRAM, meta), None)
        self.assertEqual(r["metadata"]["creators"][0]["address"], t.b58encode(KEY_B))
        self.assertIn("creators", {f["check"] for f in r["flags"]})

    def test_holder_concentration(self):
        largest = [{"address": "a", "amount": "600000000"}, {"address": "b", "amount": "100000000"}]
        r = t.assess(MINT, account(t.TOKEN_PROGRAM, mint_bytes()), None, largest)
        self.assertEqual(r["holders"]["top1_pct"], 60.0)
        self.assertEqual(r["holders"]["top10_pct"], 70.0)

    def test_not_a_mint(self):
        with self.assertRaises(LookupError):
            t.assess(MINT, account("11111111111111111111111111111111", b""), None, None)
        with self.assertRaises(LookupError):
            t.assess(MINT, None, None, None)


class Token2022(unittest.TestCase):
    def scan(self, extensions):
        data = token2022_bytes(mint_bytes(), extensions)
        return t.assess(MINT, account(t.TOKEN_2022_PROGRAM, data), None, None)

    def test_permanent_delegate(self):
        r = self.scan([(12, KEY_A)])
        self.assertEqual(r["verdict"], "HIGH RISK")
        self.assertIn("PermanentDelegate", r["extensions"])

    def test_unset_permanent_delegate_is_ignored(self):
        self.assertNotIn("permanent_delegate", {f["check"] for f in self.scan([(12, bytes(32))])["flags"]})

    def test_transfer_hook(self):
        r = self.scan([(14, bytes(32) + KEY_B)])
        self.assertIn("transfer_hook", {f["check"] for f in r["flags"]})

    def test_default_frozen(self):
        self.assertEqual(self.scan([(6, b"\x02")])["verdict"], "HIGH RISK")
        self.assertEqual(self.scan([(6, b"\x01")])["verdict"], "NO RED FLAGS")

    def test_pausable(self):
        self.assertEqual(self.scan([(26, KEY_A + b"\x00")])["verdict"], "HIGH RISK")

    def test_non_transferable(self):
        self.assertEqual(self.scan([(9, b"")])["verdict"], "HIGH RISK")

    def test_transfer_fee(self):
        value = bytes(32) + bytes(32) + struct.pack("<Q", 0)
        value += struct.pack("<QQH", 0, 0, 0) + struct.pack("<QQH", 0, 10**9, 250)
        r = self.scan([(1, value)])
        fee = [f for f in r["flags"] if f["check"] == "transfer_fee"][0]
        self.assertIn("2.5%", fee["detail"])
        self.assertEqual(r["verdict"], "CAUTION")

    def test_token2022_metadata_extension(self):
        value = KEY_A + bytes(32) + borsh("Cat") + borsh("CAT") + borsh("https://x") + struct.pack("<I", 0)
        r = self.scan([(18, bytes(64)), (19, value)])
        self.assertEqual(r["metadata"]["symbol"], "CAT")
        self.assertTrue(r["metadata"]["is_mutable"])

    def test_immutable_token2022_metadata_is_clean(self):
        value = bytes(32) + bytes(32) + borsh("Cat") + borsh("CAT") + borsh("https://x") + struct.pack("<I", 0)
        self.assertEqual(self.scan([(18, bytes(64)), (19, value)])["verdict"], "NO RED FLAGS")


if __name__ == "__main__":
    unittest.main()
