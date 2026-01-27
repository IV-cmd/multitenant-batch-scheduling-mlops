"""Compare two fifo-experiment result files."""
import json
import sys


def compare(strict, besteffort):
    rows = ["metric\tStrictFIFO\tBestEffortFIFO"]
    for key in ("jobs", "wait_p50", "wait_p95", "wait_max", "large_wait_mean", "makespan", "unfinished"):
        rows.append(f"{key}\t{strict.get(key)}\t{besteffort.get(key)}")
    return "\n".join(rows)


def main():
    with open(sys.argv[1]) as first, open(sys.argv[2]) as second:
        print(compare(json.load(first), json.load(second)))


if __name__ == "__main__":
    main()
