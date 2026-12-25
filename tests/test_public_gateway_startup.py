"""Subprocess regression for the public gateway entry point."""
import pathlib
import urllib.error
import urllib.request

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _request(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, exc.read()



def test_gateway_script_starts_and_handles_request(tmp_path):
    """Exercise the real entry point, not just importing the handler."""
    import os
    import re
    import subprocess
    import sys
    import time

    env = dict(os.environ)
    env.update(GATEWAY_BIND="127.0.0.1", GATEWAY_PORT="0",
               GATEWAY_UPSTREAM="http://127.0.0.1:9",
               GATEWAY_RATE_PER_MIN="60")
    output_path = tmp_path / "gateway.log"
    with output_path.open("w", encoding="utf-8") as output:
        proc = subprocess.Popen(
            [sys.executable, str(_ROOT / "scripts" / "public_gateway.py")],
            env=env, stdout=output, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 15
            match = None
            while time.monotonic() < deadline:
                text = output_path.read_text(encoding="utf-8")
                match = re.search(r"http://127\.0\.0\.1:(\d+)", text)
                if match or proc.poll() is not None:
                    break
                time.sleep(0.1)
            assert match is not None, output_path.read_text(encoding="utf-8")
            base = f"http://127.0.0.1:{match.group(1)}"
            assert _request(f"{base}/api/status")[0] == 403
            # An allowed route must reach the unavailable local upstream and
            # return 502, rather than crash on an undefined helper at startup.
            assert _request(f"{base}/api/x402/payto")[0] == 502
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
