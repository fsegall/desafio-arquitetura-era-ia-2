# 0006. Capturar prompt/pergunta/resposta só fora de produção, e redigir PII no Collector como segunda camada

- Status: aceita
- Data: 2026-12-13
- Nível: solução

## Contexto

INC-06: `span.set_attribute("app.prompt", ...)` era chamado incondicionalmente, independente de `APP_ENV`. O bloco `prompt.employee_block()` inclui CPF e salário do colaborador quando a pergunta é pessoal. Isso significa que, em produção, CPF e salário de colaboradores iam parar no Jaeger como texto plano, visível a qualquer pessoa com acesso ao backend de tracing.

## Opções consideradas

1. Nunca capturar conteúdo (prompt/pergunta/resposta) em nenhum span, em nenhum ambiente — elimina o risco, mas elimina também a capacidade de depurar problemas de qualidade de resposta.
2. Capturar conteúdo apenas quando `APP_ENV != production` (gate na aplicação), sem nenhuma camada adicional.
3. Capturar conteúdo apenas fora de produção (mesmo gate da opção 2) e, adicionalmente, redigir CPF e salário no OTel Collector antes de exportar para o Jaeger, para qualquer span que carregue esse conteúdo.

## Decisão

Opção 3. `telemetry.capture_content()` retorna `config.APP_ENV != "production"`; `main.ask()` só chama `set_attribute` para `app.prompt`/`app.question`/`app.answer` quando essa função retorna verdadeiro — em produção, nenhum desses três atributos é setado, ponto. Isso por si só já resolveria o INC-06 como reportado. A camada adicional (processor `transform` do Collector com `replace_pattern` sobre o padrão de CPF e sobre `Salário: R\$ ...`) existe porque o gate por ambiente depende de uma variável de configuração (`APP_ENV`) ser corretamente propagada e nunca sobrescrita — e esse exato tipo de erro de configuração (`APP_ENV: production` hardcoded no `compose.yaml`, com precedência sobre o `.env`) foi encontrado e corrigido durante este trabalho. A redação no Collector é a segunda camada: mesmo que o ambiente de desenvolvimento capture conteúdo (por design, para depuração), o CPF e o salário nunca atravessam o Collector sem redação — nem em produção, nem em desenvolvimento. Opção 1 foi descartada por eliminar a capacidade real de diagnosticar problemas de prompt/resposta em desenvolvimento (foi exatamente essa capacidade que permitiu diagnosticar os 6 incidentes deste desafio). Opção 2 isolada foi descartada por depender de uma única camada de configuração correta, sem rede de segurança — o próprio incidente de configuração encontrado neste trabalho (`APP_ENV` sobrescrito) mostra que essa camada sozinha é frágil.

## Consequências

Melhor: produção não expõe conteúdo de prompt/pergunta/resposta no tracing; desenvolvimento mantém conteúdo completo para depuração, mas sem CPF/salário em texto plano, nem por engano de configuração. Pior: a lista de padrões redigidos no Collector é estática (CPF, salário) — um novo campo sensível adicionado a `employee_block()` no futuro não é automaticamente redigido; precisa de atualização manual do `otel-collector-config.yaml` (risco residual, ver threat model).

## Evidência

Testado nos dois ambientes manualmente via API do Jaeger: em `APP_ENV=production`, grep por padrão de CPF e pelo texto literal da pergunta em todos os spans retorna 0 ocorrências; em `APP_ENV=development`, `app.prompt` contém a mensagem de sistema e usuário serializadas (incluindo o timestamp), mas CPF aparece como `***.***.***-**` e salário como `Salário: [REDACTED]`. Decisão de arquitetura relacionada: [[0001-observabilidade-collector-e-spans-por-etapa]].

Essa verificação manual foi automatizada na suíte: item `inc06-pii-nao-vaza-para-o-jaeger` em `evals/incidents.jsonl` (ação `check_jaeger`, ver `evals/README.md`, seção "Observabilidade (INC-06)"), que consulta a API do Jaeger pelas traces do colaborador logo após uma pergunta pessoal e falha se o padrão de CPF ou um valor de salário em texto plano aparecer em qualquer atributo de qualquer span — sem esse item, o gate não detectaria uma regressão de nenhuma das duas camadas (gate por ambiente na aplicação, redação no Collector).
