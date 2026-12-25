"""Regression tests for cloud/OCI/Hetzner ARM64 deployment assets in deploy/oci/."""

from pathlib import Path
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
OCI_DIR = REPO_ROOT / "deploy" / "oci"


def test_oci_required_files_exist():
    expected = [
        "Dockerfile.oci",
        "docker-compose.oci.yml",
        "env.oci.example",
        "setup_oci_arm64.sh",
        "backup_oci.sh",
        "validate_oci.sh",
        "deploy_from_windows.ps1",
        "README_OCI.md",
    ]
    for name in expected:
        assert (OCI_DIR / name).is_file(), f"Missing {name} in deploy/oci/"


def test_oci_dockerfile_hardening():
    df = (OCI_DIR / "Dockerfile.oci").read_text(encoding="utf-8")
    assert "USER conway" in df
    assert "signer_auth_token" in df
    assert '"--host", "127.0.0.1"' in df
    df_no_comments = "\n".join(
        line for line in df.splitlines() if not line.lstrip().startswith("#")
    )
    for forbidden in ("xmrig", "monerod", "p2pool", "signer.key"):
        assert forbidden not in df_no_comments.lower()


def test_oci_compose_security_and_network_isolation():
    raw = (OCI_DIR / "docker-compose.oci.yml").read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    services = data["services"]

    assert set(services.keys()) == {
        "conway-postgres",
        "conway-redis",
        "conway-app",
        "conway-gateway",
        "conway-cloudflared",
    }
    # No service may publish host ports; ingress is Cloudflare Tunnel only.
    for name, svc in services.items():
        assert "ports" not in svc, f"{name} must not expose host ports"
        assert "no-new-privileges:true" in svc.get("security_opt", [])

    # Gateway and cloudflared share conway-app's loopback namespace so
    # scripts/run_gateway.py's fail-closed GATEWAY_BIND=127.0.0.1 holds.
    assert services["conway-gateway"]["network_mode"] == "service:conway-app"
    assert services["conway-cloudflared"]["network_mode"] == "service:conway-app"

    services_text = yaml.safe_dump(services).lower()
    for forbidden in ("xmrig", "monerod", "p2pool", "signer.key"):
        assert forbidden not in services_text


def test_oci_env_example_preserves_mainnet_and_remote_signer_isolation():
    env_text = (OCI_DIR / "env.oci.example").read_text(encoding="utf-8")
    kv = {}
    for line in env_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        kv[k.strip()] = v.strip()

    assert kv["SIMULATION_MODE"] == "false"
    assert kv["GATEWAY_BIND"] == "127.0.0.1"
    assert kv["GATEWAY_PORT"] == "8788"
    assert kv["MINING_ENABLED"] == "false"
    assert kv["P2POOL_ENABLED"] == "false"
    assert kv["USDC_MINT"] == "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    assert kv["CONWAY_TOKEN_MINT"] == "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
    assert "127.0.0.1" not in kv["MAINNET_SIGNER_URL"]
    assert "localhost" not in kv["MAINNET_SIGNER_URL"]
    assert "REPLACE_WITH_" in kv["POSTGRES_PASSWORD"]
    assert "REPLACE_WITH_" in kv["CLOUDFLARE_TUNNEL_TOKEN"]
    assert "REPLACE_WITH_" in kv["MAINNET_SIGNER_TOKEN"]

