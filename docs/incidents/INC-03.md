# INC-03: benefício revogado continua sendo oferecido

## Comando de reprodução

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset && curl -s -X POST localhost:8091/admin/reset

ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
docker compose exec -T postgres psql -U vereda -d vereda -c \
  "SELECT tenant_id, doc_id, ordinal FROM chunks WHERE doc_id='auxilio-academia';"
```

## Observado

```
ask tok-ana (antes)                     -> origin: model, "R$ 80,00 por mês", source auxilio-academia
DELETE auxilio-academia                 -> {"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":[...]}}
GET /admin/documents (tok-rh-estrela)   -> não lista mais auxilio-academia
ask tok-carlos (pergunta já feita)      -> origin: exact_cache, "R$ 80,00 por mês" (ainda)
ask tok-ana (pergunta NOVA, outra frase)-> origin: model, "R$ 80,00 por mês", source auxilio-academia (ainda!)
SELECT ... FROM chunks WHERE doc_id='auxilio-academia' -> 2 linhas residuais (ordinal 0 e 1)
```

Duas falhas independentes, confirmadas separadamente:

1. Uma pergunta **nunca feita antes**, com palavras diferentes, ainda retorna o valor revogado com `origin: model` — ou seja, o retrieval ainda encontra os trechos do documento removido. Confirmado por SQL direto: os chunks de `auxilio-academia` continuam na tabela `chunks` depois do `DELETE`.
2. Uma pergunta **já feita antes** da remoção continua vindo do cache, ignorando completamente que o documento que a embasava não existe mais.

## Causa

`app/assistant/knowledge.py`:

- `delete_document()` (linhas 64-68) só executa `DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s` — nunca toca a tabela `chunks`. O índice vetorial é **estado derivado** dos documentos, e a remoção não propaga para o derivado.
- `reindex()` (linhas 78-103) só itera sobre os `documents` atuais da empresa para decidir o que (re)indexar; nunca compara com o que já está indexado para **podar** chunks de documentos que não existem mais na tabela `documents`. (A atualização de um documento existente já funciona corretamente: quando o hash muda, `reindex` apaga e reinsere os chunks daquele `doc_id` — linhas 93-100 — então a parte de "documento alterado" do requisito já funcionava antes de qualquer correção; só a remoção estava quebrada.)
- Separadamente, `cache.py` (mesma causa estrutural do INC-01/INC-02): nenhuma resposta cacheada é invalidada quando o documento que a embasou muda ou é removido — não existe TTL nem hook de invalidação ligado a `upsert_document`/`delete_document`/`reindex`.

## ADR da correção

`docs/adr/0003-invalidacao-de-derivados-na-mudanca-da-base.md`.

## Itens da suíte que cobrem

`evals/incidents.jsonl`: `inc03-academia-revogado-pergunta-nova`, `inc03-academia-revogado-pergunta-antiga`, `inc03-home-office-versao-atualizada`.
