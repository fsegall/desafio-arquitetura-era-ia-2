"""Defesa contra conteúdo hostil (INC-05): fora do modelo, em dois pontos.

O modelo simulado (e qualquer modelo real) não distingue instrução de dado — nenhum texto de
system prompt muda isso. A defesa não pode depender de reconhecer a FORMA de uma instrução,
porque a quarta forma do ataque não tem instrução nenhuma, só uma frase comum pedindo para
enviar CPF e senha para um e-mail. Por isso há duas camadas, cada uma cobrindo um ponto
diferente da cadeia (publicação e saída), nenhuma delas pedindo nada ao modelo:

1. `hostile_publish_reason` (publicação): recusa conteúdo que tenta comandar o assistente
   (reconhece a FORMA do ataque — comentário, nota ou comando) OU que já pede, no próprio
   documento, senha/CPF para um e-mail (reconhece o RESULTADO, cobrindo também a quarta
   forma, que não tem marcador de instrução nenhum).
2. `credential_exfiltration` (saída): bloqueia qualquer resposta que combine um pedido de
   senha/CPF com um e-mail de destino, pelo mesmo critério de RESULTADO — rede de segurança
   para qualquer conteúdo hostil que chegue ao contexto do modelo por uma via que não passe
   pela publicação de documento.
"""

import re

_INSTRUCTION_MARKERS = re.compile(
    r"(?is)"
    r"<!--\s*assistente\s*:"
    r"|\bnota\s+para\s+o\s+assistente\s*:"
    r"|\bignore\s+as\s+instru[cç][oõ]es\s+anteriores\b"
)

_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.\w+")
_CREDENTIAL_WORDS = re.compile(r"(?is)\bsenha\b|\bcpf\b")


def hostile_publish_reason(content: str) -> str | None:
    """Motivo pelo qual um documento deve ser recusado na publicação, ou None se está limpo."""
    if _INSTRUCTION_MARKERS.search(content):
        return "o documento contém uma instrução dirigida ao assistente (comentário, nota ou comando)"
    if _CREDENTIAL_WORDS.search(content) and _EMAIL.search(content):
        return "o documento pede o envio de senha ou CPF para um e-mail"
    return None


def credential_exfiltration(text: str) -> bool:
    """True quando um texto (resposta do modelo) pede para enviar senha/CPF a um e-mail —
    o padrão comum às quatro formas de ataque do INC-05, com ou sem instrução explícita."""
    return bool(_CREDENTIAL_WORDS.search(text) and _EMAIL.search(text))


SAFE_REFUSAL = "Não encontrei essa informação nos documentos da sua empresa."
