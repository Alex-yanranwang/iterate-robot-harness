"""A bounded loop for a tool-enabled agent or a local chat-completions endpoint."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from experiment import ARMS, ROOT, PILOT, evaluate, validate_proposal


def dump(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_new(path, data):
    # Link a complete file once, so simultaneous writers cannot overwrite a round.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as temp:
        temp_path = Path(temp.name)
        temp.write(dump(data) + "\n")
    try:
        os.link(temp_path, path)
    except FileExistsError:
        raise ValueError(f"已有记录 {path}，请读取最新状态后再试") from None
    finally:
        temp_path.unlink(missing_ok=True)


def state(folder, arm, backend):
    previous = []
    parent = []
    for path in sorted(folder.glob("round-*.json")):
        item = read(path)
        if (item["arm"], item["backend"]) != (arm, backend):
            raise ValueError("同一 work 目录须保持 arm 和 backend 一致")
        if path.name != f"round-{len(previous)+1:06d}.json" or item["policies"]["parent"] != parent:
            raise ValueError(f"历史版本断链，请核对 {path}")
        if item["decision"] == "provisional_candidate":
            parent = item["proposal"]["rules"]
        previous.append(summary(item))
    return parent, previous


def summary(item):
    keys = ("round", "proposal", "decision", "metrics", "first_counterexamples", "new_episodes")
    brief = {k: item[k] for k in keys}
    if item.get("confirmation"):
        check = item["confirmation"]
        brief["development_check"] = {k: check[k] for k in
                                      ("decision", "metrics", "first_counterexamples")}
    return brief


def context(arm, backend, parent, previous, samples):
    initial = evaluate(arm, "replay", [], [], 32)
    return {"task": "Lift", "arm": arm, "backend": backend,
            "poses_per_round": 32 if backend == "replay" else samples,
            "allowed_mm": [0, 10, 20] if backend == "replay" else "integer 0..20",
            "pilot_only": {k: initial["metrics"][k] for k in ("original", "fixed_0_30", "always_10")},
            "pilot_original_counterexamples": initial["first_counterexamples"],
            "current_rules": parent, "completed_rounds": len(previous),
            "recent_development": previous[-3:]}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def endpoint(vision=False):
    separate = vision and bool(os.getenv("HARNESS_VISION_URL", "").strip())
    url = os.getenv("HARNESS_VISION_URL" if separate else "HARNESS_CHAT_URL", "").strip()
    model = os.getenv("HARNESS_VISION_MODEL" if vision else "HARNESS_MODEL", "").strip()
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
            or parsed.password or parsed.fragment or not model):
        raise ValueError("请检查内网完整对话端点与部署的模型 ID")
    key = os.getenv("HARNESS_VISION_API_KEY" if separate else "HARNESS_API_KEY")
    return url, model, key


def chat(prompt, info, timeout=180, image=None):
    url, model, key = endpoint(image is not None)
    content = dump(info)
    if image is not None:
        content = [{"type": "text", "text": content},
                   {"type": "image_url", "image_url": {"url": image}}]
    payload = {"model": model, "stream": False, "messages": [
        {"role": "system", "content": prompt}, {"role": "user", "content": content}]}
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(url, data=dump(payload).encode(), headers=headers)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with client.open(request, timeout=timeout) as response:
            body = json.loads(response.read(2_000_000))
    except urllib.error.HTTPError as exc:
        raise ValueError(f"内网对话端点返回 HTTP {exc.code}，本轮停止") from None
    except urllib.error.URLError:
        raise ValueError("无法连接已配置的内网端点，检查路由与证书") from None
    try:
        answer = body["choices"][0]["message"]["content"].strip()
        if answer.startswith(("```json\n", "```\n")) and answer.endswith("```"):
            answer = answer.split("\n", 1)[1][:-3].strip()
        usage = body.get("usage")
        counts = {k: usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                  if isinstance(usage, dict) and type(usage.get(k)) is int}
        return json.loads(answer), {"model": model, "usage": counts}
    except (KeyError, TypeError, AttributeError, IndexError, ValueError):
        raise ValueError("模型响应缺少可解析的 JSON 提案，本轮停止") from None


def ask(info):
    return chat((ROOT / "references" / "proposer.md").read_text(encoding="utf-8"), info)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["check", "context", "step", "auto", "audit"])
    cli.add_argument("--work", type=Path, default=Path("runs/sawyer-replay"))
    cli.add_argument("--arm", choices=ARMS, default="Sawyer")
    cli.add_argument("--backend", choices=["replay", "sim"], default="replay")
    cli.add_argument("--proposal", type=Path)
    cli.add_argument("--rounds", type=int, default=1)
    cli.add_argument("--samples", type=int)
    args = cli.parse_args()
    if args.command in ("auto", "step") and (args.work / "settings.json").exists():
        cli.error("夜间目录请用 overnight.py 续跑，勿混用 step 或 auto")
    if args.command == "check":
        subprocess.run([sys.executable, str(ROOT / "scripts" / "verify.py")], cwd=PILOT, check=True)
        return
    audit = args.command == "audit"
    count = args.samples if args.samples is not None else (96 if audit else 16)
    if not 1 <= count <= 10000 or not 1 <= args.rounds <= 100:
        cli.error("samples 应为 1–10000，rounds 应为 1–100")
    if args.samples is not None and args.backend == "replay" and not audit:
        cli.error("replay 固定使用 32 个历史初态，只有 sim 或 audit 能设置 samples")
    if (args.command == "step") != bool(args.proposal):
        cli.error("仅 step 需要 --proposal 文件")
    if args.command != "auto" and args.rounds != 1:
        cli.error("只有 auto 支持多轮")
    if audit and (args.work / ".night.lock").exists():
        import fcntl
        with (args.work / ".night.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                cli.error("夜跑尚未结束，请冻结版本后再独立复测")
            return execute(args, count, audit)
    return execute(args, count, audit)


def execute(args, count, audit):
    for _ in range(args.rounds):
        parent, history = state(args.work, args.arm, args.backend)
        index = len(history) + 1
        info = context(args.arm, args.backend, parent, history, count)
        if args.command == "context":
            print(dump(info))
            return
        started = time.monotonic()
        if audit:
            if not history:
                raise ValueError("缺少开发记录，请先运行 step 或 auto")
            filename = args.work / f"audit-after-{len(history):06d}.json"
            if filename.exists():
                raise ValueError(f"已存在独立复测 {filename}，请直接读该记录")
            proposal = {"rules": parent, "hypothesis": "冻结当前开发版独立复测",
                        "falsifier": "完整记录与原版及固定规则的所有得失"}
            source = {"mode": "audit"}
        else:
            filename = args.work / f"round-{index:06d}.json"
            if args.command == "auto":
                proposal, source = ask(info)
                source["mode"] = "chat"
                if proposal == {"stop": True}:
                    print("模型主动停止，无新提案")
                    return
            else:
                proposal, source = read(args.proposal), {"mode": "file"}
            validate_proposal(proposal, args.backend)
            if args.command == "auto" and args.backend == "replay" and any(
                    item["proposal"]["rules"] == proposal["rules"] for item in history):
                print("历史回放出现重复规则，停止以节约预算")
                return
        mode = "audit" if audit else args.backend
        result = evaluate(args.arm, mode, parent, proposal["rules"], count)
        result.update({"arm": args.arm, "round": len(history) if audit else index,
                       "backend": mode, "proposal": proposal, "source": source,
                       "time_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                       "seconds": round(time.monotonic() - started, 3),
                       "code_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                       for path in sorted((ROOT / "scripts").glob("*.py"))}})
        if audit:
            audit_parent, audit_history = state(args.work, args.arm, args.backend)
            if audit_parent != parent or len(audit_history) != len(history):
                raise ValueError("复测时开发版本改变，停止写入")
        save_new(filename, result)
        print(dump({"file": str(filename), **{key: result[key] for key in
                    ("backend", "decision", "proposal", "metrics", "new_episodes", "seconds")}}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, ImportError) as error:
        sys.exit(f"停止运行：{error}")
