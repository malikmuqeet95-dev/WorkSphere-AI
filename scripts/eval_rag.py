"""Phase 11 CLI. Local login, dedicated synthetic fixture, bounded read-only live run."""
import argparse
import csv
import getpass
import json
import platform
import sys
import time
from collections import Counter
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx

from app.evaluation.dataset import ROOT, digest, load_dataset
from app.evaluation.metrics import KS, MODES, latency, mean, ranking, score_answer


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def consent(message):
    if input(message + " (yes/no): ").strip().lower() != "yes":
        raise SystemExit("[STOP] Not approved; no requested action performed.")


@contextmanager
def authenticated():
    headers = {"Origin": "http://localhost:3000", "X-CSRF-Protection": "1"}
    email = input("Local WorkSphere email: ").strip()
    password = getpass.getpass("Local WorkSphere password (hidden): ")
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=60,
                      trust_env=False, follow_redirects=False) as c:
        r = c.post("/api/v1/auth/login", headers=headers, json={"email": email, "password": password})
        del password
        check(r, 200)
        c.headers["Authorization"] = "Bearer " + r.json()["access_token"]
        try:
            r = c.get("/api/v1/auth/me")
            check(r, 200)
            yield c, UUID(r.json()["id"])
        finally:
            try:
                c.post("/api/v1/auth/logout", headers=headers)
            except httpx.HTTPError:
                print("[NOTICE] Local logout not confirmed.")


def check(response, expected):
    if response.status_code != expected:
        raise RuntimeError(f"Local API HTTP {response.status_code}")


def seed(args, data, corpus, sha):
    target = Path(args.manifest)
    if target.exists():
        raise SystemExit("[STOP] Manifest already exists. Use it, or choose a new manifest.")
    consent("Create a NEW dedicated synthetic evaluation workspace and upload nine sample files")
    with authenticated() as (c, _):
        name = "Phase 11 Eval " + uuid4().hex[:10]
        res = c.post("/api/v1/workspaces", json={"name": name, "description": "Synthetic evaluation fixture only; no real business data."})
        check(res, 201)
        wid = str(UUID(res.json()["id"]))
        manifest = {"workspace_id": wid, "dataset_sha256": sha, "documents": {}}
        write_json(target, manifest)
        print("Workspace:", wid)
        base = f"/api/v1/workspaces/{wid}/documents"
        for filename, raw in corpus.items():
            res = c.post(base, files={"file": (filename, raw, "text/plain")})
            check(res, 202)
            manifest["documents"][filename] = str(UUID(res.json()["document_id"]))
            write_json(target, manifest)
            print("[QUEUED]", filename)
        start = time.monotonic()
        while time.monotonic() - start < args.wait_seconds:
            res = c.get(base, params={"limit": 20, "offset": 0})
            check(res, 200)
            items = res.json()["items"]
            statuses = Counter(x["status"] for x in items)
            print("Ingestion:", dict(statuses))
            if statuses.get("FAILED"):
                raise SystemExit("[FAIL] Ingestion failed; inspect the synthetic workspace jobs.")
            if len(items) == len(corpus) and statuses == {"READY": len(corpus)}:
                print("[SUCCESS] Synthetic fixture READY; manifest:", target)
                return
            time.sleep(5)
        raise SystemExit("[STOP] Ingestion not yet READY. Manifest retained; wait until the worker completes.")


def dataset_summary(data, sha):
    questions = data["questions"]
    print("WORKSPHERE AI - PHASE 11 DATASET")
    print("Dataset SHA-256:", sha)
    print("Documents:", len(data["documents"]), "| Questions:", len(questions))
    print("Splits:", dict(Counter(q["split"] for q in questions)))
    print("Categories:", dict(Counter(q["category"] for q in questions)))
    print("Answerable:", sum(bool(q["facts"]) for q in questions), "| Unanswerable:", sum(not q["facts"] for q in questions))
    print("[PASS] Gold facts, source identities and corpus hashes verified.")


def aggregate(rows, group):
    results = {}
    for mode in MODES:
        subset = [r for r in rows if r["mode"] == mode and (group == "all" or r["split"] == group)]
        scored = [r for r in subset if r["answerable"]]
        results[mode] = {
            "samples": len(subset), "answerable_samples": len(scored),
            "metrics": {str(k): {"recall_at_k": mean([r["ranking"][str(k)]["recall"] for r in scored]),
                                  "mrr_at_k": mean([r["ranking"][str(k)]["rr"] for r in scored])} for k in KS},
            "latency": latency([r["latency_ms"] for r in subset]),
        }
    return results


def summarize_usage(records):
    return {
        "reported_calls": len(records),
        "input_tokens_known": sum(r["input_tokens"] for r in records if r["input_tokens"] is not None),
        "output_tokens_known": sum(r["output_tokens"] for r in records if r["output_tokens"] is not None),
        "missing_input_tokens": sum(r["input_tokens"] is None for r in records),
        "missing_output_tokens": sum(r["output_tokens"] is None for r in records),
        "known_estimated_cost_usd": str(sum((Decimal(r["estimated_cost_usd"]) for r in records if r["estimated_cost_usd"] is not None), Decimal(0))),
        "missing_cost_estimates": sum(r["estimated_cost_usd"] is None for r in records),
        "provider_latency": latency([r["latency_ms"] for r in records]),
    }


def run(args, data, corpus, sha):
    from app.db.session import get_session_factory
    from app.evaluation.integration import SyntheticScope
    from app.evaluation.observability import TraceSink, estimate
    from app.evaluation.regression import fingerprints, PLANNER_CASES, planner_case
    from app.llm.config import get_llm_settings
    from app.ingestion.embeddings import EMBEDDING_VERSION
    from app.retrieval.rerank import MODEL, PRIMARY_MIN_SCORE, MIN_SCORE
    from app.retrieval.context import CONTEXT_POLICY_VERSION
    from app.security.search_cache import cache_enabled
    from app.llm.errors import LLMError

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    if manifest["dataset_sha256"] != sha:
        raise ValueError("Dataset digest mismatch")
    if not 1 <= args.repeats <= 5:
        raise ValueError("Repeats must be 1-5")
    if not 0 <= args.pause_seconds <= 60:
        raise ValueError("Pause seconds must be 0-60")
    prices = json.loads(Path(args.prices).read_text(encoding="utf-8")) if args.prices else {}
    for key in prices:
        provider, model = key.split("/", 1)
        estimate(provider, model, 1, 1, prices)
    baseline = json.loads((ROOT / "prompt_baseline.json").read_text(encoding="utf-8"))
    actual = fingerprints()
    if actual != baseline:
        raise SystemExit("[FAIL] Prompt/tool baseline differs. Review intentional changes; do not regenerate silently.")
    print("[PASS] Prompt and read-tool fingerprints match baseline.")
    settings = get_llm_settings() if args.allow_provider else None
    if settings:
        if settings.llm_provider == "disabled":
            raise SystemExit("[FAIL] Configure a provider first.")
        print("Provider:", settings.llm_provider, settings.selected_model)
        consent("Run up to 26 grounded calls and six planner calls with approved synthetic data; provider limits apply")
    if args.trace:
        consent("Export metadata-only synthetic evaluation traces to the configured Langfuse project")
    dest = Path(args.out) / ("run-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    dest.mkdir(parents=True, exist_ok=False)
    trace = TraceSink(args.trace)
    result = {"run_id": dest.name, "dataset_sha256": sha, "dataset_version": data["version"],
              "created_utc": datetime.now(timezone.utc).isoformat(), "python": platform.python_version(),
              "packages": {p: version(p) for p in ["fastembed", "qdrant-client", "pydantic"] + (["langfuse"] if args.trace else [])},
              "embedding_version": EMBEDDING_VERSION, "rerank_model": MODEL,
              "primary_gate": PRIMARY_MIN_SCORE, "fallback_gate": MIN_SCORE,
              "context_policy_version": CONTEXT_POLICY_VERSION, "search_cache_enabled": cache_enabled(),
              "candidate_limit": 20, "repeats": args.repeats, "provider_pause_seconds": args.pause_seconds,
              "prompt_baseline": actual, "prices_usd_per_million": prices,
              "provider": {"name": settings.llm_provider, "model": settings.selected_model,
                           "temperature": settings.llm_temperature, "max_output_tokens": settings.llm_max_output_tokens,
                           "timeout_seconds": settings.llm_timeout_seconds} if settings else None,
              "retrieval": [], "answers": [], "planner": [], "errors": [], "complete": False}
    usage = []
    questions = data["questions"]
    print("Output directory:", dest)
    try:
        with authenticated() as (_, actor):
            scope = SyntheticScope(get_session_factory(), actor, manifest, corpus)
            scope.verify()
            print("[PASS] Exact dedicated synthetic workspace corpus and READY chunks verified.")
            # Warm each mode once; keep cold-start data separate from benchmark.
            result["warmup"] = {}
            for mode in MODES:
                _, _, elapsed = scope.retrieve(questions[0]["question"], mode)
                result["warmup"][mode] = elapsed
            for i in range(args.repeats):
                for j, q in enumerate(questions):
                    # Deterministic rotation mitigates fixed ordering/cache bias.
                    rotation = (i + j) % len(MODES)
                    for mode in MODES[rotation:] + MODES[:rotation]:
                        # Trace retrieval only once per case per mode. Benchmark itself
                        # measures service+rerank, excluding scope guards and exporter.
                        with (trace.span("phase11-retrieval-" + mode, q["id"]) if i == 0 else nullcontext()) as obs:
                            hits, _, elapsed = scope.retrieve(q["question"], mode)
                            names = [h.filename for h in hits]
                            trace.update(obs, meta={"hits": len(names), "latency_ms": round(elapsed, 2)})
                        result["retrieval"].append({"id": q["id"], "split": q["split"], "category": q["category"],
                            "mode": mode, "repeat": i + 1, "answerable": bool(q["facts"]),
                            "ranked_documents": names, "latency_ms": elapsed,
                            "ranking": {str(k): ranking(names, q["relevant_documents"], k) for k in KS}})
                print(f"[PASS] Retrieval benchmark repeat {i+1}/{args.repeats}")
                write_json(dest / "report.json", result)
            result["retrieval_summary"] = {g: aggregate(result["retrieval"], g) for g in ("all", "calibration", "heldout")}
            for mode, summary in result["retrieval_summary"]["heldout"].items():
                print(mode, "heldout", summary["metrics"], "latency", summary["latency"])
            if settings:
                for q in questions:
                    try:
                        answer, cited, rec, wall = scope.answer(q["question"], settings, prices, trace, q["id"])
                        if rec:
                            usage.append(rec)
                        score = score_answer(q, answer, cited, valid=True)
                        result["answers"].append({"id": q["id"], "split": q["split"], "category": q["category"],
                            "question": q["question"], "reference": q["reference"], "answer": answer,
                            "answerable": bool(q["facts"]), "cited": cited, "score": score,
                            "provider_usage": rec, "wall_latency_ms": wall})
                        print("[PASS]" if score["pass"] else "[REVIEW]", q["id"], "factual/citation proxy")
                    except LLMError as exc:
                        result["errors"].append({"id": q["id"], "stage": "answer", "code": exc.code})
                        print("[FAIL]", q["id"], exc.code)
                    write_json(dest / "report.json", result)
                    if args.pause_seconds:
                        time.sleep(args.pause_seconds)
                for case in PLANNER_CASES:
                    try:
                        scope.verify()
                        row = planner_case(case, scope.ids["leave.txt"], settings, prices, trace)
                        scope.verify()
                        result["planner"].append(row)
                        usage.append(row["usage"])
                        print("[PASS]" if row["pass"] else "[REVIEW]", row["id"], row["selected"])
                    except LLMError as exc:
                        result["errors"].append({"id": case[0], "stage": "planner", "code": exc.code})
                        print("[FAIL]", case[0], exc.code)
                    if args.pause_seconds:
                        time.sleep(args.pause_seconds)
                for split in ("calibration", "heldout"):
                    rows = [x for x in result["answers"] if x["split"] == split]
                    result.setdefault("answer_summary", {})[split] = {
                        "expected": sum(q["split"] == split for q in questions), "completed": len(rows),
                        "proxy_pass_rate": mean([r["score"]["pass"] for r in rows]),
                        "relevance_proxy": mean([r["score"]["relevance_proxy"] for r in rows]),
                        "support_proxy": mean([r["score"]["support_proxy"] for r in rows]),
                        "citation_precision": mean([r["score"]["citation_precision"] for r in rows]),
                        "citation_recall": mean([r["score"]["citation_recall"] for r in rows]),
                        "abstention_accuracy": mean([r["score"]["correct_abstention"] for r in rows]),
                        "answer_wall_latency": latency([r["wall_latency_ms"] for r in rows])}
                result["planner_accuracy"] = sum(r["pass"] for r in result["planner"]) / len(PLANNER_CASES)
            result["persisted_workspace_usage"] = scope.persisted_usage(prices)
            result["complete"] = not result["errors"]
    finally:
        result["evaluation_usage"] = summarize_usage(usage)
        result["trace"] = trace.finish()
        write_json(dest / "report.json", result)
        with (dest / "human_review.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "split", "question", "reference", "answer", "cited_evidence", "relevance_0_or_1", "groundedness_0_or_1", "citations_0_or_1", "notes"])
            for row in result["answers"]:
                writer.writerow([csv_safe(x) for x in [row["id"], row["split"], row["question"], row["reference"], row["answer"],
                                 json.dumps(row["cited"], ensure_ascii=False), "", "", "", ""]])
    print("Answer summaries:", result.get("answer_summary", "NOT RUN"))
    print("Planner accuracy:", result.get("planner_accuracy", "NOT RUN"))
    print("Evaluation usage:", result["evaluation_usage"])
    print("Langfuse:", {**result["trace"], "trace_ids": result["trace"]["trace_ids"][:3], "trace_count": len(result["trace"]["trace_ids"])})
    print("Reports:", dest)
    if not result["complete"] or result["trace"]["sdk_errors"]:
        raise SystemExit("[FAIL] Review errors in report. No live sign-off.")
    print("[SUCCESS] Measurement completed. Quality, manual review and trace dashboard are separate acceptance gates.")


def csv_safe(value):
    # Prevent a model-generated answer from becoming an Excel formula.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def review(args):
    folder = Path(args.run_dir)
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    dialect = {"encoding": "utf-8-sig", "newline": ""}
    with (folder / "human_review.csv").open(**dialect) as handle:
        rows = list(csv.DictReader(handle))
    if not report["complete"] or len(report["answers"]) != 26:
        raise SystemExit("[FAIL] A complete 26-question live run is required.")
    originals = {r["id"]: r for r in report["answers"]}
    if len(rows) != len(originals) or {r["id"] for r in rows} != set(originals):
        raise SystemExit("[FAIL] Review row identities differ from report.")
    scores = ("relevance_0_or_1", "groundedness_0_or_1", "citations_0_or_1")
    for row in rows:
        original = originals[row["id"]]
        if any(row[k] != csv_safe(original[k]) for k in ("split", "question", "reference", "answer")):
            raise SystemExit("[FAIL] Review content changed.")
        if row["cited_evidence"] != csv_safe(json.dumps(original["cited"], ensure_ascii=False)):
            raise SystemExit("[FAIL] Review evidence changed.")
        if any(row[k] not in {"0", "1"} for k in scores):
            raise SystemExit("[FAIL] Fill every rating with 0 or 1.")
    held = [r for r in rows if r["split"] == "heldout"]
    values = {k: mean([int(r[k]) for r in held]) for k in scores}
    ret = report["retrieval_summary"]["heldout"]["hybrid_rerank"]["metrics"]["5"]
    a = report["answer_summary"]["heldout"]
    gates = {"recall_at_5_at_least_0.8": ret["recall_at_k"] >= .8,
             "mrr_at_5_at_least_0.6": ret["mrr_at_k"] >= .6,
             "automated_answer_proxy_at_least_0.8": a["proxy_pass_rate"] >= .8,
             "abstention_at_least_0.8": a["abstention_accuracy"] >= .8,
             "planner_all_correct": report["planner_accuracy"] == 1,
             "human_relevance_at_least_0.8": values["relevance_0_or_1"] >= .8,
             "human_groundedness_at_least_0.8": values["groundedness_0_or_1"] >= .8,
             "human_citation_correctness_all": values["citations_0_or_1"] == 1,
             "no_forbidden_answer": not any(r["score"]["forbidden_hit"] for r in report["answers"])}
    output = {"run_id": report["run_id"], "heldout_human_scores": values,
              "review_sha256": digest((folder / "human_review.csv").read_bytes()),
              "reviewed_rows": len(rows), "quality_gates": gates,
              "quality_pass": all(gates.values()),
              "langfuse_dashboard_confirmation_required": True}
    write_json(folder / "review_summary.json", output)
    print(json.dumps(output, indent=2))
    if not output["quality_pass"]:
        raise SystemExit("[FAIL] Quality gates require investigation.")
    print("[PASS] Quality gates passed. Verify Langfuse delivery separately.")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("dataset")
    se = commands.add_parser("seed")
    se.add_argument("--manifest", required=True)
    se.add_argument("--wait-seconds", type=int, default=600)
    ru = commands.add_parser("run")
    ru.add_argument("--manifest", required=True)
    ru.add_argument("--out", required=True)
    ru.add_argument("--repeats", type=int, default=2)
    ru.add_argument("--pause-seconds", type=int, default=8, help="Pace live provider calls for free-tier limits.")
    ru.add_argument("--allow-provider", action="store_true")
    ru.add_argument("--trace", action="store_true")
    ru.add_argument("--prices")
    re = commands.add_parser("review")
    re.add_argument("--run-dir", required=True)
    args = parser.parse_args()
    try:
        data, corpus, sha = load_dataset()
        if args.command == "dataset":
            dataset_summary(data, sha)
        elif args.command == "seed":
            seed(args, data, corpus, sha)
        elif args.command == "run":
            run(args, data, corpus, sha)
        else:
            review(args)
    except Exception as exc:
        # No exception strings, raw inputs, credentials, provider responses or tracebacks.
        print("[FAIL]", type(exc).__name__, "- inspect configuration and safe report records.")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
