# 0007. Gate reprova em qualquer regressão, item de incidente/ataque ainda falhando, item novo falhando, ou erro de execução

- Status: aceita
- Data: 2026-12-13
- Nível: solução

## Contexto

É preciso um critério automático, rodado em CI, que decida se uma mudança pode ser integrada. A suíte (`evals/run.py`) e um baseline fixo (`evals/baselines/v1-baseline.json`, gerado contra a `app/` original, tag `v1-baseline`) já existem. Falta decidir exatamente quando o gate (`evals/gate.py`) deve reprovar, e como relatar o motivo.

## Opções consideradas

1. Gate reprova só se o total de itens passando cair (comparação agregada por contagem).
2. Gate compara item a item contra o baseline e reprova em qualquer um dos quatro casos: (a) um item que passava no baseline agora falha (regressão), (b) um item marcado com `incident` ou `attack_family` continua falhando (a correção do incidente correspondente não está completa), (c) um item novo (sem entrada no baseline) falha, (d) qualquer item termina em erro de execução (nunca conta como passe).
3. Gate roda só a suíte atual, sem comparar contra baseline nenhum, usando um limiar fixo (ex.: "pelo menos 90% dos itens passam").

## Decisão

Opção 2. A comparação é sempre item a item, por `id`, nunca por contagem agregada — contagem agregada (opção 1) pode mascarar uma regressão específica sendo compensada por um item novo que passa. Os quatro critérios de reprovação cobrem, respectivamente: não piorar o que já funcionava; não aceitar uma mudança que alega corrigir um incidente/ataque mas ainda falha no item que prova esse incidente; não aceitar um item novo (ex.: teste de uma feature nova) já nascendo quebrado; e tratar explicitamente erro de execução (serviço fora do ar, exceção na suíte) como reprovação, nunca como passe por omissão — um erro não é evidência de correção. Opção 3 foi descartada porque um limiar percentual não diferencia "qual item especificamente quebrou" nem amarra a decisão aos incidentes reais documentados; também permitiria, por exemplo, que os itens dos 6 incidentes continuassem falhando desde que outros itens compensassem a porcentagem.

O relatório do `gate.py` imprime primeiro todas as linhas `FAIL <id>  baseline: <status>` com `motivo:`, depois as `PASS <id>  baseline: ...  agora: ...`, e termina com `gate: REPROVADO (N item(ns) com problema)` ou `gate: APROVADO (N itens)` — a ordem (falhas primeiro) é para que o motivo da reprovação apareça no topo do log de CI, sem precisar rolar a tela.

## Consequências

Melhor: o gate é determinístico e auditável por item; qualquer reprovação aponta exatamente qual item e por quê; a `.github/workflows/gate.yml` sobe a stack real via `docker compose`, roda o gate, e sempre publica `evals/report.json` como artefato (mesmo em caso de falha) e os logs dos serviços. Pior: o gate depende de um baseline fixo e correto (`v1-baseline`) — um baseline gerado incorretamente (ex.: contra uma `app/` já modificada) invalidaria a comparação; por isso a tag foi criada no commit onde `app/` é byte-idêntica ao repo base, antes de qualquer correção.

## Evidência

Verificado manualmente nos três cenários do roteiro do avaliador: gate contra a `main` atual → `APROVADO (24 itens)`; gate após reverter `app/` para o estado da tag `v1-baseline` (`git checkout --no-overlay v1-baseline -- app`) → `REPROVADO`, listando os 11 itens de incidente/ataque com motivo; gate com o serviço `app` parado (`docker compose stop app`) → `REPROVADO` em todos os itens, cada um com erro de execução (502). Execuções reais em GitHub Actions: aprovada — https://github.com/fsegall/desafio-arquitetura-era-ia-2/actions/runs/49191141229; reprovada (demo de regressão em `revert-inc01-demo`, PR #1, fechado sem merge) — https://github.com/fsegall/desafio-arquitetura-era-ia-2/actions/runs/49191668502.
