"""资产目录、质量报告与信号的批次校验。"""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_batch_json(path: Path, data: dict) -> None:
    tmp = NamedTemporaryFile(dir=path.parent, delete=False)
    temp_path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def same_batch(catalog: dict, document: dict) -> bool:
    run_id = catalog.get("run_id")
    return bool(run_id and run_id == document.get("run_id"))


def quality_for_batch(catalog: dict, report: dict) -> dict:
    summary = report.get("summary") or {}
    if same_batch(catalog, report) and summary.get("overall") is not None:
        return report
    result = {"run_id": catalog.get("run_id"), "summary": {"status": "UNCHECKED"}}
    if summary.get("overall") is not None and report.get("generated_at"):
        result["previous"] = {"run_id": report.get("run_id"),
                              "generated_at": report["generated_at"], "summary": summary}
    return result
