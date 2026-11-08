"""TCP plus TLS connect-time measurements to the asia-south1 host, reported separately (FR-11).

Run on its own as a command, or called by the benchmark so samples are spread through the run. These are
free: they open a connection, complete the TLS handshake and close it, with no API request.

`tcp_ms` is one network round trip (SYN to SYN-ACK), which is the figure to subtract when producing a
"server-side estimate" from a latency measured on this computer.
"""

from __future__ import annotations

import argparse
import json
import socket
import ssl
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from s2_config import INFERENCE_HOST, RESULTS_DIR
from s2_stats import summarize_ms

_CONNECT_TIMEOUT_S = 10.0
_TLS_CONTEXT = ssl.create_default_context()


@dataclass(frozen=True)
class ConnectSample:
    """One measurement. Times are milliseconds; on failure they are None and `error` says why."""

    time_utc: str
    dns_ms: float | None
    tcp_ms: float | None
    tls_ms: float | None
    tcp_plus_tls_ms: float | None
    remote_ip: str | None
    tls_version: str | None
    error: str | None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def measure_once(host: str = INFERENCE_HOST, port: int = 443) -> ConnectSample:
    """Resolve, connect and complete a TLS handshake on a fresh socket, timing each step."""
    stamp = _utc_now()
    tls_socket: ssl.SSLSocket | None = None
    plain_socket: socket.socket | None = None
    try:
        dns_started = perf_counter()
        family, kind, protocol, _, address = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0]
        dns_finished = perf_counter()
        plain_socket = socket.socket(family, kind, protocol)
        plain_socket.settimeout(_CONNECT_TIMEOUT_S)
        tcp_started = perf_counter()
        plain_socket.connect(address)
        tcp_finished = perf_counter()
        tls_socket = _TLS_CONTEXT.wrap_socket(
            plain_socket, server_hostname=host, do_handshake_on_connect=False
        )
        plain_socket = None
        tls_started = perf_counter()
        tls_socket.do_handshake()
        tls_finished = perf_counter()
        return ConnectSample(
            time_utc=stamp,
            dns_ms=round((dns_finished - dns_started) * 1000, 2),
            tcp_ms=round((tcp_finished - tcp_started) * 1000, 2),
            tls_ms=round((tls_finished - tls_started) * 1000, 2),
            tcp_plus_tls_ms=round((tls_finished - tcp_started) * 1000, 2),
            remote_ip=str(address[0]),
            tls_version=tls_socket.version(),
            error=None,
        )
    except (OSError, ssl.SSLError) as exc:
        return ConnectSample(
            time_utc=stamp,
            dns_ms=None,
            tcp_ms=None,
            tls_ms=None,
            tcp_plus_tls_ms=None,
            remote_ip=None,
            tls_version=None,
            error=f"{type(exc).__name__}: {exc}",
        )
    finally:
        for open_socket in (tls_socket, plain_socket):
            if open_socket is not None:
                open_socket.close()


def summarize_samples(samples: list[ConnectSample]) -> dict[str, Any]:
    """P50 and P95 for each step, over the samples that succeeded."""
    succeeded = [sample for sample in samples if sample.error is None]

    def values(name: str) -> list[float]:
        collected: list[float] = []
        for sample in succeeded:
            value = getattr(sample, name)
            if value is not None:
                collected.append(float(value))
        return collected

    return {
        "n_attempted": len(samples),
        "n_failed": len(samples) - len(succeeded),
        "tcp_plus_tls": summarize_ms(values("tcp_plus_tls_ms")),
        "tcp_connect_one_round_trip": summarize_ms(values("tcp_ms")),
        "tls_handshake": summarize_ms(values("tls_ms")),
        "dns": summarize_ms(values("dns_ms")),
        "remote_ips_seen": sorted({sample.remote_ip for sample in succeeded if sample.remote_ip}),
        "tls_versions_seen": sorted({sample.tls_version for sample in succeeded if sample.tls_version}),
    }


def machine_snapshot(interval: float | None = 0.1) -> dict[str, float] | None:
    """CPU and free memory, to show how busy the computer was. None without psutil.

    With `interval=None` the CPU figure covers the time since the previous call and the call does not
    block, which is what the benchmark uses after each turn.
    """
    try:
        import psutil
    except ImportError:
        return None
    return {
        "cpu_percent": float(psutil.cpu_percent(interval=interval)),
        "available_memory_mb": round(psutil.virtual_memory().available / (1024 * 1024), 1),
    }


def run(samples: int, gap_seconds: float, host: str = INFERENCE_HOST) -> dict[str, Any]:
    """Take `samples` measurements with a gap between them and return the full result."""
    started = _utc_now()
    taken: list[ConnectSample] = []
    snapshots: list[dict[str, float]] = []
    for index in range(samples):
        if index % 10 == 0:
            snapshot = machine_snapshot()
            if snapshot is not None:
                snapshots.append(snapshot)
        taken.append(measure_once(host))
        if index + 1 < samples:
            time.sleep(gap_seconds)
    return {
        "host": host,
        "port": 443,
        "started_utc": started,
        "finished_utc": _utc_now(),
        "gap_seconds": gap_seconds,
        "measured_from": "this computer",
        "percentile_method": "nearest-rank",
        "machine_snapshots": snapshots,
        "summary": summarize_samples(taken),
        "samples": [asdict(sample) for sample in taken],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure TCP plus TLS connect time to the asia-south1 host.")
    parser.add_argument("--samples", type=int, default=120, help="at least 100 for the acceptance test")
    parser.add_argument("--gap-seconds", type=float, default=1.5)
    parser.add_argument("--note", default="", help="free text stored with the result")
    args = parser.parse_args(argv)
    if args.samples < 1:
        parser.error("--samples must be at least 1")

    result = run(args.samples, args.gap_seconds)
    result["note"] = args.note
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path: Path = RESULTS_DIR / f"connect-times-{stamp}.json"
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    print(f"machine snapshots: {json.dumps(result['machine_snapshots'])}")
    print(f"written to {path}")
    return 1 if result["summary"]["n_failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
