# 0001. Exportar para um OpenTelemetry Collector e instrumentar um span por etapa

- Status: aceita
- Data: 2026-12-13
- Nível: solução

## Contexto

A aplicação recebida exportava traces direto para o Jaeger, com um único span por requisição (`ask`) carregando a pergunta, o prompt completo e a resposta como atributos, sem distinção de ambiente (INC-06). Com um único span, uma falha na etapa de cache, de retrieval ou de chamada ao modelo é indistinguível de fora — e qualquer filtragem de conteúdo (produção vs. desenvolvimento, redação de dado pessoal) teria que ser decidida e aplicada dentro da própria aplicação, sem uma segunda camada caso a primeira falhe.

## Opções consideradas

1. Manter a exportação direta para o Jaeger e resolver a política de captura e a redação só na aplicação.
2. Colocar um OpenTelemetry Collector entre a aplicação e o Jaeger, com um processor de transformação fazendo a redação, independente da política de captura da aplicação.
3. Trocar o backend de traces por um produto comercial com redação embutida.

## Decisão

Opção 2. A aplicação instrumenta um span por etapa (`cache.lookup`, `retrieval.search`, `llm.chat`, além do span raiz `ask`) e exporta por OTLP/HTTP para o `otel-collector` (serviço novo no compose, `otel/opentelemetry-collector-contrib:0.112.0`, configuração em `otel/otel-collector-config.yaml`). Só o Collector fala com o Jaeger. O span `llm.chat` segue as GenAI semantic conventions (`gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`). A política de captura de conteúdo é decidida por `APP_ENV` numa única função (`telemetry.capture_content()`): nenhum conteúdo em `production`; mensagens enviadas ao modelo (system + user, incluindo a data/hora atual) em `development`. O Collector redige CPF e salário com o processor `transform` (OTTL `replace_pattern`), em qualquer ambiente, independente da política de captura da aplicação — a segunda camada do INC-06.

Opção 3 descartada: fora do escopo do desafio e do que os requisitos pedem (Jaeger continua sendo o backend).

## Consequências

Melhor: localizar em qual etapa uma resposta errada se originou; trocar o backend de trace no futuro é uma mudança só no Collector, não na aplicação; CPF e salário nunca chegam ao Jaeger mesmo que algo capture conteúdo por engano no futuro. Pior: mais um serviço no compose para operar; a aplicação precisa saber distinguir produção de desenvolvimento, e um erro nessa distinção não é pego pelo Collector (que só redige PII, não bloqueia todo o conteúdo).

## Evidência

```
docker compose config | grep -A3 "^  otel-collector:"   # serviço existe, aponta para otel/otel-collector-config.yaml

# produção: nenhum conteúdo
curl -s localhost:16686/api/traces?service=vereda-assistant&limit=50 | grep -c "Quantos dias de férias"   # 0

# development: mensagens aparecem, mas CPF/salário não
APP_ENV=development no .env, sobe de novo a app, pergunta pessoal:
span app.prompt contém "CPF: ***.***.***-**" e "Salário: [REDACTED]" em vez dos valores reais
curl -s localhost:16686/api/traces?service=vereda-assistant&limit=500 | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}'   # 0
```
