"""运行 python scripts/test_weekly_pairs.py 验证周报逐题配对。"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from build_pages import render_weekly_pairs
from build_assets import dws_weekly


def main():
    now = datetime.now(timezone.utc)
    with TemporaryDirectory() as directory:
        runs = Path(directory)

        def archive(name, days, scores, *, answer=False, **overrides):
            mode = "ans" if answer else "run"
            path = runs / f"{mode}-{name}-{days}.json"
            revision = {"commit": f"revision-{days}", "dirty_count": 0}
            env = {"protocol": "pooled", "embedding_backend": "tfidf",
                   "harness_sha256": "harness", "pool_sha256": "pool", "db_path": ":memory:",
                   "edges_disabled": False, "revision": revision, "agent_id": "eval",
                   "mode": "precision", "model_sha256": "model"}
            doc = {"created_at": (now - timedelta(days=days)).isoformat(),
                   "series": "weekly-baseline",
                   "evalset_sha256": "dataset", "k": 5, "environment": env, "items_total": len(scores),
                   **overrides}
            score_key = "verdict" if answer else "hit_at_k"
            rows = [{"id": f"q{i}", "type": "cross_session", "query": "测试题", score_key: score}
                    for i, score in enumerate(scores)]
            if answer:
                doc.update(evalset=name, revision=revision, device="cpu", quantized=False, rows=rows)
            else:
                doc.update(evalset_name=name, mode="precision", shared_memory_agent="eval", items=rows)
            path.write_text(json.dumps(doc), encoding="utf-8")

        archive("stable", 8, [False, True, True, None])
        archive("stable", 2, [True, False, True, None])
        archive("stable", 1, [False, False, False, None], series="general")
        archive("changed", 8, [True])
        archive("changed", 3, [True])
        archive("changed", 1, [False], k=3, evalset_sha256="new-dataset")
        archive("legacy", 9, [True], environment={})
        archive("legacy", 1, [False], environment={})
        archive("answer", 8, ["partial", "abstain_ok"], answer=True)
        archive("answer", 1, ["correct", "abstain_fail"], answer=True)
        archive("partial", 8, ["correct"], answer=True)
        archive("partial", 1, ["wrong"], answer=True, items_total=2)

        weekly = dws_weekly(runs, {}, {})
        recall = weekly["eval"]
        assert recall["this"] == recall["last"] == {"cases": 3, "hit_rate": 0.6667}
        assert recall["delta_hit_rate"] == 0 and recall["verdict"] == "same"
        assert recall["improved"] == recall["regressed"] == 1
        assert [row["case_id"] for row in recall["pairs"][0]["changes"]] == ["q0", "q1"]
        exclusions = {entry["evalset"]: entry["reasons"] for entry in recall["excluded"]}
        assert exclusions["changed"] == ["题集指纹不同", "Top-K不同"]
        assert "缺少共享题库指纹" in exclusions["legacy"]
        answer = weekly["answer_eval"]
        assert answer["this"] == {"cases": 1, "correct_rate": 1.0}
        assert answer["delta_correct_rate"] == 1.0 and answer["improved"] == 1
        assert answer["excluded"][0]["reasons"] == ["逐题明细不完整或题目不一致"]
        assert "由对变错" in render_weekly_pairs("召回", recall)
        assert "题集指纹不同" in render_weekly_pairs("召回", recall)

        (runs / "run-stable-2.json").unlink()
        recall = dws_weekly(runs, {}, {})["eval"]
        assert recall["verdict"] == "incomparable" and recall["delta_hit_rate"] is None


if __name__ == "__main__":
    main()
