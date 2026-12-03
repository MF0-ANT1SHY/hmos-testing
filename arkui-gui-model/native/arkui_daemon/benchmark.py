"""Measure warm, end-to-end observations of one already-focused app from the emulator host."""
import argparse
import json
import statistics
import time

from ab_eval_6tools import CampaignDevice, DirectHdcTransport, device_for_slot
from arkui_model import DaemonArkUIProbe, ShellArkUIProbe, configure_observation


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("target", help="HDC target for this guest")
    cli.add_argument("bundle")
    cli.add_argument("--samples", type=int, default=10)
    args = cli.parse_args()
    if args.samples < 1:
        cli.error("--samples must be positive")
    native, native_probe = device_for_slot(args.target, args.bundle)
    if not isinstance(native_probe, DaemonArkUIProbe):
        cli.error("no authenticated daemon on this slot")
    size = native.capabilities().screen_size
    legacy = CampaignDevice(DirectHdcTransport(args.target), args.bundle)
    for label, device, probe in (("hdc", legacy, ShellArkUIProbe(legacy)), ("daemon", native, native_probe)):
        for arm, p1, p2 in (("baseline", False, False), ("p1_only", True, False),
                            ("p2_only", False, True), ("p1_p2", True, True)):
            active = configure_observation(device, probe, args.bundle, semantic_equivalence=p1,
                                           lazy_observation=p2, screen_size=size)
            ms = []
            for _ in range(args.samples + 1):
                start = time.perf_counter()
                res = active.dump_layout()
                ms.append(round((time.perf_counter() - start) * 1000, 2))
                if res.exit_code or args.bundle not in res.output or (p1 and "__arkui_runtime__" not in res.output):
                    raise RuntimeError(f"invalid {label}/{arm} observation: {res.output[:160]}")
            print(json.dumps(dict(transport=label, arm=arm, median_ms=statistics.median(ms[1:]),
                                  samples_ms=ms[1:], screen_size=size)), flush=True)


if __name__ == "__main__":
    main()
