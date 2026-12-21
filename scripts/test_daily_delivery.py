"""验证定时产出告警和补传，测试只使用临时目录与模拟网络。"""
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from build_pages import build_index
from scheduled import daily_runs
from signals import main as build_signals


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        assets = root / "数据中台" / "assets"
        runs = root / "评测中台" / "runs"
        assets.mkdir(parents=True)
        runs.mkdir(parents=True)
        logs = root / "logs"
        logs.mkdir()
        marker = logs / ".sync_state.json"
        now = datetime.now(timezone.utc)
        old = (now - timedelta(days=70)).isoformat()
        run_id = "a" * 32

        def write(path, doc):
            path.write_text(json.dumps(doc), encoding="utf-8")

        write(assets / "provenance.json", {"summary": {"required_missing": ["required"]},
              "sources": [{"id": "cz_events", "mtime": old}]})
        ods = assets / "ods"
        ods.mkdir()
        write(ods / "kb_docs.json", {"ods": {"files": [{"mtime": old}]}})
        write(assets / "catalog.json", {"run_id": run_id})
        write(runs / "run-new-general.json", {"series": "general", "created_at": now.isoformat()})
        baseline = runs / "run-old-weekly-baseline-v1.json"
        write(baseline, {"series": "weekly-baseline", "created_at": old})

        with patch("sys.argv", ["signals.py", "--root", str(root)]):
            assert build_signals() == 0
        report = json.loads((assets / "signals.json").read_bytes())
        levels = {signal["code"]: signal["level"] for signal in report["signals"]}
        assert levels["data_fresh_eval"] == levels["source_health"] == "bad"
        assert "proj_fresh_kb" not in levels and "proj_fresh_cz" not in levels
        assert [source["last_update"] for source in report["source_updates"]] == [old, old]
        with patch("build_pages.ROOT", root):
            assert "按需更新" in build_index() and "定时产出与发布" in build_index()

        assert not daily_runs.ran_today(runs, "run-*.json", "weekly-baseline")
        write(baseline, {"series": "weekly-baseline", "created_at": now.isoformat()})
        assert daily_runs.ran_today(runs, "run-*.json", "weekly-baseline")

        attempt = "upload_failed"
        uploads = []

        def transfer(cmd, **_):
            remote = cmd[-2]
            is_result_upload = cmd[0] == "scp" and remote == str(baseline)
            if is_result_upload:
                uploads.append(attempt)
                if attempt == "upload_failed":
                    raise subprocess.CalledProcessError(1, cmd)
            if cmd[0] == "ssh":
                response = {"status": "fail"} if attempt == "publish_failed" else {
                    "status": "ok", "run_id": run_id}
                return subprocess.CompletedProcess(cmd, 0, json.dumps(response))
            if cmd[0] == "scp" and remote.startswith("test@server:"):
                write(Path(cmd[-1]), {"run_id": run_id})
            return subprocess.CompletedProcess(cmd, 0, "")

        status = {"steps": {"固定评测": {"status": "ok"}}}
        with (
            patch.multiple(daily_runs, ROOT=root, MARKER=marker, SSH_TARGET="test@server",
                           PROJECT_DATA_FILES=[(root / "approved.txt", "approved")]),
            patch.object(daily_runs, "find_tool", side_effect=lambda name: name),
            patch.object(daily_runs.subprocess, "run", side_effect=transfer),
        ):
            approved = root / "approved.txt"
            private = root / "private.txt"
            approved.touch()
            private.touch()
            pending = dict(daily_runs.pending_files())
            assert pending[approved] == "approved" and private not in pending
            for attempt in ("upload_failed", "publish_failed"):
                assert not daily_runs.sync_to_server(status)
                assert status["phase"] == attempt and not marker.exists()
            attempt = "published"
            assert daily_runs.sync_to_server(status)
            assert marker.exists() and not daily_runs.pending_files()
            assert status["published_run_id"] == run_id and status["pull"] == "ok"
        assert uploads == ["upload_failed", "publish_failed", "published"]


if __name__ == "__main__":
    main()
