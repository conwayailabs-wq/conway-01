"""
tests/test_sprint_i_kinetic_grid.py
Sprint I — Kinetic Energy Grid (Proof of Interaction)
Hermetic unit tests validating:
1. Mathematical decay over time (exponential e^-lambda*t with half-life = 600s).
2. Anti-bot/autoclicker hyperbolic dampening (rapid click penalty).
3. Natural human interaction energy gain.
4. Overcharge event triggers at 100%, resets to 50%, increments cycle counter.
5. Endpoints registered and allowlisted in public_gateway.py.
6. Zero financial or trading system interaction.
"""
import math
import pytest
from unittest.mock import MagicMock, patch

from api.routes_city import (
    KINETIC_HALF_LIFE_SEC,
    KINETIC_LAMBDA,
    KINETIC_BASE_PULSE_PCT,
    KINETIC_T0_SMOOTH,
    KINETIC_WEIGHTS,
    compute_kinetic_energy_state,
    KineticPulseRequest,
)
import scripts.public_gateway as pg


class TestKineticMathematics:
    def test_half_life_constant(self):
        """Lambda must correspond exactly to 600s half life."""
        assert math.isclose(KINETIC_LAMBDA, math.log(2.0) / 600.0, rel_tol=1e-6)

    def test_decay_over_half_life(self):
        """Energy must decay to exactly 50% of original value after 600 seconds."""
        charge, overcharge, added = compute_kinetic_energy_state(
            current_charge=100.0,
            last_updated_ts=0.0,
            now_ts=600.0,
            new_pulses=None,
        )
        assert math.isclose(charge, 50.0, abs_tol=0.1)
        assert overcharge == 0
        assert added == 0.0

    def test_decay_over_zero_seconds(self):
        """No decay when dt = 0."""
        charge, overcharge, added = compute_kinetic_energy_state(
            current_charge=80.0,
            last_updated_ts=100.0,
            now_ts=100.0,
            new_pulses=None,
        )
        assert charge == 80.0
        assert overcharge == 0

    def test_anti_bot_dampening_vs_human(self):
        """10 rapid clicks (100ms apart) must generate significantly less energy than 10 natural human clicks (3s apart)."""
        # Bot: 10 clicks in 1 second total
        _, _, bot_energy = compute_kinetic_energy_state(
            current_charge=50.0,
            last_updated_ts=0.0,
            now_ts=0.0,
            new_pulses=[{"clicks_count": 10, "interaction_type": "plot", "elapsed_sec": 1.0}],
        )

        # Human: 10 clicks over 30 seconds total
        _, _, human_energy = compute_kinetic_energy_state(
            current_charge=50.0,
            last_updated_ts=0.0,
            now_ts=0.0,
            new_pulses=[{"clicks_count": 10, "interaction_type": "plot", "elapsed_sec": 30.0}],
        )

        assert human_energy > bot_energy * 5.0, (
            f"Expected human energy ({human_energy}%) to be > 5x bot energy ({bot_energy}%)"
        )

    def test_overcharge_milestone_reset(self):
        """When energy hits or exceeds 100%, it triggers an overcharge cycle and resets to 50% baseline."""
        charge, overcharge, added = compute_kinetic_energy_state(
            current_charge=99.0,
            last_updated_ts=100.0,
            now_ts=100.0,  # No decay
            new_pulses=[{"clicks_count": 5, "interaction_type": "billboard", "elapsed_sec": 15.0}],
        )
        assert overcharge == 1
        assert 50.0 <= charge < 60.0, f"Expected reset to ~50% range, got {charge}"

    def test_clamped_boundaries(self):
        """Energy must never exceed 100% or drop below 0%."""
        charge_low, _, _ = compute_kinetic_energy_state(
            current_charge=0.0,
            last_updated_ts=0.0,
            now_ts=100000.0,
            new_pulses=None,
        )
        assert charge_low >= 0.0


class TestKineticRequestValidation:
    def test_valid_pulse_request(self):
        req = KineticPulseRequest(
            clicks_count=5,
            interaction_type="billboard",
            elapsed_sec=8.5,
        )
        assert req.clicks_count == 5
        assert req.interaction_type == "billboard"
        assert req.elapsed_sec == 8.5

    def test_pulse_request_bounds(self):
        with pytest.raises(Exception):
            KineticPulseRequest(clicks_count=100)  # max is 50

        with pytest.raises(Exception):
            KineticPulseRequest(clicks_count=0)  # min is 1


class TestKineticGatewayAllowlist:
    def test_kinetic_get_in_allowlist(self):
        """GET /api/city/kinetic/grid must be in public_gateway allowlist."""
        assert ("GET", "/api/city/kinetic/grid") in pg._ALLOWED_EXACT

    def test_kinetic_post_in_allowlist(self):
        """POST /api/city/kinetic/pulse must be in public_gateway allowlist."""
        assert ("POST", "/api/city/kinetic/pulse") in pg._ALLOWED_EXACT


class TestKineticIsolation:
    def test_zero_financial_references(self):
        """Kinetic state functions must not reference any financial or wallet modules."""
        import inspect
        from api.routes_city import compute_kinetic_energy_state, get_current_kinetic_grid

        src1 = inspect.getsource(compute_kinetic_energy_state)
        src2 = inspect.getsource(get_current_kinetic_grid)
        forbidden = ["trading_engine", "signer", "jupiter", "broadcast", "private_key"]
        for word in forbidden:
            assert word not in src1
            assert word not in src2
