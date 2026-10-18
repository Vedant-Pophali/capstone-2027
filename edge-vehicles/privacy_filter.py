"""
Differential Privacy Filter for Weight Deltas.

Implements the mentor-specified DP-SGD/DP-FL requirements:
  1. L2-Norm Gradient Clipping
  2. Calibrated Gaussian Noise Injection
  3. Top-K Sparsity Filter (exploiting SNN sparsity)

Works on PyTorch state_dict tensors directly.
Does NOT modify PUF or ML model internals.
"""
import io
import torch
import numpy as np


def clip_weight_deltas(state_dict: dict, max_norm: float = 1.0) -> dict:
    """
    L2-Norm Clipping on weight deltas (per mentor spec):
    
        ΔW̄ = ΔW / max(1, ||ΔW||₂ / C)
    
    Clips the global L2 norm of all parameter tensors combined.
    
    Args:
        state_dict: PyTorch state_dict (OrderedDict of str -> Tensor).
        max_norm: Clipping bound C.
    
    Returns:
        Clipped state_dict (new dict, does not mutate input).
    """
    # Compute global L2 norm across all parameters
    all_params = []
    for key, tensor in state_dict.items():
        all_params.append(tensor.float().flatten())
    
    global_vector = torch.cat(all_params)
    l2_norm = torch.norm(global_vector, p=2).item()
    
    clip_factor = max(1.0, l2_norm / max_norm)
    
    clipped = {}
    for key, tensor in state_dict.items():
        clipped[key] = tensor.float() / clip_factor
    
    return clipped


def add_gaussian_noise(state_dict: dict, sigma: float = 0.01, max_norm: float = 1.0) -> dict:
    """
    Gaussian Noise Injection (per mentor spec):
    
        Add calibrated noise N(0, σ²C²I) to each parameter tensor.
    
    This mathematically bounds membership inference advantage by (ε, δ).
    
    Args:
        state_dict: PyTorch state_dict (should already be L2-clipped).
        sigma: Noise multiplier σ.
        max_norm: Clipping bound C (used to scale noise).
    
    Returns:
        Noised state_dict (new dict).
    """
    noised = {}
    noise_scale = sigma * max_norm
    
    for key, tensor in state_dict.items():
        noise = torch.normal(mean=0.0, std=noise_scale, size=tensor.shape)
        noised[key] = tensor.float() + noise
    
    return noised


def topk_sparsify(state_dict: dict, top_k_ratio: float = 0.1) -> dict:
    """
    Top-K Sparsity Filter (exploiting SNN sparsity per mentor spec):
    
    Transmit only the top-k% weight updates by magnitude, zeroing out the rest.
    Reduces attack surface for inference while cutting transmission bandwidth.
    
    Args:
        state_dict: PyTorch state_dict.
        top_k_ratio: Fraction of weights to keep (0.1 = top 10%).
    
    Returns:
        Sparsified state_dict (new dict).
    """
    sparse = {}
    for key, tensor in state_dict.items():
        flat = tensor.float().flatten()
        k = max(1, int(len(flat) * top_k_ratio))
        
        # Find threshold: keep only top-k by absolute magnitude
        topk_vals, topk_indices = torch.topk(flat.abs(), k)
        
        mask = torch.zeros_like(flat)
        mask[topk_indices] = 1.0
        
        sparse[key] = (flat * mask).reshape(tensor.shape)
    
    return sparse


def apply_privacy_filter(
    state_dict: dict,
    max_norm: float = 1.0,
    sigma: float = 0.01,
    top_k_ratio: float = 0.1,
    enable_clipping: bool = True,
    enable_noise: bool = True,
    enable_sparsity: bool = True,
) -> dict:
    """
    Full DP pipeline: Clip → Noise → Sparsify.
    
    Each stage can be individually toggled.
    
    Args:
        state_dict: Raw PyTorch state_dict from local training.
        max_norm: L2 clipping bound C.
        sigma: Gaussian noise multiplier.
        top_k_ratio: Fraction of weights to keep.
        enable_clipping: Whether to apply L2-norm clipping.
        enable_noise: Whether to inject Gaussian noise.
        enable_sparsity: Whether to apply top-k sparsification.
    
    Returns:
        Privacy-filtered state_dict ready for encryption.
    """
    result = state_dict
    
    if enable_clipping:
        result = clip_weight_deltas(result, max_norm=max_norm)
    
    if enable_noise:
        result = add_gaussian_noise(result, sigma=sigma, max_norm=max_norm)
    
    if enable_sparsity:
        result = topk_sparsify(result, top_k_ratio=top_k_ratio)
    
    return result


def state_dict_to_bytes(state_dict: dict) -> bytes:
    """Serializes a PyTorch state_dict to raw bytes (same format as .pth file)."""
    buffer = io.BytesIO()
    torch.save(state_dict, buffer)
    return buffer.getvalue()


def bytes_to_state_dict(raw_bytes: bytes) -> dict:
    """Deserializes raw bytes back to a PyTorch state_dict."""
    buffer = io.BytesIO(raw_bytes)
    return torch.load(buffer, map_location="cpu", weights_only=True)
