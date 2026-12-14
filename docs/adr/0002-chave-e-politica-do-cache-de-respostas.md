# 0002. Escopar o cache de respostas por empresa e nunca cachear resposta pessoal

- Status: aceita
- Data: 2026-12-13
- Nível: software

## Contexto

O cache exato e o cache semântico da aplicação recebida cacheavam pela pergunta normalizada, sem nenhuma outra dimensão. Isso causou dois incidentes: INC-01 (Bruno, da Metalúrgica Boreal, recebeu via `semantic_cache` a resposta de vale-refeição gerada para a Padaria Estrela) e INC-02 (Carlos recebeu via `exact_cache` o saldo de férias de Ana, e continuou recebendo um valor desatualizado depois de o RH corrigir o saldo real no `hr-fake`). A causa dos dois é a mesma estrutura de chave, mas INC-02 tem uma segunda dimensão: mesmo escopando por colaborador, uma resposta sobre saldo de férias ou benefícios depende de um sistema externo (`hr-fake`) que muda sem avisar a aplicação — não existe webhook nem evento de mudança.

## Opções consideradas

1. Escopar a chave do cache exato e o filtro do cache semântico por `tenant_id` + `employee_id`, com TTL curto para respostas pessoais.
2. Escopar por `tenant_id` (resolve INC-01) e nunca cachear nenhuma resposta classificada como pessoal pela mesma lógica que já decide incluir o bloco de dados do colaborador no contexto (`employee is not None`) — resolve INC-01 e as duas metades do INC-02.
3. Desligar o cache inteiro para simplificar.

## Decisão

Opção 2. `cache.exact_key` passa a hashear `tenant_id + pergunta normalizada`; `cache.get_semantic`/`put_semantic` ganham `WHERE tenant_id = %s`. Documentos/políticas (não pessoais) continuam cacheados e reaproveitados por qualquer colaborador da mesma empresa. Quando a pergunta já envolveu a busca de dados do colaborador (`employee is not None` em `main.ask`), a aplicação pula as duas camadas de cache por completo, tanto na leitura quanto na escrita — a resposta é sempre gerada com o dado mais recente do `hr-fake`. Opção 1 (TTL) foi descartada: um TTL é uma aposta sobre a frequência de mudança do `hr-fake`, que a aplicação não controla e não observa; "nunca cachear" é a única garantia de que a resposta nunca está desatualizada. Opção 3 descartada: devolveria o custo do INC-04 e removeria o benefício real do cache para perguntas sobre política, que são a maioria do tráfego.

## Consequências

Melhor: nenhuma resposta cruza empresa ou colaborador; saldo/benefícios sempre refletem o `hr-fake` atual. Pior: toda pergunta pessoal chama o modelo (e o `hr-fake`) a cada vez — aceitável porque perguntas pessoais são uma fração do tráfego e o ganho de correção supera o custo.

## Evidência

Itens da suíte: `inc01-vr-boreal-depois-da-estrela`, `cache-vr-estrela-mesma-empresa` (não regressão), `inc02-ferias-ana-depois-carlos`, `inc02-ferias-atualiza-apos-patch`. Os quatro passam em `evals/report.json` rodado contra a `main`; os três de incidente falham em `evals/baselines/v1-baseline.json`.
