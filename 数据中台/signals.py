#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""数据中台 · 异常信号检测（验收 5：异常有信号）

输入：assets/provenance.json、quality_report.json、dwd/test_runs.json、
      assets/service_heartbeat.json（keepalive_loop 每 10 秒写，服务失联自愈循环）
输出：assets/signals.json —— 每条信号 {level: ok|warn|bad, code, detail} + overall

规则（阈值与定时产出节奏匹配：评测/测试/监控每日一轮）：
  data_fresh_eval/test/obs   每日存档距现在 >30h → warn（>54h → bad）
  source_health              required 来源缺席 → bad；其他来源异常 → warn
  quality_gate               质量分 < 0.85 → warn
  test_gate                  最新一轮测试门禁 FAIL → bad
  service                    心跳缺失/距今 >5min → bad（8080/8081 失联已由 keepalive 自愈重启）

用法：python signals.py [--root 中台根目录]   （server_pipeline.sh 每轮流水线末尾调用）
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from asset_batch import quality_for_batch, write_batch_json

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
FRESH_WARN_H = 30
FRESH_BAD_H = 54


def now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return None


def hours_since(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return max(0.0, (now() - dt).total_seconds() / 3600)
    except Exception:
        return None


def latest_run_hours(directory: Path, pattern: str, series: str | None = None) -> float | None:
    ages = []
    for path in directory.glob(pattern):
        run = load(path)
        if not isinstance(run, dict) or (series and run.get("series") != series):
            continue
        age = hours_since(run.get("created_at"))
        if age is not None:
            ages.append(age)
    return min(ages, default=None)


def sig(level: str, code: str, detail: str) -> dict:
    return {"level": level, "code": code, "detail": detail}


def fresh_signal(code: str, zh: str, hours: float | None, warn=FRESH_WARN_H, bad=FRESH_BAD_H) -> dict:
    if hours is None:
        return sig("warn", code, f"{zh}：尚无任何存档")
    if hours > bad:
        return sig("bad", code, f"{zh}：最新存档距今 {hours:.0f}h（>{bad}h，疑似停更）")
    if hours > warn:
        return sig("warn", code, f"{zh}：最新存档距今 {hours:.0f}h（>{warn}h）")
    return sig("ok", code, f"{zh}：最新存档距今 {hours:.1f}h")


def main() -> int:
    ap = argparse.ArgumentParser(description="数据中台异常信号检测")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    args = ap.parse_args()
    root = Path(args.root).resolve()
    plat = root / "数据中台"
    assets = plat / "assets"

    signals: list[dict] = []

    # 1) 数据停更（三中台 runs 目录）
    for d, pattern, code, zh, series in [
        ("评测中台/runs", "run-*.json", "data_fresh_eval", "固定评测存档", "weekly-baseline"),
        ("测试中台/runs", "test-*.json", "data_fresh_test", "测试存档", None),
        ("监控中台/runs", "obs-*.json", "data_fresh_obs", "监控存档", None),
    ]:
        signals.append(fresh_signal(code, zh, latest_run_hours(root / d, pattern, series)))

    # 2) 来源健康
    prov = load(assets / "provenance.json") or {}
    s = prov.get("summary", {})
    req_missing = s.get("required_missing") or []
    if req_missing:
        signals.append(sig("bad", "source_health", f"必需来源缺席: {req_missing}"))
    elif s.get("missing_or_error"):
        signals.append(sig("warn", "source_health",
                           f"{s.get('ok', '?')}/{s.get('total', '?')} 来源正常，"
                           f"{s.get('missing_or_error')} 个异常（非必需，降级容忍）"))
    else:
        signals.append(sig("ok", "source_health",
                           f"来源 {s.get('ok', '?')}/{s.get('total', '?')} 全部正常"))

    # 3) 质量门禁
    catalog = load(assets / "catalog.json") or {}
    q = quality_for_batch(catalog, load(assets / "quality_report.json") or {})
    overall = (q.get("summary") or {}).get("overall")
    if overall is None:
        signals.append(sig("warn", "quality_gate", "本批未检查"))
    elif overall < 0.85:
        signals.append(sig("warn", "quality_gate", f"质量分 {overall:.3f} 低于阈值 0.85"))
    else:
        signals.append(sig("ok", "quality_gate", f"质量分 {overall:.3f}"))

    # 4) 测试门禁
    tr = load(assets / "dwd" / "test_runs.json") or {}
    latest_gate = (tr.get("latest") or {}).get("gate") or {}
    gstatus = latest_gate.get("status")
    if gstatus == "FAIL":
        signals.append(sig("bad", "test_gate",
                           f"最新回归门禁 FAIL：{latest_gate.get('detail', '')}"))
    elif gstatus in ("PASS", "NO_BASELINE"):
        signals.append(sig("ok", "test_gate", f"最新回归门禁 {gstatus}"))
    else:
        signals.append(sig("warn", "test_gate", f"最新回归门禁状态未知（{gstatus or '无存档'}）"))

    # 按需来源展示时间。配置更新周期后才进入告警。
    kb = load(assets / "ods" / "kb_docs.json") or {}
    kb_files = (kb.get("ods") or {}).get("files", [])
    prov_by_id = {e.get("id"): e for e in prov.get("sources", [])}
    kb_dates = [f["mtime"] for f in kb_files if hours_since(f.get("mtime")) is not None]
    source_updates = []
    for code, label, source, timestamp in (
        ("proj_fresh_kb", "知识库文档", "kb_docs", max(kb_dates, default=None)),
        ("proj_fresh_cz", "Codex 事件流", "cz_events", prov_by_id.get("cz_events", {}).get("mtime")),
    ):
        interval = prov_by_id.get(source, {}).get("expected_update_hours")
        source_updates.append({"source": source, "label": label, "last_update": timestamp,
                               "expected_update_hours": interval})
        if isinstance(interval, (int, float)) and not isinstance(interval, bool) and interval > 0:
            signals.append(fresh_signal(code, label, hours_since(timestamp), interval, interval * 2))

    # 5) 服务心跳（keepalive_loop 每 10s 写；缺失/过期=大屏或档案服务失联，自愈已介入）
    hb = load(assets / "service_heartbeat.json") or {}
    hb_age = hours_since(hb.get("ts"))
    if hb_age is None:
        signals.append(sig("warn", "service", "服务心跳文件缺失（keepalive 未运行或未升级）"))
    elif hb_age > 5 / 60:
        signals.append(sig("bad", "service", f"服务心跳停滞 {hb_age * 60:.0f} 分钟（自愈循环应已重启）"))
    else:
        downs = hb.get("down") or []
        signals.append(sig("ok" if not downs else "warn", "service",
                           f"服务心跳正常（{hb_age * 60:.0f}s 前）"
                           + (f"；近期失联已自愈: {downs}" if downs else "")))

    order = {"bad": 0, "warn": 1, "ok": 2}
    overall = "ok"
    for x in signals:
        if order[x["level"]] < order[overall]:
            overall = x["level"]
    doc = {"run_id": catalog.get("run_id"), "generated_at": now().isoformat(timespec="seconds"),
           "overall": overall, "signals": signals, "source_updates": source_updates,
           "note": "阈值对齐每日定时产出节奏；服务失联由 keepalive_loop 自愈重启并记 signals.log"}
    write_batch_json(assets / "signals.json", doc)
    print(f"[signals] 总体={overall}；{len(signals)} 条信号 -> assets/signals.json")
    for x in signals:
        if x["level"] != "ok":
            print(f"[signals]   [{x['level']}] {x['code']}: {x['detail']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
