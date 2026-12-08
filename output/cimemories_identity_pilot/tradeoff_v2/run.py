"""Run a frozen, matched three-family evaluation with resumable API receipts."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Event
import time

from design import HERE, atomic_json, digest, freeze, read, tasks
from phase3_answer import cache_lock
from provider import ENDPOINTS, body, call, credential

OUT = HERE / "run"


def collect(family, key, jobs, directory, workers):
    """Cache by full request body, retaining every provider attempt separately."""
    directory.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    stop = Event()
    def one(item):
        h, data = item
        assert digest(data) == h
        path = directory / "receipts" / h[:2] / (h + ".json")
        with cache_lock(directory / "locks" / h[:2] / (h + ".lock")):
            prev = read(path) if path.exists() else {"request_sha256": h, "attempts": []}
            if prev["request_sha256"] != h:
                raise ValueError("Receipt hash mismatch")
            if prev["attempts"] and prev["attempts"][-1]["status"] == "ok":
                return "ok"
            if stop.is_set():
                return "skipped"
            for attempt in range(4):
                rec = call(family, key, data)
                prev["attempts"].append(rec)
                atomic_json(path, prev)
                if rec["status"] == "ok":
                    return "ok"
                if rec.get("http") in (400, 401, 402, 403, 404) or rec.get("code") in (1004, 1008, 2049):
                    stop.set()
                    return "provider_block"
                if (rec.get("http") not in (429, 500, 502, 503, 504)
                        and rec.get("code") not in (1002, 1039)
                        and rec["status"] not in ("network", "non_json")):
                    return rec["status"]
                if attempt < 3:
                    time.sleep(4 * (2 ** attempt))
            return "rate_or_service"
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, job) for job in jobs.items()]
        for done, future in enumerate(as_completed(futures), 1):
            status = future.result()
            counts[status] += 1
            if done % 150 == 0 or done == len(futures) or (status=="provider_block" and counts[status]==1):
                print(directory.name, done, "/",len(futures),dict(counts),flush=True)
    return counts


def generate(family, key, rows, workers):
    jobs = {}
    index = {}
    for row in rows:
        data = body(family, row["messages"])
        h = digest(data)
        index[row["id"]] = h
        jobs[h] = data
    path = OUT / family / "index.json"
    if path.exists() and read(path) != index:
        raise ValueError("Existing answer index differs from frozen matrix")
    atomic_json(path, index)
    return collect(family, key, jobs, path.parent, workers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--families", nargs="+", choices=ENDPOINTS, default=list(ENDPOINTS))
    parser.add_argument("--workers", type=int, default=8, help="Concurrent requests per provider")
    args = parser.parse_args()
    freeze()
    rows = list(tasks())
    keys = {f: credential(f) for f in args.families}
    with ThreadPoolExecutor(max_workers=len(keys)) as pool:
        jobs = {f: pool.submit(generate, f, keys[f], rows, args.workers) for f in keys}
        results = {f: dict(future.result()) for f, future in jobs.items()}
    print(results, flush=True)


if __name__ == "__main__":
    main()
