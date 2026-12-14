"""Check pairing, recompute observed rates, and verify replay of one-shot choices."""
import csv
import math
from pathlib import Path


def summary(rows):
    return {
        "n": len(rows),
        "lifted": sum(int(row["lifted"]) for row in rows),
        "contact": sum(int(row["sampled_table_contact"]) for row in rows),
        "lifted_without_sampled_contact": sum(int(row["lifted"]) * (1 - int(row["sampled_table_contact"])) for row in rows),
    }


def read(path, count):
    with Path(path).open() as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == count
    for row in rows:
        assert int(row["lifted"]) == int(float(row["z_final"]) > 0.84)
    return rows


def key(row):
    return tuple(row[c] for c in ["seed", "x", "y", "yaw", "z_start"])


def check():
    for arm in ["Panda", "Sawyer", "IIWA", "UR5e"]:
        data = read(f"{arm}.csv", 96)
        assert len({key(row) for row in data}) == 32
        for mm in [0, 10, 20]:
            rows = [row for row in data if int(row["height_mm"]) == mm]
            assert sorted(int(row["seed"]) for row in rows) == list(range(100, 132))
            print(arm, mm, summary(rows))

    data = {}
    for mode in ["original", "raised", "conditional"]:
        rows = read(f"new_{mode}.csv", 96)
        assert [int(row["seed"]) for row in rows] == list(range(1000, 1096))
        data[mode] = rows
        print(mode, summary(rows))

    activations = 0
    for before, after, conditional in zip(data["original"], data["raised"], data["conditional"]):
        assert key(before) == key(after) == key(conditional)
        use_new = math.degrees(float(before["yaw"])) % 90 < 30
        activations += int(use_new)
        expected = after if use_new else before
        for name in ["height_mm", "lifted", "sampled_table_contact"]:
            assert conditional[name] == expected[name]
    print("Conditional predictions match direct outcomes on 96 paired poses. Activations:", activations)


if __name__ == "__main__":
    check()
