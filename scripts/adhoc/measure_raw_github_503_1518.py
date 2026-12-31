#!/usr/bin/env python3
"""Measure how long temporary raw.githubusercontent.com errors last.

Purpose: check the waits proposed in claw issue #1518 (2 s, then 5 s).
Inputs:  a claw commit SHA; requests four governed files once every two seconds.
Outputs: one status line per file on stdout ("." is 200), then how often a
         download starting at each sample would fail with one attempt and with
         three attempts (samples at +0, +2 and +8 s, the nearest to +0, +2, +7).
         As in the checker, only HTTP 500, 502, 503 and 504 are retried.
Limit:   a request slower than two seconds delays the samples after it.
Run:     PR #1521 used SHA 1e99937d17560ce5e750aa01514573373af578d6 and the
         default 28 samples, which give 96 starts.
Date:    2026-12-26. Read-only, no credentials, standard library only.
"""

import sys
import threading
import time
import urllib.error
import urllib.request

SHA = sys.argv[1]
SAMPLES = int(sys.argv[2]) if len(sys.argv) > 2 else 28
BASE = f"https://raw.githubusercontent.com/CultureBotAI/culturebotai-claw/{SHA}/src/kg_microbe_governance/"
FILES = (
    "vendored_artifacts.json",
    "candidates.json",
    "artifacts/scripts/check_vendored_sync.py",
    "artifacts/workflows/pr-shepherd.yml",
)
RETRIED = {500, 502, 503, 504}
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


def fails(attempts: list[int]) -> bool:
    for code in attempts:
        if code == 200:
            return False
        if code not in RETRIED:
            return True
    return True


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
        three += fails([codes[index + step] for step in (0, 1, 4)])
print(f"starts={total} fail_one_attempt={one} fail_three_attempts={three}")
