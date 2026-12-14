"""File interface for a resident agent with native subagents and image tools."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

from jobs import prompt_for, validate_reply
from run import dump, read, save_new

ACTIVE = {"proposing", "screening", "confirming"}


def exchange(work, payload, guard, deadline):
    role, info = payload["role"], payload["info"]
    n = info["completed_rounds"]
    ident = f"{n+1:06d}-{role}-{uuid.uuid4().hex[:12]}"
    folder = work / "inbox"
    task = folder / (ident + ".task.json")
    answer = folder / (ident + ".reply.json")
    end = min(deadline, time.monotonic() + payload["timeout"])
    request = dict(id=ident, pid=os.getpid(), role=role, instruction=prompt_for(role), context=info,
                   expires_unix=time.time() + end - time.monotonic())
    if role == "vision":
        request["image"] = str((work / f"view-after-{n:06d}.jpg").resolve())
    save_new(task, request)
    try:
        while time.monotonic() < end:
            guard()
            if answer.is_file():
                try:
                    if answer.stat().st_size > 65536:
                        return {"error": "reply_too_large"}
                    return validate_reply(role, info, read(answer), {"model": "native-agent"})
                except (ValueError, RecursionError):
                    return {"error": "invalid_reply"}
            time.sleep(0.2)
        guard()
        return {"error": "timeout"}
    finally:
        task.unlink(missing_ok=True)
        answer.unlink(missing_ok=True)


def pending(work):
    items = []
    if not (work / "status.json").exists():
        return items
    status = read(work / "status.json")
    if status["phase"] != "proposing":
        return items
    for task in sorted((work / "inbox").glob("*.task.json")):
        try:
            info = read(task)
            if info.get("pid") != status["pid"] or info["expires_unix"] < time.time():
                continue
            if (task.parent / (info["id"] + ".reply.json")).exists():
                continue
            items.append(dict(id=info["id"], role=info["role"], task=str(task.resolve()),
                              seconds_left=max(0, int(info["expires_unix"] - time.time()))))
        except FileNotFoundError:
            continue
    return items


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, default=Path("runs/night-01"))
    p.add_argument("--wait", type=int, default=60)
    p.add_argument("--reply", help="Task ID. Read one JSON reply from stdin.")
    a = p.parse_args()
    if a.reply:
        if not re.fullmatch(r"\d{6}-(refine|explore|vision|judge)-[a-f0-9]{12}", a.reply):
            p.error("invalid task id")
        if a.reply not in {item["id"] for item in pending(a.work)}:
            sys.exit("task already answered or expired")
        data = json.loads(sys.stdin.buffer.read(65537))
        save_new(a.work / "inbox" / (a.reply + ".reply.json"), data)
        return
    end = time.monotonic() + a.wait
    while True:
        status = a.work / "status.json"
        phase = read(status)["phase"] if status.exists() else "starting"
        if phase in ACTIVE:
            try:
                os.kill(read(status)["pid"], 0)
            except ProcessLookupError:
                print(dump({"phase": "process_missing", "tasks": []}))
                return
        items = pending(a.work)
        if items or (phase not in ACTIVE and phase != "starting") or time.monotonic() >= end:
            print(dump({"phase": phase, "tasks": items}))
            return
        time.sleep(0.5)


if __name__ == "__main__":
    main()
