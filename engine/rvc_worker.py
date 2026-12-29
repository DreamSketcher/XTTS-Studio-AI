"""Run one RVC conversion in the isolated dependency stack (not a sandbox)."""

import argparse
import traceback
import sys


def main():
    parser = argparse.ArgumentParser()
    for name in (
        "models-dir",
        "model",
        "input",
        "output",
        "device",
        "pitch",
        "method",
        "index-rate",
    ):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--trace-id", default="")
    parser.add_argument("--protect", type=float, default=0.33)
    parser.add_argument("--rms-mix-rate", type=float, default=0.25)
    parser.add_argument("--filter-radius", type=int, default=3)
    args = parser.parse_args()
    if args.trace_id:
        # Set only by the parent when the user enabled diagnostics.
        import engine.diagnostics

        engine.diagnostics.enabled = lambda: True
    from engine.rvc_pipeline import RVCPostProcessor

    processor = RVCPostProcessor(models_dir=args.models_dir, device=args.device)
    processor.run_inference_via_lib(
        args.input,
        args.output,
        args.model,
        pitch_shift=int(args.pitch),
        f0_method=args.method,
        index_rate=float(args.index_rate),
        trace_id=args.trace_id,
        protect=args.protect,
        rms_mix_rate=args.rms_mix_rate,
        filter_radius=args.filter_radius,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
