"""Paired check of shared grasp targets in robosuite. Python 3.12.
Example: python paired_lift.py --arm Sawyer
"""
import argparse
import csv
import math
from pathlib import Path

import numpy as np
import robosuite


def episode(env, seed, height_mm, snapshots=None):
    env.reset()
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(-0.03, 0.03, size=2)
    yaw = rng.uniform(-np.pi, np.pi)
    if callable(height_mm):
        height_mm = height_mm(yaw)
    pose = [x, y, 0.831, math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)]
    env.sim.data.set_joint_qpos(env.cube.joints[0], np.array(pose))
    env.sim.forward()
    for _ in range(6):
        obs, _, _, _ = env.step([0, 0, 0, 0, 0, 0, -1])
    goal = obs["cube_pos"].copy()
    height = height_mm / 1000
    table_contact = False
    gripper = env.robots[0].gripper["right"]
    phases = [(0.10, -1, 24), (height, -1, 24), (height, 1, 12), (0.14, 1, 24)]
    for phase, (offset, grip, duration) in enumerate(phases):
        target = goal + [0, 0, offset]
        for _ in range(duration):
            move = np.clip((target - obs["robot0_eef_pos"]) / 0.05, -1, 1)
            obs, reward, _, _ = env.step(np.r_[move, 0.0, 0.0, 0.0, grip])
            table_contact |= bool(env.check_contact(gripper, "table_collision"))
        if snapshots is not None and phase > 0:
            snapshots.append(env.sim.data.qpos.copy().tolist())
    return dict(seed=seed, x=x, y=y, yaw=yaw, z_start=goal[2], height_mm=height_mm,
                lifted=int(reward > 0), z_final=obs["cube_pos"][2],
                sampled_table_contact=int(table_contact))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", choices=["Sawyer", "Panda", "IIWA", "UR5e"], required=True)
    parser.add_argument("--start", type=int, default=100)
    parser.add_argument("--count", type=int, default=32)
    args = parser.parse_args()
    env = robosuite.make("Lift", robots=args.arm, has_renderer=False,
                         has_offscreen_renderer=False, use_camera_obs=False,
                         initialization_noise=None, hard_reset=False, seed=13,
                         control_freq=20, reward_shaping=False)
    try:
        with Path(f"{args.arm}.csv").open("w", newline="") as fh:
            writer = None
            for seed in range(args.start, args.start + args.count):
                heights = [0, 10, 20] if seed % 2 == 0 else [20, 10, 0]
                for height in heights:
                    row = dict(arm=args.arm, gripper=type(env.robots[0].gripper["right"]).__name__,
                               **episode(env, seed, height))
                    if writer is None:
                        writer = csv.DictWriter(fh, fieldnames=list(row))
                        writer.writeheader()
                    writer.writerow(row)
                fh.flush()
    finally:
        env.close()


if __name__ == "__main__":
    main()
