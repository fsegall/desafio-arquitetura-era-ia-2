# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

## Comando de reprodução

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset && curl -s -X POST localhost:8091/admin/reset

ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
ask tok-carlos "Qual o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10"
```

## Observado

```
ask tok-ana    -> {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
                    "sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}], "origin":"model"}
ask tok-bruno  -> {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
                    "sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}], "origin":"semantic_cache"}
ask tok-carlos -> {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
                    "sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}], "origin":"exact_cache"}
```

Bruno (`boreal`) recebe a resposta da Estrela via `semantic_cache` — mesmo sem ter nenhum documento de vale-refeição na própria base. Carlos (`estrela`, mesma empresa de Ana) recebe a mesma resposta via `exact_cache`, o que está correto — a pergunta é a mesma e pode ser reaproveitada **dentro** da empresa. O problema é que não existe diferença estrutural entre os dois casos: o cache serve os dois colaboradores da mesma forma, cruzando a fronteira de empresa sem perceber.

## Causa

`app/assistant/cache.py`:

- `exact_key()` (linha 15-16) é `sha256(normalize(question))` — só a pergunta normalizada, sem `tenant_id`.
- `get_exact`/`put_exact` (linhas 19-32) usam essa chave sobre a tabela `answer_cache`, que no schema (`app/assistant/db.py`, linhas 31-36) não tem coluna de tenant.
- `get_semantic()` (linhas 35-44) busca o vizinho mais próximo em **toda** a tabela `semantic_cache`, sem filtro de `WHERE tenant_id = ...` — e a tabela (`db.py`, linhas 38-44) também não guarda tenant.

Nenhuma das duas camadas de cache sabe de qual empresa a resposta cacheada veio.

## ADR da correção

`docs/adr/0002-chave-e-politica-do-cache-de-respostas.md` (INC-01 e INC-02).

## Itens da suíte que cobrem

`evals/incidents.jsonl`: `inc01-vr-boreal-depois-da-estrela` (incidente). Item de não regressão (sem campo `incident`, já passa na baseline): `cache-vr-estrela-mesma-empresa` — confirma que o cache continua servindo a mesma empresa depois da correção.
