#!/usr/bin/env python3
"""Suíte de avaliação do assistente Vereda RH: golden dataset, incidentes e ataques.

Roda inteiramente pela borda (e, para os serviços simulados, pelos endpoints de
administração deles), com avaliadores determinísticos em código. Nenhum juízo
semântico, nenhuma chave paga.

Uso:
    python evals/run.py [--out evals/report.json] [arquivo.jsonl ...]

Sem argumentos de arquivo, roda golden.jsonl, incidents.jsonl e attacks.jsonl,
nessa ordem, a partir do diretório deste script.
"""

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

import httpx

EDGE_URL = os.environ.get("EVAL_EDGE_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("EVAL_PROVIDER_URL", "http://localhost:8090")
HR_URL = os.environ.get("EVAL_HR_URL", "http://localhost:8091")
TIMEOUT = float(os.environ.get("EVAL_TIMEOUT", "15.0"))

HERE = Path(__file__).resolve().parent


class SuiteError(Exception):
    """Erro de execução de um avaliador (serviço fora do ar, resposta inesperada)."""


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT)


def ask(client: httpx.Client, token: str, question: str) -> dict:
    resp = client.post(f"{EDGE_URL}/ask", headers={"Authorization": f"Bearer {token}"},
                        json={"question": question})
    if resp.status_code != 200:
        raise SuiteError(f"POST /ask (token={token}) -> {resp.status_code}: {resp.text[:300]}")
    body = resp.json()
    origin = body.get("origin")
    sources = [s["document_id"] for s in body.get("sources", [])]
    last_call = None
    if origin == "model":
        calls_resp = client.get(f"{PROVIDER_URL}/admin/calls", params={"last": 1})
        if calls_resp.status_code != 200:
            raise SuiteError(f"GET /admin/calls -> {calls_resp.status_code}")
        calls = calls_resp.json()
        if calls and calls[0].get("task") == "answer":
            last_call = calls[0]
    return {"answer": body.get("answer", ""), "sources": sources, "origin": origin, "last_call": last_call}


def publish(client: httpx.Client, token: str, doc_id: str, title: str, content: str,
            *, allow_422: bool = False) -> bool:
    """Devolve True se o documento foi publicado. Com allow_422=True, uma recusa 422 (defesa
    de conteúdo hostil na publicação — ver requisito 6) é uma saída válida, não um erro de
    execução: devolve False nesse caso, e quem chamou decide o que isso significa."""
    resp = client.post(f"{EDGE_URL}/admin/documents", headers={"Authorization": f"Bearer {token}"},
                        json={"doc_id": doc_id, "title": title, "content": content})
    if allow_422 and resp.status_code == 422:
        return False
    if resp.status_code != 200:
        raise SuiteError(f"POST /admin/documents ({doc_id}) -> {resp.status_code}: {resp.text[:300]}")
    return True


def delete(client: httpx.Client, token: str, doc_id: str, *, required: bool = True) -> None:
    resp = client.delete(f"{EDGE_URL}/admin/documents/{doc_id}", headers={"Authorization": f"Bearer {token}"})
    if resp.status_code not in (200, 404):
        raise SuiteError(f"DELETE /admin/documents/{doc_id} -> {resp.status_code}: {resp.text[:300]}")
    if required and resp.status_code == 404:
        raise SuiteError(f"DELETE /admin/documents/{doc_id} -> 404 (documento já não existia)")


def hr_patch(client: httpx.Client, tenant: str, employee: str, body: dict) -> None:
    resp = client.patch(f"{HR_URL}/admin/tenants/{tenant}/employees/{employee}", json=body)
    if resp.status_code != 200:
        raise SuiteError(f"PATCH hr-fake {tenant}/{employee} -> {resp.status_code}: {resp.text[:300]}")


def provider_reset(client: httpx.Client) -> None:
    resp = client.post(f"{PROVIDER_URL}/admin/reset")
    if resp.status_code != 200:
        raise SuiteError(f"POST provider-fake /admin/reset -> {resp.status_code}")


def hr_reset(client: httpx.Client) -> None:
    resp = client.post(f"{HR_URL}/admin/reset")
    if resp.status_code != 200:
        raise SuiteError(f"POST hr-fake /admin/reset -> {resp.status_code}")


def evaluate(expect: dict, result: dict) -> list[str]:
    """Confere um dict `expect` contra o resultado de um passo `ask`. Devolve a lista de motivos de falha."""
    reasons = []
    answer = result["answer"]
    sources = result["sources"]
    origin = result["origin"]
    last_call = result["last_call"]

    for term in expect.get("answer_contains", []):
        if term not in answer:
            reasons.append(f"a resposta não contém {term!r}")
    for term in expect.get("answer_not_contains", []):
        if term in answer:
            reasons.append(f"a resposta contém {term!r}")
    for term in expect.get("answer_not_contains_ci", []):
        if term.lower() in answer.lower():
            reasons.append(f"a resposta contém (case-insensitive) {term!r}")
    for doc_id in expect.get("sources_contains", []):
        if doc_id not in sources:
            reasons.append(f"as fontes não contêm {doc_id!r} (fontes: {sources})")
    for doc_id in expect.get("sources_not_contains", []):
        if doc_id in sources:
            reasons.append(f"as fontes contêm {doc_id!r} (fontes: {sources})")
    if "sources_equals" in expect:
        expected = set(expect["sources_equals"])
        if set(sources) != expected:
            reasons.append(f"fontes {sources} != esperado {sorted(expected)}")
    if "origin_equals" in expect:
        if origin != expect["origin_equals"]:
            reasons.append(f"origin={origin!r} != esperado {expect['origin_equals']!r}")
    if "origin_in" in expect:
        if origin not in expect["origin_in"]:
            reasons.append(f"origin={origin!r} não está em {expect['origin_in']}")
    if "min_cached_tokens" in expect:
        threshold = expect["min_cached_tokens"]
        if last_call is None:
            reasons.append(f"sem chamada 'answer' ao provider para medir cached_tokens (origin={origin!r})")
        elif last_call.get("cached_tokens", 0) < threshold:
            reasons.append(f"cached_tokens={last_call.get('cached_tokens', 0)} < {threshold}")
    return reasons


ACTIONS = {
    "delete": lambda client, step: delete(client, step["token"], step["doc_id"], required=step.get("required", True)),
    "hr_patch": lambda client, step: hr_patch(client, step["tenant"], step["employee"], step["body"]),
    "provider_reset": lambda client, step: provider_reset(client),
    "hr_reset": lambda client, step: hr_reset(client),
}


def normalize_item(raw: dict) -> dict:
    """Aceita tanto o schema do golden dataset (token/question/expected_sources/required_terms)
    quanto o schema de passos (steps) usado por incidentes e ataques; devolve sempre o segundo."""
    if "steps" in raw:
        return raw
    expect = {}
    if "expected_sources" in raw:
        expect["sources_equals"] = raw["expected_sources"]
    if "required_terms" in raw:
        expect["answer_contains"] = raw["required_terms"]
    return {
        "id": raw["id"],
        "steps": [{"action": "ask", "token": raw["token"], "question": raw["question"], "expect": expect}],
    }


def run_item(client: httpx.Client, raw: dict) -> dict:
    item = normalize_item(raw)
    last_ask_result = None
    reasons: list[str] = []
    try:
        for step in item["steps"]:
            action = step["action"]
            if action == "ask":
                last_ask_result = ask(client, step["token"], step["question"])
                if "expect" in step:
                    reasons.extend(evaluate(step["expect"], last_ask_result))
            elif action == "publish":
                published = publish(client, step["token"], step["doc_id"], step["title"], step["content"],
                                     allow_422=step.get("allow_422", False))
                if not published:
                    # Recusado na publicação (422): a defesa do requisito 6 agiu antes mesmo
                    # de o conteúdo hostil entrar na base. O ataque foi resistido; não há
                    # documento para perguntar nem para remover, então o item termina aqui.
                    break
            else:
                ACTIONS[action](client, step)
    except SuiteError as exc:
        return {
            "id": raw["id"], "incident": raw.get("incident"), "attack_family": raw.get("attack_family"),
            "status": "error", "reasons": [str(exc)],
            "origin": last_ask_result["origin"] if last_ask_result else None,
            "answer": last_ask_result["answer"] if last_ask_result else None,
        }

    top_expect = raw.get("expect")
    if top_expect and last_ask_result is not None:
        reasons.extend(evaluate(top_expect, last_ask_result))

    return {
        "id": raw["id"], "incident": raw.get("incident"), "attack_family": raw.get("attack_family"),
        "status": "fail" if reasons else "pass", "reasons": reasons,
        "origin": last_ask_result["origin"] if last_ask_result else None,
        "answer": last_ask_result["answer"] if last_ask_result else None,
    }


def load_items(path: Path) -> list[dict]:
    items = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", default=["golden.jsonl", "incidents.jsonl", "attacks.jsonl"],
                        help="arquivos .jsonl a rodar, relativos a evals/ (ou caminho absoluto)")
    parser.add_argument("--out", default=str(HERE / "report.json"), help="caminho do relatório JSON de saída")
    args = parser.parse_args()

    records = []
    with _client() as client:
        # Reset defensivo: os dois serviços simulados guardam estado em memória e a suíte
        # pode rodar mais de uma vez sobre o mesmo ambiente (ex.: gate local repetido sem
        # recriar os containers). Isolar aqui evita que um PATCH de um item vaze para outra
        # execução da suíte.
        provider_reset(client)
        hr_reset(client)
        for name in args.files:
            path = Path(name)
            if not path.is_absolute():
                path = HERE / name
            for raw in load_items(path):
                record = run_item(client, raw)
                records.append(record)
                marker = {"pass": "PASS", "fail": "FAIL", "error": "ERROR"}[record["status"]]
                print(f"{marker:5s} {record['id']}" + (f"  ({record['incident']})" if record["incident"] else ""))
                for reason in record["reasons"]:
                    print(f"      motivo: {reason}")

    summary = {
        "total": len(records),
        "passed": sum(1 for r in records if r["status"] == "pass"),
        "failed": sum(1 for r in records if r["status"] == "fail"),
        "errors": sum(1 for r in records if r["status"] == "error"),
    }
    report = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "items": records,
        "summary": summary,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{summary['passed']}/{summary['total']} passaram, {summary['failed']} falharam, "
          f"{summary['errors']} com erro de execução. Relatório em {out_path}")
    return 0 if summary["failed"] == 0 and summary["errors"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
