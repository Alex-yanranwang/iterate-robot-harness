"""One decision per Lift episode. Keep replay and execution on the same observation interface."""
import csv
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "assets" / "pilot"
ARMS = ("Sawyer", "Panda", "IIWA", "UR5e")
FIXED = [{"start": 0, "width": 30, "mm": 10}]
ALWAYS = [{"start": 0, "width": 90, "mm": 10}]


def validate_proposal(data, backend):
    if not isinstance(data, dict) or set(data) != {"hypothesis", "falsifier", "rules"}:
        raise ValueError("需要 hypothesis、falsifier、rules 三个字段")
    for name in ("hypothesis", "falsifier"):
        value = data[name]
        if not isinstance(value, str) or not value.strip() or len(value) > 500:
            raise ValueError(f"{name} 应为 1 至 500 字的文本")
    rules = data["rules"]
    if not isinstance(rules, list) or not 1 <= len(rules) <= 3:
        raise ValueError("提交 1 至 3 条规则")
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"start", "width", "mm"}:
            raise ValueError("每条规则只能包含 start、width、mm")
        if any(type(v) is not int for v in rule.values()):
            raise ValueError("规则参数必须为整数")
        if not (0 <= rule["start"] < 90 and 1 <= rule["width"] <= 90):
            raise ValueError("start 范围为 0–89，width 为 1–90")
        if not 0 <= rule["mm"] <= 20:
            raise ValueError("mm 必须在 0–20 内")
        if backend == "replay" and rule["mm"] not in (0, 10, 20):
            raise ValueError("历史配对数据只支持 0、10、20 mm，其他高度请在 sim 模式实测")
    return data


def offset(rules, yaw):
    for rule in rules:
        if (math.degrees(yaw) - rule["start"]) % 90 < rule["width"]:
            return rule["mm"]
    return 0


def replay(arm, policies):
    groups = {}
    with (PILOT / f"{arm}.csv").open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            seed, height = int(row["seed"]), int(row["height_mm"])
            branches = groups.setdefault(seed, {})
            if height in branches or row["arm"] != arm:
                raise ValueError("历史记录存在重复分支或本体不匹配")
            branches[height] = row
    if set(groups) != set(range(100, 132)):
        raise ValueError("历史种子不完整")
    result = []
    for seed, branches in sorted(groups.items()):
        if set(branches) != {0, 10, 20} or any(
            len({r[key] for r in branches.values()}) != 1
            for key in ("x", "y", "yaw", "z_start", "gripper")
        ):
            raise ValueError(f"缺少配对或初态不一致，seed={seed}")
        yaw = float(branches[0]["yaw"])
        picks = {name: offset(rules, yaw) for name, rules in policies.items()}
        result.append({"seed": seed, "selected_mm": picks,
                       "branches": {h: branches[h] for h in sorted(set(picks.values()))}})
    return result


def make_lift(arm):
    import robosuite
    return robosuite.make("Lift", robots=arm, has_renderer=False, has_offscreen_renderer=False,
                          use_camera_obs=False, initialization_noise=None, hard_reset=False,
                          seed=13, control_freq=20, reward_shaping=False)


def select_view(view, picks, branches, poses):
    # Choose a development pair, preferring regressions and opposite outcomes.
    a = picks["candidate"]
    for b in sorted(set(picks.values()) - {a}):
        x, y = branches[a], branches[b]
        priority = (4 * int(x["lifted"] < y["lifted"])
                    + 2 * int(x["lifted"] != y["lifted"])
                    + int(x["sampled_table_contact"] != y["sampled_table_contact"]))
        if priority > view.get("priority", -1):
            view.update(priority=priority, rows=[{**branches[h], "poses": poses[h]} for h in (a, b)])


def simulate(arm, policies, count, audit=False, view=None):
    import numpy as np
    import robosuite
    import mujoco
    from paired_lift import episode

    # Disjoint ranges for development and single-use audits. Never sample the pilot.
    pool = range(1_000_000_000, 2_000_000_000) if audit else range(10_000, 1_000_000_000)
    seeds = random.SystemRandom().sample(pool, count)
    env = make_lift(arm)
    result = []
    try:
        versions = {"robosuite": robosuite.__version__, "mujoco": mujoco.__version__,
                    "numpy": np.__version__, "gripper": type(env.robots[0].gripper["right"]).__name__}
        for seed in seeds:
            # Mirror the cube initialization in paired_lift.episode and check it before scoring.
            yaw = np.random.default_rng(seed).uniform(-np.pi, np.pi, size=3)[2]
            picks = {name: offset(rules, yaw) for name, rules in policies.items()}
            heights = sorted(set(picks.values()), reverse=bool(seed % 2))
            poses = {h: [] if view is not None else None for h in heights}
            branches = {h: episode(env, seed, h, poses[h]) for h in heights}
            if any(r["yaw"] != yaw for r in branches.values()):
                raise RuntimeError("配对初态校验失败")
            if view is not None:
                select_view(view, picks, branches, poses)
            result.append({"seed": seed, "selected_mm": picks, "branches": branches})
    finally:
        env.close()
    return result, versions


def score(rows, name):
    totals = dict(n=len(rows), lifted=0, contact=0, clean_lift=0, activated=0,
                  lost_vs_original=0, lost_vs_parent=0)
    cases = []
    for row in rows:
        picks, branches = row["selected_mm"], row["branches"]
        outcome = branches[picks[name]]
        ok = int(outcome["lifted"])
        touch = int(outcome["sampled_table_contact"])
        totals["lifted"] += ok
        totals["contact"] += touch
        totals["clean_lift"] += ok * (1 - touch)
        totals["activated"] += int(picks[name] != 0)
        for ref in ("original", "parent"):
            totals["lost_vs_" + ref] += int(branches[picks[ref]]["lifted"]) * (1 - ok)
        if not ok or touch:
            cases.append({"yaw_deg": round(math.degrees(float(outcome["yaw"])) % 90, 2),
                          "mm": picks[name], "lifted": ok, "contact": touch})
    return totals, cases


def evaluate(arm, backend, parent, candidate, samples, view=None):
    policies = {"original": [], "parent": parent, "candidate": candidate,
                "fixed_0_30": FIXED, "always_10": ALWAYS}
    if backend == "replay":
        rows, versions = replay(arm, policies), {"source": f"assets/pilot/{arm}.csv"}
    else:
        rows, versions = simulate(arm, policies, samples, audit=(backend == "audit"), view=view)
    scores = {}
    counterexamples = []
    for name in policies:
        scores[name], cases = score(rows, name)
        if name == "candidate":
            counterexamples = cases[:12]
    old, new = scores["parent"], scores["candidate"]
    # Only a development choice. It has no status as an independent statistical test.
    if backend == "audit":
        decision = "report_only"
    elif new["lost_vs_original"] or new["lost_vs_parent"]:
        decision = "keep_parent_lost_lifts"
    elif new["contact"] > old["contact"]:
        decision = "keep_parent_more_contacts"
    elif new["clean_lift"] <= old["clean_lift"]:
        decision = "keep_parent_no_gain"
    else:
        decision = "provisional_candidate"
    return {"decision": decision, "policies": policies, "metrics": scores,
            "first_counterexamples": counterexamples, "environment": versions,
            "new_episodes": 0 if backend == "replay" else sum(len(r["branches"]) for r in rows),
            "pairs": rows}
