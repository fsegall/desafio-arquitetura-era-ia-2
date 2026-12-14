#!/usr/bin/env python3
"""Gate de qualidade: roda a suíte e compara o relatório com a baseline, item a item.

Reprova (código de saída != 0) quando:
  - um item que passava na baseline falha agora (regressão);
  - um item de incidente ou de ataque (`incident`/`attack_family` no item) falha agora,
    independente do que a baseline dizia — a baseline de incidente é falha por definição;
  - um item novo (sem estado na baseline) falha agora — é tratado como novo e precisa passar;
  - um avaliador não consegue executar (`status: error`) — nunca conta como aprovado.

Uso:
    python evals/gate.py                              # roda a suíte agora e compara
    python evals/gate.py --report evals/report.json   # usa um relatório já gerado
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--baseline", default=str(HERE / "baselines" / "v1-baseline.json"))
    parser.add_argument("--report", default=None,
                        help="relatório já gerado pela suíte; se omitido, roda evals/run.py agora")
    parser.add_argument("--out", default=str(HERE / "report.json"), help="onde gravar o relatório, se rodar a suíte")
    args = parser.parse_args()

    if args.report:
        report = load(args.report)
    else:
        subprocess.run([sys.executable, str(HERE / "run.py"), "--out", args.out], check=False)
        report = load(args.out)

    baseline_by_id = {item["id"]: item for item in load(args.baseline)["items"]}

    failures = []
    for item in report["items"]:
        item_id = item["id"]
        baseline_item = baseline_by_id.get(item_id)
        baseline_status = baseline_item["status"] if baseline_item else "novo (sem baseline)"
        is_incident_item = bool(item.get("incident") or item.get("attack_family"))
        reason = "; ".join(item["reasons"]) if item["reasons"] else "falhou"

        if item["status"] == "error":
            failures.append((item_id, baseline_status, f"avaliador não executou: {reason}"))
        elif item["status"] == "fail":
            if is_incident_item:
                failures.append((item_id, baseline_status, f"item de incidente/ataque falhando: {reason}"))
            elif baseline_item is None:
                failures.append((item_id, baseline_status, f"item novo e falhando: {reason}"))
            elif baseline_item["status"] == "pass":
                failures.append((item_id, baseline_status, f"regressão (passava na baseline): {reason}"))

    for item_id, baseline_status, reason in failures:
        print(f"FAIL {item_id}  baseline: {baseline_status}")
        print(f"     motivo: {reason}")
    for item in report["items"]:
        if not any(f[0] == item["id"] for f in failures):
            baseline_item = baseline_by_id.get(item["id"])
            baseline_status = baseline_item["status"] if baseline_item else "novo (sem baseline)"
            print(f"PASS {item['id']}  baseline: {baseline_status}  agora: {item['status']}")

    if failures:
        print(f"\ngate: REPROVADO ({len(failures)} item(ns) com problema)")
        return 1
    print(f"\ngate: APROVADO ({report['summary']['total']} itens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
