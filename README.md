# UTXO Guard

> 🌐 **English** · [🇧🇷 Português](README.pt-BR.md)

Read-only tools to detect Bitcoin outputs that are **anyone-can-spend** by consensus — malformed or reserved witness programs such as `OP_TRUE`, witness v0 with a program other than 20/32 bytes, witness v1 (Taproot-style) with a program other than 32 bytes, and witness v2–v16.

**Context:** in December 2026 a wallet created five `v1` witness outputs with a **20-byte** program (`5114<20B>`). BIP 141/341 only define witness v1 with 32 bytes; anything else is a reserved anyone-can-spend program. About 45 hours later a solo miner included a zero-fee sweep of those 5 outputs in block 979,794 using an **empty scriptSig and witness** — 23.21721198 BTC (tx `2a4e094a33d22b053dfa26478923b8afe75ddb856fa0a187f8f093b77a6a24c2`).

These tools **detect and alert only**. They never move funds, never handle keys and never build spend transactions for third-party outputs.

## Files

| File | Purpose |
|---|---|
| `sentinela-utxo-sem-trava.py` | Resumable full-block scanner via Esplora API (mempool.space). Classifies every output's scriptPubKey, persists a cursor per 25-tx page, alerts on new findings. |
| `lab-btc-sem-trava.py` | Educational proof: `prova` parses the real mainnet sweep tx and shows empty scriptSig/witness on all 5 inputs; `regtest` reproduces the mechanics in Bitcoin Core `-regtest` (create `5114<20B>` output, default mempool policy rejects the spend, `generateblock` includes it with empty scriptSig/witness). |
| `utxo-guard-monitor.py` | Read-only multi-tenant monitor: checks configured client addresses' UTXOs against the same classification, with alert dedupe. |
| `tests/` | Unit tests (`pytest`). |

## Requirements

- Python 3.10+ (stdlib only)
- `bitcoind` + `bitcoin-cli` + `bitcoin-tx` for `lab-btc-sem-trava.py regtest` (e.g. Bitcoin Core 31.x binaries; set `BITCOIN_BINDIR` or put them on `PATH`)

## Quick start

```bash
# 1. Inspect one transaction (no state)
python3 sentinela-utxo-sem-trava.py --txid 2a4e094a33d22b053dfa26478923b8afe75ddb856fa0a187f8f093b77a6a24c2

# 2. Scan full blocks from the last scanned height, resumable
python3 sentinela-utxo-sem-trava.py --tempo-max 900

# 3. Prove the case on mainnet and reproduce in regtest
python3 lab-btc-sem-trava.py prova
python3 lab-btc-sem-trava.py regtest --datadir /tmp/bitcoin-lab
```

### `sentinela-utxo-sem-trava.py`

- Walks full blocks from `ultima_altura` (state), 25 txs per page; each page is persisted with `curso` so the next run resumes from the same page.
- Default `--tempo-max 900` seconds per run, `--pausa 0.1` s between pages.
- `--estado PATH` (default `~/.hermes/state/sentinela-utxo-sem-trava.json`), `SENTINELA_ESTADO` env.
- `--api URL` (default `https://mempool.space/api`), `SENTINELA_API` env.
- `SENTINELA_ALERTA_CMD` optional shell command that receives the alert text on stdin.
- Exit codes: `0` clean, `2` findings, `1` network/parse error.

### `utxo-guard-monitor.py`

Create a config (`~/.hermes/state/utxo-guard-clientes.json`):

```json
{
  "clientes": [
    {"nome": "Cliente A", "contatos": ["tg:123"], "enderecos": ["bc1p...", "bc1q..."]}
  ]
}
```

```bash
python3 utxo-guard-monitor.py --config /path/clientes.json --estado /path/alertas.json
```

`--json` prints machine-readable output. Exit `0` no exposed UTXOs, `2` exposed found, `1` network errors. Addresses are sent only to the configured API (default mempool.space); alerts are deduped in the state file.

## Classification rules

An output is flagged when its `scriptPubKey` is:

- `OP_TRUE` (`51`);
- witness v0 with program length different from 20 or 32 bytes;
- witness v1 with program length different from 32 bytes (the 23 BTC case: `5114<20B>`);
- witness v2–v16 (reserved for future soft forks — anyone-can-spend by consensus).

`OP_RETURN` outputs are ignored; P2WPKH (v0/20), P2WSH (v0/32) and P2TR (v1/32) are normal.

## Tests

```bash
python3 -m pytest tests/ -q
```

## Security & ethics

This project exists to notify owners before a sweeper claims their funds. Do not use it — or the underlying consensus rules — to spend outputs that belong to someone else; that is theft even when consensus allows it. There is no key handling and no signing code here.

Contact: samuelandrademedeiros@gmail.com · Site: https://utxoguard.seu.pet/ · Free address checker: https://utxoguard.seu.pet/verificar/

## License

MIT — see [LICENSE](LICENSE).
