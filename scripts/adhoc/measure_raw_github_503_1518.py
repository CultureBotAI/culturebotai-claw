#!/usr/bin/env python3
"""Measure how long temporary raw.githubusercontent.com errors last.

Purpose: check the waits proposed in claw issue #1518 (2 s, then 5 s).
Inputs:  a claw commit SHA; requests four governed files once every two seconds.
Outputs: one status line per file on stdout ("." is 200), then how often a
         download starting at each sample would fail with one attempt and with
         three attempts (samples at +0, +2 and +8 s, the nearest to +0, +2, +7).
Date:    2026-12-26. Read-only, no credentials, standard library only.
"""

import sys
import threading
import time
import urllib.error
import urllib.request

SHA = sys.argv[1]
SAMPLES = int(sys.argv[2]) if len(sys.argv) > 2 else 30
BASE = f"https://raw.githubusercontent.com/CultureBotAI/culturebotai-claw/{SHA}/src/kg_microbe_governance/"
FILES = (
    "vendored_artifacts.json",
    "candidates.json",
    "artifacts/scripts/check_vendored_sync.py",
    "artifacts/workflows/pr-shepherd.yml",
)
results: dict[str, list[int]] = {name: [] for name in FILES}


def status(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            response.read()
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return 0


def probe(name: str, start: float) -> None:
    for index in range(SAMPLES):
        time.sleep(max(0.0, start + 2 * index - time.monotonic()))
        results[name].append(status(BASE + name))


begin = time.monotonic()
threads = [threading.Thread(target=probe, args=(name, begin)) for name in FILES]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()

one = three = total = 0
for name, codes in results.items():
    print(f"{name:45s} " + " ".join("." if code == 200 else str(code) for code in codes))
    for index in range(len(codes) - 4):
        total += 1
        one += codes[index] != 200
        three += all(codes[index + step] != 200 for step in (0, 1, 4))
print(f"starts={total} fail_one_attempt={one} fail_three_attempts={three}")
