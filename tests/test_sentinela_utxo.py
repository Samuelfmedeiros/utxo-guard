# -*- coding: utf-8 -*-
"""Testes unitários da classificação de saídas anyone-can-spend e do parse de tx.

Caso 23 BTC (bloco 979.794): spk `5114<20B>` (witness v1 estilo-Taproot com
programa de 20 bytes) — gasta sem assinatura por consenso (BIP 141/341).
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent


def _mod(nome: str):
    spec = importlib.util.spec_from_file_location(nome, SCRIPTS / f"{nome}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sentinela = _mod("sentinela-utxo-sem-trava")
lab = _mod("lab-btc-sem-trava")


def test_classifica_alerta_5114_caso_23btc():
    assert sentinela.classificar_spk("5114" + "11" * 20)


def test_classifica_alerta_op_true():
    assert sentinela.classificar_spk("51")


def test_classifica_alerta_witness_v2():
    assert sentinela.classificar_spk("5220" + "22" * 32)


def test_classifica_ok_p2wpkh():
    assert sentinela.classificar_spk("0014" + "aa" * 20) is None


def test_classifica_ok_p2wsh():
    assert sentinela.classificar_spk("0020" + "bb" * 32) is None


def test_classifica_ok_p2tr():
    assert sentinela.classificar_spk("5120" + "cc" * 32) is None


def test_classifica_op_return_ignora():
    assert sentinela.classificar_spk("6a0768656c6c6f") is None


def test_classifica_vazio_seguro():
    assert sentinela.classificar_spk("") is None


def test_varrer_completo_blocos_inteiros_e_dedupe(tmp_path, monkeypatch):
    """Varre blocos inteiros (página 0 + resto), acha 5114<20B> e fecha no tip."""
    def tx(txid, spk="0014" + "aa" * 20):
        return {"txid": txid, "vout": [{"scriptpubkey": spk, "value": 1000}]}

    def fake_get(url):
        if url.endswith("/blocks/tip/height"):
            return 2
        if url.endswith("/block-height/1"):
            return "h1"
        if url.endswith("/block-height/2"):
            return "h2"
        if url.endswith("/block/h1"):
            return {"tx_count": 30}
        if url.endswith("/block/h2"):
            return {"tx_count": 1}
        if url.endswith("/block/h1/txs/0"):
            txs = [tx(f"a{i}") for i in range(25)]
            txs[3] = tx("expose", "5114" + "11" * 20)
            return txs
        if url.endswith("/block/h1/txs/25"):
            return [tx(f"b{i}") for i in range(5)]
        if url.endswith("/block/h2/txs/0"):
            return [tx("coinbase")]
        raise AssertionError("url inesperada: " + url)

    monkeypatch.setattr(sentinela, "_get", fake_get)
    estado = {"vistos": [], "ultima_altura": 0}
    r = sentinela.varrer_completo("http://x", estado, tmp_path / "est.json", tempo_max_s=0, sleep_s=0)
    assert r["blocos_ok"] == 2
    assert r["txs_lidas"] == 31
    assert len(r["achados"]) == 1 and r["achados"][0]["txid"] == "expose"
    assert r["ultima_altura"] == 2 and r["cursor"] is None
    # estado persistido: segunda passada não repete achado
    estado2 = json.loads((tmp_path / "est.json").read_text())
    assert "expose:0" in estado2["vistos"]


def test_varrer_completo_retoma_do_cursor_apos_falha(tmp_path, monkeypatch):
    """Falha no meio do bloco salva o cursor; próxima execução retoma da mesma página."""
    def tx(txid):
        return {"txid": txid, "vout": [{"scriptpubkey": "0014" + "aa" * 20, "value": 1000}]}

    falhar = {"on": True}

    def fake_get(url):
        if url.endswith("/blocks/tip/height"):
            return 1
        if url.endswith("/block-height/1"):
            return "h1"
        if url.endswith("/block/h1"):
            return {"tx_count": 30}
        if url.endswith("/block/h1/txs/0"):
            return [tx(f"a{i}") for i in range(25)]
        if url.endswith("/block/h1/txs/25"):
            if falhar["on"]:
                raise OSError("rede caiu")
            return [tx(f"b{i}") for i in range(5)]
        raise AssertionError("url inesperada: " + url)

    monkeypatch.setattr(sentinela, "_get", fake_get)
    est_path = tmp_path / "est.json"
    estado = {"vistos": [], "ultima_altura": 0}
    r1 = sentinela.varrer_completo("http://x", estado, est_path, tempo_max_s=0, sleep_s=0)
    assert r1["blocos_ok"] == 0 and r1["falhas"] == 1
    assert r1["cursor"] == {"altura": 1, "hash": "h1", "tx_count": 30, "pagina": 1}
    assert json.loads(est_path.read_text())["curso"]["pagina"] == 1

    falhar["on"] = False
    estado2 = json.loads(est_path.read_text())
    r2 = sentinela.varrer_completo("http://x", estado2, est_path, tempo_max_s=0, sleep_s=0)
    assert r2["blocos_ok"] == 1 and r2["txs_lidas"] == 5
    assert r2["ultima_altura"] == 1 and r2["cursor"] is None


def test_parse_tx_script_sig_e_witness_vazios():
    # tx sintética: version=2, 1 input (prev zerado, vout 0, scriptsig len 0),
    # 1 output (0.01 BTC = 1000000 sats, spk = 5114 + 20 bytes '11'), locktime 0
    raw = (
        "02000000"
        "01"
        + "00" * 32 + "00000000"
        + "00"          # scriptSig vazio
        + "ffffffff"
        "01"
        + "40420f0000000000"   # 1_000_000 sats
        + "16"                 # len scriptPubKey = 22 bytes
        + "5114" + "11" * 20
        + "00000000"
    )
    p = lab.parse_tx(raw)
    assert p["segwit"] is False
    assert len(p["vins"]) == 1
    assert p["vins"][0]["scriptsig"] == ""
    assert p["vins"][0]["witness"] == []
    assert p["vouts"][0]["spk"] == "5114" + "11" * 20
    assert p["vouts"][0]["valor_sats"] == 1_000_000
