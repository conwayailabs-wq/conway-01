import datetime
import json

from api.routes_mining_proof import load_24h_hashrate_samples
from miner_onboarding.p2pool_telemetry import parse_p2pool_stratum_json

NOW = 1_800_000_000.0
GOOD = {"source": "p2pool_stratum", "hashrate_verified": True}


def _write(path, start_offset, step, n, **extra):
    with path.open("w") as f:
        for i in range(n):
            t = NOW - start_offset + i * step
            ts = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            rec = {"ts_utc": ts, "hashrate_hps": 90.0, "xmrig_running": True}
            rec.update(extra)
            f.write(json.dumps(rec) + "\n")


def test_full_verified(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, 86400 - 30, 60, 1440, **GOOD)
    r = load_24h_hashrate_samples(p, NOW)
    assert r["continuous_24h_verified"] is True, r["verification_failed_checks"]
    assert r["label"] == "24H VERIFIED MINING"


def test_legacy_without_provenance_not_verified(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, 86400 - 30, 60, 1440)
    r = load_24h_hashrate_samples(p, NOW)
    assert r["continuous_24h_verified"] is False
    assert "unverified_provenance" in r["verification_failed_checks"]
    assert r["label"] == "24H DATA COVERAGE"


def test_stale_writer_not_verified(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, 90000, 60, 1440, **GOOD)  # last sample ~1h old
    r = load_24h_hashrate_samples(p, NOW)
    assert r["continuous_24h_verified"] is False
    assert "stale_last_sample" in r["verification_failed_checks"]


def test_too_few_samples_not_verified(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, 86400 - 30, 120, 720, **GOOD)
    assert load_24h_hashrate_samples(p, NOW)["continuous_24h_verified"] is False


def test_zero_sample_breaks_verification(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, 86400 - 30, 60, 1440, **GOOD)
    lines = p.read_text().splitlines()
    rec = json.loads(lines[700]); rec["hashrate_hps"] = 0.0; lines[700] = json.dumps(rec)
    p.write_text("\n".join(lines) + "\n")
    r = load_24h_hashrate_samples(p, NOW)
    assert r["continuous_24h_verified"] is False
    assert "zero_hashrate_samples" in r["verification_failed_checks"]


def test_old_file_gives_no_samples(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, 10 * 86400, 60, 100, **GOOD)  # like the real file: last sample 10 days old
    r = load_24h_hashrate_samples(p, NOW)
    assert r["samples_24h"] == 0 and r["continuous_24h_verified"] is False


def test_stratum_does_not_use_24h_as_current():
    r = parse_p2pool_stratum_json(json.dumps({"hashrate_15m": 0, "hashrate_1h": 0, "hashrate_24h": 500, "connections": 0}))
    assert r["hashrate_hps"] == 0.0
    assert r["hashrate_24h_hps"] == 500.0
    assert r["hashrate_window"] == "15m"


def test_stratum_missing_15m_is_unavailable():
    r = parse_p2pool_stratum_json(json.dumps({"hashrate_24h": 500}))
    assert r["hashrate_hps"] == 0.0 and r["hashrate_window"] == "UNAVAILABLE"
