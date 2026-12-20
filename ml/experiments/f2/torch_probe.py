"""Compatibility check with synthetic tensors. Run only in the approved lab venv."""

from __future__ import annotations

import json
import argparse
import sys
from pathlib import Path
from time import perf_counter


def run(*, ieee: bool = False, aten: bool = False):
    import torch

    if sys.prefix == sys.base_prefix or not Path(torch.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("torch_probe_requires_isolated_venv")
    if torch.__version__ != "2.11.0+cu128":
        raise ValueError("torch_probe_unapproved_build")
    if ieee:
        torch.backends.fp32_precision = "ieee"
        torch.backends.cuda.matmul.fp32_precision = "ieee"
        torch.backends.cudnn.fp32_precision = "ieee"
    if aten:
        torch.backends.cudnn.enabled = False
    torch.manual_seed(41)
    torch.set_num_threads(1)
    base = torch.nn.GRU(8, 16, batch_first=True, bidirectional=True)
    initial = base.state_dict()
    inputs = torch.randn(2, 5, 8)

    def check(device):
        model = torch.nn.GRU(8, 16, batch_first=True, bidirectional=True).to(device)
        model.load_state_dict(initial)
        features = inputs.to(device).detach().requires_grad_(True)
        if device == "cuda":
            torch.cuda.reset_peak_memory_stats()
            torch.cuda.synchronize()
        start = perf_counter()
        response, _ = model(features)
        response.square().mean().backward()
        if device == "cuda":
            torch.cuda.synchronize()
        elapsed = (perf_counter() - start) * 1_000
        finite = torch.isfinite(response).all().item() and torch.isfinite(features.grad).all().item()
        finite = finite and all(param.grad is not None and torch.isfinite(param.grad).all().item()
                                for param in model.parameters())
        no_update = all(torch.equal(param.detach().cpu(), value) for param, value in zip(model.parameters(), initial.values()))
        passed = finite and no_update and response.device.type == device and tuple(response.shape) == (2, 5, 32)
        return {"status": "passed" if passed else "failed", "shape": list(response.shape), "finite_gradients": finite,
                "parameters_unchanged": no_update, "forward_backward_ms": elapsed}, response.detach().cpu(), features.grad.cpu()

    result = {"torch": torch.__version__, "python": sys.version.split()[0], "cuda_build": torch.version.cuda,
              "precision_mode": "ieee" if ieee else "default", "cudnn_enabled": torch.backends.cudnn.enabled,
              "data": "synthetic_tensors_only", "training_steps": 0}
    cpu, cpu_tensor, cpu_grad = check("cpu")
    result["cpu"] = cpu
    if not torch.cuda.is_available():
        result["gpu"] = {"status": "not_available"}
        return result
    free, total = torch.cuda.mem_get_info()
    if free < 256 * 1024 * 1024:
        result["gpu"] = {"status": "not_available", "reason": "insufficient_free_vram"}
        return result
    gpu, gpu_tensor, gpu_grad = check("cuda")
    aligned = torch.allclose(cpu_tensor, gpu_tensor, rtol=2e-4, atol=2e-5)
    aligned &= torch.allclose(cpu_grad, gpu_grad, rtol=2e-4, atol=2e-5)
    if not aligned:
        gpu["status"] = "failed"
    result["gpu"] = gpu | {
        "device": torch.cuda.get_device_name(), "compute_capability": list(torch.cuda.get_device_capability()),
        "architectures": torch.cuda.get_arch_list(), "cpu_gpu_agreement": bool(aligned),
        "max_output_difference": (cpu_tensor - gpu_tensor).abs().max().item(),
        "max_input_gradient_difference": (cpu_grad - gpu_grad).abs().max().item(),
        "peak_tensor_allocated_bytes": torch.cuda.max_memory_allocated(), "free_bytes_before": free, "total_bytes": total,
    }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ieee", action="store_true")
    parser.add_argument("--aten", action="store_true", help="Use native CUDA RNN operators without cuDNN")
    args = parser.parse_args()
    result = run(ieee=args.ieee, aten=args.aten)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["cpu"]["status"] == result["gpu"]["status"] == "passed" else 2)
