"""Unit tests for Conway-01 native SIMD hardware acceleration bridge."""

import pytest
from agent_core.simd_accel import (
    get_hardware_acceleration_info,
    fast_dot_product,
    fast_batch_vector_search,
    fast_nn_128_inference,
)


def test_hardware_acceleration_detection():
    info = get_hardware_acceleration_info()
    assert "status" in info
    assert "instruction_set" in info
    assert "tier_id" in info
    assert info["tier_id"] in (0, 1, 2, 3)


def test_fast_dot_product_math():
    vec_a = bytes([1, 2, 3, 4] * 8)
    vec_b = bytes([2, 1, 0, 1] * 8)
    # [1*2 + 2*1 + 3*0 + 4*1] * 8 = [2 + 2 + 0 + 4] * 8 = 8 * 8 = 64
    score = fast_dot_product(vec_a, vec_b)
    assert score == 64


def test_fast_batch_vector_search():
    dim = 16
    query = bytes([1] * dim)
    # Candidate 0: all 2s (score: 16 * 2 = 32)
    # Candidate 1: all 5s (score: 16 * 5 = 80)
    candidates = bytes([2] * dim + [5] * dim)
    scores = fast_batch_vector_search(query, candidates, dim)
    assert len(scores) == 2
    assert scores[0] == 32
    assert scores[1] == 80


def test_fast_nn_128_inference():
    for dim, expected in ((8, 26), (32, 74), (64, 138)):
        inputs = bytes([1] * dim)
        biases = [10] * 128
        # All weights 2 -> output = 10 + dim * 2
        weights = bytes([2] * (dim * 128))
        outputs = fast_nn_128_inference(inputs, biases, weights)
        assert len(outputs) == 128
        assert all(val == expected for val in outputs), f"dim={dim} got mismatch: {set(outputs)}"
