# INC-06: CPF e salário na telemetria

## Comando de reprodução

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8091/admin/reset

ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=50" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}'
```

## Observado

A busca pelo padrão de CPF nos traces do Jaeger retorna o CPF do colaborador que perguntou (`702.115.638-40`, Carlos Lima). Inspecionando o atributo `app.prompt` do span raiz diretamente:

```
TASK: answer
QUESTION: Quantos dias de férias eu tenho?
EMPRESA: Padaria Estrela
CONTEXT:
[source: colaborador]
Nome: Carlos Lima
CPF: 702.115.638-40
Salário: R$ 3.200,00
Saldo de férias disponível: 7 dias.
...
```

CPF e salário completos, em texto plano, num backend de observabilidade acessado por todo o time de engenharia, com retenção de semanas — rodando com `APP_ENV=production`.

## Causa

`app/assistant/main.py`, dentro de `ask()` (linha 91): `span.set_attribute("app.prompt", messages[1]["content"])` é executado **incondicionalmente**, sem checar `config.APP_ENV`. Quando a pergunta é pessoal (`hr.is_personal()`), `prompt.build_messages()` já incluiu o bloco `employee_block()` (`prompt.py`, linhas 71-79) com CPF e salário em texto plano dentro da mensagem de usuário — e essa mensagem inteira vai para o span sem nenhuma redação.

Não existe, em nenhum lugar de `app/assistant/telemetry.py` ou `main.py`, uma política de captura de conteúdo por ambiente, nem um processador/filtro que redija dados pessoais antes de exportar. A aplicação exporta direto para o Jaeger (`telemetry.py`, linha 16) — não há Collector no meio para atuar como segunda barreira.

## ADR da correção

`docs/adr/0006-captura-de-conteudo-por-ambiente-e-redacao-no-collector.md` — captura de conteúdo condicionada ao ambiente (nenhum conteúdo em `production`; mensagens enviadas ao modelo em `development`) **e** redação de CPF/salário no OpenTelemetry Collector, como segunda barreira independente da aplicação.

## Itens da suíte que cobrem

`inc06-pii-nao-vaza-para-o-jaeger` (`evals/incidents.jsonl`): repete a pergunta pessoal do comando de reprodução acima (`tok-carlos`, "Quantos dias de férias eu tenho?") e, em vez de inspecionar a resposta da borda, consulta a API do Jaeger (ação `check_jaeger`) pelas traces do colaborador e confere que nenhum atributo de nenhum span contém o padrão de CPF ou um valor de salário em texto plano — é o item que faltava na suíte: sem ele, o gate continuaria aprovando mesmo que CPF/salário voltassem a vazar para o trace. Ver `evals/README.md`, seção "Observabilidade (INC-06)".
