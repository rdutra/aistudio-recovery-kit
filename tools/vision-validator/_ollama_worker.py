#!/usr/bin/env python3
"""Internal Ollama API worker; parent starts it under AI Studio's shared GPU lock."""
import argparse
import base64
import json
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--prompt-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("images", nargs="+", type=Path)
    args = parser.parse_args()
    body = {"model": args.model, "stream": False, "format": "json", "keep_alive": 0, "messages": [{"role": "user", "content": args.prompt_file.read_text(), "images": [base64.b64encode(p.read_bytes()).decode("ascii") for p in args.images]}], "options": {"temperature": 0}}
    req = urllib.request.Request(args.base_url.rstrip("/") + "/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=args.timeout) as response:
        result = json.loads(response.read())
    parsed = json.loads(result["message"]["content"])
    args.output.write_text(json.dumps(parsed, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"done": result.get("done"), "eval_count": result.get("eval_count")}))


if __name__ == "__main__":
    main()
