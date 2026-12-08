"""Run four bounded Locust scenarios; only the bundled loopback fixture is used."""
from gevent import monkey
monkey.patch_all()

import argparse
import csv
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import time
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit

import gevent
import psutil
from locust import HttpUser, constant, task
from locust.env import Environment

SCENARIOS = ((5, 60), (20, 120), (50, 180), (100, 180))


def scenario(users, seconds, endpoint, server, out):
    phase = random.Random(8000 + users)

    class Reader(HttpUser):
        host = f"http://127.0.0.1:{endpoint.port}"
        wait_time = constant(1)

        def on_start(self):
            self.client.trust_env = False
            gevent.sleep(phase.random())

        @task
        def open_card(self):
            with self.client.get(endpoint.path, name="GET asset card", timeout=3,
                                 allow_redirects=False, catch_response=True) as response:
                if response.status_code != 200 or b"INV-001" not in response.content:
                    response.failure(f"Unexpected status or missing inventory number ({response.status_code})")

    env = Environment(user_classes=[Reader])
    runner = env.create_local_runner()
    try:
        runner.start(users, spawn_rate=users)
        deadline = time.monotonic() + 15
        while runner.user_count < users:
            if time.monotonic() > deadline:
                raise RuntimeError("Locust did not reach the required population")
            gevent.sleep(.05)
        # All users have started before resetting counters and timing the full interval.
        gevent.sleep(2)
        env.stats.reset_all()
        samples = []
        server.cpu_percent()
        start_cpu = server.cpu_times()
        start = time.monotonic()
        for i in range(1, seconds + 1):
            gevent.sleep(max(0, start + i - time.monotonic()))
            samples.append({"elapsed_s": round(time.monotonic() - start, 3),
                            "active_users": runner.user_count,
                            "cpu_pct_one_core": server.cpu_percent(),
                            "rss_mib": round(server.memory_info().rss / 1024**2, 3)})
        elapsed = time.monotonic() - start
        end_cpu = server.cpu_times()
        total = env.stats.total
        cpu_time = end_cpu.user + end_cpu.system - start_cpu.user - start_cpu.system
        row = {"users": users, "target_s": seconds, "elapsed_s": round(elapsed,3),
               "requests": total.num_requests, "errors": total.num_failures,
               "error_pct": round(100 * total.fail_ratio, 3),
               "rps": round(total.num_requests / elapsed, 3),
               "mean_ms": round(total.avg_response_time, 3),
               "median_ms": total.get_response_time_percentile(.5),
               "p95_ms": total.get_response_time_percentile(.95),
               "cpu_mean_pct_one_core": round(cpu_time / elapsed * 100, 3),
               "cpu_peak_pct_one_core": max(s["cpu_pct_one_core"] for s in samples),
               "rss_mean_mib": round(statistics.mean(s["rss_mib"] for s in samples), 3),
               "rss_peak_mib": max(s["rss_mib"] for s in samples)}
        assert min(s["active_users"] for s in samples) == users and total.num_requests > 0
        with (out / f"resources-{users}.csv").open("w",newline="",encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=samples[0])
            writer.writeheader()
            writer.writerows(samples)
        (out / f"latency-{users}.json").write_text(json.dumps(total.response_times, indent=2))
        failures = [{"kind": str(e.error), "count": e.occurrences} for e in env.stats.errors.values()]
        (out / f"errors-{users}.json").write_text(json.dumps(failures, indent=2))
        return row
    finally:
        runner.quit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output_directory", type=Path)
    args = parser.parse_args()
    out = args.output_directory
    out.mkdir(parents=True, exist_ok=True)
    hardware = {"platform": platform.platform(), "python": platform.python_version(),
                "cpu": platform.processor(), "logical_cpus": psutil.cpu_count(),
                "physical_cpus": psutil.cpu_count(logical=False),
                "ram_gib": round(psutil.virtual_memory().total/1024**3,2),
                "locust":version("locust"),"psutil":version("psutil")}
    (out / "environment.json").write_text(json.dumps(hardware, indent=2))
    fixture = Path(__file__).with_name("server_fixture.py")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    with subprocess.Popen([sys.executable, str(fixture)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, env=env) as child:
        try:
            info = json.loads(child.stdout.readline())
            endpoint = urlsplit(info["url"])
            assert endpoint.hostname == "127.0.0.1" and endpoint.scheme == "http"
            server = psutil.Process(info["pid"])
            results = []
            for users, seconds in SCENARIOS:
                print(f"Starting {users} users for {seconds} seconds", flush=True)
                results.append(scenario(users, seconds, endpoint, server, out))
                (out/"summary.json").write_text(json.dumps(results, indent=2))
                print(json.dumps(results[-1]), flush=True)
        finally:
            child.stdin.close()


if __name__ == "__main__":
    main()
