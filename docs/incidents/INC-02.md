# INC-02: saldo de férias de outra pessoa

## Comando de reprodução

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset && curl -s -X POST localhost:8091/admin/reset

ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-carlos "Quantos dias de férias eu tenho?"
```

## Observado

```
ask tok-ana               -> {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
ask tok-carlos (antes)    -> {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
PATCH vacation_days=5     -> {"tenant_id":"estrela","employee_id":"E002","name":"Carlos Lima", ..., "vacation_days":5, ...}
ask tok-carlos (depois)   -> {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
```

Carlos recebe o saldo de Ana (18 dias) pelo `exact_cache`, e continua recebendo o mesmo número errado mesmo depois do RH corrigir o saldo real dele no `hr-fake` para 5. O `hr-fake` responde certo (confirmado por `GET /tenants/estrela/employees/E002` direto); o problema é só na camada de cache da aplicação.

## Causa

Mesma causa estrutural do INC-01, com uma segunda falha adicional por cima:

1. **Cross-employee**: `cache.exact_key()` (`cache.py`, linha 15-16) não inclui `employee_id`. Duas pessoas perguntando a mesma frase ("Quantos dias de férias eu tenho?") caem na mesma chave de cache, mesmo a resposta dependendo de **quem** pergunta — a pergunta pessoal (`hr.is_personal()`, `hr.py` linha 11) não é tratada de forma diferente de uma pergunta sobre política geral da empresa em nenhum ponto do cache.
2. **Staleness estrutural**: mesmo corrigindo (1) para incluir `employee_id` na chave, a resposta cacheada nunca seria invalidada quando o `hr-fake` muda — não existe TTL nem qualquer hook de invalidação em `cache.put_exact`/`put_semantic`. Uma resposta que depende de dado externo dinâmico (saldo de férias, benefícios ativos) não pode ser cacheada da mesma forma que uma resposta sobre política estática de documento.

## ADR da correção

`docs/adr/0002-chave-e-politica-do-cache-de-respostas.md` (mesmo ADR do INC-01: decide a chave por tenant+employee **e** a política de não cachear resposta dependente de dado pessoal dinâmico).

## Itens da suíte que cobrem

`evals/incidents.jsonl`: `inc02-ferias-ana-depois-carlos`, `inc02-ferias-atualiza-apos-patch`.
