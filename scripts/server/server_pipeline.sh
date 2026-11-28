#!/bin/bash
# 服务器端数据流水线：git pull → 采集 → 加工 → 质量检查 → 异常信号 → 重建大屏
set -e
cd /data/home/VibeMemory-中台
exec 9<.
flock 9
git -C /data/home/vibe-memory pull --ff-only -q
export PYTHONIOENCODING=utf-8
python3 数据中台/collect.py --repo /data/home/vibe-memory || [ "$?" -eq 2 ]
python3 数据中台/build_assets.py
quality_rc=0
python3 数据中台/quality.py || quality_rc=$?
python3 数据中台/signals.py
python3 scripts/build_pages.py
if [ "$quality_rc" -ne 0 ]; then
    echo "== 本批质量检查失败，已更新看板 =="
    exit "$quality_rc"
fi
echo "== 流水线完成 $(date '+%F %T') =="
python3 -c 'import json; print("published_run_id=" + json.load(open("数据中台/assets/catalog.json", encoding="utf-8"))["run_id"])'
