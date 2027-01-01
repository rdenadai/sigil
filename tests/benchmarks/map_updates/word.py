"""Compare the actual compiler builds for #685, including an integer-key control."""

import argparse
import json
import random
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from run import Workload, model_result, positive  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True, help="baseline checkout")
    parser.add_argument("--size", type=positive, default=300000)
    parser.add_argument("--pairs", type=positive, default=10)
    options = parser.parse_args()
    order = random.Random(685)
    compilers = {"before": options.before.resolve(), "after": HERE.parents[2]}
    with TemporaryDirectory() as scratch:
        for name in ("word_count", "histogram"):
            expected = model_result(name, options.size)
            builds = {}
            for label, compiler in compilers.items():
                folder = Path(scratch) / label
                folder.mkdir(exist_ok=True)
                workload = Workload(name, options.size, expected, compiler, ["--optimize"], folder)
                workload.compile()
                workload.run()
                builds[label] = workload
            times = {key: [] for key in builds}
            for _ in range(options.pairs):
                for key in order.sample(list(builds), 2):
                    times[key].append(builds[key].run())
            ratio = median(a["cpu_s"] / b["cpu_s"] for a, b in zip(*times.values(), strict=True))
            print(json.dumps(dict(case=name, size=options.size, times=times, speedup=ratio)))


if __name__ == "__main__":
    main()
