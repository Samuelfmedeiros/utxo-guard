# UTXO Guard

> 🌐 [🇺🇸 English](README.md) · **Português**

Ferramentas somente leitura para detectar saídas Bitcoin **gastáveis por qualquer um (anyone-can-spend)** por consenso — programas de witness malformados ou reservados, como `OP_TRUE`, witness v0 com programa diferente de 20/32 bytes, witness v1 (estilo Taproot) com programa diferente de 32 bytes, e witness v2–v16.

**Contexto:** em dezembro de 2026 uma carteira criou cinco saídas witness `v1` com programa de **20 bytes** (`5114<20B>`). A BIP 141/341 só define witness v1 com 32 bytes; qualquer outro tamanho é um programa reservado anyone-can-spend. Cerca de 45 horas depois, um minerador solo incluiu um gasto sem taxa dessas 5 saídas no bloco 979.794 com **scriptSig e witness vazios** — 23,21721198 BTC (tx `2a4e094a33d22b053dfa26478923b8afe75ddb856fa0a187f8f093b77a6a24c2`).

Estas ferramentas **apenas detectam e alertam**. Nunca movem fundos, nunca lidam com chaves e nunca constroem transações de gasto de saídas de terceiros.

## Arquivos

| Arquivo | Função |
|---|---|
| `sentinela-utxo-sem-trava.py` | Varredura resumível de blocos inteiros via API Esplora (mempool.space). Classifica o scriptPubKey de cada saída, persiste cursor por página de 25 txs e alerta sobre achados novos. |
| `lab-btc-sem-trava.py` | Prova educativa: `prova` analisa a tx real da mainnet e mostra scriptSig/witness vazios nos 5 inputs; `regtest` reproduz a mecânica no Bitcoin Core `-regtest` (criar a saída `5114<20B>`, a política padrão do mempool rejeita o gasto, `generateblock` inclui com scriptSig/witness vazios). |
| `utxo-guard-monitor.py` | Monitor multi-tenant somente leitura: confere UTXOs dos endereços cadastrados de clientes com a mesma classificação, com dedupe de alertas. |
| `tests/` | Testes unitários (`pytest`). |

## Pré-requisitos

- Python 3.10+ (somente stdlib)
- `bitcoind` + `bitcoin-cli` + `bitcoin-tx` para `lab-btc-sem-trava.py regtest` (ex.: Bitcoin Core 31.x; defina `BITCOIN_BINDIR` ou ponha no `PATH`)

## Uso rápido

```bash
# 1. Inspecionar uma transação específica (sem estado)
python3 sentinela-utxo-sem-trava.py --txid 2a4e094a33d22b053dfa26478923b8afe75ddb856fa0a187f8f093b77a6a24c2

# 2. Varrer blocos inteiros a partir da última altura, resumível
python3 sentinela-utxo-sem-trava.py --tempo-max 900

# 3. Provar o caso na mainnet e reproduzir em regtest
python3 lab-btc-sem-trava.py prova
python3 lab-btc-sem-trava.py regtest --datadir /tmp/bitcoin-lab
```

### `sentinela-utxo-sem-trava.py`

- Percorre blocos inteiros a partir de `ultima_altura` (estado), 25 txs por página; cada página é persistida com o `curso`, então a próxima execução retoma da mesma página.
- Default `--tempo-max 900` segundos por execução, `--pausa 0.1` s entre páginas.
- `--estado PATH` (default `~/.hermes/state/sentinela-utxo-sem-trava.json`), env `SENTINELA_ESTADO`.
- `--api URL` (default `https://mempool.space/api`), env `SENTINELA_API`.
- `SENTINELA_ALERTA_CMD` comando shell opcional que recebe o texto do alerta no stdin.
- Saídas: `0` limpo, `2` achados, `1` erro de rede/parse.

### `utxo-guard-monitor.py`

Crie a config (`~/.hermes/state/utxo-guard-clientes.json`):

```json
{
  "clientes": [
    {"nome": "Cliente A", "contatos": ["tg:123"], "enderecos": ["bc1p...", "bc1q..."]}
  ]
}
```

```bash
python3 utxo-guard-monitor.py --config /caminho/clientes.json --estado /caminho/alertas.json
```

`--json` imprime saída legível por máquina. Exit `0` sem UTXOs expostos, `2` achou exposto, `1` erro de rede. Os endereços vão apenas para a API configurada (default mempool.space); os alertas ficam deduplicados no arquivo de estado.

## Regras de classificação

Uma saída é marcada quando o `scriptPubKey` é:

- `OP_TRUE` (`51`);
- witness v0 com programa de tamanho diferente de 20 ou 32 bytes;
- witness v1 com programa de tamanho diferente de 32 bytes (caso dos 23 BTC: `5114<20B>`);
- witness v2–v16 (reservados a soft-forks futuros — anyone-can-spend por consenso).

Saídas `OP_RETURN` são ignoradas; P2WPKH (v0/20), P2WSH (v0/32) e P2TR (v1/32) são normais.

## Testes

```bash
python3 -m pytest tests/ -q
```

## Segurança e ética

Este projeto existe para avisar donos antes que um varredor pegue seus fundos. Não use isso — nem as regras de consenso — para gastar saídas de outra pessoa; é roubo mesmo quando o consenso permite. Não há código de chaves nem de assinatura aqui.

Contato: samuelandrademedeiros@gmail.com · Site: https://utxoguard.seu.pet/ · Verificador gratuito: https://utxoguard.seu.pet/verificar/

## Licença

MIT — veja [LICENSE](LICENSE).
