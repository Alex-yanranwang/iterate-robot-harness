"""Offline integration test. Real Lift + offscreen renderer, scripted loopback model replies."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]


class Mock(BaseHTTPRequestHandler):
    images = 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        system, user = [m["content"] for m in request["messages"]]
        vision = isinstance(user, list)
        assert self.path == ("/vision" if vision else "/text")
        assert request["model"] == ("visual" if vision else "text")
        assert self.headers.get("Authorization") == ("Bearer key-b" if vision else "Bearer key-a")
        if vision:
            raw = user[1]["image_url"]["url"]
            assert raw.startswith("data:image/jpeg;base64,")
            assert base64.b64decode(raw.split(",")[1]).startswith(b"\xff\xd8")
            Mock.images += 1
            user = user[0]["text"]
        info = json.loads(user)
        assert "audit" not in user and "poses" not in info
        n = info["completed_rounds"]
        if vision:
            assert len(info["view_rows"]) == 2
        if "options" in info:
            reply = {"pick": "explore", "reason": "test selector"}
        elif n == 0 or (n == 1 and vision):
            mm = 18 if vision else (20 if "寻找与当前规则" in system else 19)
            reply = {"hypothesis": "scripted test", "falsifier": "a lost lift",
                     "rules": [{"start": 0, "width": 90, "mm": mm}]}
        elif "寻找与当前规则" in system:
            reply = {"stop": True}
        else:
            reply = "请确认能否继续？"
        message = reply if isinstance(reply, str) else json.dumps(reply)
        body = json.dumps({"choices": [{"message": {"content": message}}]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)


def test(work):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Mock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    addr = "http://127.0.0.1:" + str(server.server_port)
    env = dict(os.environ, HARNESS_MODEL="text", HARNESS_CHAT_URL=addr + "/text",
               HARNESS_VISION_MODEL="visual", HARNESS_VISION_URL=addr + "/vision",
               HARNESS_API_KEY="key-a", HARNESS_VISION_API_KEY="key-b")
    # Panda's baseline is saturated in the pilot. Use different heights to test the pipeline.
    args = [sys.executable, str(ROOT / "scripts/overnight.py"), "--work", str(work),
            "--arm", "Panda", "--samples", "3", "--confirm-samples", "4", "--hours", "0.15"]
    try:
        for rounds in (1, 3, 3):
            subprocess.run(args + ["--rounds", str(rounds)], env=env, check=True, stdin=subprocess.DEVNULL)
        assert Mock.images == 2
        records = [json.loads(p.read_text()) for p in sorted(work.glob("round-*.json"))]
        assert [r["source"]["selected"] for r in records] == ["explore", "vision", "fallback"]
        assert records[1]["source"]["agents"]["refine"]["error"] == "invalid_response_or_endpoint"
        assert records[1]["source"]["agents"]["explore"]["error"] == "abstained"
        assert len(list(work.glob("view-*.jpg"))) == 2
        assert all("key-a" not in p.read_text() and "key-b" not in p.read_text()
                   for p in work.glob("*.json"))
        print("Passed parallel proposals, review, two real JPEGs, abstention, question, fallback, resume.")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        test(Path(d))
