#!/usr/bin/env python3
"""Sentinela de saídas Bitcoin sem trava de assinatura (anyone-can-spend) — READ-ONLY.

Referência real: bloco 979.548 (10/12/2026) — 23,21721198 BTC em 5 saídas com
witness program de 20 bytes (Taproot exige 32; scriptPubKey `5114<20B>`, tipo
"unknown") ficaram ~45h expostas até um minerador varrer no bloco 979.794
(tx 2a4e094a33d22b053dfa26478923b8afe75ddb856fa0a187f8f093b77a6a24c2, fee 0).

Esta sentinela DETECTA e ALERTA. Nunca gasta, nunca move fundos de terceiros
(apropriação de UTXO alheio é roubo, ainda que o consenso permita o gasto).

Regra de consenso (BIP 141/341): witness program com versão/tamanho fora do
definido é anyone-can-spend; minerador pode incluir direto, sem retransmissão.

Uso:
  python3 sentinela-utxo-sem-trava.py [--tempo-max SEG] [--blocos N] [--pausa S]
                                      [--api URL] [--estado PATH] [--txid TXID]

Varredura: blocos INTEIROS a partir de `ultima_altura` (estado), paginados de
25 em 25 txs e persistidos por cursor (`curso`) — se o tempo acabar, a próxima
execução retoma da mesma página. Default: 900 s por execução (15 min; cron de
30 min); pausa 0.1 s entre páginas. `--txid` inspeciona uma tx específica
(sem estado).

Env (sem hardcode de valor real):
  SENTINELA_API         base da API (default https://mempool.space/api)
  SENTINELA_ESTADO      estado (default ~/.hermes/state/sentinela-utxo-sem-trava.json)
  SENTINELA_ALERTA_CMD  comando opcional; recebe o alerta completo no stdin
  SENTINELA_TEMPO_MAX   orçamento de tempo por execução em segundos (default 900)

Exit: 0 = varredura limpa; 2 = achados; 1 = erro de rede/parse.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

UA = "sentinela-utxo-sem-trava/1.0 (read-only; alerta; nao gasta)"
HOME = Path.home()
ESTADO_DEFAULT = str(HOME / ".hermes" / "state" / "sentinela-utxo-sem-trava.json")
SAT = 100_000_000


def _get(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode()
    try:
        return json.loads(raw)
    except Exception:
        return raw.strip()


def classificar_spk(spk_hex: str):
    """Devolve motivo de risco se a saída for gasto-sem-assinatura; None se protegida/irrelevante."""
    try:
        b = bytes.fromhex(spk_hex or "")
    except ValueError:
        return None
    if len(b) == 1 and b[0] == 0x51:
        return "OP_TRUE (gasto por qualquer um)"
    if len(b) < 2:
        return None
    op = b[0]
    if op == 0x6A:  # OP_RETURN: provavelmente inutilizável, não alerta
        return None
    if op == 0x00:
        ver = 0
    elif 0x51 <= op <= 0x60:
        ver = op - 0x50
    else:
        return None
    push = b[1]
    if not (0x01 <= push <= 0x4B and len(b) == 2 + push):
        return None  # não é formato witness program
    prog = push
    if ver == 0:
        if prog in (20, 32):
            return None  # P2WPKH / P2WSH: protegidos
        return f"witness v0 com programa de {prog} bytes (esperado 20 ou 32)"
    if ver == 1:
        if prog == 32:
            return None  # P2TR (Taproot): protegido
        return f"witness v1 estilo-Taproot com programa de {prog} bytes (Taproot exige 32) — caso dos 23 BTC"
    return f"witness v{ver} (reservado para upgrade futuro) — anyone-can-spend por consenso"


def _salvar(est_path: Path, estado: dict):
    """Grava estado atômico (cursor de varredura sobrevive a kill/timeout)."""
    tmp = est_path.with_name(est_path.name + ".tmp")
    tmp.write_text(json.dumps(estado))
    os.replace(tmp, est_path)


def _scan_txs(txs, estado):
    """Extrai achados (saídas anyone-can-spend) de uma página de txs; dedupe por txid:vout."""
    achados = []
    vistos = estado.setdefault("vistos", [])
    for tx in txs:
        for idx, vout in enumerate(tx.get("vout", [])):
            motivo = classificar_spk(vout.get("scriptpubkey", ""))
            if not motivo:
                continue
            chave = f"{tx['txid']}:{idx}"
            if chave in vistos:
                continue
            vistos.append(chave)
            achados.append({
                "txid": tx["txid"], "vout": idx,
                "valor_btc": round(vout.get("value", 0) / SAT, 8),
                "motivo": motivo,
                "spk": vout.get("scriptpubkey", ""),
            })
    return achados


def varrer_completo(base: str, estado: dict, est_path: Path, tempo_max_s: float = 600.0,
                    sleep_s: float = 0.2, max_blocos: int = 0):
    """Varre blocos INTEIROS desde `ultima_altura` (resumível por cursor).

    Cada página de 25 txs é persistida com o cursor (`curso`) — se o tempo
    acabar ou a rede cair, a próxima execução retoma da mesma página.
    Sem `max_blocos` (0), segue até alcançar o tip ou o tempo máximo.
    """
    inicio = time.time()
    tip = int(_get(f"{base}/blocks/tip/height"))
    estado.setdefault("vistos", [])
    if not isinstance(estado.get("ultima_altura"), int):
        estado["ultima_altura"] = tip - 1
    achados, lidas, blocos_ok, falhas = [], 0, 0, 0

    while True:
        if tempo_max_s and (time.time() - inicio) >= tempo_max_s:
            break
        if max_blocos and blocos_ok >= max_blocos:
            break
        curso = estado.get("curso")
        if not curso:
            altura = int(estado.get("ultima_altura", tip - 1)) + 1
            if altura > tip:
                break
            try:
                h = _get(f"{base}/block-height/{altura}")
                blk = _get(f"{base}/block/{h}")
            except Exception:
                falhas += 1
                break
            curso = {"altura": altura, "hash": h, "tx_count": int(blk.get("tx_count", 0)), "pagina": 0}
            estado["curso"] = curso
            _salvar(est_path, estado)
        off = int(curso["pagina"]) * 25
        if off >= int(curso["tx_count"]):
            estado["ultima_altura"] = int(curso["altura"])
            estado["curso"] = None
            _salvar(est_path, estado)
            blocos_ok += 1
            continue
        try:
            txs = _get(f"{base}/block/{curso['hash']}/txs/{off}")
        except Exception:
            falhas += 1
            break
        lidas += len(txs)
        achados += _scan_txs(txs, estado)
        if not txs or len(txs) < 25 or off + len(txs) >= int(curso["tx_count"]):
            estado["ultima_altura"] = int(curso["altura"])
            estado["curso"] = None
            blocos_ok += 1
        else:
            curso["pagina"] = int(curso["pagina"]) + 1
        _salvar(est_path, estado)
        if sleep_s:
            time.sleep(sleep_s)

    return {
        "achados": achados, "txs_lidas": lidas, "blocos_ok": blocos_ok,
        "falhas": falhas, "tip": tip, "ultima_altura": estado.get("ultima_altura"),
        "cursor": estado.get("curso"),
    }


def alertar(texto: str):
    cmd = os.environ.get("SENTINELA_ALERTA_CMD", "").strip()
    if not cmd:
        return
    try:
        subprocess.run(cmd, shell=True, input=texto.encode(), timeout=30)
    except Exception as e:
        print(f"ALERTA_FALHOU: {e}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tempo-max", type=float, default=float(os.environ.get("SENTINELA_TEMPO_MAX", "900")),
                    help="orçamento de tempo (s) por execução; cursor retoma na próxima")
    ap.add_argument("--blocos", type=int, default=0, help="limite de blocos completos nesta execução (0=sem limite)")
    ap.add_argument("--pausa", type=float, default=0.1, help="sleep entre páginas (s)")
    ap.add_argument("--api", default=os.environ.get("SENTINELA_API", "https://mempool.space/api").rstrip("/"))
    ap.add_argument("--estado", default=os.environ.get("SENTINELA_ESTADO", ESTADO_DEFAULT))
    ap.add_argument("--txid", default="", help="inspeciona 1 tx específica (sem dedupe/estado)")
    args = ap.parse_args()

    if args.txid:
        tx = _get(f"{args.api}/tx/{args.txid}")
        for idx, vout in enumerate(tx.get("vout", [])):
            motivo = classificar_spk(vout.get("scriptpubkey", ""))
            if motivo:
                print(f"ACHADO|{args.txid}|{idx}|{round(vout.get('value', 0) / SAT, 8)}|{motivo}|{vout.get('scriptpubkey', '')}")
        print(f"INSPECAO|{args.txid}|bloco={tx.get('status', {}).get('block_height')}")
        return 0

    est_path = Path(args.estado)
    est_path.parent.mkdir(parents=True, exist_ok=True)
    estado = {}
    if est_path.exists():
        try:
            estado = json.loads(est_path.read_text())
        except Exception:
            estado = {}
    estado.setdefault("vistos", [])

    try:
        r = varrer_completo(args.api, estado, est_path, tempo_max_s=args.tempo_max,
                            sleep_s=args.pausa, max_blocos=args.blocos)
    except Exception as e:
        print(f"ERRO|{type(e).__name__}|{e}")
        return 1

    achados = r["achados"]
    for a in achados:
        print(f"ACHADO|{a['txid']}|vout={a['vout']}|{a['valor_btc']} BTC|{a['motivo']}|spk={a['spk']}")
    if r["falhas"]:
        print(f"ERRO|varredura|paginas_falhas={r['falhas']}|retoma_no_cursor")
    cur = r["cursor"]
    cur_txt = f"{cur['altura']}:{cur['pagina']}" if cur else "-"
    print(f"VARREDURA|blocos={r['blocos_ok']}|txs_lidas={r['txs_lidas']}|achados={len(achados)}|"
          f"paginas_falhas={r['falhas']}|ultima_altura={r['ultima_altura']}|tip={r['tip']}|"
          f"cursor={cur_txt}|parcial={'sim' if cur else 'nao'}")

    if achados:
        msg = "\n".join(f"ACHADO|{a['txid']}|vout={a['vout']}|{a['valor_btc']} BTC|{a['motivo']}" for a in achados)
        alertar(f"[SENTINELA-UTXO] Saídas anyone-can-spend detectadas:\n{msg}")

    _salvar(est_path, estado)
    return 2 if achados else 0


if __name__ == "__main__":
    sys.exit(main())
