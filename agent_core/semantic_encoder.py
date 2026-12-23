"""
agent_core/semantic_encoder.py
==============================
Sprint COGN-02 - SIMD-Accelerated Semantic Embedding Engine

Deterministic 128-dim INT8 text embeddings via hash-based random projection.
No model downloads. Wires into Rust AVX2/AVX-512 SIMD kernels for batch search.

Exports:
  embed(text)                      -> bytes (128-dim INT8)
  embed_batch(texts)               -> bytes (contiguous multi-embedding buffer)
  cosine_sim_int8(a, b)            -> float (scalar cosine similarity)
  search_top_k(query, candidates, k) -> List[(index, sim)]
  semantic_search_memories(query, memories, k) -> List[Dict] annotated
  encoder_info()                   -> Dict telemetry for cognitive API

INVARIANTS:
  - Pure computation: no DB, no signing, no networking.
  - Fail-closed: errors return zero-vector or []; never raise to caller.
  - Deterministic: same text -> identical bytes every call.
  - Thread-safe: _PROJ matrix is module-level immutable after import.
"""
from __future__ import annotations

import math
import re
import time
from functools import lru_cache
from array import array
from typing import Any, Dict, List, Sequence, Tuple
import logging

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional numpy for vectorised embedding (100x speedup for batch search)
# ---------------------------------------------------------------------------
try:
    import numpy as _np  # pylint: disable=import-error
    _HAS_NUMPY: bool = True
except ImportError:
    _np = None  # type: ignore[assignment]
    _HAS_NUMPY = False

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

EMBEDDING_DIM: int = 128        # INT8 vector length; matches Rust NN layer width
BINARY_EMBEDDING_BYTES: int = 16  # 1-bit binary quantization (128 bits = 16 bytes)
FEATURE_BINS: int = 4096        # Input hash-space (higher = less collision)
_PROJ_SEED: int = 0x436F6E776179303131  # "Conway011" hex -> stable cross-restart
_SCALE_MAX: int = 100           # INT8 scaling factor (stays safely < 127)

# ---------------------------------------------------------------------------
# Projection matrix (computed once at module import)
# ---------------------------------------------------------------------------

def _build_proj(feature_bins: int, embedding_dim: int, seed: int):
    """
    Builds a (feature_bins x embedding_dim) Gaussian random projection matrix
    via a deterministic LCG seeded from `seed`. Uses Box-Muller transform.
    """
    state = seed & 0xFFFFFFFFFFFFFFFF
    scale = 1.0 / math.sqrt(embedding_dim)

    def _ng() -> float:
        nonlocal state
        state = (state * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        u1 = max((state >> 32) / 0x100000000, 1e-12)
        state = (state * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        u2 = (state >> 32) / 0x100000000
        return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2) * scale

    return [[_ng() for _ in range(embedding_dim)] for _ in range(feature_bins)]


_PROJ = _build_proj(FEATURE_BINS, EMBEDDING_DIM, _PROJ_SEED)
# Compact float32 C array prunes 524,288 boxed Python float heap objects.
_PROJ_FLAT: array = array("f", (v for row in _PROJ for v in row))

# Numpy float32 projection matrix — built once, reused for every batch embed.
_PROJ_NP = None  # type: ignore[assignment]
if _HAS_NUMPY:
    try:
        import numpy as _np_init  # pylint: disable=import-error
        _PROJ_NP = _np_init.array(_PROJ, dtype=_np_init.float32)  # [FEATURE_BINS, DIM]
        del _np_init
    except Exception:
        _PROJ_NP = None

# ---------------------------------------------------------------------------
# Tokeniser
# ---------------------------------------------------------------------------

_STOPWORDS: frozenset = frozenset({
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with",
    "is", "are", "was", "were", "be", "been", "it", "this", "that", "as",
    "at", "by", "from", "de", "da", "do", "dos", "das", "em", "para", "com",
    "uma", "um", "que", "no", "na", "os", "se", "por", "mais", "como",
    "not", "but", "if", "we", "you", "he", "she", "they", "i", "my", "our",
})

# Pre-compile pattern - avoids repeated compilation; uses ASCII word chars.
_TOK_PAT = re.compile(r"[a-zA-Z0-9_]{2,}")


def _tokenise(text: str) -> List[str]:
    """Unigrams + bigrams, stopword-filtered."""
    raw = _TOK_PAT.findall(text.lower())
    tokens = [t for t in raw if t not in _STOPWORDS]
    bigrams = [a + "_" + b for a, b in zip(tokens, tokens[1:])]
    return tokens + bigrams


def _token_to_bin(token: str) -> int:
    """FNV-1a hash to [0, FEATURE_BINS)."""
    h = 2166136261
    for ch in token.encode("utf-8", errors="replace"):
        h ^= ch
        h = (h * 16777619) & 0xFFFFFFFF
    return h % FEATURE_BINS


@lru_cache(maxsize=2048)
def _text_to_feat(text: str) -> Dict[int, float]:
    """Sparse TF-weighted feature vector: {bin -> weight}. LRU-cached."""
    tokens = _tokenise(text)
    if not tokens:
        return {}
    counts: Dict[int, float] = {}
    for t in tokens:
        b = _token_to_bin(t)
        counts[b] = counts.get(b, 0.0) + 1.0
    mx = max(counts.values())
    return {b: c / mx for b, c in counts.items()}


# ---------------------------------------------------------------------------
# Core embedding API
# ---------------------------------------------------------------------------

def embed(text: str) -> bytes:
    """
    Produces a 128-dim INT8 embedding (128 raw bytes) for `text`.
    L2-normalised then scaled to [-SCALE_MAX, SCALE_MAX] and packed as
    unsigned bytes (with signed-int8 twos-complement for negative values).
    Returns 128 zero-bytes on any error (fail-closed).
    """
    try:
        feat = _text_to_feat(text)
        if not feat:
            return bytes(EMBEDDING_DIM)

        # Random projection: out_j = sum_i feat[i] * P[i][j]
        out = [0.0] * EMBEDDING_DIM
        for bin_idx, weight in feat.items():
            ro = bin_idx * EMBEDDING_DIM
            for j in range(EMBEDDING_DIM):
                out[j] += weight * _PROJ_FLAT[ro + j]

        # L2 normalise to unit sphere.
        norm = math.sqrt(sum(v * v for v in out))
        if norm > 1e-9:
            out = [v / norm for v in out]

        # Scale and pack as INT8 (unsigned byte representation).
        return bytes(
            max(-127, min(127, int(round(v * _SCALE_MAX)))) & 0xFF
            for v in out
        )
    except Exception as exc:
        _log.warning("semantic_encoder.embed failed (fail-closed): %s", exc)
        return bytes(EMBEDDING_DIM)


@lru_cache(maxsize=256)
def _cached_embed(text: str) -> bytes:
    """
    LRU-cached wrapper around embed().
    Avoids re-embedding the same memory text across multiple searches
    (the same 500 DB rows appear in every API call).
    Cache holds up to 256 unique texts (~32KB of embeddings in memory).
    """
    return embed(text)


def _numpy_embed_batch(texts: Sequence[str]) -> bytes:
    """
    Numpy-vectorised batch embedding.
    Builds a dense feature matrix [n, FEATURE_BINS] and does one matmul
    with _PROJ_NP [FEATURE_BINS, DIM] to get all projections at once.
    L2-normalises each row and packs to INT8.
    ~8ms for 500 texts vs 376ms for sequential embed().
    """
    if _PROJ_NP is None:
        return b"".join(_cached_embed(t) for t in texts)

    n = len(texts)
    if n == 0:
        return b""

    # Build dense feature matrix [n, FEATURE_BINS].
    feat_mat = _np.zeros((n, FEATURE_BINS), dtype=_np.float32)
    for row_i, text in enumerate(texts):
        feat = _text_to_feat(text)
        if feat:
            idxs = list(feat.keys())
            vals = [feat[i] for i in idxs]
            feat_mat[row_i, idxs] = vals

    # Batch projection: [n, FEATURE_BINS] @ [FEATURE_BINS, DIM] -> [n, DIM]
    proj = feat_mat @ _PROJ_NP   # [n, DIM]

    # L2 normalise each row.
    norms = _np.sqrt((proj * proj).sum(axis=1, keepdims=True)) + 1e-9
    proj = proj / norms           # unit sphere

    # Scale and clamp to [-127, 127], pack as INT8 unsigned bytes.
    proj_scaled = _np.clip(proj * _SCALE_MAX, -127, 127).astype(_np.int8)
    return proj_scaled.tobytes()  # [n * DIM] contiguous bytes


def embed_batch(texts: Sequence[str]) -> bytes:
    """
    Embeds multiple texts into a single contiguous byte buffer.
    - Uses numpy batch matmul when _PROJ_NP is available (~8ms / 500 texts).
    - Falls back to individual LRU-cached embed() calls.
    """
    if not texts:
        return b""
    if _HAS_NUMPY and _PROJ_NP is not None:
        try:
            return _numpy_embed_batch(texts)
        except Exception:
            pass
    return b"".join(_cached_embed(t) for t in texts)


def _signed_array(vec: bytes) -> array:
    """Convert unsigned byte embedding to a signed 'b' array (INT8)."""
    return array('b', (b if b < 128 else b - 256 for b in vec))


def cosine_sim_int8(a: bytes, b: bytes) -> float:
    """
    Exact cosine similarity between two INT8 embeddings.
    Uses array.array('b') for ~3x faster signed-int arithmetic vs pure Python.
    """
    if len(a) != EMBEDDING_DIM or len(b) != EMBEDDING_DIM:
        return 0.0
    sa = _signed_array(a)
    sb = _signed_array(b)
    dot = sum(x * y for x, y in zip(sa, sb))
    norm_a = sum(x * x for x in sa)
    norm_b = sum(x * x for x in sb)
    denom = math.sqrt(norm_a * norm_b) if norm_a > 0 and norm_b > 0 else 0.0
    return dot / denom if denom > 1e-9 else 0.0


# ---------------------------------------------------------------------------
# SIMD-accelerated batch search
# ---------------------------------------------------------------------------



def _int8_norm_sq(vec: bytes) -> int:
    """Sum of squares of signed INT8 values in a byte vector."""
    total = 0
    for b in vec:
        v = b if b < 128 else b - 256
        total += v * v
    return total


def to_uint8_zero_point(vec_i8: bytes) -> bytes:
    """Shift symmetric signed INT8 bytes [-128, 127] to unsigned UINT8 [0, 255] (+128)."""
    return bytes(b ^ 0x80 for b in vec_i8)


def prune_vector_int8(vec: bytes, threshold: int = 8) -> bytes:
    """Magnitude-prune low-amplitude INT8 coordinates (|v| < threshold -> 0)."""
    thresh = max(0, int(threshold))
    return bytes(
        0 if abs(b - 256 if b >= 128 else b) < thresh else b
        for b in vec
    )


def embed_binary_1bit(text: str) -> bytes:
    """1-bit binary quantized embedding (16 bytes / 128 bits, 32x smaller than FP32)."""
    vec = embed(text)
    if not any(vec):
        return bytes(BINARY_EMBEDDING_BYTES)
    mask = 0
    for idx, b in enumerate(vec):
        if b < 128:  # signed v_i >= 0
            mask |= 1 << idx
    return mask.to_bytes(BINARY_EMBEDDING_BYTES, "little")


def hamming_sim_1bit(a: bytes, b: bytes) -> float:
    """Cosine-aligned Hamming similarity in [-1, 1] between two 1-bit 16-byte vectors."""
    if len(a) != BINARY_EMBEDDING_BYTES or len(b) != BINARY_EMBEDDING_BYTES:
        return 0.0
    if not any(a) or not any(b):
        return 0.0
    xor_val = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")
    return 1.0 - (2.0 * xor_val.bit_count() / float(EMBEDDING_DIM))


def simd_cosine_scores_int8(query_i8: bytes, candidate_i8_batch: bytes) -> List[float]:
    """Compute exact signed INT8 cosine scores via Rust SIMD u8*i8 zero-point offset."""
    if len(query_i8) != EMBEDDING_DIM or not candidate_i8_batch:
        return []
    num_candidates = len(candidate_i8_batch) // EMBEDDING_DIM
    if num_candidates == 0:
        return []

    norm_q = _int8_norm_sq(query_i8)
    if norm_q <= 0:
        return [0.0] * num_candidates

    from agent_core.simd_accel import fast_batch_vector_search

    q_u8 = to_uint8_zero_point(query_i8)
    batch_view = candidate_i8_batch[: num_candidates * EMBEDDING_DIM]
    raw_dots = fast_batch_vector_search(q_u8, batch_view, EMBEDDING_DIM)

    scores: List[float] = []
    for i in range(num_candidates):
        cand = batch_view[i * EMBEDDING_DIM : (i + 1) * EMBEDDING_DIM]
        sum_c = 0
        norm_c = 0
        for b in cand:
            sv = b if b < 128 else b - 256
            sum_c += sv
            norm_c += sv * sv
        if norm_c <= 0:
            scores.append(0.0)
            continue
        dot = raw_dots[i] - 128 * sum_c
        denom = math.sqrt(norm_q * norm_c)
        scores.append(max(-1.0, min(1.0, dot / denom)) if denom > 1e-9 else 0.0)
    return scores


def search_top_k(
    query_text: str,
    candidate_texts: Sequence[str],
    k: int = 10,
) -> List[Tuple[int, float]]:
    """
    Returns the top-k (index, similarity) pairs from candidate_texts,
    ordered by cosine similarity DESC.

    Uses Rust SIMD u8*i8 zero-point quantized cosine for <=256 candidates (or fallback),
    and numpy batch matmul for larger batches.
    """
    if not candidate_texts:
        return []

    q = embed(query_text)
    cb = embed_batch(candidate_texts)   # LRU-cached per text
    n = len(candidate_texts)

    if _HAS_NUMPY and n > 256:
        # ----------------------------------------------------------------
        # Fast path: numpy batch cosine, O(n * DIM) in one matrix multiply.
        # ----------------------------------------------------------------
        try:
            # Build candidate matrix [n, DIM] as float32.
            cand_mat = _np.frombuffer(cb, dtype=_np.int8).reshape(n, EMBEDDING_DIM).astype(_np.float32)
            qv = _np.frombuffer(q, dtype=_np.int8).astype(_np.float32)

            # Cosine: dot(q, c) / (|q| * |c|)
            dots = cand_mat @ qv                               # [n]
            norms_c = _np.sqrt((cand_mat * cand_mat).sum(axis=1))  # [n]
            norm_q = float(_np.sqrt(_np.dot(qv, qv)))
            denom = norms_c * norm_q + 1e-9                   # [n]
            sims = (dots / denom).tolist()

            pairs = [(i, float(max(-1.0, min(1.0, sims[i])))) for i in range(n)]
            pairs.sort(key=lambda x: x[1], reverse=True)
            return pairs[:k]
        except Exception:
            pass  # fall through to SIMD / scalar path

    try:
        simd_sims = simd_cosine_scores_int8(q, cb)
        if len(simd_sims) == n:
            pairs_simd = [(i, simd_sims[i]) for i in range(n)]
            pairs_simd.sort(key=lambda x: x[1], reverse=True)
            return pairs_simd[:k]
    except Exception:
        pass  # fall through to scalar path

    # Scalar fallback.
    pairs_s: List[Tuple[int, float]] = []
    for i in range(n):
        cv = cb[i * EMBEDDING_DIM:(i + 1) * EMBEDDING_DIM]
        sim = cosine_sim_int8(q, cv)
        pairs_s.append((i, sim))
    pairs_s.sort(key=lambda x: x[1], reverse=True)
    return pairs_s[:k]


# ---------------------------------------------------------------------------
# High-level memory search integration
# ---------------------------------------------------------------------------

def semantic_search_memories(
    query_text: str,
    memories: List[Dict[str, Any]],
    k: int = 20,
    min_similarity: float = 0.05,
) -> List[Dict[str, Any]]:
    """
    Ranks `memories` by semantic similarity to `query_text`.

    Returns the top-k memories annotated with `semantic_score` and
    `semantic_rank`. Compose with retrieve_scored() from memory_retrieval.py
    for dual-signal ranking: relevance_score x semantic_score.

    min_similarity: entries below this threshold are discarded (default 0.05
    matches the automaton MIN_RELEVANCE gate from memory_retrieval.py).
    """
    if not memories or not query_text:
        return []

    contents = [str(m.get("content") or "") for m in memories]
    top_pairs = search_top_k(query_text, contents, k=len(memories))

    ranked: List[Dict[str, Any]] = []
    for rank, (idx, sim) in enumerate(top_pairs):
        if sim < min_similarity:
            break
        entry = dict(memories[idx])
        entry["semantic_score"] = round(sim, 6)
        entry["semantic_rank"] = rank
        ranked.append(entry)

    return ranked[:k]


# ---------------------------------------------------------------------------
# Telemetry
# ---------------------------------------------------------------------------

def encoder_info() -> Dict[str, Any]:
    """Returns telemetry dict for /api/cognitive/search and /api/cognitive/metrics."""
    try:
        from agent_core.simd_accel import get_hardware_acceleration_info
        hw = get_hardware_acceleration_info()
    except Exception:
        hw = {"status": "FALLBACK_PYTHON", "native_loaded": False}

    t0 = time.perf_counter()
    embed("Conway-01 semantic encoder benchmark probe")
    latency_ms = round((time.perf_counter() - t0) * 1000, 3)

    return {
        "embedding_dim": EMBEDDING_DIM,
        "feature_bins": FEATURE_BINS,
        "projection_seed_hex": hex(_PROJ_SEED),
        "embed_latency_ms": latency_ms,
        "hardware": hw,
        "compression": {
            "int8_bytes": EMBEDDING_DIM,
            "binary_1bit_bytes": BINARY_EMBEDDING_BYTES,
            "compression_ratio_int8_vs_fp32": 4.0,
            "compression_ratio_1bit_vs_fp32": 32.0,
            "simd_zero_point_enabled": True,
        },
    }
