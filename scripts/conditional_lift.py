"""Small, exploratory exercise in choosing an applicability condition.
Train on the 32 Sawyer poses in Sawyer.csv, test on new simulated poses.
Run once in each mode: original, raised, conditional.
"""
import argparse
import csv
import math
from pathlib import Path

import robosuite
from paired_lift import episode


def is_active(yaw, start, width):
    # The horizontal square footprint repeats every 90 degrees.
    return (math.degrees(yaw) - start) % 90 < width


def fit_condition():
    with Path("Sawyer.csv").open() as source:
        train = {(int(row["seed"]), int(row["height_mm"])): row for row in csv.DictReader(source)}
    scores = []
    for start in range(0, 90, 5):
        for width in range(0, 91, 5):
            wins = regressions = changes = 0
            for seed in range(100, 132):
                old = train[seed, 0]
                active = is_active(float(old["yaw"]), start, width)
                new = train[seed, 10] if active else old
                changes += int(active)
                regressions += int(old["lifted"] == "1" and new["lifted"] == "0")
                wins += int(new["lifted"] == "1" and new["sampled_table_contact"] == "0")
            scores.append((regressions, -wins, changes, width, start))
    regressions, negative_wins, changes, width, start = min(scores)
    print("Train regressions, clean lifts, activations, width and start in degrees:",
          regressions, -negative_wins, changes, width, start)
    return start, width


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("original", "raised", "conditional"))
    args = parser.parse_args()
    start, width = fit_condition()
    env = robosuite.make("Lift", robots="Sawyer", has_renderer=False, has_offscreen_renderer=False,
                         use_camera_obs=False, initialization_noise=None, hard_reset=False, seed=13,
                         control_freq=20, reward_shaping=False)
    try:
        with Path(f"new_{args.mode}.csv").open("w", newline="") as output:
            writer = None
            for seed in range(1000, 1096):
                def offset_for_pose(yaw):
                    if args.mode == "conditional":
                        return 10 if is_active(yaw, start, width) else 0
                    return 10 if args.mode == "raised" else 0
                row = episode(env, seed, offset_for_pose)
                if writer is None:
                    writer = csv.DictWriter(output, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)
                output.flush()
    finally:
        env.close()


if __name__ == "__main__":
    main()
