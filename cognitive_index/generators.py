"""
cognitive_index/generators.py
=============================
Seeded procedural item generators for 7 cognitive domains:
  1. matrix_reasoning      - 3x3 matrix reasoning visual puzzles (procedural SVG)
  2. number_series         - Numerical & logical sequences
  3. verbal_analogies      - Bilingual (PT/EN) semantic analogies
  4. spatial_rotation      - 2D mental rotation & mirror discrimination (SVG)
  5. working_memory        - Digit span / n-back / order recall
  6. deductive_logic       - Constraint puzzles with code-verified unique solution
  7. quantitative_reasoning - Short quantitative ratio/rate/probability problems

Every generator:
  - Is 100% deterministic given (seed, target_difficulty).
  - Guarantees >= 300 distinct items per domain via parameter space.
  - Guarantees exactly 1 correct answer and 3 unique plausible distractors.
"""
from __future__ import annotations

import hashlib
import itertools
import random
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

GENERATOR_VERSION = "cri-v1.0"

DOMAINS = (
    "matrix_reasoning",
    "number_series",
    "verbal_analogies",
    "spatial_rotation",
    "working_memory",
    "deductive_logic",
    "quantitative_reasoning",
)

DOMAIN_LABELS = {
    "matrix_reasoning": {"pt": "Raciocínio Matricial (Matrix Reasoning)", "en": "Matrix Reasoning"},
    "number_series": {"pt": "Séries Numéricas", "en": "Number Series"},
    "verbal_analogies": {"pt": "Analogias Verbais", "en": "Verbal Analogies"},
    "spatial_rotation": {"pt": "Rotação Espacial", "en": "Spatial Rotation"},
    "working_memory": {"pt": "Memória de Trabalho", "en": "Working Memory"},
    "deductive_logic": {"pt": "Lógica Dedutiva", "en": "Deductive Logic"},
    "quantitative_reasoning": {"pt": "Raciocínio Quantitativo", "en": "Quantitative Reasoning"},
}


@dataclass(frozen=True)
class GeneratedItem:
    item_id: str
    domain: str
    difficulty_b: float
    discrimination_a: float
    target_time_sec: int
    seed: int
    generator_version: str
    prompt_pt: str
    prompt_en: str
    options: List[str]
    correct_index: int
    stimulus_svg: Optional[str] = None
    stimulus_text: Optional[str] = None
    options_are_svg: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_client_dict(self, lang: str = "pt") -> Dict[str, Any]:
        """Serialize item for client/API WITHOUT exposing correct_index."""
        prompt = self.prompt_pt if lang == "pt" else self.prompt_en
        return {
            "item_id": self.item_id,
            "domain": self.domain,
            "domain_label": DOMAIN_LABELS[self.domain].get(lang, self.domain),
            "difficulty_b": round(self.difficulty_b, 3),
            "target_time_sec": self.target_time_sec,
            "seed": self.seed,
            "generator_version": self.generator_version,
            "prompt": prompt,
            "prompt_pt": self.prompt_pt,
            "prompt_en": self.prompt_en,
            "stimulus_svg": self.stimulus_svg,
            "stimulus_text": self.stimulus_text,
            "options": list(self.options),
            "options_are_svg": self.options_are_svg,
        }


def _make_item_id(domain: str, seed: int, diff_bucket: float) -> str:
    raw = f"{GENERATOR_VERSION}:{domain}:{seed}:{diff_bucket:.2f}".encode("utf-8")
    return f"cri_{domain[:4]}_{hashlib.sha256(raw).hexdigest()[:12]}"


def _shuffle_options(rng: random.Random, correct: str, distractors: List[str]) -> Tuple[List[str], int]:
    unique_distractors: List[str] = []
    seen = {correct}
    for d in distractors:
        if d not in seen:
            seen.add(d)
            unique_distractors.append(d)
    if len(unique_distractors) < 3:
        raise ValueError(f"Expected >= 3 unique distractors, got {len(unique_distractors)}")
    chosen = [correct] + unique_distractors[:3]
    rng.shuffle(chosen)
    return chosen, chosen.index(correct)


# ---------------------------------------------------------------------------
# 1. Matrix Reasoning (Procedural SVG 3x3)
# ---------------------------------------------------------------------------
_SHAPES = ("circle", "square", "triangle", "diamond")
_FILLS = ("solid", "outline", "striped")
_COLORS = ("#38bdf8", "#a78bfa", "#34d399")


def _render_cell_svg(shape: str, count: int, fill: str, rot: int, color: str, size: int = 72) -> str:
    cx, cy = size / 2, size / 2
    offsets = {
        1: [(0, 0)],
        2: [(-14, 0), (14, 0)],
        3: [(-16, 10), (16, 10), (0, -14)],
    }[count]
    fill_attr = color if fill == "solid" else ("none" if fill == "outline" else "url(#diag)")
    elems = [
        f'<defs><pattern id="diag" width="6" height="6" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">'
        f'<line x1="0" y1="0" x2="0" y2="6" stroke="{color}" stroke-width="2"/></pattern></defs>'
    ]
    for dx, dy in offsets:
        tx, ty = cx + dx, cy + dy
        if shape == "circle":
            elems.append(f'<circle cx="{tx}" cy="{ty}" r="9" fill="{fill_attr}" stroke="{color}" stroke-width="2"/>')
        elif shape == "square":
            elems.append(
                f'<rect x="{tx-8}" y="{ty-8}" width="16" height="16" fill="{fill_attr}" '
                f'stroke="{color}" stroke-width="2" transform="rotate({rot} {tx} {ty})"/>'
            )
        elif shape == "triangle":
            pts = f"{tx},{ty-10} {tx-9},{ty+8} {tx+9},{ty+8}"
            elems.append(
                f'<polygon points="{pts}" fill="{fill_attr}" stroke="{color}" stroke-width="2" '
                f'transform="rotate({rot} {tx} {ty})"/>'
            )
        else:  # diamond
            pts = f"{tx},{ty-10} {tx+9},{ty} {tx},{ty+10} {tx-9},{ty}"
            elems.append(
                f'<polygon points="{pts}" fill="{fill_attr}" stroke="{color}" stroke-width="2" '
                f'transform="rotate({rot} {tx} {ty})"/>'
            )
    return "".join(elems)


def _tile_svg(shape: str, count: int, fill: str, rot: int, color: str) -> str:
    inner = _render_cell_svg(shape, count, fill, rot, color, size=72)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 72 72" width="72" height="72">'
        '<rect x="1" y="1" width="70" height="70" rx="8" fill="#0f172a" stroke="#334155" stroke-width="1.5"/>'
        f"{inner}</svg>"
    )


def _gen_matrix_reasoning(seed: int, target_b: float) -> GeneratedItem:
    rng = random.Random(seed ^ 0xA11CE)
    # 5 difficulty tiers spanning b in [-2.5, +2.5]; discrimination_a kept at 1.35 (premissa)
    if target_b < -1.4:
        n_rules, base_b = 1, -2.15
    elif target_b < -0.4:
        n_rules, base_b = 1, -1.05
    elif target_b < 0.6:
        n_rules, base_b = 2, 0.05
    elif target_b < 1.5:
        n_rules, base_b = 3, 1.05
    else:
        n_rules, base_b = 4, 2.15

    shape_perm = list(_SHAPES)
    rng.shuffle(shape_perm)
    fill_perm = list(_FILLS)
    rng.shuffle(fill_perm)
    count_perm = [1, 2, 3]
    rng.shuffle(count_perm)
    rot_base = rng.choice([0, 45, 90, 180])
    color = rng.choice(_COLORS)

    grid_cells = []
    target_tuple = None
    for r in range(3):
        for c in range(3):
            sh = shape_perm[(r + c) % 3] if n_rules >= 1 else shape_perm[0]
            ct = count_perm[(c if n_rules >= 2 else 0)]
            fl = fill_perm[(r if n_rules >= 3 else 0)]
            rt = (rot_base + 45 * c + (90 * r if n_rules >= 4 else 0)) % 360 if n_rules >= 3 else rot_base
            if r == 2 and c == 2:
                target_tuple = (sh, ct, fl, rt)
            else:
                grid_cells.append((r, c, _render_cell_svg(sh, ct, fl, rt, color)))

    svg_parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 246 246" width="246" height="246">']
    svg_parts.append('<rect x="0" y="0" width="246" height="246" rx="12" fill="#020617" stroke="#1e293b"/>')
    for r, c, inner in grid_cells:
        x, y = 12 + c * 76, 12 + r * 76
        svg_parts.append(f'<g transform="translate({x},{y})"><rect width="70" height="70" rx="8" fill="#0f172a" stroke="#334155"/>{inner}</g>')
    # Missing cell (2, 2)
    svg_parts.append(
        '<g transform="translate(164,164)"><rect width="70" height="70" rx="8" fill="#1e293b" '
        'stroke="#38bdf8" stroke-dasharray="4 3"/><text x="35" y="43" text-anchor="middle" '
        'fill="#38bdf8" font-size="24" font-family="monospace">?</text></g></svg>'
    )

    sh_t, ct_t, fl_t, rt_t = target_tuple
    correct_svg = _tile_svg(sh_t, ct_t, fl_t, rt_t, color)

    # Build guaranteed distinct distractors
    candidates = []
    for sh in shape_perm[:3]:
        for ct in (1, 2, 3):
            for fl in fill_perm:
                if (sh, ct, fl, rt_t) != target_tuple:
                    candidates.append((sh, ct, fl, rt_t))
    rng.shuffle(candidates)
    distractors = [_tile_svg(s, c, f, r, color) for (s, c, f, r) in candidates[:6]]
    options, correct_idx = _shuffle_options(rng, correct_svg, distractors)

    return GeneratedItem(
        item_id=_make_item_id("matrix_reasoning", seed, target_b),
        domain="matrix_reasoning",
        difficulty_b=max(-2.5, min(2.5, base_b + rng.uniform(-0.28, 0.28))),
        discrimination_a=1.35,
        target_time_sec=45,
        seed=seed,
        generator_version=GENERATOR_VERSION,
        prompt_pt="Qual figura completa corretamente o padrão da matriz 3×3?",
        prompt_en="Which figure correctly completes the 3×3 matrix pattern?",
        options=options,
        correct_index=correct_idx,
        stimulus_svg="".join(svg_parts),
        options_are_svg=True,
        metadata={"rules": n_rules},
    )


# ---------------------------------------------------------------------------
# 2. Number Series
# ---------------------------------------------------------------------------
def _gen_number_series(seed: int, target_b: float) -> GeneratedItem:
    rng = random.Random(seed ^ 0xB22DF)
    if target_b < -1.4:
        mode, base_b = 0, -2.15
    elif target_b < -0.4:
        mode, base_b = 0, -1.05
    elif target_b < 0.6:
        mode, base_b = 1, 0.05
    elif target_b < 1.5:
        mode, base_b = 2, 1.05
    else:
        mode, base_b = 3, 2.15

    if mode == 0:
        start = rng.randint(2, 15 if base_b < -1.5 else 30)
        step = rng.randint(1, 5) if base_b < -1.5 else rng.randint(6, 19)
        seq = [start + i * step for i in range(6)]
        ans = seq[-1]
        shown = seq[:5]
        distractor_vals = [ans + step, ans - step, ans + 2, ans + step + 1]
    elif mode == 1:
        a = rng.randint(1, 15)
        d0 = rng.randint(2, 9)
        k = rng.randint(2, 6)
        seq = [a]
        for i in range(5):
            seq.append(seq[-1] + d0 + i * k)
        ans = seq[-1]
        shown = seq[:5]
        distractor_vals = [ans + k, ans - k, ans + d0, ans - 2]
    elif mode == 2:
        a = rng.randint(2, 9)
        b = rng.randint(3, 12)
        c_shift = rng.randint(1, 5)
        seq = [a, b]
        for _ in range(4):
            seq.append(seq[-1] + seq[-2] + c_shift)
        ans = seq[-1]
        shown = seq[:5]
        distractor_vals = [ans + c_shift + 1, ans - c_shift, ans + seq[3], ans - 3]
    else:
        a = rng.randint(2, 8)
        k = rng.randint(1, 6)
        seq = [a]
        for i in range(5):
            sign = 1 if i % 2 == 0 else -1
            seq.append(2 * seq[-1] + sign * k)
        ans = seq[-1]
        shown = seq[:5]
        distractor_vals = [ans + k, ans - k, 2 * seq[-2] + k, ans + 4]

    # Ensure at least 3 unique distractors distinct from ans
    unique_d: list[int] = []
    for v in distractor_vals + [ans + 1, ans - 1, ans + 3, ans - 3, ans + 5, ans - 5]:
        if v != ans and v not in unique_d:
            unique_d.append(v)
        if len(unique_d) == 3:
            break

    seq_str = ", ".join(str(x) for x in shown) + ", ?"
    options, correct_idx = _shuffle_options(rng, str(ans), [str(v) for v in unique_d])

    return GeneratedItem(
        item_id=_make_item_id("number_series", seed, target_b),
        domain="number_series",
        difficulty_b=max(-2.5, min(2.5, base_b + rng.uniform(-0.28, 0.28))),
        discrimination_a=1.25,
        target_time_sec=40,
        seed=seed,
        generator_version=GENERATOR_VERSION,
        prompt_pt=f"Qual número completa a sequência lógica: {seq_str}",
        prompt_en=f"Which number completes the logical sequence: {seq_str}",
        stimulus_text=seq_str,
        options=options,
        correct_index=correct_idx,
        metadata={"mode": mode},
    )


# ---------------------------------------------------------------------------
# 3. Verbal Analogies (Bilingual PT/EN, >2,000 combinations)
# ---------------------------------------------------------------------------
_ANALOGY_RELATIONS: List[Tuple[str, List[Tuple[str, str, str, str]]]] = [
    ("antonym", [
        ("quente", "frio", "hot", "cold"),
        ("claro", "escuro", "light", "dark"),
        ("rápido", "lento", "fast", "slow"),
        ("forte", "fraco", "strong", "weak"),
        ("alto", "baixo", "tall", "short"),
        ("cheio", "vazio", "full", "empty"),
        ("novo", "antigo", "new", "old"),
        ("duro", "macio", "hard", "soft"),
        ("fácil", "difícil", "easy", "difficult"),
        ("aberto", "fechado", "open", "closed"),
    ]),
    ("tool_function", [
        ("bússola", "navegação", "compass", "navigation"),
        ("termômetro", "temperatura", "thermometer", "temperature"),
        ("microscópio", "ampliação", "microscope", "magnification"),
        ("bisturi", "incisão", "scalpel", "incision"),
        ("leme", "direção", "rudder", "steering"),
        ("âncora", "fixação", "anchor", "mooring"),
        ("barômetro", "pressão", "barometer", "pressure"),
        ("telescópio", "astronomia", "telescope", "astronomy"),
        ("osciloscópio", "sinal", "oscilloscope", "signal"),
        ("criptografia", "sigilo", "cryptography", "confidentiality"),
    ]),
    ("part_whole", [
        ("página", "livro", "page", "book"),
        ("átomo", "molécula", "atom", "molecule"),
        ("pixel", "imagem", "pixel", "image"),
        ("nota", "melodia", "note", "melody"),
        ("engrenagem", "relógio", "gear", "clock"),
        ("bloco", "blockchain", "block", "blockchain"),
        ("célula", "tecido", "cell", "tissue"),
        ("verso", "poema", "verse", "poem"),
        ("tecla", "teclado", "key", "keyboard"),
        ("vértice", "grafo", "vertex", "graph"),
    ]),
    ("cause_effect", [
        ("faísca", "incêndio", "spark", "fire"),
        ("seca", "escassez", "drought", "scarcity"),
        ("treino", "maestria", "practice", "mastery"),
        ("atrito", "calor", "friction", "heat"),
        ("inflação", "desvalorização", "inflation", "devaluation"),
        ("latência", "atraso", "latency", "delay"),
        ("redundância", "resiliência", "redundancy", "resilience"),
        ("auditoria", "conformidade", "audit", "compliance"),
        ("criptoanálise", "vulnerabilidade", "cryptanalysis", "vulnerability"),
        ("calibração", "precisão", "calibration", "accuracy"),
    ]),
]


def _gen_verbal_analogies(seed: int, target_b: float) -> GeneratedItem:
    rng = random.Random(seed ^ 0xC33E1)
    if target_b < -1.4:
        rel_idx, base_b = 0, -2.10
    elif target_b < -0.4:
        rel_idx, base_b = 2, -1.00
    elif target_b < 0.7:
        rel_idx, base_b = 1, 0.15
    elif target_b < 1.5:
        rel_idx, base_b = 3, 1.05
    else:
        rel_idx, base_b = 3, 2.10
    rel_name, pairs = _ANALOGY_RELATIONS[rel_idx]
    if base_b >= 2.0:
        p1, p2 = rng.sample(pairs[4:], 2)
    elif base_b <= -2.0:
        p1, p2 = rng.sample(pairs[:6], 2)
    else:
        p1, p2 = rng.sample(pairs, 2)

    # Bilingual formatted option "PT / EN" so both languages work cleanly
    a_pt, b_pt, a_en, b_en = p1
    c_pt, d_pt, c_en, d_en = p2
    correct = f"{d_pt} ({d_en})"

    other_pairs = [p for rname, plist in _ANALOGY_RELATIONS for p in plist if p != p2 and p != p1]
    rng.shuffle(other_pairs)
    distractors = [f"{p[1]} ({p[3]})" for p in other_pairs[:5]]
    options, correct_idx = _shuffle_options(rng, correct, distractors)

    prompt_pt = f"Complete a analogia: {a_pt} está para {b_pt} assim como {c_pt} está para ___"
    prompt_en = f"Complete the analogy: {a_en} is to {b_en} as {c_en} is to ___"

    return GeneratedItem(
        item_id=_make_item_id("verbal_analogies", seed, target_b),
        domain="verbal_analogies",
        difficulty_b=max(-2.5, min(2.5, base_b + rng.uniform(-0.28, 0.28))),
        discrimination_a=1.15,
        target_time_sec=35,
        seed=seed,
        generator_version=GENERATOR_VERSION,
        prompt_pt=prompt_pt,
        prompt_en=prompt_en,
        options=options,
        correct_index=correct_idx,
        metadata={"relation": rel_name},
    )


# ---------------------------------------------------------------------------
# 4. Spatial Rotation (Procedural Asymmetric Polyomino SVG)
# ---------------------------------------------------------------------------
_POLYOMINOES = [
    [(0, 0), (0, 1), (0, 2), (1, 2)],         # L-shape
    [(1, 0), (1, 1), (0, 1), (0, 2)],         # S-shape
    [(0, 0), (1, 0), (1, 1), (1, 2), (2, 1)], # F-like asymmetric
    [(0, 0), (0, 1), (1, 1), (2, 1), (2, 2)], # Z-extended
    [(0, 0), (1, 0), (0, 1), (0, 2), (1, 2)], # C-asymmetric with dot
]


def _rotate_cells(cells: List[Tuple[int, int]], steps_90: int) -> List[Tuple[int, int]]:
    pts = list(cells)
    for _ in range(steps_90 % 4):
        pts = [(y, -x) for (x, y) in pts]
    min_x = min(x for x, _ in pts)
    min_y = min(y for _, y in pts)
    return sorted((x - min_x, y - min_y) for x, y in pts)


def _mirror_cells(cells: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    pts = [(-x, y) for x, y in cells]
    min_x = min(x for x, _ in pts)
    min_y = min(y for _, y in pts)
    return sorted((x - min_x, y - min_y) for x, y in pts)


def _poly_svg(cells: List[Tuple[int, int]], accent: str) -> str:
    rects = []
    for x, y in cells:
        rx, ry = 12 + x * 16, 12 + y * 16
        fill = "#f59e0b" if (x, y) == cells[0] else accent
        rects.append(f'<rect x="{rx}" y="{ry}" width="14" height="14" rx="3" fill="{fill}" stroke="#0f172a"/>')
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 76 76" width="76" height="76">'
        '<rect x="1" y="1" width="74" height="74" rx="8" fill="#0f172a" stroke="#334155"/>'
        f'{"".join(rects)}</svg>'
    )


def _gen_spatial_rotation(seed: int, target_b: float) -> GeneratedItem:
    rng = random.Random(seed ^ 0xD44F2)
    if target_b < -1.4:
        base = _POLYOMINOES[0]
        rot_steps, base_b = 1, -2.10
    elif target_b < -0.4:
        base = rng.choice(_POLYOMINOES[:2])
        rot_steps, base_b = rng.choice([1, 3]), -1.00
    elif target_b < 0.6:
        base = rng.choice(_POLYOMINOES[1:4])
        rot_steps, base_b = rng.choice([1, 2, 3]), 0.05
    elif target_b < 1.5:
        base = rng.choice(_POLYOMINOES[2:])
        rot_steps, base_b = rng.choice([2, 3]), 1.05
    else:
        base = rng.choice(_POLYOMINOES[2:])
        rot_steps, base_b = 2, 2.10
    deg = rot_steps * 90
    accent = rng.choice(["#38bdf8", "#a78bfa", "#34d399"])

    stim_svg = _poly_svg(_rotate_cells(base, 0), accent)
    true_rot = _rotate_cells(base, rot_steps)
    correct_svg = _poly_svg(true_rot, accent)

    mirrored = _mirror_cells(base)
    distractor_shapes = [
        _rotate_cells(mirrored, r) for r in (0, 1, 2, 3)
    ] + [
        _rotate_cells(base, (rot_steps + 1) % 4),
    ]
    distractors = []
    for ds in distractor_shapes:
        if ds != true_rot:
            distractors.append(_poly_svg(ds, accent))

    options, correct_idx = _shuffle_options(rng, correct_svg, distractors)

    return GeneratedItem(
        item_id=_make_item_id("spatial_rotation", seed, target_b),
        domain="spatial_rotation",
        difficulty_b=max(-2.5, min(2.5, base_b + rng.uniform(-0.28, 0.28))),
        discrimination_a=1.20,
        target_time_sec=40,
        seed=seed,
        generator_version=GENERATOR_VERSION,
        prompt_pt=f"Qual figura representa a forma abaixo rotacionada em {deg}° no sentido horário (sem espelhamento)?",
        prompt_en=f"Which figure represents the shape below rotated {deg}° clockwise (without mirroring)?",
        stimulus_svg=stim_svg,
        options=options,
        correct_index=correct_idx,
        options_are_svg=True,
        metadata={"degrees": deg},
    )


# ---------------------------------------------------------------------------
# 5. Working Memory (Digit Span / Reverse / 2-Back)
# ---------------------------------------------------------------------------
def _gen_working_memory(seed: int, target_b: float) -> GeneratedItem:
    rng = random.Random(seed ^ 0xE5503)
    if target_b < -1.4:
        length, base_b = 4, -2.15
    elif target_b < -0.4:
        length, base_b = 5, -1.05
    elif target_b < 0.6:
        length, base_b = 6, 0.05
    elif target_b < 1.5:
        length, base_b = 7, 1.05
    else:
        length, base_b = 8, 2.15
    digits = [str(rng.randint(1, 9)) for _ in range(length)]
    task_kind = rng.choice(["reverse", "2back_sum"])

    if task_kind == "reverse":
        ans = "".join(reversed(digits))
        d1 = "".join(digits)
        d2 = "".join(reversed(digits[:-1])) + digits[-1]
        d3 = ans[:-2] + ans[-1] + ans[-2]
        d4 = ans[1:] + ans[0]
        stim = " ".join(digits)
        prompt_pt = f"Observe a sequência ({stim}) e escolha-a exatamente na ordem INVERSA:"
        prompt_en = f"Observe the sequence ({stim}) and select it in exact REVERSE order:"
        raw_d = [d1, d2, d3, d4]
        distractors = []
        for cand in raw_d:
            if cand != ans and cand not in distractors:
                distractors.append(cand)
        # Fallback: mutate a digit deterministically until 3 unique distractors exist
        pos = 0
        while len(distractors) < 3:
            mutated = list(ans)
            mutated[pos % len(mutated)] = str((int(mutated[pos % len(mutated)]) % 9) + 1)
            cand = "".join(mutated)
            if cand != ans and cand not in distractors:
                distractors.append(cand)
            pos += 1
    else:
        idx_target = length - 1
        val = int(digits[idx_target]) + int(digits[idx_target - 2])
        ans = str(val)
        stim = " ".join(digits)
        prompt_pt = f"Na sequência ({stim}), qual é a soma do último dígito com o dígito 2 posições antes dele (2-back)?"
        prompt_en = f"In sequence ({stim}), what is the sum of the last digit and the digit 2 positions before it (2-back)?"
        distractors = [
            str(int(digits[idx_target]) + int(digits[idx_target - 1])),
            str(val + 1),
            str(max(1, val - 1)),
            str(val + 2),
        ]

    unique_d: list[str] = []
    for d in distractors:
        if d != ans and d not in unique_d:
            unique_d.append(d)
    k_fallback = 1
    while len(unique_d) < 3:
        if "/" in ans:
            num_s, den_s = ans.split("/", 1)
            cand = f"{int(num_s) + k_fallback}/{int(den_s) + k_fallback + 1}"
        elif ans.startswith("$"):
            cand = f"${int(ans[1:]) + k_fallback * 3}"
        else:
            cand = f"{int(ans) + k_fallback * 2}"
        if cand != ans and cand not in unique_d:
            unique_d.append(cand)
        k_fallback += 1

    options, correct_idx = _shuffle_options(rng, ans, unique_d)
    return GeneratedItem(
        item_id=_make_item_id("working_memory", seed, target_b),
        domain="working_memory",
        difficulty_b=max(-2.5, min(2.5, base_b + rng.uniform(-0.28, 0.28))),
        discrimination_a=1.10,
        target_time_sec=35,
        seed=seed,
        generator_version=GENERATOR_VERSION,
        prompt_pt=prompt_pt,
        prompt_en=prompt_en,
        stimulus_text=stim,
        options=options,
        correct_index=correct_idx,
        metadata={"length": length, "kind": task_kind},
    )


# ---------------------------------------------------------------------------
# 6. Deductive Logic (Code-Verified Unique-Solution Ordering Puzzle)
# ---------------------------------------------------------------------------
def _gen_deductive_logic(seed: int, target_b: float) -> GeneratedItem:
    rng = random.Random(seed ^ 0xF6614)
    if target_b < -1.3:
        entities, base_b = ["Alfa", "Beta", "Gama"], -2.05
    elif target_b < -0.3:
        entities, base_b = ["Alfa", "Beta", "Gama", "Delta"], -0.95
    elif target_b < 0.7:
        entities, base_b = ["Alfa", "Beta", "Gama", "Delta"], 0.15
    elif target_b < 1.5:
        entities, base_b = ["Alfa", "Beta", "Gama", "Delta", "Épsilon"], 1.15
    else:
        entities, base_b = ["Alfa", "Beta", "Gama", "Delta", "Épsilon"], 2.15
    last_idx = len(entities) - 1
    true_order = list(entities)
    rng.shuffle(true_order)
    pos = {name: idx for idx, name in enumerate(true_order)}

    # Build minimal clues that uniquely determine `true_order`
    all_perms = list(itertools.permutations(entities))
    clues_pt: List[str] = []
    clues_en: List[str] = []
    candidate_clues: List[Tuple[str, str, Any]] = []

    for a, b in itertools.combinations(entities, 2):
        if pos[a] < pos[b]:
            candidate_clues.append((
                f"{a} vem antes de {b}",
                f"{a} comes before {b}",
                lambda p, x=a, y=b: p.index(x) < p.index(y),
            ))
        else:
            candidate_clues.append((
                f"{b} vem antes de {a}",
                f"{b} comes before {a}",
                lambda p, x=b, y=a: p.index(x) < p.index(y),
            ))

    for name in entities:
        p_idx = pos[name]
        if p_idx == 0:
            candidate_clues.append((f"{name} está na 1ª posição", f"{name} is in 1st position", lambda p, n=name: p[0] == n))
        elif p_idx == last_idx:
            candidate_clues.append((f"{name} está na última posição", f"{name} is in last position", lambda p, n=name, li=last_idx: p[li] == n))
        else:
            candidate_clues.append((f"{name} não está nas pontas", f"{name} is not at either end", lambda p, n=name, li=last_idx: 0 < p.index(n) < li))

    rng.shuffle(candidate_clues)
    active_preds = []
    remaining = list(all_perms)
    for pt_txt, en_txt, pred in candidate_clues:
        filtered = [perm for perm in remaining if pred(perm)]
        if len(filtered) < len(remaining):
            clues_pt.append(pt_txt)
            clues_en.append(en_txt)
            active_preds.append(pred)
            remaining = filtered
        if len(remaining) == 1:
            break

    # Safety: ensure unique solution
    assert len(remaining) == 1 and list(remaining[0]) == true_order
    ans = " > ".join(true_order)

    wrong_perms = [p for p in all_perms if list(p) != true_order]
    rng.shuffle(wrong_perms)
    distractors = [" > ".join(p) for p in wrong_perms[:5]]
    unique_d: list[str] = []
    for d in distractors:
        if d != ans and d not in unique_d:
            unique_d.append(d)
    k_fallback = 1
    while len(unique_d) < 3:
        if "/" in ans:
            num_s, den_s = ans.split("/", 1)
            cand = f"{int(num_s) + k_fallback}/{int(den_s) + k_fallback + 1}"
        elif ans.startswith("$"):
            cand = f"${int(ans[1:]) + k_fallback * 3}"
        else:
            cand = f"{int(ans) + k_fallback * 2}"
        if cand != ans and cand not in unique_d:
            unique_d.append(cand)
        k_fallback += 1

    options, correct_idx = _shuffle_options(rng, ans, unique_d)

    return GeneratedItem(
        item_id=_make_item_id("deductive_logic", seed, target_b),
        domain="deductive_logic",
        difficulty_b=max(-2.5, min(2.5, base_b + rng.uniform(-0.28, 0.28))),
        discrimination_a=1.30,
        target_time_sec=55,
        seed=seed,
        generator_version=GENERATOR_VERSION,
        prompt_pt="Considere as regras: " + "; ".join(clues_pt) + ". Qual é a única ordem válida (1º > 4º)?",
        prompt_en="Given the rules: " + "; ".join(clues_en) + ". What is the unique valid order (1st > 4th)?",
        options=options,
        correct_index=correct_idx,
        metadata={"clue_count": len(clues_pt)},
    )


# ---------------------------------------------------------------------------
# 7. Quantitative Reasoning (Exact Fraction/Integer Math)
# ---------------------------------------------------------------------------
def _gen_quantitative_reasoning(seed: int, target_b: float) -> GeneratedItem:
    rng = random.Random(seed ^ 0x97725)
    if target_b < -1.3:
        kind, base_b = "margin", -2.10
    elif target_b < -0.3:
        kind, base_b = rng.choice(["margin", "rate"]), -0.95
    elif target_b < 0.7:
        kind, base_b = rng.choice(["rate", "probability"]), 0.15
    elif target_b < 1.5:
        kind, base_b = "probability", 1.10
    else:
        kind, base_b = "compound", 2.15

    if kind == "margin":
        cost = rng.choice([20, 25, 40, 50, 80, 100, 120, 150, 200])
        pct = rng.choice([10, 15, 20, 25, 30, 40, 50])
        price = Fraction(cost * (100 + pct), 100)
        ans_val = int(price) if price.denominator == 1 else float(price)
        ans = f"${ans_val}"
        distractors = [
            f"${cost + pct}",
            f"${int(cost * (100 - pct) / 100)}",
            f"${int(ans_val) + 10}",
            f"${max(1, int(ans_val) - 5)}",
        ]
        prompt_pt = f"Um serviço tem custo base de ${cost} e margem de {pct}% sobre o custo. Qual é o preço final?"
        prompt_en = f"A service has a base cost of ${cost} and a {pct}% markup over cost. What is the final price?"
    elif kind == "rate":
        workers = rng.randint(2, 6)
        hours = rng.randint(2, 8)
        tasks = workers * hours * rng.randint(2, 5)
        per_worker_hour = tasks // (workers * hours)
        new_workers = workers + rng.randint(1, 3)
        new_hours = rng.randint(2, 5)
        ans_num = per_worker_hour * new_workers * new_hours
        ans = f"{ans_num}"
        distractors = [
            f"{ans_num + per_worker_hour}",
            f"{max(1, ans_num - per_worker_hour)}",
            f"{tasks}",
            f"{ans_num + new_workers}",
        ]
        prompt_pt = (
            f"Se {workers} nós processam {tasks} tarefas em {hours} horas no mesmo ritmo, "
            f"quantas tarefas {new_workers} nós processam em {new_hours} horas?"
        )
        prompt_en = (
            f"If {workers} nodes process {tasks} tasks in {hours} hours at the same rate, "
            f"how many tasks do {new_workers} nodes process in {new_hours} hours?"
        )
    elif kind == "compound":
        base_val = rng.choice([100, 120, 150, 200, 250, 300])
        up_pct = rng.choice([10, 20, 25, 30, 40])
        down_pct = rng.choice([10, 15, 20, 25])
        final_frac = Fraction(base_val * (100 + up_pct) * (100 - down_pct), 10000)
        ans_val = int(final_frac) if final_frac.denominator == 1 else round(float(final_frac), 2)
        ans = f"${ans_val}"
        distractors = [
            f"${base_val + int(base_val * (up_pct - down_pct) / 100)}",
            f"${int(ans_val) + 6}",
            f"${max(1, int(ans_val) - 6)}",
            f"${base_val}",
        ]
        prompt_pt = (
            f"Um ativo vale ${base_val}, sobe {up_pct}% e em seguida cai {down_pct}%. "
            "Qual é o valor final?"
        )
        prompt_en = (
            f"An asset worth ${base_val} rises {up_pct}% and then drops {down_pct}%. "
            "What is the final value?"
        )
    else:
        red = rng.randint(2, 6)
        blue = rng.randint(3, 8)
        green = rng.randint(1, 5)
        total = red + blue + green
        frac = Fraction(blue, total)
        ans = f"{frac.numerator}/{frac.denominator}"
        distractors = [
            f"{red}/{total}",
            f"{green}/{total}",
            f"{blue}/{total + 1}",
            f"{blue + 1}/{total}",
        ]
        prompt_pt = (
            f"Uma urna tem {red} esferas vermelhas, {blue} azuis e {green} verdes. "
            "Ao sortear uma ao acaso, qual a probabilidade simplificada de ser azul?"
        )
        prompt_en = (
            f"An urn has {red} red, {blue} blue, and {green} green spheres. "
            "Drawing one at random, what is the simplified probability of drawing blue?"
        )

    unique_d: list[str] = []
    for d in distractors:
        if d != ans and d not in unique_d:
            unique_d.append(d)
    k_fallback = 1
    while len(unique_d) < 3:
        if "/" in ans:
            num_s, den_s = ans.split("/", 1)
            cand = f"{int(num_s) + k_fallback}/{int(den_s) + k_fallback + 1}"
        elif ans.startswith("$"):
            cand = f"${int(ans[1:]) + k_fallback * 3}"
        else:
            cand = f"{int(ans) + k_fallback * 2}"
        if cand != ans and cand not in unique_d:
            unique_d.append(cand)
        k_fallback += 1

    options, correct_idx = _shuffle_options(rng, ans, unique_d)
    return GeneratedItem(
        item_id=_make_item_id("quantitative_reasoning", seed, target_b),
        domain="quantitative_reasoning",
        difficulty_b=max(-2.5, min(2.5, base_b + rng.uniform(-0.28, 0.28))),
        discrimination_a=1.25,
        target_time_sec=45,
        seed=seed,
        generator_version=GENERATOR_VERSION,
        prompt_pt=prompt_pt,
        prompt_en=prompt_en,
        options=options,
        correct_index=correct_idx,
        metadata={"kind": kind},
    )


_GENERATORS = {
    "matrix_reasoning": _gen_matrix_reasoning,
    "number_series": _gen_number_series,
    "verbal_analogies": _gen_verbal_analogies,
    "spatial_rotation": _gen_spatial_rotation,
    "working_memory": _gen_working_memory,
    "deductive_logic": _gen_deductive_logic,
    "quantitative_reasoning": _gen_quantitative_reasoning,
}


def generate_item(domain: str, seed: int, target_difficulty: float = 0.0) -> GeneratedItem:
    if domain not in _GENERATORS:
        raise ValueError(f"Unknown cognitive domain: {domain}")
    return _GENERATORS[domain](seed, target_difficulty)

