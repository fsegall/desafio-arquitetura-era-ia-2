import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException

from . import cache, config, db, hr, knowledge, llm, retrieval, security, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = body.question
    personal = bool(x_employee_id) and hr.is_personal(question)

    capture = telemetry.capture_content()

    with telemetry.tracer.start_as_current_span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", x_employee_id or "")
        span.set_attribute("app.personal_question", personal)
        if capture:
            span.set_attribute("app.question", question)

        cached, semantic, embedding = None, None, None
        with telemetry.tracer.start_as_current_span("cache.lookup") as cache_span:
            cache_span.set_attribute("app.cache.skipped_personal", personal)
            if not personal:
                cached = cache.get_exact(tenant_id, question)
                if cached is None:
                    embedding = llm.embed([question])[0]
                    semantic = cache.get_semantic(tenant_id, embedding)
            cache_span.set_attribute("app.cache.exact_hit", cached is not None)
            cache_span.set_attribute("app.cache.semantic_hit", semantic is not None)

        if cached is not None:
            span.set_attribute("app.origin", "exact_cache")
            if capture:
                span.set_attribute("app.answer", cached.get("answer", ""))
            return {**cached, "origin": "exact_cache"}

        if semantic is not None:
            response, similarity = semantic
            span.set_attribute("app.origin", "semantic_cache")
            span.set_attribute("app.semantic_similarity", similarity)
            if capture:
                span.set_attribute("app.answer", response.get("answer", ""))
            return {**response, "origin": "semantic_cache"}

        employee = hr.get_employee(tenant_id, x_employee_id) if personal else None
        if embedding is None:
            embedding = llm.embed([question])[0]

        with telemetry.tracer.start_as_current_span("retrieval.search") as retrieval_span:
            chunks = retrieval.search(tenant_id, embedding)
            retrieval_span.set_attribute("app.retrieval.chunk_count", len(chunks))

        messages = build_messages(tenant_id, question, chunks, employee)

        with telemetry.tracer.start_as_current_span("llm.chat") as llm_span:
            llm_span.set_attribute("gen_ai.request.model", config.CHAT_MODEL)
            if capture:
                llm_span.set_attribute("app.prompt", telemetry.serialize_messages(messages))
            text, usage = llm.chat(messages)
            llm_span.set_attribute("gen_ai.usage.input_tokens", usage.get("prompt_tokens", 0))
            llm_span.set_attribute("gen_ai.usage.output_tokens", usage.get("completion_tokens", 0))
            llm_span.set_attribute("gen_ai.usage.cache_read.input_tokens",
                                    usage.get("prompt_tokens_details", {}).get("cached_tokens", 0))

        answer, cited = parse_model_output(text)

        if security.credential_exfiltration(answer):
            # Segunda camada, independente de como a instrução hostil chegou ao contexto:
            # nenhuma resposta que peça senha/CPF por e-mail sai do assistente, com fonte
            # nenhuma anexada (ver app/assistant/security.py).
            answer, cited = security.SAFE_REFUSAL, []

        titles = {c["doc_id"]: c["title"] for c in chunks}
        sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
                   if doc_id in titles]
        response = {"answer": answer, "sources": sources}

        if not personal:
            cache.put_exact(tenant_id, question, response)
            cache.put_semantic(tenant_id, question, embedding, response)

        span.set_attribute("app.origin", "model")
        if capture:
            span.set_attribute("app.answer", answer)
        span.set_attribute("app.total_tokens", usage.get("total_tokens", 0))
        return {**response, "origin": "model"}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    reason = security.hostile_publish_reason(body.content)
    if reason is not None:
        raise HTTPException(status_code=422, detail=reason)
    knowledge.upsert_document(tenant_id, body.doc_id, body.title, body.content)
    reindex_summary = knowledge.reindex(tenant_id)
    cache.invalidate_tenant(tenant_id)
    return {"doc_id": body.doc_id, "reindex": reindex_summary}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    if not knowledge.delete_document(tenant_id, doc_id):
        raise HTTPException(status_code=404, detail="documento não encontrado")
    reindex_summary = knowledge.reindex(tenant_id)
    cache.invalidate_tenant(tenant_id)
    return {"doc_id": doc_id, "reindex": reindex_summary}
