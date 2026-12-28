"""
Differential Privacy Filter, Model-Delta Utilities & Flat Tensor Codec.

Supports both PyTorch Tensor dicts (.pth state_dicts) and NumPy ndarray dicts
so the pipeline and SMPC share layer can operate without pickle serialization.

Key correctness properties:
  1. Excludes BatchNorm buffers (running_mean, running_var, num_batches_tracked)
     and integer/bool tensors from clipping, noise, and sparsification.
  2. Computes/applies true weight deltas (delta = W_local - W_global) with schema checks.
  3. Provides a deterministic, pickle-free flat float32 codec ready for SMPC quantization.
  4. Provides an analytic RDP-based (epsilon, delta)-DP budget estimator.
"""
import hashlib
import io
import json
import math
from typing import Dict, Optional, Tuple
import numpy as np

# Buffer suffixes that must NEVER be clipped, noised, or sparsified
_NON_DP_BUFFER_SUFFIXES = (
    "num_batches_tracked",
    "running_mean",
    "running_var",
)


def _is_torch_tensor(value) -> bool:
    return type(value).__module__.startswith("torch") and hasattr(value, "detach")


def _to_numpy_array(value) -> np.ndarray:
    if _is_torch_tensor(value):
        return value.detach().cpu().numpy()
    return np.asarray(value)


def _from_numpy_like(arr: np.ndarray, template):
    if _is_torch_tensor(template):
        import torch
        return torch.from_numpy(np.ascontiguousarray(arr)).to(device=template.device, dtype=template.dtype)
    return arr.astype(template.dtype, copy=False)


def _is_floating_dtype(value) -> bool:
    arr = _to_numpy_array(value)
    return np.issubdtype(arr.dtype, np.floating)


def is_trainable_dp_key(key: str, value) -> bool:
    """Return True iff `key` is a floating-point parameter safe for DP perturbation."""
    if key.endswith(_NON_DP_BUFFER_SUFFIXES):
        return False
    return _is_floating_dtype(value)


def compute_model_schema_hash(state_dict: dict) -> str:
    """
    Deterministic SHA-256 fingerprint over ordered trainable parameter names and shapes.
    Used to catch architecture mismatches (e.g. 10-class vs 11-class head) before FL/SMPC.
    """
    entries = []
    for key in sorted(state_dict.keys()):
        if is_trainable_dp_key(key, state_dict[key]):
            shape = list(_to_numpy_array(state_dict[key]).shape)
            entries.append([key, shape])
    canonical = json.dumps(entries, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def compute_weight_delta(local_state: dict, global_state: dict) -> dict:
    """
    Compute delta = W_local - W_global for trainable floating-point parameters.
    Validates matching keys and tensor shapes; copies non-DP buffers untouched.
    """
    local_schema = compute_model_schema_hash(local_state)
    global_schema = compute_model_schema_hash(global_state)
    if local_schema != global_schema:
        raise ValueError(
            f"Model schema mismatch between local ({local_schema[:12]}) and global ({global_schema[:12]}). "
            "Cannot compute weight delta across incompatible architectures (e.g., 10 vs 11 classes)."
        )

    delta = {}
    for key, local_val in local_state.items():
        if is_trainable_dp_key(key, local_val):
            local_arr = _to_numpy_array(local_val).astype(np.float32)
            global_arr = _to_numpy_array(global_state[key]).astype(np.float32)
            if local_arr.shape != global_arr.shape:
                raise ValueError(f"Shape mismatch for '{key}': {local_arr.shape} vs {global_arr.shape}")
            delta[key] = _from_numpy_like(local_arr - global_arr, local_val)
        else:
            # Preserve non-DP buffers (e.g. BatchNorm running stats / num_batches_tracked)
            delta[key] = local_val.clone() if _is_torch_tensor(local_val) else np.array(local_val, copy=True)
    return delta


def apply_weight_delta(global_state: dict, delta_state: dict) -> dict:
    """Reconstruct updated weights W_new = W_global + delta on trainable parameters."""
    updated = {}
    for key, global_val in global_state.items():
        if key in delta_state and is_trainable_dp_key(key, global_val):
            g_arr = _to_numpy_array(global_val).astype(np.float32)
            d_arr = _to_numpy_array(delta_state[key]).astype(np.float32)
            if g_arr.shape != d_arr.shape:
                raise ValueError(f"Shape mismatch applying delta for '{key}': {g_arr.shape} vs {d_arr.shape}")
            updated[key] = _from_numpy_like(g_arr + d_arr, global_val)
        elif key in delta_state:
            updated[key] = delta_state[key]
        else:
            updated[key] = global_val
    return updated


def clip_weight_deltas(state_dict: dict, max_norm: float = 1.0) -> dict:
    """
    Global L2-Norm clipping over trainable floating-point parameters only:
        delta_bar = delta / max(1, ||delta||_2 / C)
    Non-DP buffers (BatchNorm stats, int64 counters) are preserved unchanged.
    """
    if max_norm <= 0:
        raise ValueError(f"max_norm must be positive, got {max_norm}")

    dp_keys = [k for k, v in state_dict.items() if is_trainable_dp_key(k, v)]
    if dp_keys:
        sq_sum = 0.0
        for key in dp_keys:
            arr = _to_numpy_array(state_dict[key]).astype(np.float64, copy=False)
            sq_sum += float(np.sum(arr * arr))
        l2_norm = math.sqrt(sq_sum)
        clip_factor = max(1.0, l2_norm / float(max_norm))
    else:
        clip_factor = 1.0

    clipped = {}
    for key, val in state_dict.items():
        if key in dp_keys:
            arr = (_to_numpy_array(val).astype(np.float32) / clip_factor).astype(np.float32)
            clipped[key] = _from_numpy_like(arr, val)
        else:
            clipped[key] = val.clone() if _is_torch_tensor(val) else np.array(val, copy=True)
    return clipped


def add_gaussian_noise(
    state_dict: dict,
    sigma: float = 0.01,
    max_norm: float = 1.0,
    seed: Optional[int] = None,
) -> dict:
    """
    Add calibrated Gaussian noise N(0, (sigma * max_norm)^2 I) to trainable DP parameters only.
    Non-DP buffers are left untouched so BatchNorm statistics never go negative or NaN.
    """
    if sigma < 0 or max_norm < 0:
        raise ValueError("sigma and max_norm must be non-negative")

    noise_scale = float(sigma) * float(max_norm)
    rng = np.random.default_rng(seed)
    noised = {}
    for key, val in state_dict.items():
        if is_trainable_dp_key(key, val):
            arr = _to_numpy_array(val).astype(np.float32)
            if noise_scale > 0:
                noise = rng.normal(loc=0.0, scale=noise_scale, size=arr.shape).astype(np.float32)
                arr = arr + noise
            noised[key] = _from_numpy_like(arr, val)
        else:
            noised[key] = val.clone() if _is_torch_tensor(val) else np.array(val, copy=True)
    return noised


def topk_sparsify(state_dict: dict, top_k_ratio: float = 0.1) -> dict:
    """
    Keep only the top-k fraction of entries by absolute magnitude per trainable tensor.
    NOTE: Keeps dense shape with zeros for compatibility; use sparse/mask encoding if true
    bandwidth compression is required outside dense SMPC secret sharing.
    """
    if not (0.0 < top_k_ratio <= 1.0):
        raise ValueError(f"top_k_ratio must be in (0, 1], got {top_k_ratio}")

    sparse = {}
    for key, val in state_dict.items():
        if is_trainable_dp_key(key, val):
            arr = _to_numpy_array(val).astype(np.float32)
            flat = arr.reshape(-1)
            k = max(1, int(flat.size * top_k_ratio))
            if k >= flat.size:
                out = arr.copy()
            else:
                topk_idx = np.argpartition(np.abs(flat), -k)[-k:]
                out_flat = np.zeros_like(flat)
                out_flat[topk_idx] = flat[topk_idx]
                out = out_flat.reshape(arr.shape)
            sparse[key] = _from_numpy_like(out, val)
        else:
            sparse[key] = val.clone() if _is_torch_tensor(val) else np.array(val, copy=True)
    return sparse


def apply_privacy_filter(
    state_dict: dict,
    max_norm: float = 1.0,
    sigma: float = 0.01,
    top_k_ratio: float = 0.1,
    enable_clipping: bool = True,
    enable_noise: bool = True,
    enable_sparsity: bool = True,
    seed: Optional[int] = None,
) -> dict:
    """Full DP pipeline: Clip -> Noise -> Sparsify (post-processing preserves DP)."""
    result = state_dict

    if enable_clipping:
        result = clip_weight_deltas(result, max_norm=max_norm)

    if enable_noise:
        result = add_gaussian_noise(result, sigma=sigma, max_norm=max_norm, seed=seed)

    if enable_sparsity:
        result = topk_sparsify(result, top_k_ratio=top_k_ratio)

    return result


def estimate_dp_epsilon(
    sigma: float,
    delta: float = 1e-5,
    num_rounds: int = 1,
    sampling_rate: float = 1.0,
) -> float:
    """
    Estimate vehicle-level (epsilon, delta)-DP using Rényi Differential Privacy (RDP)
    composition for the Gaussian mechanism with noise multiplier `sigma` over `num_rounds`.

    Uses exact closed-form RDP for full participation (q = 1.0):
        eps_RDP(alpha) = num_rounds * alpha / (2 * sigma^2)
    For subsampling (0 < q < 1), applies the standard amplification upper bound:
        eps_RDP_sub(alpha) <= q^2 * alpha / (2 * sigma^2)  [first-order approx when q << 1]
    and converts to (epsilon, delta)-DP via:
        eps = min_alpha [ eps_RDP(alpha) + ln(1/delta) / (alpha - 1) ]
    """
    if sigma <= 0:
        return float("inf")
    if not (0.0 < delta < 1.0):
        raise ValueError(f"delta must be in (0, 1), got {delta}")
    if num_rounds < 1:
        raise ValueError(f"num_rounds must be >= 1, got {num_rounds}")
    if not (0.0 < sampling_rate <= 1.0):
        raise ValueError(f"sampling_rate must be in (0, 1], got {sampling_rate}")

    log_inv_delta = math.log(1.0 / delta)
    best_eps = float("inf")
    for alpha in range(2, 513):
        if sampling_rate == 1.0:
            rdp = num_rounds * (alpha / (2.0 * sigma * sigma))
        else:
            # Exact Poisson-subsampled Gaussian RDP upper bound for integer alpha (Mironov 2019 style bound)
            # Conservative bound via log-sum-exp for binomial expansion is valid for q in (0, 1).
            q = sampling_rate
            log_terms = []
            inv_s2 = 1.0 / (sigma * sigma)
            for j in range(alpha + 1):
                log_comb = math.lgamma(alpha + 1) - math.lgamma(j + 1) - math.lgamma(alpha - j + 1)
                log_prob = j * math.log(q) + (alpha - j) * math.log(1.0 - q)
                log_mgf = (j * (j - 1) / 2.0) * inv_s2
                log_terms.append(log_comb + log_prob + log_mgf)
            m = max(log_terms)
            log_sum = m + math.log(sum(math.exp(t - m) for t in log_terms))
            rdp = num_rounds * (log_sum / (alpha - 1.0))

        eps = rdp + log_inv_delta / (alpha - 1.0)
        if eps < best_eps:
            best_eps = eps
    return best_eps


def encode_flat_vector(state_dict: dict) -> Tuple[bytes, dict]:
    """
    Pickle-free canonical codec: serializes ordered trainable DP parameters into a
    flat little-endian float32 byte array plus a manifest for exact reconstruction.
    Designed to feed directly into fixed-point quantization & additive SMPC sharing.
    """
    chunks = []
    tensor_meta = []
    offset = 0

    for key in sorted(state_dict.keys()):
        if not is_trainable_dp_key(key, state_dict[key]):
            continue
        arr = np.ascontiguousarray(_to_numpy_array(state_dict[key]), dtype="<f4")
        flat = arr.reshape(-1)
        tensor_meta.append({
            "name": key,
            "shape": list(arr.shape),
            "offset": offset,
            "length": int(flat.size),
        })
        chunks.append(flat)
        offset += int(flat.size)

    combined = np.concatenate(chunks) if chunks else np.array([], dtype="<f4")
    manifest = {
        "format": "flat_float32_v1",
        "dtype": "float32",
        "schema_hash": compute_model_schema_hash(state_dict),
        "num_elements": int(combined.size),
        "tensors": tensor_meta,
    }
    return combined.tobytes(), manifest


def decode_flat_vector(raw_bytes: bytes, manifest: dict) -> Dict[str, np.ndarray]:
    """Reconstructs named float32 NumPy arrays from a flat canonical byte buffer + manifest."""
    if manifest.get("format") != "flat_float32_v1":
        raise ValueError(f"Unsupported encoding format: {manifest.get('format')!r}")

    expected_elems = int(manifest["num_elements"])
    flat = np.frombuffer(raw_bytes, dtype="<f4")
    if flat.size != expected_elems:
        raise ValueError(f"Payload element count mismatch: got {flat.size}, expected {expected_elems}")

    restored: Dict[str, np.ndarray] = {}
    for entry in manifest["tensors"]:
        start = int(entry["offset"])
        length = int(entry["length"])
        shape = tuple(entry["shape"])
        restored[entry["name"]] = flat[start:start + length].reshape(shape).copy()

    return restored


def state_dict_to_bytes(state_dict: dict) -> bytes:
    """Legacy helper: serializes a PyTorch state_dict via torch.save (prefer encode_flat_vector)."""
    import torch
    buffer = io.BytesIO()
    torch.save(state_dict, buffer)
    return buffer.getvalue()


def bytes_to_state_dict(raw_bytes: bytes) -> dict:
    """Legacy helper: deserializes a PyTorch state_dict via torch.load(weights_only=True)."""
    import torch
    buffer = io.BytesIO(raw_bytes)
    return torch.load(buffer, map_location="cpu", weights_only=True)
