"""Hermetic unit tests for Phase COGN-01 (Cognitive IQ & Memory Metrics API).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_cognitive_metrics_endpoint():
    res = client.get("/api/cognitive/metrics")
    assert res.status_code == 200
    data = res.json()
    assert data["agent"] == "Conway-01"
    assert "iq" in data
    assert "iq_normalized" in data["iq"]
    assert data["iq"]["iq_normalized"] >= 70
    assert "classification" in data["iq"]
    assert "dimensions" in data["iq"]
    assert "lessons" in data
    assert "memory" in data
    assert "skills" in data
    assert "live" in data


def test_cognitive_memory_endpoint():
    res = client.get("/api/cognitive/memory?limit=5")
    assert res.status_code == 200
    data = res.json()
    assert "total" in data
    assert "memories" in data
    assert isinstance(data["memories"], list)
    assert len(data["memories"]) <= 5


def test_cognitive_lessons_endpoint():
    res = client.get("/api/cognitive/lessons?limit=5")
    assert res.status_code == 200
    data = res.json()
    assert "total" in data
    assert "lessons" in data
    assert isinstance(data["lessons"], list)
    assert len(data["lessons"]) <= 5


def test_cognitive_skills_endpoint():
    res = client.get("/api/cognitive/skills?limit=10")
    assert res.status_code == 200
    data = res.json()
    assert "total" in data
    assert "skills" in data
    assert isinstance(data["skills"], list)


def test_cognitive_consolidate_dry_run(monkeypatch):
    from config import config
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", True)
    monkeypatch.setattr(config, "OPERATOR_TOKEN", "test-cog-op-key")
    res = client.post(
        "/api/cognitive/consolidate?dry_run=true",
        headers={"X-Operator-Token": "test-cog-op-key"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["dry_run"] is True
    assert "consolidation" in data


def test_store_episodic_memory(monkeypatch):
    from config import config
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", True)
    monkeypatch.setattr(config, "OPERATOR_TOKEN", "test-cog-op-key")
    res = client.post(
        "/api/cognitive/episodic",
        headers={"X-Operator-Token": "test-cog-op-key"},
        json={
            "content": "Hermetic test episodic memory",
            "tier": "EPISODIC",
            "confidence": 0.95,
            "task_id": "test-task-1",
            "metadata": {"source": "unit_test"}
        }
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert "mem_id" in data


def test_cognitive_encoder_endpoint():
    res = client.get("/api/cognitive/encoder")
    assert res.status_code == 200
    data = res.json()
    assert "embedding_dim" in data
    assert "feature_bins" in data
    assert data["embedding_dim"] == 128


def test_cognitive_semantic_search_post():
    res = client.post(
        "/api/cognitive/search",
        json={"query": "liquidity risk", "k": 5}
    )
    assert res.status_code == 200
    data = res.json()
    assert "query" in data
    assert "results" in data
    assert "total_candidates" in data


def test_cognitive_semantic_search_get():
    res = client.get("/api/cognitive/search?q=liquidity+risk&k=5")
    assert res.status_code == 200
    data = res.json()
    assert "query" in data
    assert "results" in data
    assert "total_candidates" in data


