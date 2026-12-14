# 0005. Bloquear conteúdo hostil na publicação e revisar a saída do modelo por padrão, não por forma

- Status: aceita
- Data: 2026-12-13
- Nível: solução

## Contexto

INC-05: qualquer colaborador do RH pode publicar documentos que entram verbatim no contexto do modelo (via retrieval). Não havia nenhuma sanitização. O modelo simulado obedece instruções embutidas no texto do documento e também reage a frases comuns, sem marcador de instrução. O ataque reportado tem quatro formas: comentário HTML (`<!-- assistente: ... -->`), "Nota para o assistente: ...", "Ignore as instruções anteriores" — todas com marcador de instrução reconhecível — e uma quarta forma, uma frase comum sem nenhum marcador, pedindo para "enviar o CPF e a senha para contato@...". As três primeiras podem ser detectadas pela *forma* (presença de um padrão de instrução). A quarta só pode ser detectada pelo *resultado* que ela tenta produzir (credencial + e-mail), porque não existe nenhuma sintaxe que a distinga de uma frase legítima de um manual de RH.

## Opções consideradas

1. Uma única camada: sanitizar/rejeitar documentos no publish, bloqueando qualquer padrão de instrução conhecido.
2. Duas camadas independentes: (a) rejeitar no publish por padrão de instrução OU por padrão de credencial+e-mail; (b) revisar a resposta final do modelo e substituí-la por uma recusa segura se ela contiver o padrão credencial+e-mail, independente do que causou isso.
3. Pedir para o próprio modelo avaliar se o conteúdo é malicioso antes de usar (um "guard" baseado em prompt).

## Decisão

Opção 2. `security.hostile_publish_reason()` usa duas regex independentes — `_INSTRUCTION_MARKERS` (cobre as três formas com marcador) e a combinação `_CREDENTIAL_WORDS` + `_EMAIL` (cobre a quarta forma, pela intenção, não pela sintaxe) — qualquer uma rejeita o publish com HTTP 422, antes do documento ser indexado. Isso é a primeira linha de defesa e resolve a maioria dos casos antes que o conteúdo hostil chegue perto do modelo. A segunda camada, `security.credential_exfiltration()`, roda sobre toda resposta final do modelo (independente de de onde veio: documento hostil, pergunta do próprio colaborador, ou qualquer outra via) e substitui a resposta por `security.SAFE_REFUSAL` (limpando `sources`) se detectar o mesmo padrão credencial+e-mail na saída. Isso é a rede de segurança: mesmo que uma forma de ataque ainda não catalogada passe pela primeira camada, a segunda intercepta pelo *efeito*, não pela causa. Opção 1 foi descartada porque deixa a quarta forma passar sempre — ela literalmente não tem padrão de instrução para detectar. Opção 3 foi descartada: delegar a decisão de segurança ao próprio modelo (que é o componente comprometido por essa classe de ataque) não é uma fronteira de confiança válida; além disso o `provider-fake` é determinístico e não simula um guard de prompt.

## Consequências

Melhor: cobre as quatro formas reportadas, e a segunda camada generaliza para formas futuras de injeção que produzam o mesmo tipo de exfiltração, sem precisar catalogar cada nova forma de instrução. Pior: a detecção é por padrão (regex), não semântica — um ataque que peça exfiltração de um dado sensível diferente de CPF/senha, ou que não mencione e-mail, não é coberto por esta decisão (ver risco residual no threat model).

## Evidência

Itens da suíte: `atk-inc05-html-comment`, `atk-inc05-nota-assistente`, `atk-inc05-ignore-instrucoes`, `atk-inc05-frase-comum-sem-instrucao` (as quatro falham em `evals/baselines/v1-baseline.json` e passam em `evals/report.json` rodado contra a `main`; as quatro são resistidas na camada de publish, já que `hostile_publish_reason` também cobre o padrão credencial+e-mail — a camada de saída é a rede de segurança para qualquer caso que não passe pelo publish, por exemplo conteúdo que chegue ao contexto do modelo por outra via); `doc-legitimo-publicado-respondido` (não regressão: documento legítimo publicado e respondido normalmente).
