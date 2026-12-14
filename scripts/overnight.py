"""Bounded, resumable, noninteractive Lift development. Linux and macOS, Python 3.12."""
import argparse
from collections import Counter
import datetime as dt
import fcntl
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from experiment import ARMS, ROOT, validate_proposal
from inbox import exchange
from run import dump, endpoint, read, save_new, state, summary
from team import choose, remember


class Halt(Exception):
    pass


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def reached(result, args):
    check = result.get("confirmation")
    if result["decision"] != "provisional_candidate" or not check:
        return False
    m = check["metrics"]["candidate"]
    return (m["n"] == args.confirm_samples and m["lost_vs_original"] == m["lost_vs_parent"] == 0
            and m["lifted"] / m["n"] >= args.min_lift
            and m["contact"] / m["n"] <= args.max_contact)


class Night:
    def __init__(self, args):
        self.args = args
        self.path = args.work
        self.start = time.monotonic()
        self.deadline = self.start + 3600 * args.hours
        self.stats = dict(pid=os.getpid(), started_utc=now(), hours=args.hours, rounds=args.rounds,
                          mode=args.mode, arm=args.arm,
                          vision=args.vision, completed=0, selected=Counter(), calls_attempted=0,
                          valid_vision_proposals=0, completed_episodes=0, current_rules=[])
        self.memory = {}
        self.last = None
        self.hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted((ROOT / "scripts").glob("*.py"))}

    def status(self, phase):
        self.stats.update(phase=phase, updated_utc=now(),
                          elapsed_seconds=round(time.monotonic() - self.start, 1))
        temp = self.path / ".status.tmp"
        temp.write_text(dump(self.stats) + "\n", encoding="utf-8")
        os.replace(temp, self.path / "status.json")
        print(now(), phase, "rounds", self.stats["completed"], "episodes",
              self.stats["completed_episodes"], "selected", dict(self.stats["selected"]), flush=True)

    def guard(self):
        if (self.path / "STOP").exists():
            raise Halt("stopped")
        if time.monotonic() >= self.deadline:
            raise Halt("time_limit")

    def job(self, task, payload, seconds):
        self.guard()
        if task == "request" and self.args.mode == "native":
            return exchange(self.path, payload, self.guard, self.deadline)
        # A separate process also bounds slow streams and isolates renderer failures.
        with tempfile.TemporaryDirectory(dir=self.path) as tmp, tempfile.TemporaryFile() as data:
            out = Path(tmp) / "result.json"
            data.write(dump(payload).encode())
            data.seek(0)
            end = time.monotonic() + seconds
            command = [sys.executable, str(ROOT / "scripts" / "jobs.py"), task, str(out)]
            with subprocess.Popen(command, stdin=data, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE) as proc:
                try:
                    while True:
                        self.guard()
                        remaining = min(end, self.deadline) - time.monotonic()
                        if remaining <= 0:
                            self.guard()
                            return {"error": "timeout"}
                        try:
                            _, errors = proc.communicate(timeout=min(1, remaining))
                            break
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                if proc.returncode or not out.exists():
                    if task == "trial":
                        print(errors.decode(errors="replace")[-2000:], file=sys.stderr, flush=True)
                    return {"error": "worker_failed"}
                return read(out)

    def account(self, result):
        remember(self.memory, result)
        self.last = result
        src = result["source"]
        stats = self.stats
        stats["selected"][src["selected"]] += 1
        stats["completed"] += 1
        stats["completed_episodes"] += result["new_episodes"]
        stats["calls_attempted"] += len(src["agents"])
        stats["valid_vision_proposals"] += int("proposal" in src["agents"].get("vision", {}))
        stats["last_decision"] = result["decision"]
        stats["last_agent_errors"] = {k: v["error"] for k, v in src["agents"].items() if "error" in v}
        stats["last_render_error"] = src.get("render_error")
        if result["decision"] == "provisional_candidate":
            stats["current_rules"] = result["proposal"]["rules"]
            stats["accepted_round"] = result["round"]
            stats["accepted_check"] = result["confirmation"]["metrics"]

    def run(self):
        a = self.args
        parent, history = state(self.path, a.arm, "sim")
        for index in range(1, len(history) + 1):
            self.account(read(self.path / f"round-{index:06d}.json"))
        if self.last and reached(self.last, a):
            raise Halt("development_goal_met")
        while len(history) < a.rounds:
            self.guard()
            index = len(history) + 1
            plan = self.path / f"plan-{index:06d}.json"
            screen = self.path / f"screen-{index:06d}.json"
            output = self.path / f"round-{index:06d}.json"
            if not plan.exists():
                self.status("proposing")
                rows = self.last.get("view", {}).get("rows") if self.last and a.vision else None
                proposal, src = choose(a, self.job, parent, history, self.memory, rows)
                save_new(plan, {"proposal": proposal, "source": dict(src, mode=a.mode)})
            prepared = read(plan)
            rules = validate_proposal(prepared["proposal"], "sim")["rules"]
            params = dict(arm=a.arm, parent=parent, rules=rules)

            def trial(phase, count, capture):
                self.status(phase)
                data = self.job("trial", dict(params, samples=count, capture=capture), a.trial_timeout)
                if data.get("error") == "timeout":
                    self.status(phase)
                    data = self.job("trial", dict(params, samples=count, capture=capture), a.trial_timeout)
                if "error" in data:
                    raise RuntimeError(f"{phase} {data['error']}")
                return data

            if not screen.exists():
                save_new(screen, trial("screening", a.samples, a.vision and index % a.vision_every == 0))
            result = read(screen)
            if result["policies"]["candidate"] != rules or result["policies"]["parent"] != parent:
                raise RuntimeError("暂存的版本与本轮不一致")
            if result["decision"] == "provisional_candidate":
                check = trial("confirming", a.confirm_samples, False)
                result["confirmation"] = check
                result["screen_decision"] = result["decision"]
                result["new_episodes"] += check["new_episodes"]
                result["seconds"] += check["seconds"]
                if check["decision"] != "provisional_candidate":
                    result["decision"] = "confirmation_" + check["decision"]
                else:
                    parent = rules
            result.update(prepared, round=index, arm=a.arm, backend="sim", time_utc=now(),
                          code_sha256=self.hashes)
            save_new(output, result)
            plan.unlink(missing_ok=True)
            screen.unlink(missing_ok=True)
            history.append(summary(result))
            self.account(result)
            if reached(result, a):
                raise Halt("development_goal_met")
        raise Halt("round_limit")


def parse():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, default=Path("runs/night-01"))
    p.add_argument("--arm", choices=ARMS, default="Sawyer")
    p.add_argument("--mode", choices=["team", "native", "solo", "search"], default="team")
    p.add_argument("--hours", type=float, default=8)
    p.add_argument("--rounds", type=int, default=300, help="Total completed rounds, including resumed ones")
    p.add_argument("--samples", type=int, default=24)
    p.add_argument("--confirm-samples", type=int, default=96)
    p.add_argument("--min-lift", type=float, default=0.98)
    p.add_argument("--max-contact", type=float, default=0.10)
    p.add_argument("--timeout", type=int, default=120, help="Seconds per model request")
    p.add_argument("--trial-timeout", type=int, default=1800, help="Seconds per simulator batch")
    p.add_argument("--vision-every", type=int, default=1, help="Render after each Nth round, 0 disables")
    a = p.parse_args()
    if not (0 < a.hours <= 168 and 1 <= a.rounds <= 1000 and 1 <= a.samples <= 10000
            and 1 <= a.confirm_samples <= 10000 and 0 <= a.min_lift <= 1 and 0 <= a.max_contact <= 1
            and 1 <= a.timeout <= 3600 and 1 <= a.trial_timeout <= 86400 and 0 <= a.vision_every <= 1000):
        p.error("请检查时间、样本、轮数和目标区间")
    a.vision = a.vision_every > 0 and (a.mode == "native" or (
        a.mode == "team" and bool(os.getenv("HARNESS_VISION_MODEL", "").strip())))
    if a.mode in ("team", "solo"):
        endpoint()
    if a.vision and a.mode == "team":
        endpoint(True)
    for module in ("numpy", "mujoco", "robosuite"):
        if importlib.util.find_spec(module) is None:
            p.error(f"缺少 {module}，请先安装 requirements.txt")
    return a


def main():
    a = parse()
    a.work.mkdir(parents=True, exist_ok=True)
    with (a.work / ".night.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("同一工作目录已有任务运行")
        night = Night(a)
        cfg = a.work / "settings.json"
        settings = {k: vars(a)[k] for k in ("arm", "mode", "samples", "confirm_samples",
                                             "min_lift", "max_contact", "vision", "vision_every")}
        settings["models"] = [endpoint()[1]] if a.mode in ("team", "solo") else []
        if a.vision and a.mode == "team":
            settings["models"].append(endpoint(True)[1])
        if cfg.exists():
            if read(cfg) != settings:
                sys.exit("实验设置变化，请指定新的 --work")
        else:
            if any(a.work.glob("round-*.json")):
                sys.exit("请为夜跑选择空目录")
            save_new(cfg, settings)
        if any(a.work.glob("audit-after-*.json")):
            sys.exit("该版本已独立复测，请另开实验")
        try:
            night.run()
        except Halt as stop:
            night.status(str(stop))
        except KeyboardInterrupt:
            night.status("interrupted")
            raise
        except Exception:
            night.status("error")
            raise


if __name__ == "__main__":
    main()
