<h1 align="center">Solana Token Risk Scanner: Check Mint Authority, Freeze Authority and Metadata Before You Buy</h1>

<p align="center">
  <b>One command tells you whether someone can still mint more of a token, freeze your balance, swap its metadata or block your sells.</b><br>
  <sub>A single-file Python scanner for SPL Token and Token-2022 mints that reads the chain directly over Solana RPC. No API key, no dependencies. Maintained by <a href="https://nolimitnodes.com/">NoLimitNodes</a>, companion code for the <a href="https://nolimitnodes.com/blog/solana-token-risk-scanner-mint-freeze-authority">token risk scanner guide</a>.</sub>
</p>

<p align="center">
  <a href="./LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-lightgrey?style=flat-square"></a>
  <a href="#quickstart-scan-a-token-in-10-seconds"><img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-blue?style=flat-square"></a>
  <a href="#repo-layout"><img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-green?style=flat-square"></a>
  <a href="#what-it-checks"><img alt="SPL Token and Token-2022" src="https://img.shields.io/badge/tokens-SPL%20%2B%20Token--2022-blueviolet?style=flat-square"></a>
  <a href="https://nolimitnodes.com/"><img alt="Powered by NoLimitNodes" src="https://img.shields.io/badge/powered%20by-NoLimitNodes-FBDE00?style=flat-square&labelColor=000000"></a>
  <a href="https://solana.com"><img alt="Solana Mainnet" src="https://img.shields.io/badge/solana-mainnet-9945FF?style=flat-square"></a>
</p>

<p align="center">
  <a href="#quickstart-scan-a-token-in-10-seconds">Quickstart</a> ·
  <a href="#what-it-checks">Checks</a> ·
  <a href="#output-and-exit-codes">Output</a> ·
  <a href="#use-it-from-python">Python API</a> ·
  <a href="#use-cases">Use cases</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="#learn-more-on-nolimitnodes-academy">Academy</a>
</p>

---

> **Not financial advice.** A clean result means none of the on-chain controls below are active. It does not mean a token is safe: liquidity can still be pulled, a pool can be thin, and a team can still sell. Use this as one check among several.

## What this is

A Solana token risk scanner that checks the on-chain controls behind a rug pull before you buy. Give it a mint address and it reads the mint account and metadata straight from Solana RPC, then reports whether the **mint authority** and **freeze authority** are revoked, whether the **metadata is mutable**, and whether a Token-2022 mint carries extensions such as a **permanent delegate**, **transfer hook** or **pause authority** that let someone move, block or freeze your tokens.

It is one Python file with no dependencies, so you can drop it into a bot, a script or a CI check. It works against the public mainnet RPC with no key. For bulk scans or a live pipeline, point it at a dedicated endpoint such as [NoLimitNodes RPC](https://nolimitnodes.com/products/rpc-nodes). The [step-by-step guide](https://nolimitnodes.com/blog/solana-token-risk-scanner-mint-freeze-authority) explains the byte layouts this code reads.

**If you've been looking for any of these, you're in the right place:**

- A **Solana rug checker** you can run yourself, without a website or API key
- A way to **check if mint authority is revoked** on a Solana token
- A **freeze authority checker** for SPL tokens
- A **Token-2022 extension scanner** that flags permanent delegate, transfer hook, pausable and non-transferable mints
- A **Solana token metadata mutable check** for Metaplex and Token-2022 metadata
- A **pump.fun token safety check** that runs in a sniper or alert bot before it buys
- **Python code to read a Solana mint account** with only the standard library

## Who this is for

- **Trading bot developers** who want a fast pre-buy filter for snipers and copy traders
- **Alert bot builders** who want to tag new pools and launches with a risk verdict
- **Traders** who want to check a token from the terminal before buying
- **Wallet and dashboard teams** who need to show token warnings to users
- **Developers learning Solana account layouts** who want a small, readable example

## Quickstart: scan a token in 10 seconds

You need Python 3.9 or newer. Nothing to install.

```bash
git clone https://github.com/no-limit-nodes/solana-token-risk-scanner.git
cd solana-token-risk-scanner
python3 token_risk_scanner.py DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263
```

Output:

```text
DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263  Bonk (Bonk)
  verdict:          CAUTION
  program:          spl-token
  supply:           87,994,285,707,750.7500  (decimals 5)
  mint authority:   revoked
  freeze authority: revoked
  metadata:         mutable (metaplex)
  [MED]  mutable_metadata: 9AhKqLR67hwapvG8SA2JFXaCshXc9nALJjpKaHZrsbkw can change name, symbol and image
```

Scan several mints at once, or a file with one mint per line (`#` starts a comment):

```bash
python3 token_risk_scanner.py <mint1> <mint2> <mint3>
python3 token_risk_scanner.py --file examples/mints.txt
```

### Use a dedicated RPC endpoint

The public endpoint `api.mainnet-beta.solana.com` is rate-limited. It often refuses `getTokenLargestAccounts`, so holder concentration shows as unavailable. For steady results, use your own endpoint:

1. Create an account at **[app.nolimitnodes.com/register](https://app.nolimitnodes.com/register)**. You get a 5-day free Pro trial, with no credit card required.
2. Copy your RPC URL from the dashboard and export it:

```bash
export SOLANA_RPC_URL="https://your-rpc-endpoint"
python3 token_risk_scanner.py --file examples/mints.txt
```

The scanner reads `--rpc` first, then `SOLANA_RPC_URL`, then `NLN_RPC_URL`, and falls back to the public endpoint.

## What it checks

### Mint account (SPL Token and Token-2022)

| Check | Level | What it means for you |
|---|---|---|
| `mint_authority` | high | Whoever holds this key can mint new supply at any time and dilute your position. |
| `freeze_authority` | high | Whoever holds this key can freeze your token account, so you cannot sell or send. |

Both come from the 82-byte base mint layout. Each authority is a `COption<Pubkey>`: tag `0` means revoked, tag `1` means the next 32 bytes are the holder.

### Metadata

| Check | Level | What it means for you |
|---|---|---|
| `mutable_metadata` | medium | The update authority can change the name, symbol and image after you buy. |
| `creators` | info | Creators are listed in Metaplex metadata, but none are verified, so they say nothing about who made the token. |
| `metadata` | info | No Metaplex or Token-2022 metadata was found. |

For SPL tokens the scanner derives the Metaplex metadata address (seeds `"metadata"`, the Token Metadata program and the mint) and parses it. For Token-2022 mints it reads the `TokenMetadata` extension first, where an empty update authority means the metadata is immutable.

### Token-2022 extensions

| Extension | Check | Level | What it means for you |
|---|---|---|---|
| PermanentDelegate | `permanent_delegate` | high | A delegate can transfer or burn tokens out of any holder's account. |
| TransferHook | `transfer_hook` | high | Every transfer runs another program, which can reject sells. |
| Pausable | `pausable` | high | An authority can pause all transfers, or transfers are paused now. |
| NonTransferable | `non_transferable` | high | Tokens cannot be moved at all. |
| DefaultAccountState | `default_account_state` | high | New token accounts start frozen. |
| TransferFeeConfig | `transfer_fee`, `transfer_fee_authority` | medium | A fee is taken on every transfer, or someone can change that fee. |
| MintCloseAuthority | `mint_close_authority` | medium | The mint can be closed once supply reaches zero. |
| Confidential transfer extensions | `confidential_transfers` | info | Balances or amounts can be hidden from public view. |
| InterestBearingConfig, ScaledUiAmount | `ui_amount_changes` | info | The displayed balance is scaled, so it can differ from the raw amount. |
| Any type the scanner does not know | `unknown_extension` | medium | Review it by hand. |

Extensions are read from the Token-2022 TLV area that starts after the 165-byte base and the account-type byte.

### Holder concentration (informational)

`getTokenLargestAccounts` gives the share of supply held by the largest token account and by the top 10. It never changes the verdict, because the largest account is often a bonding curve, a liquidity pool or an exchange. Use `--no-holders` to skip the call.

## Output and exit codes

The verdict is the highest level found:

| Verdict | When | Exit code |
|---|---|---|
| `NO RED FLAGS` | Only `info` flags, or none | `0` |
| `CAUTION` | At least one `medium` flag | `1` |
| `HIGH RISK` | At least one `high` flag | `2` |
| error | Bad address, not a mint, account not found or RPC failure | `3` |

With several mints, the exit code is the worst result. That makes it easy to use in a shell script:

```bash
python3 token_risk_scanner.py --no-holders "$MINT" > /dev/null
[ $? -eq 0 ] && echo "no on-chain red flags"
```

`--json` prints one JSON object per mint, which is useful for piping into `jq` or a database:

```bash
python3 token_risk_scanner.py --json --no-holders DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 | jq '{verdict, flags}'
```

```json
{
  "verdict": "CAUTION",
  "flags": [
    {
      "level": "medium",
      "check": "mutable_metadata",
      "detail": "9AhKqLR67hwapvG8SA2JFXaCshXc9nALJjpKaHZrsbkw can change name, symbol and image"
    }
  ]
}
```

### CLI reference

| Flag | Default | Purpose |
|---|---|---|
| `mints` | none | One or more mint addresses |
| `--file PATH` | none | Read mint addresses from a file, one per line |
| `--rpc URL` | `$SOLANA_RPC_URL`, then `$NLN_RPC_URL`, then public mainnet | Solana JSON-RPC endpoint |
| `--json` | off | Print one JSON object per mint |
| `--no-holders` | off | Skip `getTokenLargestAccounts` |

## Use it from Python

```python
from token_risk_scanner import Rpc, scan

report = scan("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", Rpc("https://api.mainnet-beta.solana.com"))
if report["verdict"] == "HIGH RISK":
    print("skip:", [f["check"] for f in report["flags"] if f["level"] == "high"])
```

`assess()` is a pure function that takes raw `getMultipleAccounts` results. If your bot already holds the mint account bytes, for example from a gRPC stream, call it directly and skip the network.

## Use cases

### Trading bots

- **Sniper pre-buy filter.** Scan each new mint and skip anything with an active mint or freeze authority. The [PumpFun sniper bot](https://github.com/no-limit-nodes/pumpfun-sniper-bot) and [copy trading bot](https://github.com/no-limit-nodes/solana-copy-trading-bot) are good places to add it.
- **Token-2022 guard.** Refuse to buy mints with a permanent delegate, transfer hook or pause authority, since those can block or reverse your position.

### Alerts and dashboards

- **Risk tags on new pool alerts.** Add the verdict to every alert from the [Solana new pool alert bot](https://github.com/no-limit-nodes/solana-new-pool-alert-bot) or the [PumpFun Telegram alert bot](https://github.com/no-limit-nodes/pumpfun-telegram-alert-bot).
- **Wallet warnings.** Show a badge next to tokens whose metadata or supply can still change.

### Research

- **Batch audits.** Run `--json` over a list of mints and load the results into a database to see how often launches revoke their authorities.

## How it works

1. **Derive** the Metaplex metadata address for the mint, a program derived address computed locally with SHA-256 and an ed25519 off-curve check.
2. **Fetch** the mint and metadata accounts in one `getMultipleAccounts` call, base64 encoded, at `confirmed` commitment.
3. **Check the owner.** `TokenkegQ...` is SPL Token, `TokenzQd...` is Token-2022, and anything else is rejected as not a mint.
4. **Parse** the 82-byte base mint, the Token-2022 extension TLVs, and the Metaplex or Token-2022 metadata.
5. **Score** each finding as high, medium or info, and set the verdict to the highest level.
6. **Optionally** call `getTokenLargestAccounts` for holder concentration. Rate-limited calls are retried twice with backoff.

## Repo layout

```text
solana-token-risk-scanner/
├── token_risk_scanner.py   # scanner, CLI and Python API (standard library only)
├── tests/
│   └── test_scanner.py     # offline tests with hand-built account bytes
├── examples/
│   └── mints.txt           # sample mint list for --file
├── LICENSE
└── README.md
```

Run the tests with:

```bash
python3 -m unittest discover -s tests
```

The tests build mint, metadata and Token-2022 extension bytes by hand, so they need no network.

## FAQ

<details>
<summary><b>How do I check if a Solana token's mint authority is revoked?</b></summary>

Read the mint account with `getAccountInfo` and look at the first four bytes. They are the `mint_authority` option tag: `0` means revoked, `1` means the next 32 bytes are the key that can still mint. This scanner does that for you and prints `revoked` or the authority address.
</details>

<details>
<summary><b>What does freeze authority mean on a Solana token?</b></summary>

The freeze authority can call `FreezeAccount` on any holder's token account. A frozen account cannot send or sell the token until the authority thaws it. Stablecoins such as USDC keep it for compliance, but for a new memecoin an active freeze authority is a common honeypot pattern.
</details>

<details>
<summary><b>Does a clean result mean the token is safe?</b></summary>

No. It means the mint, freeze, metadata and Token-2022 controls are not active. The team can still hold most of the supply, pull liquidity from the pool, or dump on buyers. Combine this with pool liquidity, holder distribution and creator history before you trade.
</details>

<details>
<summary><b>Why is USDC marked HIGH RISK?</b></summary>

USDC keeps both its mint and freeze authority, because Circle issues new supply and must be able to freeze accounts. The scanner reports controls, not intent. A HIGH RISK verdict on a regulated stablecoin is expected. On an anonymous new token, the same flags are a reason to walk away.
</details>

<details>
<summary><b>Does it work with pump.fun and Token-2022 tokens?</b></summary>

Yes. It reads the owner program of each mint and handles both SPL Token and Token-2022. For Token-2022 it parses the extension area, including `TokenMetadata`, `PermanentDelegate`, `TransferHook`, `Pausable` and `TransferFeeConfig`. Newer pump.fun launches use Token-2022 with an immutable metadata extension.
</details>

<details>
<summary><b>Do I need an API key?</b></summary>

No. The scanner works against the public mainnet RPC. That endpoint is rate-limited and often refuses `getTokenLargestAccounts`, so for bots, batch scans or steady holder data, set `SOLANA_RPC_URL` to a dedicated endpoint. NoLimitNodes offers a 5-day free Pro trial with no credit card.
</details>

<details>
<summary><b>How do I add this check to my trading bot?</b></summary>

Import `scan` and `Rpc` from `token_risk_scanner.py` and call `scan(mint, rpc)` before you buy. Skip the trade when `report["verdict"] == "HIGH RISK"`. If you already have the account bytes from a stream, call `assess()` directly to avoid the extra RPC round trip.
</details>

## Learn more on NoLimitNodes Academy

- [Build a Solana new-pool alert bot](https://nolimitnodes.com/academy/build-new-pool-alert-bot-solana): find new tokens the moment they get a pool, then scan them with this repo
- [What is a Solana RPC node?](https://nolimitnodes.com/academy/what-is-a-solana-rpc-node): the endpoint every check in this scanner runs against
- [Solana RPC code snippets](https://nolimitnodes.com/academy/snippets): more copy-paste RPC calls in curl, TypeScript and Python
- [NoLimitNodes Academy](https://nolimitnodes.com/academy): all lessons, walkthroughs and practice quizzes

## Contributing

Issues and pull requests are welcome. If you add a check, add a test in `tests/test_scanner.py` that builds the account bytes by hand, and run `python3 -m unittest discover -s tests` before you open the PR.

## License

[MIT](./LICENSE).

## Related resources

- [Build a Solana token risk scanner](https://nolimitnodes.com/blog/solana-token-risk-scanner-mint-freeze-authority): the guide behind this repo, including creator wallet scoring
- [NoLimitNodes RPC nodes](https://nolimitnodes.com/products/rpc-nodes)
- [NoLimitNodes token creations stream](https://nolimitnodes.com/products/token-creations) and [wallet transfers stream](https://nolimitnodes.com/products/wallet-transfers), for building a creator reputation index
- [Solana RPC token methods](https://nolimitnodes.com/docs/api-reference/solana-rpc/tokens) and [account methods](https://nolimitnodes.com/docs/api-reference/solana-rpc/accounts)
- [SPL Token program](https://spl.solana.com/token) and [Token-2022 extensions](https://spl.solana.com/token-2022/extensions)
- [Metaplex Token Metadata](https://developers.metaplex.com/token-metadata)

---

<p align="center">
  <b>Scanning tokens in a bot or at scale?</b><br>
  <a href="https://app.nolimitnodes.com/register">Register, get a 5-day free Pro trial, grab your RPC endpoint →</a>
</p>
