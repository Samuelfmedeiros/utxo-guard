#!/usr/bin/env python3
"""Lab educativo do caso "23 BTC sem trava" — prova com dados REAIS da mainnet.

Modo `prova` (testado, roda hoje): baixa a tx real do roubo
(2a4e094a33d22b053dfa26478923b8afe75ddb856fa0a187f8f093b77a6a24c2, bloco
979.794) e mostra, parseando o raw hex, que os 5 inputs foram gastos com
scriptSig VAZIO e witness VAZIO — nenhuma assinatura exigida, porque as saídas
de origem (`5114<20B>`) não impõem nenhuma condição (BIP 141/341: versão de
witness desconhecida = anyone-can-spend por consenso).

Modo `regtest` (VERIFICADO 15/12/2026 com Bitcoin Core 31.3 em
~/.local/share/bitcoin-core/bitcoin-31.3/bin; aceita BITCOIN_BINDIR):
sobe bitcoind -regtest isolado, cria saída OP_1<20B>, mostra que a política
padrão do mempool rejeita o gasto (como na mainnet), minera direto no bloco
(generateblock) e prova o gasto com scriptSig/witness VAZIOS. Dinheiro de
mentira, zero risco.

Uso:
  python3 lab-btc-sem-trava.py prova [--api URL]
  python3 lab-btc-sem-trava.py regtest [--datadir DIR]

Env: SENTINELA_API (default https://mempool.space/api)
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

TX_ROUBO = "2a4e094a33d22b053dfa26478923b8afe75ddb856fa0a187f8f093b77a6a24c2"
SAT = 100_000_000


def _get(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": "lab-btc-sem-trava/1.0 (educativo)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode()
    try:
        return json.loads(raw)
    except Exception:
        return raw.strip()


def _varint(b: bytes, i: int):
    p = b[i]
    if p < 0xFD:
        return p, i + 1
    if p == 0xFD:
        return int.from_bytes(b[i + 1:i + 3], "little"), i + 3
    if p == 0xFE:
        return int.from_bytes(b[i + 1:i + 5], "little"), i + 5
    return int.from_bytes(b[i + 1:i + 9], "little"), i + 9


def parse_tx(hex_tx: str) -> dict:
    b = bytes.fromhex(hex_tx)
    i = 4  # version
    segwit = b[i] == 0x00 and b[i + 1] == 0x01
    if segwit:
        i += 2
    nvin, i = _varint(b, i)
    vins = []
    for _ in range(nvin):
        prev_txid = b[i:i + 32][::-1].hex(); i += 32
        vout_idx = int.from_bytes(b[i:i + 4], "little"); i += 4
        sl, i = _varint(b, i)
        scriptsig = b[i:i + sl].hex(); i += sl
        seq = int.from_bytes(b[i:i + 4], "little"); i += 4
        wstack = []
        if segwit:
            nitems, i = _varint(b, i)
            for _ in range(nitems):
                l, i = _varint(b, i)
                wstack.append(b[i:i + l].hex()); i += l
        vins.append({"prev_txid": prev_txid, "prev_vout": vout_idx,
                     "scriptsig": scriptsig, "witness": wstack})
    nvout, i = _varint(b, i)
    vouts = []
    for _ in range(nvout):
        val = int.from_bytes(b[i:i + 8], "little"); i += 8
        sl, i = _varint(b, i)
        vouts.append({"valor_sats": val, "spk": b[i:i + sl].hex()}); i += sl
    locktime = int.from_bytes(b[i:i + 4], "little")
    return {"segwit": segwit, "vins": vins, "vouts": vouts, "locktime": locktime}


def modo_prova(api: str) -> int:
    tx = _get(f"{api}/tx/{TX_ROUBO}")
    raw = _get(f"{api}/tx/{TX_ROUBO}/hex")
    p = parse_tx(raw) if isinstance(raw, str) else None
    if not p:
        print("ERRO|parse do raw tx falhou")
        return 1

    total_in = sum(v["prevout"]["value"] for v in tx.get("vin", []) if v.get("prevout"))
    print(f"TX|{TX_ROUBO}")
    print(f"BLOCO|{tx.get('status', {}).get('block_height')}|confirmado={tx.get('status', {}).get('confirmed')}")
    print(f"TOTAL_GASTO|{total_in} sats = {total_in / SAT} BTC|FEE|{tx.get('fee')} sats")
    sem_assinatura = True
    for n, vin in enumerate(p["vins"]):
        origem = tx["vin"][n].get("prevout", {})
        spk = origem.get("scriptpubkey", "")
        w = "vazio" if not vin["witness"] else f"{len(vin['witness'])} itens"
        print(f"INPUT_{n}|spk_origem={spk}|tipo={origem.get('scriptpubkey_type')}|scriptSig={vin['scriptsig'] or 'VAZIO'}|witness={w}")
        if vin["scriptsig"] or vin["witness"]:
            sem_assinatura = False
    veredito = "PROVA: gasto SEM assinatura nenhuma (scriptSig e witness vazios) — a trava nunca existiu nas saídas de origem" if sem_assinatura else "FALHA: input com assinatura — prova não fecha"
    print(veredito)
    return 0 if sem_assinatura else 1


def _bindir():
    import shutil
    env = os.environ.get("BITCOIN_BINDIR")
    cands = []
    if env:
        cands.append(Path(env))
    base = Path.home() / ".local" / "share" / "bitcoin-core"
    if base.exists():
        cands += sorted((p / "bin" for p in base.glob("bitcoin-*") if (p / "bin" / "bitcoind").exists()),
                        key=lambda p: p, reverse=True)
    for c in cands:
        if (c / "bitcoind").exists() and (c / "bitcoin-cli").exists():
            return c
    w = shutil.which("bitcoind")
    return Path(w).parent if w else None


def modo_regtest(datadir: str) -> int:
    """Prova em -regtest: cria saída OP_1<20B>, minera e gasta com scriptSig/witness VAZIOS.

    Requer bitcoind/bitcoin-cli (baixados em ~/.local/share/bitcoin-core/bitcoin-*/bin
    ou no PATH) e usa -acceptnonstdtxn=1 (regtest) para a tx de funding entrar na
    mempool — na mainnet a política padrão rejeita esse scriptPubKey, por isso o
    minerador do caso real incluiu direto no bloco.
    """
    import shutil as _sh
    import time as _t
    import json as _json

    bindir = _bindir()
    if not bindir:
        print("BITCOIND_AUSENTE|instale (ex.: pacman -S bitcoin) ou defina BITCOIN_BINDIR; modo regtest NÃO VERIFICADO neste host")
        return 3
    port = int(os.environ.get("BITCOIN_REGTEST_PORT", "18449"))
    dd = Path(datadir).expanduser()
    dd.mkdir(parents=True, exist_ok=True)
    # bitcoin-cli (cliente) NÃO aceita -port, só -rpcport — flag vai apenas no bitcoind
    based = ["-regtest", f"-datadir={dd}", f"-rpcport={port}", "-rpcuser=lab", "-rpcpassword=lab"]

    def rpc(*args, wallet=None):
        cmd = [str(bindir / "bitcoin-cli"), *based]
        if wallet:
            cmd.append(f"-rpcwallet={wallet}")
        cmd += [str(a) for a in args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(f"rpc {args[0]} rc={r.returncode}: {r.stderr.strip()[:300]}")
        out = r.stdout.strip()
        try:
            return _json.loads(out)
        except Exception:
            return out

    def txutil(*args):
        cmd = [str(bindir / "bitcoin-tx"), "-regtest", *args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise RuntimeError(f"bitcoin-tx rc={r.returncode}: {r.stderr.strip()[:200]}")
        return r.stdout.strip()

    try:
        rpc("getblockchaininfo")
    except Exception:
        subprocess.run(
            [str(bindir / "bitcoind"), *based, f"-port={port}", "-daemon", "-listen=0",
             "-acceptnonstdtxn=1", "-fallbackfee=0.0001", "-txindex=1", "-printtoconsole=0"],
            capture_output=True, text=True, timeout=30,
        )
        for _ in range(45):
            try:
                rpc("getblockchaininfo")
                break
            except Exception:
                _t.sleep(1)
        else:
            print("BITCOIND_SUBIR_FALHOU|sem RPC em 45s")
            return 1

    try:
        try:
            rpc("createwallet", "lab")
        except Exception:
            try:
                rpc("loadwallet", "lab")
            except Exception:
                pass
        mina = rpc("getnewaddress", wallet="lab")
        rpc("generatetoaddress", 101, mina, wallet="lab")
        utxos = rpc("listunspent", 101, 9999999, wallet="lab")
        if not utxos:
            rpc("generatetoaddress", 1, mina, wallet="lab")
            utxos = rpc("listunspent", 1, 9999999, wallet="lab")
        u = max(utxos, key=lambda x: float(x["amount"]))
        troco = rpc("getnewaddress", wallet="lab")
        spk = "5114" + "11" * 20
        valor = 0.01
        valor_troco = round(float(u["amount"]) - valor - 0.001, 8)
        raw = txutil("-create", f"in={u['txid']}:{u['vout']}",
                    f"outscript={valor}:0x{spk}", f"outaddr={valor_troco}:{troco}")
        signed = rpc("signrawtransactionwithwallet", raw, wallet="lab")
        if isinstance(signed, str):
            signed = _json.loads(signed)
        if not signed.get("complete"):
            print(f"FUNDING_NAO_ASSINADA|{signed}")
            return 1
        fund_txid = rpc("sendrawtransaction", signed["hex"])
        blk = rpc("generatetoaddress", 1, mina, wallet="lab")
        dec = rpc("getrawtransaction", fund_txid, 2)
        vout = next(i for i, o in enumerate(dec["vout"]) if o["scriptPubKey"]["hex"] == spk)
        print(f"REGTEST_FUNDING|txid={fund_txid}|bloco={blk[0]}|vout={vout}|spk={spk}|valor={valor} BTC")

        # ── gasto SEM assinatura: scriptSig vazio, witness vazio ──
        # A política padrão rejeita witness v1<20B> ("Witness version reserved for
        # soft-fork upgrades") — como no caso real, a inclusão só é possível
        # minerando direto no bloco (generateblock força a tx no bloco).
        drain = rpc("getnewaddress", wallet="lab")
        raw2 = txutil("-create", f"in={fund_txid}:{vout}",
                      f"outaddr={round(valor - 0.0005, 8)}:{drain}")
        txid2 = rpc("decoderawtransaction", raw2)["txid"]
        polit = ""
        try:
            rpc("sendrawtransaction", raw2)
            polit = "mempool_aceitou"
        except Exception as e:
            polit = "mempool_rejeitou(" + str(e).splitlines()[0][:120] + ")"
        gb = rpc("generateblock", mina, _json.dumps([raw2]), wallet="lab")
        dec2 = rpc("getrawtransaction", txid2, 2)
        spam = dec2["vin"][0]
        blk2 = dec2.get("blockhash", "")
        print(f"REGTEST_POLITICA|{polit}")
        print(f"REGTEST_GASTO|txid={txid2}|bloco={blk2}|scriptSig={spam.get('scriptSig', {}).get('hex', '') or 'VAZIO'}|witness={spam.get('txinwitness') or 'VAZIO'}")
        if (spam.get("scriptSig", {}).get("hex", "") == "" and not spam.get("txinwitness")):
            print("REGTEST_PROVA_OK|saida OP_1<20 bytes> criada e gasta sem nenhuma assinatura (scriptSig e witness vazios)")
            return 0
        print("REGTEST_PROVA_FALHOU|input veio com assinatura")
        return 1
    except Exception as e:
        print(f"REGTEST_ERRO|{type(e).__name__}|{e}")
        return 1
    finally:
        try:
            rpc("stop")
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("modo", choices=["prova", "regtest"])
    ap.add_argument("--api", default=os.environ.get("SENTINELA_API", "https://mempool.space/api").rstrip("/"))
    ap.add_argument("--datadir", default=str(Path.home() / ".bitcoin-lab"))
    args = ap.parse_args()
    return modo_prova(args.api) if args.modo == "prova" else modo_regtest(args.datadir)


if __name__ == "__main__":
    sys.exit(main())
