"""运行 python scripts/test_asset_batch.py 验证质量检查失败后的页面和 API。"""
import json
import subprocess
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import Request, urlopen

import build_pages
from server import zhongtai_server


def main():
    source_root = Path(__file__).resolve().parent.parent
    with TemporaryDirectory() as directory:
        root = Path(directory)
        platform = root / "数据中台"
        assets = platform / "assets"
        assets.mkdir(parents=True)
        build_pages.ROOT = root
        zhongtai_server.PLATFORM = str(platform)

        def write(name, document):
            (assets / name).write_text(json.dumps(document), encoding="utf-8")

        def run(script, expected_code=0):
            process = subprocess.run(
                [sys.executable, str(source_root / "数据中台" / script), "--root", str(root)],
                capture_output=True,
            )
            assert process.returncode == expected_code, process.stderr

        with ThreadingHTTPServer(("127.0.0.1", 0), zhongtai_server.Handler) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                def api(endpoint):
                    with urlopen(f"http://127.0.0.1:{server.server_port}/api/data/{endpoint}",
                                 timeout=5) as response:
                        return json.load(response)

                write("provenance.json", {})
                run("build_assets.py")
                run_id = api("catalog")["run_id"]
                assert run_id
                write("quality_report.json", {
                    "generated_at": "2026-11-12T01:58:46+08:00",
                    "summary": {"status": "PASS", "overall": 0.9964},
                })
                write("signals.json", {"run_id": "previous", "overall": "ok"})
                assert "_error" in api("signals")

                broken_input = assets / "dwd" / "coverage.json"
                good_input = broken_input.read_bytes()
                broken_input.write_text("{", encoding="utf-8")
                run("quality.py", expected_code=1)
                broken_input.write_bytes(good_input)
                run("signals.py")

                quality = api("quality")
                assert quality["run_id"] == run_id
                assert quality["summary"] == {"status": "UNCHECKED"}
                assert quality["previous"]["summary"]["overall"] == 0.9964
                assert api("overview")["quality"] == {"status": "UNCHECKED"}
                assert any(signal["code"] == "quality_gate" and signal["level"] == "warn"
                           for signal in api("signals")["signals"])
                for html in (build_pages.build_index(), build_pages.build_data_page()):
                    assert "本批未检查" in html
                    assert "上次报告 2026-11-12" in html

                run("quality.py")
                run("signals.py")
                quality = api("quality")
                assert quality["run_id"] == api("catalog")["run_id"] == api("signals")["run_id"]
                assert quality["summary"]["status"] in {"PASS", "WARN"}
                assert "本批未检查" not in build_pages.build_index()
                assert "本批未检查" not in build_pages.build_data_page()

                run("build_assets.py")
                assert api("catalog")["run_id"] != run_id
                assert api("quality")["summary"] == {"status": "UNCHECKED"}
                assert "_error" in api("signals")

                base = f"http://127.0.0.1:{server.server_port}"
                run_id = api("catalog")["run_id"]
                for message in ("completed without batch", f"published_run_id={run_id}"):
                    zhongtai_server.PIPELINE = [sys.executable, "-c", f"print({message!r})"]
                    with urlopen(Request(base + "/api/refresh", method="POST"), timeout=5) as response:
                        publication = json.load(response)
                    if message.startswith("published_run_id="):
                        assert publication["status"] == "ok" and publication["run_id"] == run_id
                    else:
                        assert publication["status"] == "fail" and publication["run_id"] is None
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    main()
