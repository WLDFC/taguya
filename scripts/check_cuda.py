"""CUDA migration smoke check, including both engine initialization orders.

Usage: python scripts/check_cuda.py [--order wd-first|torch-first]
"""
import argparse
import ctypes
from ctypes import wintypes
import faulthandler
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def loaded_cuda_dlls():
    if sys.platform != "win32":
        return []
    process = ctypes.windll.kernel32.GetCurrentProcess
    process.restype = wintypes.HANDLE
    handle = process()
    modules = (wintypes.HMODULE * 4096)()
    needed = wintypes.DWORD()
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.EnumProcessModules.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    psapi.GetModuleFileNameExW.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    if not psapi.EnumProcessModules(handle, modules, ctypes.sizeof(modules), ctypes.byref(needed)):
        raise ctypes.WinError(ctypes.get_last_error())
    paths = []
    for module in modules[:needed.value // ctypes.sizeof(wintypes.HMODULE)]:
        path = ctypes.create_unicode_buffer(32768)
        if psapi.GetModuleFileNameExW(handle, module, path, len(path)):
            name = Path(path.value).name.lower()
            if name.startswith(("cudart", "cublas", "cudnn", "cufft", "curand", "cusparse", "nvrtc", "onnxruntime_providers_cuda")):
                paths.append(path.value)
    return sorted(paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order", choices=["wd-first", "torch-first"], default="wd-first")
    args = parser.parse_args()
    faulthandler.dump_traceback_later(180, exit=True)
    report = {"order": args.order}
    sample = next((ROOT / "data" / "testimg").glob("*.png"))
    started = time.monotonic()

    def wd14():
        from server.tagger_onnx import TAGGER
        status = TAGGER.load(TAGGER.list_models()[0])
        assert status["provider"] == "CUDAExecutionProvider", status
        scores = TAGGER.infer(str(sample))
        assert scores and max(scores.values()) > 0.3
        report["wd14"] = {"provider": status["provider"], "scores": len(scores), "maximum": max(scores.values())}
        print("WD14_GPU_OK", flush=True)

    def pytorch():
        import torch
        import torchvision
        assert torch.version.cuda == "13.0", torch.version.cuda
        assert torch.cuda.is_available()
        a = torch.randn(128, 128, device="cuda")
        product = a @ a.T
        assert torch.isfinite(product).all()
        boxes = torch.tensor([[0., 0., 10., 10.], [1., 1., 9., 9.]], device="cuda")
        kept = torchvision.ops.nms(boxes, torch.tensor([0.9, 0.8], device="cuda"), 0.5)
        assert kept.tolist() == [0]
        torch.cuda.synchronize()
        report["torch"] = {"version": torch.__version__, "vision": torchvision.__version__, "cuda": torch.version.cuda,
                           "cudnn": torch.backends.cudnn.version(), "gpu": torch.cuda.get_device_name(0)}
        print("TORCH_CUDA_NMS_OK", flush=True)
        from server.detector_yolo import DETECTOR
        status = DETECTOR.load(DETECTOR.list_models()[0])
        assert status["device"] == "cuda", status
        boxes = DETECTOR.detect(str(sample))
        backend = DETECTOR.model.predictor.model
        assert str(backend.device).startswith("cuda"), backend.device
        assert str(next(backend.model.parameters()).device).startswith("cuda")
        report["yolo"] = {"device": str(backend.device), "boxes": len(boxes)}
        print("YOLO_GPU_OK", flush=True)
        from transformers import AutoProcessor, AutoModelForCausalLM, BlipForConditionalGeneration
        from server.caption_hf import CAPTIONER
        models = CAPTIONER.list_models()
        report["hf"] = {"imports": "OK", "models": models, "generation": "not tested: no local caption model"}
        if models:
            status = CAPTIONER.load(models[0])
            assert status["device"] == "cuda", status
            caption = CAPTIONER.caption(str(sample))
            assert caption.strip()
            report["hf"] = {"model": models[0], "device": status["device"], "generation": caption}
        print("HF_IMPORT_OK", flush=True)

    if args.order == "wd-first":
        wd14()
        pytorch()
    else:
        pytorch()
        wd14()
    # Repeat WD14 after both engines have initialized to catch delayed DLL conflicts.
    wd14()
    report["loaded_cuda_dlls"] = loaded_cuda_dlls()
    assert not any(Path(p).name.lower() in {"cudart64_12.dll", "cublas64_12.dll", "cublaslt64_12.dll"} for p in report["loaded_cuda_dlls"])
    report["elapsed_seconds"] = round(time.monotonic() - started, 2)
    print(json.dumps(report, indent=2, ensure_ascii=True), flush=True)
    print("CUDA13_CHECK_OK", flush=True)
    faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    main()
