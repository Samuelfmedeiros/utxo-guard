#!/usr/bin/env python3
"""UTXO Guard — monitor multi-tenant READ-ONLY (protótipo de oferta paga).

Lê uma lista de clientes (endereços Bitcoin) e verifica, via API pública, se
algum UTXO desses endereços está exposto (gasto sem assinatura / anyone-can-spend),
reutilizando a classificação da sentinela-utxo-sem-trava.py.

NUNCA gasta, nunca move fundos de terceiros. Perigos: só alerta o DONO do endereço.

Config (default ~/.hermes/state/utxo-guard-clientes.json):
{
  "clientes": [
    {"nome": "Cliente A", "contatos": ["tg:123"], "enderecos": ["bc1p...", "bc1q..."]}
  ]
}

Uso:
  python3 utxo-guard-monitor.py [--config PATH] [--estado PATH] [--api URL] [--json]

Env: UTXO_GUARD_API (default https://mempool.space/api)
     UTXO_GUARD_ALERTA_CMD (opcional; recebe alertas no stdin)
Exit: 0 = sem expostos; 2 = achou exposto; 1 = erro de rede.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

HOME = Path.home()
API_DEFAULT = "https://mempool.space/api"
CONFIG_DEFAULT = str(HOME / ".hermes" / "state" / "utxo-guard-clientes.json")
ESTADO_DEFAULT = str(HOME / ".hermes" / "state" / "utxo-guard-alertas.json")
SAT = 100_000_000
UA = "utxo-guard-monitor/1.0 (read-only; alerta ao dono)"


def _classificador():
    """Importa classificar_spk da sentinela (fonte única)."""
    p = Path(__file__).resolve().parent / "sentinela-utxo-sem-trava.py"
    spec = importlib.util.spec_from_file_location("sentinela_utxo", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.classificar_spk


def _get(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def auditar_cliente(cliente: dict, api: str, classificar_spk, alertas_vistos: set):
    """Devolve (achados, erros) para um cliente."""
    achados, erros = [], []
    for addr in cliente.get("enderecos", []):
        try:
            utxos = _get(f"{api}/address/{addr}/utxo")
        except Exception as e:
            erros.append(f"{addr}: {type(e).__name__}: {str(e)[:120]}")
            continue
        for u in utxos:
            txid, vout = u.get("txid"), u.get("vout")
            try:
                tx = _get(f"{api}/tx/{txid}")
            except Exception as e:
                erros.append(f"{txid}: {type(e).__name__}: {str(e)[:120]}")
                continue
            outs = tx.get("vout", [])
            if vout is None or vout >= len(outs):
                continue
            spk = outs[vout].get("scriptpubkey", "")
            motivo = classificar_spk(spk)
            if not motivo:
                continue
            chave = f"{cliente.get('nome','?')}|{txid}:{vout}"
            novo = chave not in alertas_vistos
            achados.append({
                "cliente": cliente.get("nome", "?"),
                "contatos": cliente.get("contatos", []),
                "endereco": addr,
                "txid": txid, "vout": vout,
                "valor_btc": round(u.get("value", 0) / SAT, 8),
                "motivo": motivo, "spk": spk, "novo": novo,
            })
            alertas_vistos.add(chave)
    return achados, erros


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.environ.get("UTXO_GUARD_CONFIG", CONFIG_DEFAULT))
    ap.add_argument("--estado", default=os.environ.get("UTXO_GUARD_ESTADO", ESTADO_DEFAULT))
    ap.add_argument("--api", default=os.environ.get("UTXO_GUARD_API", API_DEFAULT).rstrip("/"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    cfg = Path(args.config)
    if not cfg.exists():
        print(f"SEM_CONFIG|{cfg}|crie {{\"clientes\":[{{\"nome\":\"...\",\"enderecos\":[\"bc1...\"]}}]}}")
        return 1
    try:
        clientes = json.loads(cfg.read_text(encoding="utf-8")).get("clientes", [])
    except Exception as e:
        print(f"CONFIG_INVALIDA|{cfg}|{e}")
        return 1

    estado_path = Path(args.estado)
    estado = {"alertas_vistos": []}
    if estado_path.exists():
        try:
            estado = json.loads(estado_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    vistos = set(estado.get("alertas_vistos", []))

    classificar_spk = _classificador()
    todos, todos_erros = [], []
    for c in clientes:
        a, e = auditar_cliente(c, args.api, classificar_spk, vistos)
        todos += a
        todos_erros += e

    if args.json:
        print(json.dumps({"achados": todos, "erros": todos_erros, "clientes": len(clientes)}, ensure_ascii=False))
    else:
        for a in todos:
            print(f"ACHADO|{a['cliente']}|{a['txid']}:{a['vout']}|{a['valor_btc']} BTC|{a['motivo']}|novo={'sim' if a['novo'] else 'nao'}")
        for e in todos_erros:
            print(f"ERRO|{e}")
        print(f"VARREDURA|clientes={len(clientes)}|enderecos={sum(len(c.get('enderecos',[])) for c in clientes)}|achados={len(todos)}|erros={len(todos_erros)}")

    novos = [a for a in todos if a["novo"]]
    if novos:
        cmd = os.environ.get("UTXO_GUARD_ALERTA_CMD", "").strip()
        if cmd:
            msg = "\n".join(f"[UTXO-GUARD] {a['cliente']}: {a['txid']}:{a['vout']} {a['valor_btc']} BTC — {a['motivo']}" for a in novos)
            try:
                subprocess.run(cmd, shell=True, input=msg.encode(), timeout=30)
            except Exception as e:
                print(f"ALERTA_FALHOU|{e}", file=sys.stderr)

    estado_path.parent.mkdir(parents=True, exist_ok=True)
    estado["alertas_vistos"] = sorted(vistos)
    estado_path.write_text(json.dumps(estado, ensure_ascii=False, indent=1))
    return 2 if todos else (1 if todos_erros else 0)


if __name__ == "__main__":
    sys.exit(main())
