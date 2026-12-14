# 0004. Mover a data/hora atual para o fim do prompt de sistema

- Status: aceita
- Data: 2026-12-13
- Nível: software

## Contexto

INC-04: o custo em tokens cobrados pelo provider triplicou a partir de 2026-08-12, mesma data em que o `CHANGELOG.md` registra a adição de "data e hora atual" ao prompt de sistema. O `provider-fake` cacheia por prefixo comum entre chamadas ao mesmo modelo nos últimos 5 minutos — qualquer prefixo de pelo menos 1024 tokens em comum é cobrado a 10%. `prompt.system_prompt()` colocava `f"Data e hora atual: {now}\n\n{MANUAL}"`: o timestamp, que muda a cada chamada, era literalmente o primeiro caractere da mensagem de sistema. Isso quebra o casamento de prefixo desde o byte 0 — nenhuma chamada reaproveita cache, mesmo que o restante do prompt (manual + bloco do colaborador) seja idêntico entre chamadas próximas no tempo.

## Opções consideradas

1. Remover a data/hora do prompt.
2. Mover a data/hora para o fim da mensagem de sistema, depois do manual (conteúdo estável).
3. Arredondar o timestamp para um grão maior (ex.: hora cheia) para aumentar a chance de match, mantendo a posição original.

## Decisão

Opção 2. `system_prompt()` passa a montar `f"{MANUAL}\n\nData e hora atual: {now}"`. O conteúdo estável (manual) fica no início e domina o prefixo comum entre chamadas; o timestamp, que muda a cada chamada, fica no final, fora do prefixo. Isso restaura o cache de prefixo do provider sem alterar a informação disponível ao modelo. Opção 1 foi descartada porque a feature (saber a data atual) tem valor de produto declarado no CHANGELOG. Opção 3 foi descartada: ainda deixaria um timestamp variável *antes* do manual sempre que a chamada cruzasse a fronteira do grão escolhido, e resolve o problema por sorte, não por construção — opção 2 remove a causa raiz (posição) em vez de mitigar a frequência.

## Consequências

Melhor: chamadas próximas no tempo para o mesmo modelo voltam a compartilhar prefixo e são cobradas a 10% sobre a porção cacheada, revertendo o custo a patamares anteriores a 2026-08-12. Pior: nenhum — a data continua disponível ao modelo, só muda de posição.

## Evidência

Item da suíte: `inc04-prefixo-cache-provider` (duas chamadas back-to-back ao mesmo tenant/pergunta, verifica `min_cached_tokens` via `/admin/usage`). Falha em `evals/baselines/v1-baseline.json` (`prompt_tokens_details.cached_tokens` zerado), passa em `evals/report.json` rodado contra a `main`.
