"""Probe sources run inside *other* environments, as text.

These strings are executed by `python -I -c` in the vLLM environment, which does
not have `channels_v2` installed and must not import it: the point of the probe is
to observe that environment as it is, not as our environment would make it look.

Each probe prints one line `@@PROBE@@<json>` and nothing else that matters, so a
warning on stderr (vLLM emits several) cannot be mistaken for a result.
"""

from __future__ import annotations

MARKER = "@@PROBE@@"

#: PyTorch row of the §3a step 3 table, all five checks in one process: CUDA
#: availability, device identity and capability, the architecture list, a bf16
#: matmul against an fp32 reference, and a seeded op run twice.
#:
#: The bf16 check is not pedantry. A torch wheel without `sm_120` kernels can
#: still allocate and still run, and what it then returns on this GPU is either a
#: launch failure or numbers that are quietly wrong — which is the failure mode
#: that would corrupt a whole WP3 run without raising anything.
TORCH_PROBE = r"""
import json

out = {}
try:
    import torch
except Exception as exc:
    print("@@PROBE@@" + json.dumps({"import_error": repr(exc)}))
    raise SystemExit(0)

out["torch_version"] = torch.__version__
out["cuda_build"] = getattr(torch.version, "cuda", None)
out["is_nightly"] = "dev" in torch.__version__
out["cuda_available"] = bool(torch.cuda.is_available())
try:
    out["arch_list"] = list(torch.cuda.get_arch_list())
except Exception as exc:
    out["arch_list"] = None
    out["arch_list_error"] = repr(exc)

if out["cuda_available"]:
    out["device_name"] = torch.cuda.get_device_name(0)
    out["capability"] = list(torch.cuda.get_device_capability(0))
    props = torch.cuda.get_device_properties(0)
    out["total_memory_mib"] = int(props.total_memory // (1024 * 1024))
    out["device_count"] = torch.cuda.device_count()

    # bf16 matmul against an fp32 reference on the same inputs.
    try:
        torch.manual_seed(20261107)
        a = torch.randn(512, 512, device="cuda", dtype=torch.float32)
        b = torch.randn(512, 512, device="cuda", dtype=torch.float32)
        ref = (a @ b)
        got = (a.to(torch.bfloat16) @ b.to(torch.bfloat16)).to(torch.float32)
        denom = ref.abs().mean().item()
        out["bf16_rel_error"] = float((got - ref).abs().mean().item() / denom)
        out["bf16_finite"] = bool(torch.isfinite(got).all().item())
    except Exception as exc:
        out["bf16_error"] = repr(exc)

    # A seeded op twice: identical bytes, or the run is not reproducible and no
    # seed recorded in a manifest means anything.
    try:
        def seeded():
            torch.manual_seed(1234)
            x = torch.randn(256, 256, device="cuda", dtype=torch.float32)
            return (x @ x.T).sum().item(), torch.randn(8, device="cuda").tolist()
        first, second = seeded(), seeded()
        out["seeded_identical"] = bool(first == second)
    except Exception as exc:
        out["seeded_error"] = repr(exc)

print("@@PROBE@@" + json.dumps(out))
"""

#: vLLM's parser registries are lazily populated in 0.32: the dict is empty until
#: a name is resolved, so a check that reads `ReasoningParserManager
#: .reasoning_parsers` reports zero parsers on an installation that has them all.
#: The probe therefore resolves the two names the spec requires, and records the
#: class each resolves to so the record names what will actually run.
#:
#: The import path also moved — `vllm.entrypoints.openai.tool_parsers` became
#: `vllm.tool_parsers` — so both are tried and the one that works is recorded.
PARSER_PROBE = r"""
import importlib, json

out = {"vllm_version": None, "reasoning": {}, "tool": {}}
try:
    import vllm
    out["vllm_version"] = vllm.__version__
except Exception as exc:
    print("@@PROBE@@" + json.dumps({"import_error": repr(exc)}))
    raise SystemExit(0)

try:
    from vllm.reasoning import ReasoningParserManager
    for name in %(reasoning_parsers)r:
        try:
            out["reasoning"][name] = ReasoningParserManager.get_reasoning_parser(
                name).__name__
        except Exception as exc:
            out["reasoning"][name] = "ERROR: " + repr(exc)
except Exception as exc:
    out["reasoning_manager_error"] = repr(exc)

manager = None
for path in ("vllm.tool_parsers", "vllm.entrypoints.openai.tool_parsers"):
    try:
        manager = importlib.import_module(path).ToolParserManager
        out["tool_parser_module"] = path
        break
    except Exception:
        continue
if manager is None:
    out["tool_manager_error"] = "no ToolParserManager on any known import path"
else:
    for name in %(tool_parsers)r:
        try:
            out["tool"][name] = manager.get_tool_parser(name).__name__
        except Exception as exc:
            out["tool"][name] = "ERROR: " + repr(exc)

print("@@PROBE@@" + json.dumps(out))
"""


def parser_probe(
    reasoning_parsers: tuple[str, ...], tool_parsers: tuple[str, ...]
) -> str:
    """Return the parser probe source with the names to resolve substituted in."""
    return PARSER_PROBE % {
        "reasoning_parsers": tuple(reasoning_parsers),
        "tool_parsers": tuple(tool_parsers),
    }
