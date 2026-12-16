# -*- coding: utf-8 -*-
"""Testes do protótipo multi-tenant UTXO Guard (read-only)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent


def _mod(nome: str):
    spec = importlib.util.spec_from_file_location(nome.replace("-", "_"), SCRIPTS / f"{nome}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


monitor = _mod("utxo-guard-monitor")
sentinela = _mod("sentinela-utxo-sem-trava")


def _fake_get_exposto(url):
    if "/address/" in url:
        return [{"txid": "t1", "vout": 0, "value": 50_000_000}]
    if url.endswith("/tx/t1"):
        return {"vout": [{"scriptpubkey": "5114" + "11" * 20}]}
    raise AssertionError("url inesperada: " + url)


def _fake_get_protegido(url):
    if "/address/" in url:
        return [{"txid": "t2", "vout": 0, "value": 10_000_000}]
    if url.endswith("/tx/t2"):
        return {"vout": [{"scriptpubkey": "0014" + "aa" * 20}]}
    raise AssertionError("url inesperada: " + url)


def test_monitor_acha_utxo_exposto_do_cliente(monkeypatch):
    monkeypatch.setattr(monitor, "_get", _fake_get_exposto)
    visto = set()
    c = {"nome": "Cliente A", "contatos": ["tg:1"], "enderecos": ["bc1qfake"]}
    achados, erros = monitor.auditar_cliente(c, "http://x", sentinela.classificar_spk, visto)
    assert erros == []
    assert len(achados) == 1
    a = achados[0]
    assert a["cliente"] == "Cliente A"
    assert a["valor_btc"] == 0.5
    assert "v1" in a["motivo"]
    assert a["novo"] is True
    # segunda passagem: mesmo achado não é "novo" (dedupe)
    achados2, _ = monitor.auditar_cliente(c, "http://x", sentinela.classificar_spk, visto)
    assert achados2[0]["novo"] is False


def test_monitor_ignora_utxo_protegido(monkeypatch):
    monkeypatch.setattr(monitor, "_get", _fake_get_protegido)
    c = {"nome": "Cliente B", "enderecos": ["bc1qoutro"]}
    achados, erros = monitor.auditar_cliente(c, "http://x", sentinela.classificar_spk, set())
    assert achados == [] and erros == []


def test_monitor_registra_erro_de_rede_sem_explodir(monkeypatch):
    def boom(url):
        raise OSError("network down")
    monkeypatch.setattr(monitor, "_get", boom)
    c = {"nome": "Cliente C", "enderecos": ["bc1qdown"]}
    achados, erros = monitor.auditar_cliente(c, "http://x", sentinela.classificar_spk, set())
    assert achados == []
    assert len(erros) == 1 and "bc1qdown" in erros[0]
