//! Conway-01 Native SIMD Acceleration Engine
//! High-performance vector dot-product, memory embedding search, and INT8 neural network layer inference.
//! Implements AVX-512 VNNI (vpdpbusd), AVX2 (pmaddubsw), and portable scalar fallback.

#[cfg(target_arch = "x86_64")]
use std::arch::x86_64::*;

use fips203::ml_kem_768;
use fips203::traits::{Decaps as KemDecaps, Encaps as KemEncaps, KeyGen as KemKeyGen, SerDes as KemSerDes};
use fips204::ml_dsa_65;
use fips204::traits::{SerDes as DsaSerDes, Signer as DsaSigner, Verifier as DsaVerifier};
use zeroize::Zeroize;

/// Returns the detected SIMD hardware tier on the host machine:
/// 3: AVX-512 VNNI (Ultra-fast vector neural network instructions)
/// 2: AVX2 / FMA (256-bit vector extensions)
/// 1: SSE4.2 (128-bit baseline vector extensions)
/// 0: Portable Scalar
#[no_mangle]
pub extern "C" fn conway_simd_tier() -> i32 {
    #[cfg(target_arch = "x86_64")]
    {
        if is_x86_feature_detected!("avx512vnni") && is_x86_feature_detected!("avx512f") {
            return 3;
        }
        if is_x86_feature_detected!("avx2") {
            return 2;
        }
        if is_x86_feature_detected!("sse4.2") {
            return 1;
        }
    }
    0
}

/// Computes the dot product of two quantized u8/i8 vectors of length `len`.
#[no_mangle]
pub unsafe extern "C" fn conway_simd_dot_product_i8(
    x: *const u8,
    w: *const i8,
    len: usize,
) -> i32 {
    if len == 0 || x.is_null() || w.is_null() {
        return 0;
    }
    #[cfg(target_arch = "x86_64")]
    {
        if is_x86_feature_detected!("avx512vnni") && is_x86_feature_detected!("avx512f") && len >= 64 {
            return dot_product_avx512vnni(x, w, len);
        }
        if is_x86_feature_detected!("avx2") && len >= 32 {
            return dot_product_avx2(x, w, len);
        }
    }
    dot_product_scalar(x, w, len)
}

/// Batch vector search: scores a query vector against `num_vectors` target candidate vectors,
/// each of length `dim`. Results are written to `out_scores` (preallocated `num_vectors` i32 array).
#[no_mangle]
pub unsafe extern "C" fn conway_simd_batch_vector_search(
    query: *const u8,
    candidates: *const i8,
    dim: usize,
    num_vectors: usize,
    out_scores: *mut i32,
) {
    if dim == 0 || num_vectors == 0 || query.is_null() || candidates.is_null() || out_scores.is_null() {
        return;
    }
    for i in 0..num_vectors {
        let cand_ptr = candidates.add(i * dim);
        let score = conway_simd_dot_product_i8(query, cand_ptr, dim);
        *out_scores.add(i) = score;
    }
}

/// 128-Neuron INT8 Neural Network Layer Forward Pass
/// x: *const u8 (input features, length `dim`)
/// bias: *const i32 (128 bias terms)
/// weights: *const i8 (row-major [dim][128] weights)
/// out: *mut i32 (128 output activations)
#[no_mangle]
pub unsafe extern "C" fn conway_nn_layer128_forward(
    x: *const u8,
    bias: *const i32,
    weights: *const i8,
    dim: usize,
    out: *mut i32,
) {
    if bias.is_null() || out.is_null() {
        return;
    }
    if dim == 0 {
        core::ptr::copy_nonoverlapping(bias, out, 128);
        return;
    }
    if x.is_null() || weights.is_null() {
        return;
    }
    #[cfg(target_arch = "x86_64")]
    {
        if is_x86_feature_detected!("avx512vnni") && is_x86_feature_detected!("avx512f") && dim >= 32 {
            nn_layer128_avx512vnni(x, bias, weights, dim, out);
            return;
        }
        if is_x86_feature_detected!("avx2") && dim >= 32 {
            nn_layer128_avx2(x, bias, weights, dim, out);
            return;
        }
    }
    nn_layer128_scalar(x, bias, weights, dim, out);
}

// ---------------------------------------------------------------------------
// Scalar Implementation (Universal Fallback)
// ---------------------------------------------------------------------------

#[inline]
unsafe fn dot_product_scalar(x: *const u8, w: *const i8, len: usize) -> i32 {
    let mut sum: i32 = 0;
    for i in 0..len {
        let a = *x.add(i) as i32;
        let b = *w.add(i) as i32;
        sum = sum.wrapping_add(a.wrapping_mul(b));
    }
    sum
}

#[inline]
unsafe fn nn_layer128_scalar(
    x: *const u8,
    bias: *const i32,
    weights: *const i8,
    dim: usize,
    out: *mut i32,
) {
    for o in 0..128 {
        let mut acc = *bias.add(o);
        for i in 0..dim {
            let xv = *x.add(i) as i32;
            let wv = *weights.add(i * 128 + o) as i32;
            acc = acc.wrapping_add(xv.wrapping_mul(wv));
        }
        *out.add(o) = acc;
    }
}

// ---------------------------------------------------------------------------
// AVX2 Implementation (Optimized for Modern CPUs)
// ---------------------------------------------------------------------------

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
unsafe fn dot_product_avx2(x: *const u8, w: *const i8, len: usize) -> i32 {
    let mut acc = _mm256_setzero_si256();
    let chunks = len / 32;

    for i in 0..chunks {
        let base = i * 32;
        let x_lo = _mm_loadu_si128(x.add(base) as *const __m128i);
        let w_lo = _mm_loadu_si128(w.add(base) as *const __m128i);
        let prod_lo = _mm256_madd_epi16(_mm256_cvtepu8_epi16(x_lo), _mm256_cvtepi8_epi16(w_lo));
        acc = _mm256_add_epi32(acc, prod_lo);

        let x_hi = _mm_loadu_si128(x.add(base + 16) as *const __m128i);
        let w_hi = _mm_loadu_si128(w.add(base + 16) as *const __m128i);
        let prod_hi = _mm256_madd_epi16(_mm256_cvtepu8_epi16(x_hi), _mm256_cvtepi8_epi16(w_hi));
        acc = _mm256_add_epi32(acc, prod_hi);
    }

    // Horizontal reduction of 8 lanes in acc
    let mut temp = [0i32; 8];
    _mm256_storeu_si256(temp.as_mut_ptr() as *mut __m256i, acc);
    let mut sum: i32 = temp.iter().fold(0i32, |a, &v| a.wrapping_add(v));

    // Remainder
    let rem = chunks * 32;
    for i in rem..len {
        sum = sum.wrapping_add((*x.add(i) as i32).wrapping_mul(*w.add(i) as i32));
    }
    sum
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
unsafe fn nn_layer128_avx2(
    x: *const u8,
    bias: *const i32,
    weights: *const i8,
    dim: usize,
    out: *mut i32,
) {
    // Process 8 outputs (one __m256i) at a time across the 128 outputs in row-major [dim][128] order.
    for out_chunk in 0..16 {
        let out_offset = out_chunk * 8;
        let mut acc = _mm256_loadu_si256(bias.add(out_offset) as *const __m256i);

        for i in 0..dim {
            let xb = *x.add(i) as i32;
            let x_vec = _mm256_set1_epi32(xb);
            let w_i64 = core::ptr::read_unaligned(weights.add(i * 128 + out_offset) as *const i64);
            let w_vec = _mm256_cvtepi8_epi32(_mm_cvtsi64_si128(w_i64));
            let prod32 = _mm256_mullo_epi32(x_vec, w_vec);
            acc = _mm256_add_epi32(acc, prod32);
        }

        _mm256_storeu_si256(out.add(out_offset) as *mut __m256i, acc);
    }
}

// ---------------------------------------------------------------------------
// AVX-512 VNNI Implementation (Ultra-Fast Hardware Neural Accelerator)
// ---------------------------------------------------------------------------

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx512vnni,avx512f")]
unsafe fn dot_product_avx512vnni(x: *const u8, w: *const i8, len: usize) -> i32 {
    let mut acc = _mm512_setzero_si512();
    let chunks = len / 64;

    for i in 0..chunks {
        let xv = _mm512_loadu_si512(x.add(i * 64) as *const __m512i);
        let wv = _mm512_loadu_si512(w.add(i * 64) as *const __m512i);
        acc = _mm512_dpbusd_epi32(acc, xv, wv);
    }

    let mut temp = [0i32; 16];
    _mm512_storeu_si512(temp.as_mut_ptr() as *mut __m512i, acc);
    let mut sum: i32 = temp.iter().fold(0i32, |a, &v| a.wrapping_add(v));

    let rem = chunks * 64;
    for i in rem..len {
        sum = sum.wrapping_add((*x.add(i) as i32).wrapping_mul(*w.add(i) as i32));
    }
    sum
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx512vnni,avx512f")]
unsafe fn nn_layer128_avx512vnni(
    x: *const u8,
    bias: *const i32,
    weights: *const i8,
    dim: usize,
    out: *mut i32,
) {
    // Row-major [dim][128]: process 16 outputs (one __m512i) per chunk for all `dim` rows,
    // matching scalar and AVX2 layouts exactly (including non-multiple-of-4 dimensions).
    for out_chunk in 0..8 {
        let out_offset = out_chunk * 16;
        let mut acc = _mm512_loadu_si512(bias.add(out_offset) as *const __m512i);

        for i in 0..dim {
            let xb = *x.add(i) as i32;
            let x_vec = _mm512_set1_epi32(xb);
            let w128 = _mm_loadu_si128(weights.add(i * 128 + out_offset) as *const __m128i);
            let w_vec = _mm512_cvtepi8_epi32(w128);
            let prod32 = _mm512_mullo_epi32(x_vec, w_vec);
            acc = _mm512_add_epi32(acc, prod32);
        }

        _mm512_storeu_si512(out.add(out_offset) as *mut __m512i, acc);
    }
}

// ---------------------------------------------------------------------------
// Post-Quantum Cryptography (NIST FIPS 204 ML-DSA-65 & FIPS 203 ML-KEM-768)
// ---------------------------------------------------------------------------

pub const MLDSA65_PK_BYTES: usize = 1952;
pub const MLDSA65_SK_BYTES: usize = 4032;
pub const MLDSA65_SIG_BYTES: usize = 3309;

pub const MLKEM768_EK_BYTES: usize = 1184;
pub const MLKEM768_DK_BYTES: usize = 2400;
pub const MLKEM768_CT_BYTES: usize = 1088;
pub const MLKEM768_SS_BYTES: usize = 32;

#[no_mangle]
pub extern "C" fn conway_pq_available() -> i32 {
    1
}

#[no_mangle]
pub unsafe extern "C" fn conway_pq_mldsa65_keypair(
    pk_out: *mut u8,
    sk_out: *mut u8,
) -> i32 {
    if pk_out.is_null() || sk_out.is_null() {
        return -1;
    }
    let Ok((pk, sk)) = ml_dsa_65::try_keygen() else {
        return -2;
    };
    let pk_bytes: [u8; MLDSA65_PK_BYTES] = pk.into_bytes();
    let mut sk_bytes: [u8; MLDSA65_SK_BYTES] = sk.into_bytes();
    core::ptr::copy_nonoverlapping(pk_bytes.as_ptr(), pk_out, MLDSA65_PK_BYTES);
    core::ptr::copy_nonoverlapping(sk_bytes.as_ptr(), sk_out, MLDSA65_SK_BYTES);
    sk_bytes.zeroize();
    0
}

#[no_mangle]
pub unsafe extern "C" fn conway_pq_mldsa65_sign(
    sk_ptr: *const u8,
    msg_ptr: *const u8,
    msg_len: usize,
    sig_out: *mut u8,
) -> i32 {
    if sk_ptr.is_null() || sig_out.is_null() || (msg_len > 0 && msg_ptr.is_null()) {
        return -1;
    }
    let mut sk_buf = [0u8; MLDSA65_SK_BYTES];
    core::ptr::copy_nonoverlapping(sk_ptr, sk_buf.as_mut_ptr(), MLDSA65_SK_BYTES);
    let sk_res = ml_dsa_65::PrivateKey::try_from_bytes(sk_buf);
    sk_buf.zeroize();
    let Ok(sk) = sk_res else {
        return -2;
    };
    let msg: &[u8] = if msg_len == 0 {
        &[]
    } else {
        core::slice::from_raw_parts(msg_ptr, msg_len)
    };
    let Ok(sig) = sk.try_sign(msg, &[]) else {
        return -3;
    };
    core::ptr::copy_nonoverlapping(sig.as_ptr(), sig_out, MLDSA65_SIG_BYTES);
    0
}

#[no_mangle]
pub unsafe extern "C" fn conway_pq_mldsa65_verify(
    pk_ptr: *const u8,
    msg_ptr: *const u8,
    msg_len: usize,
    sig_ptr: *const u8,
) -> i32 {
    if pk_ptr.is_null() || sig_ptr.is_null() || (msg_len > 0 && msg_ptr.is_null()) {
        return -1;
    }
    let mut pk_buf = [0u8; MLDSA65_PK_BYTES];
    core::ptr::copy_nonoverlapping(pk_ptr, pk_buf.as_mut_ptr(), MLDSA65_PK_BYTES);
    let Ok(pk) = ml_dsa_65::PublicKey::try_from_bytes(pk_buf) else {
        return 0;
    };
    let mut sig_buf = [0u8; MLDSA65_SIG_BYTES];
    core::ptr::copy_nonoverlapping(sig_ptr, sig_buf.as_mut_ptr(), MLDSA65_SIG_BYTES);
    let msg: &[u8] = if msg_len == 0 {
        &[]
    } else {
        core::slice::from_raw_parts(msg_ptr, msg_len)
    };
    if pk.verify(msg, &sig_buf, &[]) {
        1
    } else {
        0
    }
}

#[no_mangle]
pub unsafe extern "C" fn conway_pq_mlkem768_keypair(
    ek_out: *mut u8,
    dk_out: *mut u8,
) -> i32 {
    if ek_out.is_null() || dk_out.is_null() {
        return -1;
    }
    let Ok((ek, dk)) = ml_kem_768::KG::try_keygen() else {
        return -2;
    };
    let ek_bytes: [u8; MLKEM768_EK_BYTES] = ek.into_bytes();
    let mut dk_bytes: [u8; MLKEM768_DK_BYTES] = dk.into_bytes();
    core::ptr::copy_nonoverlapping(ek_bytes.as_ptr(), ek_out, MLKEM768_EK_BYTES);
    core::ptr::copy_nonoverlapping(dk_bytes.as_ptr(), dk_out, MLKEM768_DK_BYTES);
    dk_bytes.zeroize();
    0
}

#[no_mangle]
pub unsafe extern "C" fn conway_pq_mlkem768_encaps(
    ek_ptr: *const u8,
    ct_out: *mut u8,
    ss_out: *mut u8,
) -> i32 {
    if ek_ptr.is_null() || ct_out.is_null() || ss_out.is_null() {
        return -1;
    }
    let mut ek_buf = [0u8; MLKEM768_EK_BYTES];
    core::ptr::copy_nonoverlapping(ek_ptr, ek_buf.as_mut_ptr(), MLKEM768_EK_BYTES);
    let Ok(ek) = ml_kem_768::EncapsKey::try_from_bytes(ek_buf) else {
        return -2;
    };
    let Ok((ss, ct)) = ek.try_encaps() else {
        return -3;
    };
    let ct_bytes: [u8; MLKEM768_CT_BYTES] = ct.into_bytes();
    let mut ss_bytes: [u8; MLKEM768_SS_BYTES] = ss.into_bytes();
    core::ptr::copy_nonoverlapping(ct_bytes.as_ptr(), ct_out, MLKEM768_CT_BYTES);
    core::ptr::copy_nonoverlapping(ss_bytes.as_ptr(), ss_out, MLKEM768_SS_BYTES);
    ss_bytes.zeroize();
    0
}

#[no_mangle]
pub unsafe extern "C" fn conway_pq_mlkem768_decaps(
    dk_ptr: *const u8,
    ct_ptr: *const u8,
    ss_out: *mut u8,
) -> i32 {
    if dk_ptr.is_null() || ct_ptr.is_null() || ss_out.is_null() {
        return -1;
    }
    let mut dk_buf = [0u8; MLKEM768_DK_BYTES];
    core::ptr::copy_nonoverlapping(dk_ptr, dk_buf.as_mut_ptr(), MLKEM768_DK_BYTES);
    let dk_res = ml_kem_768::DecapsKey::try_from_bytes(dk_buf);
    dk_buf.zeroize();
    let Ok(dk) = dk_res else {
        return -2;
    };
    let mut ct_buf = [0u8; MLKEM768_CT_BYTES];
    core::ptr::copy_nonoverlapping(ct_ptr, ct_buf.as_mut_ptr(), MLKEM768_CT_BYTES);
    let Ok(ct) = ml_kem_768::CipherText::try_from_bytes(ct_buf) else {
        return -3;
    };
    let Ok(ss) = dk.try_decaps(&ct) else {
        return -4;
    };
    let mut ss_bytes: [u8; MLKEM768_SS_BYTES] = ss.into_bytes();
    core::ptr::copy_nonoverlapping(ss_bytes.as_ptr(), ss_out, MLKEM768_SS_BYTES);
    ss_bytes.zeroize();
    0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_dot_product_parity_and_null_guards() {
        unsafe {
            assert_eq!(conway_simd_dot_product_i8(core::ptr::null(), core::ptr::null(), 16), 0);
        }
        for len in [0usize, 1, 7, 31, 32, 33, 63, 64, 65, 128, 257] {
            let x: Vec<u8> = (0..len).map(|i| ((i * 29 + 3) % 251) as u8).collect();
            let w: Vec<i8> = (0..len).map(|i| (((i * 17 + 5) % 200) as i32 - 100) as i8).collect();
            unsafe {
                let expected = dot_product_scalar(x.as_ptr(), w.as_ptr(), len);
                let dispatched = conway_simd_dot_product_i8(x.as_ptr(), w.as_ptr(), len);
                assert_eq!(dispatched, expected, "dispatch mismatch at len={}", len);
                #[cfg(target_arch = "x86_64")]
                if is_x86_feature_detected!("avx2") && len >= 32 {
                    assert_eq!(dot_product_avx2(x.as_ptr(), w.as_ptr(), len), expected);
                }
                #[cfg(target_arch = "x86_64")]
                if is_x86_feature_detected!("avx512vnni") && is_x86_feature_detected!("avx512f") && len >= 64 {
                    assert_eq!(dot_product_avx512vnni(x.as_ptr(), w.as_ptr(), len), expected);
                }
            }
        }
    }

    #[test]
    fn test_nn_layer128_parity_all_dims() {
        let bias: Vec<i32> = (0..128).map(|o| (o as i32) * 7 - 200).collect();
        for dim in [0usize, 1, 3, 4, 8, 32, 35, 64, 128] {
            let x: Vec<u8> = (0..dim).map(|i| ((i * 13 + 1) % 250) as u8).collect();
            let w: Vec<i8> = (0..(dim * 128))
                .map(|idx| (((idx * 31 + 11) % 200) as i32 - 100) as i8)
                .collect();
            let mut out_scalar = [0i32; 128];
            let mut out_disp = [0i32; 128];
            unsafe {
                nn_layer128_scalar(x.as_ptr(), bias.as_ptr(), w.as_ptr(), dim, out_scalar.as_mut_ptr());
                conway_nn_layer128_forward(x.as_ptr(), bias.as_ptr(), w.as_ptr(), dim, out_disp.as_mut_ptr());
                assert_eq!(out_disp, out_scalar, "nn dispatch mismatch at dim={}", dim);
                #[cfg(target_arch = "x86_64")]
                if is_x86_feature_detected!("avx2") && dim >= 1 {
                    let mut out_avx2 = [0i32; 128];
                    nn_layer128_avx2(x.as_ptr(), bias.as_ptr(), w.as_ptr(), dim, out_avx2.as_mut_ptr());
                    assert_eq!(out_avx2, out_scalar, "avx2 mismatch at dim={}", dim);
                }
                #[cfg(target_arch = "x86_64")]
                if is_x86_feature_detected!("avx512vnni") && is_x86_feature_detected!("avx512f") && dim >= 1 {
                    let mut out_512 = [0i32; 128];
                    nn_layer128_avx512vnni(x.as_ptr(), bias.as_ptr(), w.as_ptr(), dim, out_512.as_mut_ptr());
                    assert_eq!(out_512, out_scalar, "avx512 mismatch at dim={}", dim);
                }
            }
        }
    }

    #[test]
    fn test_batch_vector_search_parity_and_guards() {
        let dim = 35usize;
        let query: Vec<u8> = (0..dim).map(|i| (i * 3 + 7) as u8).collect();
        let c0: Vec<i8> = (0..dim).map(|i| (i as i8) - 10).collect();
        let c1: Vec<i8> = (0..dim).map(|i| ((i * 5) % 90) as i8).collect();
        let mut cands = Vec::with_capacity(dim * 2);
        cands.extend_from_slice(&c0);
        cands.extend_from_slice(&c1);
        let mut out = [0i32; 2];
        unsafe {
            conway_simd_batch_vector_search(query.as_ptr(), cands.as_ptr(), dim, 2, out.as_mut_ptr());
            assert_eq!(out[0], dot_product_scalar(query.as_ptr(), c0.as_ptr(), dim));
            assert_eq!(out[1], dot_product_scalar(query.as_ptr(), c1.as_ptr(), dim));
            // Zero-dim guard must not write or panic
            let mut sentinel = [-999i32; 1];
            conway_simd_batch_vector_search(query.as_ptr(), cands.as_ptr(), 0, 1, sentinel.as_mut_ptr());
            assert_eq!(sentinel[0], -999);
        }
    }

    #[test]
    fn test_pq_mldsa65_and_mlkem768_roundtrip_and_tamper() {
        assert_eq!(conway_pq_available(), 1);
        let mut pk = [0u8; MLDSA65_PK_BYTES];
        let mut sk = [0u8; MLDSA65_SK_BYTES];
        let mut sig = [0u8; MLDSA65_SIG_BYTES];
        let msg = b"CONWAY-FIPS204-LATTICE-VERIFY-V1";
        unsafe {
            assert_eq!(conway_pq_mldsa65_keypair(pk.as_mut_ptr(), sk.as_mut_ptr()), 0);
            assert_eq!(conway_pq_mldsa65_sign(sk.as_ptr(), msg.as_ptr(), msg.len(), sig.as_mut_ptr()), 0);
            assert_eq!(conway_pq_mldsa65_verify(pk.as_ptr(), msg.as_ptr(), msg.len(), sig.as_ptr()), 1);
            sig[123] ^= 0x01;
            assert_eq!(conway_pq_mldsa65_verify(pk.as_ptr(), msg.as_ptr(), msg.len(), sig.as_ptr()), 0);
        }

        let mut ek = [0u8; MLKEM768_EK_BYTES];
        let mut dk = [0u8; MLKEM768_DK_BYTES];
        let mut ct = [0u8; MLKEM768_CT_BYTES];
        let mut ss1 = [0u8; MLKEM768_SS_BYTES];
        let mut ss2 = [0u8; MLKEM768_SS_BYTES];
        unsafe {
            assert_eq!(conway_pq_mlkem768_keypair(ek.as_mut_ptr(), dk.as_mut_ptr()), 0);
            assert_eq!(conway_pq_mlkem768_encaps(ek.as_ptr(), ct.as_mut_ptr(), ss1.as_mut_ptr()), 0);
            assert_eq!(conway_pq_mlkem768_decaps(dk.as_ptr(), ct.as_ptr(), ss2.as_mut_ptr()), 0);
            assert_eq!(ss1, ss2);
            ct[42] ^= 0x80;
            let mut ss_bad = [0u8; MLKEM768_SS_BYTES];
            assert_eq!(conway_pq_mlkem768_decaps(dk.as_ptr(), ct.as_ptr(), ss_bad.as_mut_ptr()), 0);
            assert_ne!(ss_bad, ss1);
        }
    }
}
