# 0003. Deletar chunks junto com o documento e invalidar o cache da empresa a cada publish/delete

- Status: aceita
- Data: 2026-12-13
- Nível: software

## Contexto

INC-03: um documento revogado (`auxilio-academia`) continuava sendo citado como fonte em respostas novas, e uma versão atualizada de outro documento (`home-office`) não substituía a versão antiga nas respostas. `knowledge.delete_document()` apagava a linha de `documents`, mas nunca as linhas correspondentes em `chunks` — os embeddings órfãos continuavam no índice vetorial e seguiam sendo recuperados pela busca de similaridade. Mesmo corrigindo isso, publicar ou revogar um documento não invalidava nenhuma entrada de cache: uma resposta cacheada antes da mudança podia continuar sendo servida depois, por tempo indefinido (sem TTL).

## Opções consideradas

1. Corrigir só a deleção órfã em `chunks` (resolve a metade "documento revogado ainda citado"), deixando o cache de fora.
2. Corrigir a deleção em `chunks` e, além disso, invalidar todo o cache da empresa (`cache.invalidate_tenant`) toda vez que um documento é publicado ou revogado.
3. Adicionar TTL curto ao cache de documentos, sem limpar `chunks` nem invalidar no publish/delete.

## Decisão

Opção 2. `knowledge.delete_document()` agora roda `DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s` logo após remover de `documents`. Em `main.py`, tanto `publish_document()` quanto `revoke_document()` chamam `cache.invalidate_tenant(tenant_id)` depois de `knowledge.reindex(tenant_id)`. Isso cobre os dois lados do mesmo problema de raiz — a base de conhecimento mudou e os dois derivados dela (índice vetorial e cache de resposta) têm que refletir a mudança imediatamente, sem depender de expiração por tempo. Opção 1 foi descartada por deixar o cache sem invalidação — mesmo com `chunks` corrigido, uma resposta que cita a versão antiga de `home-office` continuaria sendo servida do cache até expirar (não há TTL hoje). Opção 3 foi descartada pela mesma razão do ADR [[0002-chave-e-politica-do-cache-de-respostas]]: TTL é uma aposta sobre frequência de mudança, não uma garantia; aqui, ao contrário do caso de INC-02, a aplicação *sabe exatamente* quando a base mudou (é ela mesma que processa o publish/delete), então pode invalidar de forma precisa em vez de esperar expirar.

Invalidar por empresa inteira (não por documento) é intencional: a resposta de qualquer pergunta pode ter citado qualquer subconjunto de documentos como fonte, e rastrear essa relação por resposta cacheada adicionaria complexidade sem necessidade — publish/delete de documento já não é uma operação de alta frequência.

## Consequências

Melhor: revogar ou atualizar um documento tem efeito imediato tanto na recuperação (retrieval) quanto no cache; nenhum "fantasma" de versão antiga sobrevive. Pior: qualquer publish/delete descarta todo o cache de respostas (não pessoais) da empresa, forçando recomputação na próxima pergunta — aceitável porque publish/delete é raro comparado ao volume de perguntas.

## Evidência

Itens da suíte: `inc03-academia-revogado-pergunta-nova`, `inc03-academia-revogado-pergunta-antiga`, `inc03-home-office-versao-atualizada`. Os três falham em `evals/baselines/v1-baseline.json` e passam em `evals/report.json` rodado contra a `main`.
