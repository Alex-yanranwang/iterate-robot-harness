"""Independent proposals, optional paired vision and a constrained selector."""
import base64
from concurrent.futures import ThreadPoolExecutor
import math

from experiment import offset, validate_proposal
from jobs import view_rows
from run import context


def signature(rules):
    # Integer-degree interval boundaries make these 90 bins exact.
    return bytes(offset(rules, math.radians(i + 0.5)) for i in range(90))


def search(seen):
    for width in (30, 90, 45, 60, 20, 15, 10, 35, 25, 40, 50, 70, 80):
        for start in (range(0, 1) if width == 90 else range(0, 90, 5)):
            for mm in (10, 5, 3, 7, 1, 2, 4, 6, 8, 9, 11, 12, 15, 18, 20):
                rules = [dict(start=start, width=width, mm=mm)]
                if signature(rules) not in seen:
                    return {"rules": rules, "hypothesis": "在尚未测试的区间和高度组合上减少触桌并保留提起。",
                            "falsifier": "出现新增提起失败、触桌增加或未触桌的成功数没有提升。"}
    raise RuntimeError("local search exhausted")


def remember(memory, result):
    # Cumulative matched outcomes by yaw sector and height. Exclude any audits.
    for batch in (result, result.get("confirmation")):
        if not batch:
            continue
        for row in batch["pairs"]:
            branches = row["branches"]
            original = branches[0] if 0 in branches else branches["0"]
            start = int(math.degrees(original["yaw"]) % 90 // 15) * 15
            for mm, branch in branches.items():
                if not int(mm):
                    continue
                key = (start, int(mm))
                counts = memory.setdefault(key, [0, 0, 0, 0])
                counts[0] += 1
                counts[1] += original["lifted"] * (1 - branch["lifted"])
                counts[2] += original["sampled_table_contact"] - branch["sampled_table_contact"]
                counts[3] += branch["lifted"] * (1 - branch["sampled_table_contact"])


def choose(args, job, parent, history, memory, rows):
    seen = {signature([]), *(signature(r["proposal"]["rules"]) for r in history)}
    logs = {}
    if args.mode == "search":
        return search(seen), {"selected": "search", "agents": logs}

    info = context(args.arm, "sim", parent, history, args.samples)
    info.update(goal={"min_lift_rate": args.min_lift, "max_contact_rate": args.max_contact,
                      "max_lost_vs_original": 0},
                development_columns=["yaw_start_15deg", "mm", "n", "lost_vs_original",
                                     "contacts_saved_vs_original", "clean_lifts"],
                development_counts=[[*key, *values] for key, values in sorted(memory.items())])
    roles = ["solo"] if args.mode == "solo" else ["refine", "explore"]
    image = None
    render_error = None
    if rows:
        result = job("render", dict(arm=args.arm, rows=rows), 90)
        image = result.get("jpeg")
        if image:
            roles.append("vision")
            path = args.work / f"view-after-{len(history):06d}.jpg"
            path.write_bytes(base64.b64decode(image))
        else:
            render_error = result.get("error", "render_failed")

    def call(role):
        detail = info if role != "vision" else dict(info, view_rows=view_rows(rows))
        payload = dict(role=role, info=detail, timeout=args.timeout,
                       jpeg=image if role == "vision" else None)
        return job("request", payload, args.timeout + 3)

    with ThreadPoolExecutor(max_workers=len(roles)) as pool:
        logs.update(zip(roles, pool.map(call, roles)))
    options = {}
    for name, reply in logs.items():
        if "proposal" in reply:
            key = signature(reply["proposal"]["rules"])
            if key in seen:
                reply["error"] = "duplicate_or_noop"
            else:
                seen.add(key)
                options[name] = reply["proposal"]
    if len(options) > 1:
        logs["judge"] = job("request", dict(role="judge", info=dict(info, options=options),
                                            timeout=args.timeout), args.timeout + 3)
    if options:
        winner = logs.get("judge", {}).get("pick") or list(options)[len(history) % len(options)]
        proposal = options[winner]
    else:
        winner = "fallback"
        proposal = search(seen)
    return validate_proposal(proposal, "sim"), {"selected": winner, "agents": logs,
                                               "render_error": render_error}
