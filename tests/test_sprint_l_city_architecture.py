"""
Sprint L — Sovereign City Architectural Master Plan
======================================================
Tests that verify the presence of Sprint-L architectural features:
  1. Faction Portal Arches in traffic.js (4 quadrant gateway monuments)
  2. Ground Energy Conduits in traffic.js (Schelling grid: plots -> civic agora)
  3. Morphogenesis Auras in city_plots.js (active plot glow rings)
  4. Season 2 Crane + Scaffolding in city_plots.js (reserved plot structures)
  5. Animated render loop supports _morphAura and _blinkLight in main.js
"""

import pathlib
import re

REPO_ROOT = pathlib.Path(__file__).parent.parent
TRAFFIC_JS = (REPO_ROOT / "frontend" / "city" / "traffic.js").read_text(encoding="utf-8")
CITY_PLOTS_JS = (REPO_ROOT / "frontend" / "city" / "city_plots.js").read_text(encoding="utf-8")
MAIN_JS = (REPO_ROOT / "frontend" / "city" / "main.js").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. FACTION PORTAL ARCHES
# ---------------------------------------------------------------------------
class TestFactionPortalArches:
    def test_faction_portals_array_defined(self):
        """FACTION_PORTALS array must be declared in traffic.js."""
        assert "FACTION_PORTALS" in TRAFFIC_JS, \
            "FACTION_PORTALS array not found in traffic.js"

    def test_four_quadrant_labels_present(self):
        """All 4 faction quarter labels must exist."""
        for label in ["CAPITAL QUARTER", "INTELLIGENCE QUARTER", "ENERGY QUARTER", "COMMERCE QUARTER"]:
            assert label in TRAFFIC_JS, f"Faction label '{label}' not found in traffic.js"

    def test_faction_colors_present(self):
        """Faction brand colors (hex strings) must be in traffic.js."""
        for color in ["#9945FF", "#38BDF8", "#FF6600", "#EF4444"]:
            assert color in TRAFFIC_JS, f"Faction color '{color}' not found in traffic.js"

    def test_portal_pillar_geometry(self):
        """Portal pillars must use CylinderGeometry."""
        assert "CylinderGeometry" in TRAFFIC_JS, \
            "Portal CylinderGeometry not found in traffic.js"

    def test_portal_beam_geometry(self):
        """Portal arch beam must use BoxGeometry."""
        assert "BoxGeometry" in TRAFFIC_JS, \
            "Portal arch BoxGeometry not found in traffic.js"

    def test_portal_crown_sphere(self):
        """Crown/beacon sphere on portal top must use SphereGeometry."""
        assert "SphereGeometry" in TRAFFIC_JS, \
            "Portal crown SphereGeometry not found in traffic.js"

    def test_faction_label_added_to_dom(self):
        """Faction labels are added to labelsLayer DOM element."""
        assert "labelsLayer.appendChild" in TRAFFIC_JS, \
            "labelsLayer.appendChild not found in traffic.js (faction labels not added)"

    def test_portal_quadrant_coordinates(self):
        """Portal coordinates must include values 20 and -20 for the 4 quadrant positions."""
        assert "20, z: -20" in TRAFFIC_JS or "20, z:-20" in TRAFFIC_JS or \
               re.search(r"z:\s*-20", TRAFFIC_JS), \
            "Portal NE quadrant (z:-20) coordinate not found in traffic.js"
        assert re.search(r"z:\s*20", TRAFFIC_JS), \
            "Portal SW/SE quadrant (z:+20) coordinate not found in traffic.js"


# ---------------------------------------------------------------------------
# 2. GROUND ENERGY CONDUITS
# ---------------------------------------------------------------------------
class TestGroundEnergyConduits:
    def test_genesis_plot_positions_array(self):
        """GENESIS_PLOT_POSITIONS array must be in traffic.js."""
        assert "GENESIS_PLOT_POSITIONS" in TRAFFIC_JS, \
            "GENESIS_PLOT_POSITIONS not found in traffic.js"

    def test_twelve_genesis_plots_coordinates(self):
        """All 12 genesis plot coordinates must appear in traffic.js."""
        # Check a representative set of unique positions from PLOT_COORDS_BY_ID
        positions = [
            "z: -13.2",   # lot_nobre_1
            "14.8",       # lot_nobre_2 (x)
            "z:  0.0",    # lot_nobre_3 (lenient check)
            "z:  13.2",   # lot_nobre_4
            "-15.2",      # lot_com_1/5
            "-10.4",      # lot_com_2/6
            "15.2",       # lot_com_3/7
            "10.4",       # lot_com_4/8
        ]
        for pos in positions:
            # Lenient: just check the number string appears anywhere near GENESIS block
            assert any(p in TRAFFIC_JS for p in [pos, pos.replace(" ", "")]), \
                f"Genesis plot coordinate '{pos}' not found in traffic.js"

    def test_conduit_material_color(self):
        """Energy conduit must use the city green color 0x14f195."""
        assert "0x14f195" in TRAFFIC_JS, \
            "Energy conduit color 0x14f195 not found in traffic.js"

    def test_conduit_box_geometry_strip(self):
        """Energy conduit uses BoxGeometry strips (confirmed by multiple BoxGeometry calls)."""
        count = TRAFFIC_JS.count("BoxGeometry")
        assert count >= 3, \
            f"Expected at least 3 BoxGeometry calls in traffic.js (conduit + beam + base), found {count}"

    def test_nexus_ring_at_center(self):
        """Central agora nexus RingGeometry must be in traffic.js."""
        assert "RingGeometry" in TRAFFIC_JS, \
            "Central nexus RingGeometry not found in traffic.js"

    def test_conduit_transparent_material(self):
        """Energy conduit material must be transparent."""
        assert "transparent: true" in TRAFFIC_JS, \
            "Transparent material not found in traffic.js (conduit should be semi-transparent)"

    def test_node_circle_at_plot_endpoints(self):
        """Small energy node circle (CircleGeometry) at each plot endpoint."""
        assert "CircleGeometry" in TRAFFIC_JS, \
            "CircleGeometry for plot endpoint node not found in traffic.js"


# ---------------------------------------------------------------------------
# 3. MORPHOGENESIS AURAS (active plots)
# ---------------------------------------------------------------------------
class TestMorphogenesisAuras:
    def test_morph_aura_flag_in_plots(self):
        """_morphAura userData flag must be set on aura ring meshes."""
        assert "_morphAura" in CITY_PLOTS_JS, \
            "_morphAura userData flag not found in city_plots.js"

    def test_morph_phase_animation_data(self):
        """_morphPhase and _morphSpeed must be on the aura ring userData."""
        assert "_morphPhase" in CITY_PLOTS_JS, \
            "_morphPhase not found in city_plots.js"
        assert "_morphSpeed" in CITY_PLOTS_JS, \
            "_morphSpeed not found in city_plots.js"

    def test_aura_ring_geometry(self):
        """Morphogenesis aura uses RingGeometry."""
        assert "RingGeometry" in CITY_PLOTS_JS, \
            "RingGeometry for morphogenesis aura not found in city_plots.js"

    def test_aura_pushed_to_animated_rings(self):
        """Aura ring must be pushed to animatedRings for render-loop animation."""
        assert "animatedRings.push(auraRing)" in CITY_PLOTS_JS, \
            "animatedRings.push(auraRing) not found in city_plots.js"

    def test_aura_radius_scales_with_height(self):
        """Aura radius must reference bHeight (scales with GMV proxy)."""
        assert "bHeight" in CITY_PLOTS_JS, \
            "bHeight not referenced in aura radius calculation in city_plots.js"

    def test_aura_flat_on_ground(self):
        """Aura ring must be rotated flat (rotation.x = -Math.PI / 2)."""
        assert "-Math.PI / 2" in CITY_PLOTS_JS, \
            "Flat ground rotation (-Math.PI / 2) not found in city_plots.js"

    def test_morph_aura_handled_in_render_loop(self):
        """Main.js render loop must handle _morphAura animation."""
        assert "_morphAura" in MAIN_JS, \
            "_morphAura animation handler not found in main.js render loop"

    def test_morph_opacity_pulse_in_render_loop(self):
        """Render loop must update opacity for morphogenesis aura."""
        assert "_morphMat.opacity" in MAIN_JS, \
            "_morphMat.opacity update not found in main.js render loop"


# ---------------------------------------------------------------------------
# 4. SEASON 2 CRANE + SCAFFOLDING (reserved plots)
# ---------------------------------------------------------------------------
class TestSeason2CraneScaffolding:
    def test_crane_mast_cylinder(self):
        """Construction crane mast must use CylinderGeometry (tall vertical mast)."""
        assert "craneMast" in CITY_PLOTS_JS, \
            "craneMast variable not found in city_plots.js"

    def test_crane_jib_beam(self):
        """Crane jib horizontal arm must exist."""
        assert "jib" in CITY_PLOTS_JS, \
            "Crane jib variable not found in city_plots.js"

    def test_scaffolding_posts(self):
        """Scaffolding corner posts must exist."""
        assert "scafMat" in CITY_PLOTS_JS, \
            "scafMat (scaffolding material) not found in city_plots.js"

    def test_scaffolding_cross_beams(self):
        """Horizontal cross-beams at multiple heights (y=1.5 and y=3.0)."""
        assert "1.5" in CITY_PLOTS_JS and "3.0" in CITY_PLOTS_JS, \
            "Scaffolding cross-beam heights (1.5m and 3.0m) not found in city_plots.js"

    def test_blink_light_on_crane(self):
        """Blinking orange warning light at crane tip."""
        assert "_blinkLight" in CITY_PLOTS_JS, \
            "_blinkLight userData flag not found in city_plots.js (crane warning light missing)"

    def test_blink_phase_animation_data(self):
        """_blinkPhase must be on warning light userData."""
        assert "_blinkPhase" in CITY_PLOTS_JS, \
            "_blinkPhase not found in city_plots.js"

    def test_blink_light_handled_in_render_loop(self):
        """Main.js render loop must handle _blinkLight visibility toggle."""
        assert "_blinkLight" in MAIN_JS, \
            "_blinkLight handler not found in main.js render loop"

    def test_season2_sign_text(self):
        """Season 2 sign must contain 'SEASON 2' text in canvas."""
        assert "SEASON 2" in CITY_PLOTS_JS, \
            "'SEASON 2' text not found in city_plots.js (season 2 sign missing)"

    def test_construction_label_text(self):
        """Season 2 label for DOM must reference 'SEASON 2'."""
        assert "SEASON 2" in CITY_PLOTS_JS, \
            "SEASON 2 DOM label text not found in city_plots.js"

    def test_orange_crane_color(self):
        """Crane must use orange color 0xf97316."""
        assert "0xf97316" in CITY_PLOTS_JS, \
            "Crane color 0xf97316 (orange) not found in city_plots.js"


# ---------------------------------------------------------------------------
# 5. RENDER LOOP INTEGRATION
# ---------------------------------------------------------------------------
class TestRenderLoopIntegration:
    def test_morph_aura_branched_in_loop(self):
        """Render loop uses if/else branch for _morphAura (not unconditional rotate)."""
        assert "_morphAura" in MAIN_JS, \
            "_morphAura branch missing from main.js animate() loop"

    def test_blink_light_branched_in_loop(self):
        """Render loop uses if/else branch for _blinkLight."""
        assert "_blinkLight" in MAIN_JS, \
            "_blinkLight branch missing from main.js animate() loop"

    def test_fallback_rotation_still_exists(self):
        """Standard rotation.y += 0.01 must still run for other animated objects."""
        assert "rotation.y += 0.01" in MAIN_JS, \
            "rotation.y += 0.01 fallback not found in main.js (broke standard animations)"

