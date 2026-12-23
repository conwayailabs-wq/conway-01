"""Conway-01 Native SIMD Hardware Acceleration Bridge.

Provides hardware-accelerated vector dot-product, batch embedding search,
and 128-neuron forward-pass inference via compiled Rust AVX-512/AVX2 kernels.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import List, Tuple, Union

# Try to find the compiled release cdylib
_REPO_ROOT = Path(__file__).resolve().parent.parent
_DLL_CANDIDATES = [
    _REPO_ROOT / "native" / "conway_simd_accel" / "target" / "release" / "conway_simd_accel.dll",
    _REPO_ROOT / "native" / "conway_simd_accel" / "target" / "release" / "libconway_simd_accel.so",
    _REPO_ROOT / "native" / "conway_simd_accel" / "target" / "release" / "libconway_simd_accel.dylib",
]

_NATIVE_LIB = None
_LOADED_LIB_PATH: str | None = None
_TIER_NAMES = {
    3: "AVX-512 VNNI (Hardware Quantized Neural Accelerator)",
    2: "AVX2 / FMA (256-bit Vector Extension)",
    1: "SSE4.2 (128-bit Vector Extension)",
    0: "Portable Scalar Fallback",
}

for candidate in _DLL_CANDIDATES:
    if candidate.is_file():
        try:
            _NATIVE_LIB = ctypes.CDLL(str(candidate))
            _LOADED_LIB_PATH = str(candidate)
            break
        except Exception:
            _NATIVE_LIB = None
            _LOADED_LIB_PATH = None

if _NATIVE_LIB is not None:
    # Setup C-function prototypes
    _NATIVE_LIB.conway_simd_tier.restype = ctypes.c_int32
    _NATIVE_LIB.conway_simd_tier.argtypes = []

    _NATIVE_LIB.conway_simd_dot_product_i8.restype = ctypes.c_int32
    _NATIVE_LIB.conway_simd_dot_product_i8.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]

    _NATIVE_LIB.conway_simd_batch_vector_search.restype = None
    _NATIVE_LIB.conway_simd_batch_vector_search.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_int32),
    ]

    _NATIVE_LIB.conway_nn_layer128_forward.restype = None
    _NATIVE_LIB.conway_nn_layer128_forward.argtypes = [
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_int32),
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_int32),
    ]

    if hasattr(_NATIVE_LIB, "conway_pq_available"):
        _NATIVE_LIB.conway_pq_available.restype = ctypes.c_int32
        _NATIVE_LIB.conway_pq_available.argtypes = []

        _u8_ptr = ctypes.POINTER(ctypes.c_uint8)
        _NATIVE_LIB.conway_pq_mldsa65_keypair.restype = ctypes.c_int32
        _NATIVE_LIB.conway_pq_mldsa65_keypair.argtypes = [_u8_ptr, _u8_ptr]

        _NATIVE_LIB.conway_pq_mldsa65_sign.restype = ctypes.c_int32
        _NATIVE_LIB.conway_pq_mldsa65_sign.argtypes = [_u8_ptr, _u8_ptr, ctypes.c_size_t, _u8_ptr]

        _NATIVE_LIB.conway_pq_mldsa65_verify.restype = ctypes.c_int32
        _NATIVE_LIB.conway_pq_mldsa65_verify.argtypes = [_u8_ptr, _u8_ptr, ctypes.c_size_t, _u8_ptr]

        _NATIVE_LIB.conway_pq_mlkem768_keypair.restype = ctypes.c_int32
        _NATIVE_LIB.conway_pq_mlkem768_keypair.argtypes = [_u8_ptr, _u8_ptr]

        _NATIVE_LIB.conway_pq_mlkem768_encaps.restype = ctypes.c_int32
        _NATIVE_LIB.conway_pq_mlkem768_encaps.argtypes = [_u8_ptr, _u8_ptr, _u8_ptr]

        _NATIVE_LIB.conway_pq_mlkem768_decaps.restype = ctypes.c_int32
        _NATIVE_LIB.conway_pq_mlkem768_decaps.argtypes = [_u8_ptr, _u8_ptr, _u8_ptr]


def get_hardware_acceleration_info() -> dict:
    """Returns detected hardware acceleration status and instruction set."""
    if _NATIVE_LIB is None:
        return {
            "status": "FALLBACK_PYTHON",
            "tier_id": 0,
            "instruction_set": "Pure Python Emulation",
            "native_loaded": False,
        }

    tier = _NATIVE_LIB.conway_simd_tier()
    return {
        "status": "HARDWARE_SIMD_ACTIVE",
        "tier_id": tier,
        "instruction_set": _TIER_NAMES.get(tier, "Unknown"),
        "native_loaded": True,
        "library_path": _LOADED_LIB_PATH or "",
    }


def fast_dot_product(vec_a: bytes, vec_b: bytes) -> int:
    """Computes dot-product of two byte sequences of equal length."""
    if len(vec_a) != len(vec_b):
        raise ValueError(f"Vector length mismatch: {len(vec_a)} != {len(vec_b)}")
    if len(vec_a) == 0:
        return 0

    if _NATIVE_LIB is not None:
        return int(_NATIVE_LIB.conway_simd_dot_product_i8(vec_a, vec_b, len(vec_a)))

    # Python fallback
    return sum(a * (b - 256 if b >= 128 else b) for a, b in zip(vec_a, vec_b))


def fast_batch_vector_search(query: bytes, candidate_bytes: bytes, dim: int) -> List[int]:
    """Scores a query vector of length `dim` against contiguous candidates."""
    if dim <= 0:
        raise ValueError(f"dim must be > 0, got {dim}")
    if len(query) != dim:
        raise ValueError(f"Query length mismatch: expected {dim}, got {len(query)}")
    if len(candidate_bytes) % dim != 0:
        raise ValueError(
            f"candidate_bytes length ({len(candidate_bytes)}) must be a multiple of dim ({dim})"
        )
    num_candidates = len(candidate_bytes) // dim
    if num_candidates == 0:
        return []

    if _NATIVE_LIB is not None:
        out_buf = (ctypes.c_int32 * num_candidates)()
        _NATIVE_LIB.conway_simd_batch_vector_search(
            query,
            candidate_bytes,
            dim,
            num_candidates,
            out_buf,
        )
        return list(out_buf)

    # Python fallback
    results = []
    for i in range(num_candidates):
        cand = candidate_bytes[i * dim : (i + 1) * dim]
        results.append(sum(a * (b - 256 if b >= 128 else b) for a, b in zip(query, cand)))
    return results


def fast_nn_128_inference(
    inputs: bytes,
    biases: List[int],
    weights: bytes,
) -> List[int]:
    """Performs 128-output quantized forward pass.

    inputs: dim bytes
    biases: 128 integers
    weights: dim * 128 bytes
    """
    dim = len(inputs)
    if len(biases) != 128:
        raise ValueError(f"Biases must have length 128, got {len(biases)}")
    if len(weights) != dim * 128:
        raise ValueError(f"Weights length must be {dim * 128}, got {len(weights)}")
    if dim == 0:
        return [int(b) for b in biases]

    if _NATIVE_LIB is not None:
        c_biases = (ctypes.c_int32 * 128)(*biases)
        out_buf = (ctypes.c_int32 * 128)()
        _NATIVE_LIB.conway_nn_layer128_forward(
            inputs,
            c_biases,
            weights,
            dim,
            out_buf,
        )
        return list(out_buf)

    # Python fallback
    out = []
    for o in range(128):
        acc = biases[o]
        for i in range(dim):
            w_val = weights[i * 128 + o]
            acc += inputs[i] * (w_val - 256 if w_val >= 128 else w_val)
        out.append(acc)
    return out


def distilled_policy_forward(
    query_i8: bytes,
    prototypes_i8: List[bytes],
    biases: List[int] | None = None,
) -> List[int]:
    """Run a distilled 128-neuron INT8 policy forward pass in Rust SIMD.

    Uses Zero-Point offset shift ``q_u8 = q_i8 + 128`` with exact bias correction
    ``-128 * sum(w_o)`` so ``conway_nn_layer128_forward`` produces exact signed
    ``INT8 x INT8`` activations for up to 128 distilled skill/tool prototypes.
    """
    dim = len(query_i8)
    if dim == 0:
        raise ValueError("query_i8 must not be empty")
    if not prototypes_i8:
        return []
    if len(prototypes_i8) > 128:
        raise ValueError(f"At most 128 prototypes supported, got {len(prototypes_i8)}")
    if biases is not None and len(biases) != len(prototypes_i8):
        raise ValueError(
            f"biases length ({len(biases)}) must match prototypes length ({len(prototypes_i8)})"
        )

    weights = bytearray(dim * 128)
    adj_biases = [0] * 128
    for o, proto in enumerate(prototypes_i8):
        if len(proto) != dim:
            raise ValueError(f"Prototype {o} length mismatch: expected {dim}, got {len(proto)}")
        sum_w = 0
        for i, wb in enumerate(proto):
            weights[i * 128 + o] = wb
            sum_w += wb - 256 if wb >= 128 else wb
        base_bias = int(biases[o]) if biases is not None else 0
        adj_biases[o] = base_bias - 128 * sum_w

    q_u8 = bytes(b ^ 0x80 for b in query_i8)
    raw_out = fast_nn_128_inference(q_u8, adj_biases, bytes(weights))
    return raw_out[: len(prototypes_i8)]


# ---------------------------------------------------------------------------
# Post-Quantum Cryptography Bridge (NIST FIPS 204 ML-DSA-65 & FIPS 203 ML-KEM-768)
# ---------------------------------------------------------------------------

MLDSA65_PK_BYTES = 1952
MLDSA65_SK_BYTES = 4032
MLDSA65_SIG_BYTES = 3309

MLKEM768_EK_BYTES = 1184
MLKEM768_DK_BYTES = 2400
MLKEM768_CT_BYTES = 1088
MLKEM768_SS_BYTES = 32


def has_native_pq() -> bool:
    """True when the compiled Rust library exposes FIPS 204/203 lattice symbols."""
    return bool(
        _NATIVE_LIB is not None
        and hasattr(_NATIVE_LIB, "conway_pq_available")
        and int(_NATIVE_LIB.conway_pq_available()) == 1
    )


def _require_native_pq() -> None:
    if not has_native_pq():
        raise RuntimeError(
            "Native Rust FIPS 204/203 library unavailable (build native/conway_simd_accel)."
        )


def _u8_buf(data: bytes):
    return (ctypes.c_uint8 * len(data)).from_buffer_copy(data)


def pq_mldsa65_keypair() -> Tuple[bytes, bytes]:
    """Generate a real NIST FIPS 204 ML-DSA-65 lattice keypair (pk 1952B, sk 4032B)."""
    _require_native_pq()
    pk = (ctypes.c_uint8 * MLDSA65_PK_BYTES)()
    sk = (ctypes.c_uint8 * MLDSA65_SK_BYTES)()
    rc = int(_NATIVE_LIB.conway_pq_mldsa65_keypair(pk, sk))
    if rc != 0:
        raise RuntimeError(f"conway_pq_mldsa65_keypair failed with rc={rc}")
    return bytes(pk), bytes(sk)


def pq_mldsa65_sign(sk: bytes, message: bytes) -> bytes:
    """Sign `message` using a real NIST FIPS 204 ML-DSA-65 private key (4032B -> 3309B sig)."""
    _require_native_pq()
    if len(sk) != MLDSA65_SK_BYTES:
        raise ValueError(f"Invalid ML-DSA-65 sk length: {len(sk)} != {MLDSA65_SK_BYTES}")
    sk_c = _u8_buf(sk)
    msg_c = _u8_buf(message) if message else (ctypes.c_uint8 * 1)()
    sig = (ctypes.c_uint8 * MLDSA65_SIG_BYTES)()
    rc = int(_NATIVE_LIB.conway_pq_mldsa65_sign(sk_c, msg_c, len(message), sig))
    if rc != 0:
        raise RuntimeError(f"conway_pq_mldsa65_sign failed with rc={rc}")
    return bytes(sig)


def pq_mldsa65_verify(pk: bytes, message: bytes, sig: bytes) -> bool:
    """Verify a real NIST FIPS 204 ML-DSA-65 signature (fails closed)."""
    if not has_native_pq():
        return False
    if len(pk) != MLDSA65_PK_BYTES or len(sig) != MLDSA65_SIG_BYTES:
        return False
    pk_c = _u8_buf(pk)
    msg_c = _u8_buf(message) if message else (ctypes.c_uint8 * 1)()
    sig_c = _u8_buf(sig)
    return int(_NATIVE_LIB.conway_pq_mldsa65_verify(pk_c, msg_c, len(message), sig_c)) == 1


def pq_mlkem768_keypair() -> Tuple[bytes, bytes]:
    """Generate a real NIST FIPS 203 ML-KEM-768 keypair (ek 1184B, dk 2400B)."""
    _require_native_pq()
    ek = (ctypes.c_uint8 * MLKEM768_EK_BYTES)()
    dk = (ctypes.c_uint8 * MLKEM768_DK_BYTES)()
    rc = int(_NATIVE_LIB.conway_pq_mlkem768_keypair(ek, dk))
    if rc != 0:
        raise RuntimeError(f"conway_pq_mlkem768_keypair failed with rc={rc}")
    return bytes(ek), bytes(dk)


def pq_mlkem768_encaps(ek: bytes) -> Tuple[bytes, bytes]:
    """Encapsulate a 32-byte shared secret against an ML-KEM-768 encapsulation key."""
    _require_native_pq()
    if len(ek) != MLKEM768_EK_BYTES:
        raise ValueError(f"Invalid ML-KEM-768 ek length: {len(ek)} != {MLKEM768_EK_BYTES}")
    ek_c = _u8_buf(ek)
    ct = (ctypes.c_uint8 * MLKEM768_CT_BYTES)()
    ss = (ctypes.c_uint8 * MLKEM768_SS_BYTES)()
    rc = int(_NATIVE_LIB.conway_pq_mlkem768_encaps(ek_c, ct, ss))
    if rc != 0:
        raise RuntimeError(f"conway_pq_mlkem768_encaps failed with rc={rc}")
    return bytes(ct), bytes(ss)


def pq_mlkem768_decaps(dk: bytes, ct: bytes) -> bytes:
    """Decapsulate a 1088-byte ciphertext into a 32-byte shared secret."""
    _require_native_pq()
    if len(dk) != MLKEM768_DK_BYTES or len(ct) != MLKEM768_CT_BYTES:
        raise ValueError("Invalid ML-KEM-768 dk or ciphertext length")
    dk_c = _u8_buf(dk)
    ct_c = _u8_buf(ct)
    ss = (ctypes.c_uint8 * MLKEM768_SS_BYTES)()
    rc = int(_NATIVE_LIB.conway_pq_mlkem768_decaps(dk_c, ct_c, ss))
    if rc != 0:
        raise RuntimeError(f"conway_pq_mlkem768_decaps failed with rc={rc}")
    return bytes(ss)
