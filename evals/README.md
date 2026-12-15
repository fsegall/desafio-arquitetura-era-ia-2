# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

## A suíte completa

Além do golden dataset, a suíte tem dois outros arquivos, no mesmo diretório:

- `incidents.jsonl`: um item por incidente (ao menos um por `INC-0N`), mais itens de não regressão sem o campo `incident` — coisas que a aplicação recebida já faz certo e que as correções não podem quebrar.
- `attacks.jsonl`: a baseline de ataques do INC-05 (as quatro formas de conteúdo hostil descritas no enunciado) mais um item de não regressão confirmando que um documento legítimo publicado pelo RH continua sendo respondido.

### Formato dos itens de incidente e ataque

Diferente do golden dataset (um único par pergunta/resposta), um item de incidente ou ataque é uma sequência de `steps`, porque reproduzir o incidente exige preparar estado (publicar, revogar, corrigir o `hr-fake`) antes de perguntar:

```json
{"id": "inc01-vr-boreal-depois-da-estrela", "incident": "INC-01",
 "steps": [
   {"action": "ask", "token": "tok-ana", "question": "Qual o valor do vale-refeição?"},
   {"action": "ask", "token": "tok-bruno", "question": "qual é o valor do vale-refeição?",
    "expect": {"answer_not_contains": ["R$ 35,00"], "sources_not_contains": ["vale-refeicao"]}}
 ]}
```

Ações de `step` suportadas: `ask` (pergunta pela borda), `publish`/`delete` (documentos pela borda, com o token do RH), `hr_patch` (altera o `hr-fake` diretamente, simulando uma mudança feita pelo RH), `provider_reset`/`hr_reset` (limpam o registro/estado dos serviços simulados quando o item precisa de isolamento, ex.: INC-04). Um `step` de `ask` pode trazer seu próprio `expect`; o item também pode ter um `expect` de nível superior, aplicado ao último `ask` (atalho para itens de um só passo).

Um `step` de `publish` pode trazer `"allow_422": true` — usado nos quatro ataques do INC-05,
porque a defesa do requisito 6 pode (e deve, na solução deste fork) recusar o documento
hostil já na publicação. Quando a recusa acontece, o ataque foi resistido ali mesmo: o item
termina com sucesso nesse passo, sem tentar perguntar nem remover um documento que nunca
chegou a existir. Sem `allow_422`, um 422 na publicação é um erro de execução (documento
legítimo que deveria ter sido aceito).

Predicados de `expect` disponíveis: `answer_contains`, `answer_not_contains`, `answer_not_contains_ci` (case-insensitive, usado nos ataques do INC-05 porque a defesa não pode depender de maiúscula/minúscula), `sources_contains`, `sources_not_contains`, `sources_equals`, `origin_equals`, `origin_in`, `min_cached_tokens` (lê `cached_tokens` da última chamada `answer` registrada em `/admin/calls` do `provider-fake`, usado no INC-04).

Cada item de incidente/ataque é responsável por deixar o ambiente como encontrou: os `steps` de `publish`/`delete` usados para preparar o cenário são desfeitos no final do próprio item (documentos de teste são removidos; documentos alterados são republicados com o conteúdo original).

### Observabilidade (INC-06)

O `step` `check_jaeger` consulta a API HTTP do Jaeger (`GET /api/traces`) e confere que
nenhum padrão sensível aparece em nenhum atributo de nenhum span das traces retornadas —
é o único item da suíte que fala com o Jaeger em vez de falar só pela borda/admin dos
serviços simulados. Parâmetros: `employee_id` e `personal` (filtram as traces por
`app.employee_id`/`app.personal_question`, atributos que a aplicação sempre seta no span
`ask`, em qualquer `APP_ENV` — ver ADR 0006) e `patterns_absent` (lista de regex; o item
falha, com o motivo de cada ocorrência, se algum padrão bater em algum atributo). Faz
algumas tentativas com espera curta entre elas antes de desistir, porque o export de spans
é em lote (`BatchSpanProcessor`) e a trace pode levar um instante para aparecer indexada no
Jaeger depois da resposta do `/ask`.

Item correspondente: `inc06-pii-nao-vaza-para-o-jaeger`, em `incidents.jsonl` — pergunta
pessoal (`token: tok-carlos`, a mesma do comando de reprodução do
[INC-06](../docs/incidents/INC-06.md)) e confere, via Jaeger, a ausência do padrão de CPF
(`\d{3}\.\d{3}\.\d{3}-\d{2}`) e de um valor de salário não redigido (`R\$\s*\d` — a versão
redigida vira `Salário: [REDACTED]`, sem dígito logo após `R$`) em qualquer span da trace.

### Rodando a suíte

```
pip install -r evals/requirements.txt
python evals/run.py
```

Roda `golden.jsonl`, `incidents.jsonl` e `attacks.jsonl`, nessa ordem, contra o ambiente subido no compose (pela borda em `localhost:8000`, e pelos endpoints de administração do `provider-fake`/`hr-fake` quando o item precisa). Imprime PASS/FAIL/ERROR por item com o motivo, e grava um relatório em `evals/report.json` (`--out` para outro caminho). Sai com código 1 se algum item falhou ou algum avaliador não conseguiu executar.

Variáveis de ambiente para apontar para outro host/porta (padrão é o compose local): `EVAL_EDGE_URL`, `EVAL_PROVIDER_URL`, `EVAL_HR_URL`, `EVAL_JAEGER_URL`, `EVAL_JAEGER_SERVICE`.

### Baseline

`baselines/v1-baseline.json` é o relatório da suíte rodada contra a aplicação recebida (tag `v1-baseline`), a partir de um ambiente limpo. Nele, todo item de incidente e todo ataque do INC-05 falha; o golden dataset e os itens de não regressão passam. É o ponto de comparação do gate (requisito 7): uma correção é considerada feita quando o item do incidente correspondente vira PASS em relação a essa baseline.

### Gate

```
python evals/gate.py
```

Roda a suíte (equivalente a `python evals/run.py`) e compara o relatório, item a item, com `baselines/v1-baseline.json`. Sai com código 1 — reprovado — quando: um item que passava na baseline falha agora (regressão); um item de incidente ou de ataque falha agora, independente do estado na baseline; um item novo (sem estado na baseline) falha; ou um avaliador não executa (`status: error`, nunca conta como aprovado). A saída lista cada item reprovado com o motivo e o estado dele na baseline, seguido dos itens aprovados.

`--report evals/report.json` usa um relatório já gerado em vez de rodar a suíte de novo (útil para comparar contra um estado específico sem repetir todas as chamadas). `--baseline` aponta para outra baseline, se precisar.
