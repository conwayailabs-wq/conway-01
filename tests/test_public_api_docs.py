"""Tests for the curated light-mode /api-docs explorer and gateway isolation."""
from __future__ import annotations

from fastapi.testclient import TestClient

import main
from api.storefront_page import render_storefront_html
from scripts import public_gateway


def test_public_api_docs_renders_light_mode_proofs_and_endpoints():
    with TestClient(main.app) as client:
        r_get = client.get("/api-docs")
        r_head = client.head("/api-docs")

    assert r_get.status_code == 200
    assert r_head.status_code == 200
    html = r_get.text
    assert "color-scheme: light" in html
    assert "Conway Public APIs" in html
    assert "13,523,775.21" in html
    assert "35,540,053.32" in html
    assert "6 Escrows" in html
    assert "ED25519-SHAKE256-FIPS204-ENVELOPE" in html
    assert "https://www.youtube.com/@Conwayai-01Labs" in html
    assert "https://github.com/conwayailabs-wq/conway-01" in html
    # Internal/sensitive paths must never be exposed on /api-docs
    assert "/api/health/db" not in html
    assert "/admin/" not in html


def test_public_gateway_allows_api_docs_and_keeps_raw_docs_blocked():
    assert public_gateway._allowed("GET", "/api-docs") is True
    assert public_gateway._allowed("HEAD", "/api-docs") is True
    assert public_gateway._allowed("GET", "/docs") is False
    assert public_gateway._allowed("POST", "/api-docs") is False


def test_storefront_links_to_api_docs_without_exposing_raw_docs(monkeypatch):
    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html({}, 0.05, "")
    assert 'href="/api-docs"' in html
    assert 'href="/docs"' not in html
    for seo_marker in (
        '<meta name="description"',
        '<link rel="canonical" href="https://conwayagent.net/"',
        'property="og:title"',
        'property="og:image" content="https://conwayagent.net/static/token_image.png"',
        'name="twitter:card" content="summary_large_image"',
        'type="application/ld+json"',
        '5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump',
        '26 total services',
    ):
        assert seo_marker in html, f"missing SEO/OpenGraph tag: {seo_marker}"
    assert "24 pay-per-request" not in html
    assert "24 live x402" not in html


def test_seo_robots_and_sitemap_routes():
    assert public_gateway._allowed("GET", "/robots.txt") is True
    assert public_gateway._allowed("HEAD", "/robots.txt") is False
    assert public_gateway._allowed("GET", "/sitemap.xml") is True
    assert public_gateway._allowed("POST", "/sitemap.xml") is False
    assert public_gateway._allowed("GET", "/llms.txt") is True

    robots_body = main.robots_txt()
    assert "Sitemap: https://conwayagent.net/sitemap.xml" in robots_body
    assert "User-agent: Twitterbot" in robots_body

    sitemap_resp = main.sitemap_xml()
    assert sitemap_resp.status_code == 200
    assert "application/xml" in (sitemap_resp.media_type or "")
    sitemap_text = bytes(sitemap_resp.body).decode("utf-8")
    for expected_loc in (
        "<loc>https://conwayagent.net/</loc>",
        "<loc>https://conwayagent.net/facts</loc>",
        "<loc>https://conwayagent.net/verified</loc>",
        "<loc>https://conwayagent.net/try</loc>",
        "<loc>https://conwayagent.net/mining</loc>",
        "<loc>https://conwayagent.net/api-docs</loc>",
    ):
        assert expected_loc in sitemap_text

