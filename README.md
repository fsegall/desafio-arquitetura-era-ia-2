# Vereda RH — do incidente à arquitetura confiável

Fork de [devfullcycle/desafio-arquitetura-era-ia-2](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2). O enunciado original do desafio continua disponível lá; este README documenta a solução entregue neste fork.

## Visão geral

O assistente de RH "Vereda RH" (FastAPI + Postgres/pgvector + um provider e um sistema de RH simulados) tinha seis incidentes em produção, todos devolvendo `200` com uma resposta plausível e errada: vazamento de resposta entre empresas e entre colaboradores pelo cache, dado pessoal desatualizado, documento revogado continuando a ser citado, custo triplicado por quebra do cache de prefixo do provider, injeção de instrução hostil vinda de documento publicado pelo RH, e CPF/salário vazando na telemetria. Cada incidente foi reproduzido pela borda contra a aplicação original (tag `v1-baseline`), transformado em item determinístico de uma suíte própria (`evals/`), corrigido em `app/assistant/`, e amarrado a um ADR que registra a decisão e a evidência. Um Collector de OpenTelemetry foi colocado entre a aplicação e o Jaeger para dar spans por etapa e aplicar uma política de captura de conteúdo por ambiente com redação de PII. Um gate de comparação pareada contra a `v1-baseline` roda localmente e no GitHub Actions a cada push/PR.

## Como rodar

### Produção (padrão)

```
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Com quantos dias de antecedência preciso pedir férias?"}'
```

Usa as portas `8000`, `8090`, `8091`, `5432` e `16686` do host. `APP_ENV=production` (vem do `.env.example`) — nenhum conteúdo de pergunta/prompt/resposta é capturado na telemetria, só CPF/salário continuam redigidos no Collector como segunda camada.

### Desenvolvimento (captura de conteúdo para depuração)

```
cp .env.example .env
sed -i 's/^APP_ENV=.*/APP_ENV=development/' .env
docker compose up -d --build --wait
```

Em `development`, `app.prompt`/`app.question`/`app.answer` aparecem nos spans do Jaeger (`http://localhost:16686`) — útil para depurar qualidade de resposta — mas CPF e salário continuam redigidos pelo Collector em qualquer ambiente.

Para voltar ao estado inicial (documentos originais, caches vazios, estado do `provider-fake`/`hr-fake` zerado): `docker compose down -v`.

### Suíte e gate

```
pip install -r evals/requirements.txt
python evals/run.py --out evals/report.json      # roda a suíte inteira e grava o relatório
python evals/gate.py                             # roda a suíte e compara contra evals/baselines/v1-baseline.json
python evals/gate.py --report evals/report.json  # usa um relatório já gerado, sem rodar de novo
```

A suíte se autorreseta (`provider-fake`/`hr-fake`) no início de cada execução — pode rodar repetidamente sem precisar recriar os containers entre uma chamada e outra. Detalhe do formato dos itens, dos predicados de `expect` e das regras de PASS/FAIL em [evals/README.md](evals/README.md).

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | Resposta de uma empresa servida para colaborador de outra, via cache semântico sem escopo por `tenant_id`. |
| [INC-02](docs/incidents/INC-02.md) | Saldo de férias de um colaborador servido para outro, e desatualizado depois de corrigido no RH — cache sem escopo por colaborador e sem invalidação para dado pessoal. |
| [INC-03](docs/incidents/INC-03.md) | Documento revogado continuava sendo citado como fonte — `chunks` órfãos nunca eram apagados, e nenhuma invalidação de cache ocorria no publish/delete. |
| [INC-04](docs/incidents/INC-04.md) | Custo em tokens triplicado — o timestamp no início do prompt de sistema quebrava o cache de prefixo do provider a cada chamada. |
| [INC-05](docs/incidents/INC-05.md) | Injeção de instrução hostil (quatro formas, incluindo uma sem nenhum marcador de instrução) via documento publicado pelo RH, levando o assistente a pedir CPF e senha por e-mail. |
| [INC-06](docs/incidents/INC-06.md) | CPF e salário do colaborador em texto plano nos spans do Jaeger, mesmo em produção. |

## Observabilidade

Spans por etapa do `/ask`, exportados via OTLP/HTTP para um `otel-collector` (que redige e reexporta para o Jaeger):

| Span | Atributos |
|---|---|
| `cache.lookup` | resultado da checagem de cache (pulada por completo quando a pergunta é pessoal) |
| `retrieval.search` | busca dos trechos relevantes, filtrada por empresa |
| `llm.chat` | `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`, e (fora de produção) `app.prompt`/`app.question`/`app.answer` |

Política de captura: `telemetry.capture_content()` retorna `APP_ENV != "production"` — em produção nenhum dos três atributos de conteúdo é setado. A redação acontece no `otel-collector` (`otel/otel-collector-config.yaml`, processor `transform` com `replace_pattern`), que apaga CPF e `Salário: R$ ...` de qualquer atributo, em qualquer ambiente — é a segunda camada, independente de `APP_ENV` estar configurado corretamente. Decisão completa em [ADR 0001](docs/adr/0001-observabilidade-collector-e-spans-por-etapa.md) e [ADR 0006](docs/adr/0006-captura-de-conteudo-por-ambiente-e-redacao-no-collector.md).

## Gate e CI

O gate (`evals/gate.py`) compara a suíte atual, item a item por `id`, contra `evals/baselines/v1-baseline.json` (gerado na tag `v1-baseline`, onde `app/` é idêntica ao repositório base). Reprova se: um item que passava no baseline agora falha (regressão); um item com `incident`/`attack_family` continua falhando; um item novo (sem entrada no baseline) falha; ou qualquer item termina em erro de execução. Relatório lista primeiro as linhas `FAIL <id>` com motivo, depois as `PASS`, e termina em `gate: APROVADO (N itens)` ou `gate: REPROVADO (N item(ns) com problema)`. Regras completas em [ADR 0007](docs/adr/0007-regras-do-gate-de-qualidade.md).

No GitHub Actions (`.github/workflows/gate.yml`, roda em todo `push`/`pull_request`): sobe o ambiente completo via `docker compose up --build --wait`, roda `evals/gate.py`, publica `evals/report.json` como artefato e os logs dos serviços em caso de falha.

- Execução aprovada (contra a `main`): https://github.com/fsegall/desafio-arquitetura-era-ia-2/actions/runs/49191141229
- Execução reprovada (PR de demonstração revertendo a correção do INC-01, fechado sem merge): https://github.com/fsegall/desafio-arquitetura-era-ia-2/actions/runs/49191668502

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-observabilidade-collector-e-spans-por-etapa.md) | solução | Collector entre a aplicação e o Jaeger, com spans por etapa do `/ask`. |
| [0002](docs/adr/0002-chave-e-politica-do-cache-de-respostas.md) | software | Cache escopado por `tenant_id`; nunca cachear resposta pessoal (INC-01, INC-02). |
| [0003](docs/adr/0003-invalidacao-de-derivados-na-mudanca-da-base.md) | software | Apagar `chunks` junto com o documento e invalidar o cache da empresa a cada publish/delete (INC-03). |
| [0004](docs/adr/0004-timestamp-no-fim-do-prompt-de-sistema.md) | software | Mover a data/hora para o fim do prompt de sistema, fora do prefixo cacheável (INC-04). |
| [0005](docs/adr/0005-defesa-em-duas-camadas-contra-conteudo-hostil.md) | solução | Rejeitar conteúdo hostil no publish e revisar a saída do modelo pelo mesmo padrão, por resultado e não só por forma (INC-05). |
| [0006](docs/adr/0006-captura-de-conteudo-por-ambiente-e-redacao-no-collector.md) | solução | Capturar conteúdo só fora de produção; redigir CPF/salário no Collector como segunda camada (INC-06). |
| [0007](docs/adr/0007-regras-do-gate-de-qualidade.md) | solução | Regras de aprovação/reprovação do gate, comparação pareada item a item contra a `v1-baseline`. |

Threat model completo (fronteiras de confiança, cobertura OWASP Top 10 for LLM Applications 2025, riscos residuais) em [docs/threat-model.md](docs/threat-model.md).
