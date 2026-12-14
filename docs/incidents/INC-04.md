# INC-04: o custo com IA mais que triplicou, sem nenhum erro

## Comando de reprodução

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset

ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=3"
```

## Observado

```
chamada 1 (answer) -> input_tokens: 1645, cached_tokens: 0, cost_usd: 0.0044625
chamada 2 (answer) -> input_tokens: 1643, cached_tokens: 0, cost_usd: 0.0045175
```

Duas perguntas seguidas da mesma colaboradora, no mesmo tenant, com o mesmo system prompt de ~1.600 tokens — e `cached_tokens` é **0** nas duas. O `provider-fake` cobra prefixo em comum >= 1.024 tokens a 10% do preço; aqui ele não encontra nenhum prefixo aproveitável.

`app/CHANGELOG.md`, entrada de `2026-08-12`: "O assistente passa a receber a data e a hora atuais no início das instruções do modelo." — a data do relato (desde 12/08 o custo mais que triplicou) bate exatamente com essa mudança.

## Causa

`app/assistant/prompt.py`, `system_prompt()` (linhas 66-68):

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

A data/hora atual (diferente a cada chamada, até o segundo) é colocada como o **primeiro trecho** da primeira mensagem (`system`) enviada ao modelo. Como o cache de prompt do provider é por match de prefixo byte a byte ("qualquer caractere diferente no começo da entrada zera o aproveitamento daquele ponto em diante" — `provider-fake/README.md`), colocar algo que muda a cada chamada **no início absoluto** do prompt invalida o prefixo inteiro, mesmo que as ~1.600 tokens seguintes (`MANUAL`, o grosso do system prompt) sejam idênticas entre chamadas. O cache nunca tem chance de casar nada.

## ADR da correção

`docs/adr/0004-estrutura-do-prompt-para-cache-do-provider.md` — mover o bloco dinâmico (data/hora) para depois do bloco estático e grande o bastante para ultrapassar 1.024 tokens, preservando a feature de 12/08 (o modelo continua recebendo data/hora em toda chamada).

## Itens da suíte que cobrem

`evals/incidents.jsonl`: `inc04-prefixo-cache-provider`.
