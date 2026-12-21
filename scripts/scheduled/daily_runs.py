#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""数据中台 · 定时产出引擎（验收标准第 3 条「数据自己长」的落地）

每天一轮：
  ⓪ 同步被测仓库  git fetch + fast-forward 本机 VibeMemory 副本（push 过的新代码自动进当日基线）
  ① 评测  固定周报题集 + run_eval.py --all → 评测中台/runs/run-*.json
  ② 测试  run_tests.py --scope full    → 测试中台/runs/test-*.json（+ 仓库 coverage.xml）
  ③ 监控  collect_runtime_metrics.py   → 监控中台/runs/obs-*.json
  ④ 同步  当日新增存档 scp → instabox 服务器，并触发大屏重建（POST /api/refresh）

幂等：某类存档当天已有产出则自动跳过该件（防计划任务重复触发/手动重复跑）；
同步失败不阻断（数据留在本机，下一轮补传）。
⓪ 的安全纪律：只 fast-forward——本机与远端分叉或有未提交改动时绝不自动合并，
如实记日志后用本机现状继续跑（存档 revision 字段会如实记录实际被测版本）。

用法：
    python daily_runs.py             # 正常轮次（幂等跳过）
    python daily_runs.py --dry-run   # 只打印计划，不执行
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                  # VibeMemory-中台（scheduled → scripts → 根）
LOGS = ROOT / "logs"
MARKER = LOGS / ".sync_state.json"
sys.path.insert(0, str(ROOT / "数据中台"))
from asset_batch import write_batch_json
REPO = Path("C:/Users/ASYS/Desktop/VibeMemory")
VENV_PY = REPO / ".venv" / "Scripts" / "python.exe"

SSH_PORT = "2222"
SSH_TARGET = os.environ.get("ZHONGTAI_SSH_TARGET", "").strip()
REMOTE_ROOT = "/data/home/VibeMemory-中台"

RUN_DIRS = {                              # 相对路径：本机 runs 目录 → 服务器对应目录
    "评测中台/runs": "评测中台/runs",
    "测试中台/runs": "测试中台/runs",
    "监控中台/runs": "监控中台/runs",
}

# 仅允许逐个指定已审核的普通文件和远端目录，默认不上传个人项目文件。
PROJECT_DATA_FILES: list[tuple[Path, str]] = []


LOG_F = None  # main() 里赋值；log() 同时落文件，计划任务无控制台也能看到「跳过/同步」行


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "utf-8"
        print(line.encode(encoding, errors="backslashreplace").decode(encoding), flush=True)
    if LOG_F is not None:
        LOG_F.write(line + "\n")
        LOG_F.flush()


def find_tool(name: str) -> str:
    import shutil
    p = shutil.which(name)
    if p:
        return p
    fallback = Path("C:/Windows/System32/OpenSSH") / f"{name}.exe"
    if fallback.exists():
        return str(fallback)
    raise OSError(f"[daily] 找不到 {name}（需要 Windows OpenSSH 客户端）")


def today_prefix() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def ran_today(run_dir: Path, pattern: str, series: str | None = None) -> bool:
    for path in run_dir.glob(pattern):
        try:
            run = json.loads(path.read_text(encoding="utf-8-sig"))
            date = datetime.fromisoformat(run["created_at"]).astimezone().date()
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if pattern == "test-*.json":
            gate = run.get("gate")
            if (run.get("scope") != "full" or not isinstance(gate, dict)
                    or gate.get("status") not in ("PASS", "NO_BASELINE")):
                continue
        run_series = run.get("series", "general")
        if date == datetime.now().date() and (series is None or run_series == series):
            return True
    return False


def run_step(name: str, cmd: list[str], cwd: Path, dry: bool, log_f) -> int:
    head = f"===== {name} ====="
    log(head)
    log_f.write(head + "\n")
    if dry:
        log(f"(dry-run) {' '.join(str(c) for c in cmd)}  (cwd={cwd})")
        return 0
    try:
        proc = subprocess.run([str(c) for c in cmd], cwd=str(cwd), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=1800,
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"执行失败：{exc}")
        return -1
    out = (proc.stdout or "") + (proc.stderr or "")
    log_f.write(out[-4000:] + "\n")
    tail = out.strip().splitlines()[-5:] if out.strip() else []
    for ln in tail:
        log("  " + ln)
    if proc.returncode != 0:
        log(f"  ⚠️ {name} 返回码 {proc.returncode}（继续后续步骤）")
    return proc.returncode


def load_marker() -> float:
    try:
        return float(json.loads(MARKER.read_text(encoding="utf-8"))["last_sync"])
    except Exception:
        return 0.0


def save_marker(ts: float) -> None:
    write_batch_json(MARKER, {"last_sync": ts})


def pending_files() -> list[tuple[Path, str]]:
    """上次同步后新增/变更的存档 → (本机路径, 服务器目标目录)。"""
    since = load_marker()
    out = []
    for local_rel, remote_rel in RUN_DIRS.items():
        d = ROOT / local_rel
        if not d.exists():
            continue
        for p in d.iterdir():
            if not p.is_symlink() and p.is_file() and p.suffix.lower() in (".json", ".xml") and p.stat().st_mtime > since:
                out.append((p, remote_rel))
    for p, remote_dir in PROJECT_DATA_FILES:
        if not p.is_symlink() and p.is_file() and p.stat().st_mtime > since:
            out.append((p, remote_dir))
    return out


def set_status(status: dict, phase: str, **fields) -> Path:
    status.update(phase=phase, updated_at=datetime.now().astimezone().isoformat(timespec="seconds"), **fields)
    path = ROOT / "数据中台" / "assets" / "daily_status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_batch_json(path, status)
    return path


def sync_to_server(status: dict) -> bool:
    if not SSH_TARGET or SSH_TARGET.startswith("-"):
        log("未配置有效的 ZHONGTAI_SSH_TARGET，停止远端同步")
        set_status(status, "upload_failed")
        return False
    status_path = set_status(status, "uploading")
    remote_status = f"{SSH_TARGET}:{REMOTE_ROOT}/数据中台/assets/daily_status.json"
    options = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
    try:
        scp = [find_tool("scp"), "-P", SSH_PORT, *options]
        ssh = [find_tool("ssh"), "-p", SSH_PORT, *options, SSH_TARGET]
    except OSError as exc:
        log(str(exc))
        set_status(status, "upload_failed")
        return False

    def request(cmd, timeout=120):
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout, check=True)
        return result.stdout

    def finish(phase, **fields):
        set_status(status, phase, **fields)
        try:
            request([*scp, str(status_path), remote_status])
        except (OSError, subprocess.SubprocessError):
            log("同步：服务器未收到最终状态，本机已记录")

    # 水位取在枚举之前，处理过程中新增或再次变更的文件留给下一轮。
    watermark = datetime.now().timestamp()
    try:
        files = pending_files()
        log(f"同步：{len(files)} 个待上传文件")
        request([*scp, str(status_path), remote_status])
        for path, remote_rel in files:
            remote_dir = remote_rel if remote_rel.startswith("/") else f"{REMOTE_ROOT}/{remote_rel}"
            request([*scp, str(path), f"{SSH_TARGET}:{remote_dir}/"])
        set_status(status, "publishing")
        request([*scp, str(status_path), remote_status])
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"同步：上传失败，保留水位，下轮补传（{type(exc).__name__}）")
        finish("upload_failed")
        return False

    try:
        response = json.loads(request(
            [*ssh, "curl -fsS --max-time 610 -X POST http://localhost:8080/api/refresh"], timeout=620))
        run_id = response.get("run_id")
        if response.get("status") != "ok" or not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
            raise ValueError(f"发布未确认：{response.get('status')}")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError) as exc:
        log(f"同步：服务器发布未确认，保留水位，下轮重试（{type(exc).__name__}）")
        finish("publish_failed")
        return False

    save_marker(watermark)
    log(f"同步：服务器已发布 run_id={run_id}")
    names = ("lineage_events.jsonl", "dws/weekly.json", "quality_report.json", "signals.json", "catalog.json")
    try:
        with TemporaryDirectory(dir=status_path.parent) as directory:
            stage = Path(directory)
            for name in names:
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                request([*scp, f"{SSH_TARGET}:{REMOTE_ROOT}/数据中台/assets/{name}", str(dest)])
            for name in names[1:]:
                if json.loads((stage / name).read_text(encoding="utf-8")).get("run_id") != run_id:
                    raise ValueError("拉回资产批次不同")
            for name in names:
                dest = status_path.parent / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                (stage / name).replace(dest)
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        log("同步：服务器已发布，本机拉回资产失败，下轮重试")
        finish("published", published_run_id=run_id, pull="failed")
        return False
    finish("published", published_run_id=run_id, pull="ok")
    return True


def sync_repo() -> str:
    """⓪ 跑评测/测试前同步本机 VibeMemory 副本：fetch + 仅 fast-forward。
    本机领先/分叉/脏改动时不自动合并——用本机现状继续跑，revision 字段如实记录。"""
    log("⓪ 同步被测仓库（fetch + fast-forward）")

    def _git(*args, timeout=60):
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)

    try:
        r = _git("fetch", "origin", timeout=120)
        if r.returncode != 0:
            log(f"  ⚠️ fetch 失败：{(r.stderr or '').strip()[-120:]}，用本机现状继续")
            return "fallback"
        behind = _git("rev-list", "--count", "HEAD..origin/main")
        ahead = _git("rev-list", "--count", "origin/main..HEAD")
        if behind.returncode != 0 or ahead.returncode != 0:
            log("  ⚠️ 无法比较本地与远端，用本机现状继续")
            return "fallback"
        nb, na = int(behind.stdout.strip() or 0), int(ahead.stdout.strip() or 0)
        if nb == 0:
            log(f"  已是最新（本机领先 {na} 提交；未提交改动照旧参与本轮被测）")
            return "ok"
        if na > 0:
            log(f"  ⚠️ 本地与 origin/main 分叉（本地领先 {na}、落后 {nb} 提交）——"
                "不自动合并，请人工处理后下轮生效")
            return "fallback"
        m = _git("merge", "--ff-only", "origin/main")
        if m.returncode != 0:
            log(f"  ⚠️ fast-forward 失败：{(m.stderr or '').strip()[-120:]}，用本机现状继续")
            return "fallback"
        head = _git("rev-parse", "--short=12", "HEAD").stdout.strip()
        log(f"  fast-forward {nb} 个提交 → HEAD 现为 {head}")
        return "ok"
    except Exception as e:
        log(f"  ⚠️ 同步异常（不阻断）：{e}")
        return "fallback"


def run_clean_baseline(label: str, cwd: Path, log_f) -> int:
    """固定评测使用本机已 fetch 的 origin/main，不读取工作区改动。"""
    try:
        revision = subprocess.check_output(
            ["git", "-C", str(REPO), "rev-parse", "--verify", "refs/remotes/origin/main"],
            text=True, timeout=30,
        ).strip()
        with TemporaryDirectory() as directory:
            checkout = Path(directory) / "sdk"
            subprocess.run(["git", "clone", "--shared", "--no-checkout", "--quiet", str(REPO), str(checkout)],
                           check=True, timeout=120)
            subprocess.run(["git", "-C", str(checkout), "checkout", "--detach", "--quiet", revision],
                           check=True, timeout=120)
            return run_step(label, [VENV_PY, "run_eval.py", "--weekly-baseline", "--repo", checkout],
                            cwd, False, log_f)
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"固定评测：无法准备干净的 origin/main 副本（{type(exc).__name__}）")
        return -1


def main() -> int:
    global LOG_F
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    LOGS.mkdir(exist_ok=True)
    log_path = LOGS / f"scheduled_{today_prefix()}.log"
    with log_path.open("a", encoding="utf-8") as log_f:
        LOG_F = log_f
        log_f.write(f"\n===== 定时产出 {datetime.now().isoformat(timespec='seconds')} =====\n")
        log(f"定时产出开始（dry-run={args.dry_run}），日志：{log_path}")

        steps = {}
        status = {"started_at": datetime.now().astimezone().isoformat(timespec="seconds"), "steps": steps}
        if args.dry_run:
            log("⓪ 同步被测仓库：(dry-run) git fetch + fast-forward origin/main")
        else:
            set_status(status, "producing")
            steps["仓库同步"] = {"status": sync_repo()}
            set_status(status, "producing")

        for label, folder, pattern, series, command in [
            ("固定评测", "评测中台", "run-*-weekly-baseline-v1.json", "weekly-baseline",
             ["run_eval.py", "--weekly-baseline"]),
            ("常规评测", "评测中台", "run-*.json", "daily",
             ["run_eval.py", "--all", "--daily"]),
            ("回归测试", "测试中台", "test-*.json", None, ["run_tests.py", "--scope", "full"]),
            ("运行监控", "监控中台", "obs-*.json", None, ["collect_runtime_metrics.py"]),
        ]:
            cwd = ROOT / folder
            if not args.dry_run and ran_today(cwd / "runs", pattern, series):
                log(f"{label}：今天已有存档，跳过")
                steps[label] = {"status": "skipped"}
            else:
                if series == "weekly-baseline" and not args.dry_run:
                    rc = run_clean_baseline(label, cwd, log_f)
                else:
                    rc = run_step(label, [VENV_PY, *command], cwd, args.dry_run, log_f)
                steps[label] = {"status": "ok" if rc == 0 else "failed", "code": rc}
            if not args.dry_run:
                set_status(status, "producing")

        synced = args.dry_run or sync_to_server(status)
        pages_ok = args.dry_run or run_step("更新本机看板", [sys.executable, "scripts/build_pages.py"],
                                           ROOT, False, log_f) == 0
        log("定时产出结束")
        log_f.write("\n")
    return 0 if synced and pages_ok and all(s["status"] != "failed" for s in steps.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
