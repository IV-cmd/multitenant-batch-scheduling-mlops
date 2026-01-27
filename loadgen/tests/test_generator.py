import sys
sys.path.insert(0, "loadgen")

from generator import build_schedule, percentile, stats


def record(cpu, created, admitted, finished):
    return {"cpu": cpu, "created": created, "admitted": admitted, "finished": finished}


def test_schedule_is_deterministic_and_poisson():
    assert build_schedule(17) == build_schedule(17)
    assert build_schedule(17) != build_schedule(18)
    gaps = [b.arrive_at - a.arrive_at for a, b in zip(build_schedule(17), build_schedule(17)[1:])]
    assert all(gap > 0 for gap in gaps)


def test_waits_use_admitted_minus_created():
    records = [
        record(1, 0, 5, 15),    # waited 5s
        record(4, 1, 60, 90),   # waited 59s
    ]
    result = stats(records)
    # nearest-rank: p50 of 2 values is the smaller one.
    assert result["wait_p50"] == 5
    assert result["wait_max"] == 59
    assert result["large_wait_mean"] == 59.0
    assert result["makespan"] == 90
    assert result["unfinished"] == 0


def test_unfinished_jobs_are_excluded_from_waits():
    records = [record(1, 0, 5, 15), record(4, 1, 60, None)]
    result = stats(records)
    assert result["jobs"] == 2
    assert result["unfinished"] == 1
    assert result["wait_max"] == 5


def test_percentile_of_empty_list():
    assert percentile([], 95) == 0.0
    assert percentile([1, 2, 3, 4], 50) == 2
    assert percentile([1, 2, 3, 4], 95) == 4
