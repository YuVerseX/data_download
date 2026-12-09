#!/usr/bin/env python3
"""按经纬度范围从 Argo GDAC 下载剖面 NetCDF（默认南海），支持统计与断点跳过。"""
from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import math
import random
import re
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import requests
from tqdm import tqdm

BASE_URL = "https://data-argo.ifremer.fr"
INDEX_NAME, SELECTED_NAME, FAILED_NAME = "ar_index_global_prof.txt.gz", "index_selected.csv", "failed.txt"
DEFAULT_BBOX = (105.0, 121.0, 2.0, 25.0)
INDEX_MAX_AGE, MIN_YEAR, AVG_PROFILE_BYTES = 7 * 86400, 1997, 20 * 1024
CHUNK_SIZE, RETRIES, TIMEOUT, MAX_JOBS = 64 * 1024, 4, 60, 16
FATAL_HTTP = frozenset({400, 401, 403, 404, 410, 451})
NC_MAGIC, GZ_MAGIC = (b"CDF", b"\x89HDF"), (b"\x1f\x8b",)
_LOCAL, _SESSIONS, _LOCK = threading.local(), [], threading.Lock()


class Profile(NamedTuple):
    path: str
    date: str
    lat: float
    lon: float
    institution: str


def get_session() -> requests.Session:
    if (sess := getattr(_LOCAL, "session", None)) is None:
        sess = requests.Session()
        sess.headers.update({"User-Agent": "argo-downloader/2.0", "Accept-Encoding": "identity"})
        _LOCAL.session = sess
        with _LOCK:
            _SESSIONS.append(sess)
    return sess


def fmt_bytes(val: float) -> str:
    for u in ("B", "KiB", "MiB", "GiB"):
        if abs(val) < 1024:
            return f"{val:.2f} {u}"
        val /= 1024
    return f"{val:.2f} TiB"


def parse_years(spec: str) -> set[int]:
    max_year, years = time.gmtime().tm_year, set()
    for part in (p.strip() for p in spec.split(",") if p.strip()):
        m = re.fullmatch(r"(\d{4})(?:\s*-\s*(\d{4}))?", part)
        if not m:
            raise argparse.ArgumentTypeError(f"无法解析年份 {part!r}，如 2010 / 2010-2020")
        a, b = int(m[1]), int(m[2] or m[1])
        if a > b or a < MIN_YEAR or b > max_year:
            raise argparse.ArgumentTypeError(f"年份 {part!r} 超出可用范围 {MIN_YEAR}-{max_year}")
        years.update(range(a, b + 1))
    if not years:
        raise argparse.ArgumentTypeError("未指定有效年份")
    return years


def has_magic(path: Path, prefixes: tuple[bytes, ...]) -> bool:
    try:
        if not path.is_file() or path.stat().st_size <= 4:
            return False
        with path.open("rb") as fh:
            head = fh.read(4)
        return any(head.startswith(p) for p in prefixes)
    except OSError:
        return False


def is_valid_gzip(path: Path) -> bool:
    if not has_magic(path, GZ_MAGIC):
        return False
    try:
        with gzip.open(path, "rb") as fh:
            while fh.read(CHUNK_SIZE):
                pass
        return True
    except (OSError, EOFError, gzip.BadGzipFile):
        return False


def float_id(path: str) -> str:
    parts = path.split("/")
    return parts[1] if len(parts) > 1 else ""


def http_download(url: str, target: Path, prefixes: tuple[bytes, ...],
                  stop: threading.Event | None = None, check_gzip: bool = False) -> int:
    part, last_err = target.with_name(target.name + ".part"), "未知错误"
    try:
        for attempt in range(1, RETRIES + 1):
            if stop is not None and stop.is_set():
                return 0
            try:
                with get_session().get(url, stream=True, timeout=TIMEOUT) as resp:
                    if resp.status_code in FATAL_HTTP:
                        raise ValueError(f"HTTP {resp.status_code} {resp.reason}")
                    resp.raise_for_status()
                    expected = resp.headers.get("Content-Length")
                    enc = (resp.headers.get("Content-Encoding") or "").strip().lower()
                    size = 0
                    with part.open("wb") as out:
                        for chunk in resp.iter_content(CHUNK_SIZE):
                            if stop is not None and stop.is_set():
                                return 0
                            if chunk:
                                out.write(chunk)
                                size += len(chunk)
                if expected and expected.isdigit() and enc in ("", "identity") and size != int(expected):
                    raise RuntimeError(f"文件大小不完整（{size} / {expected}）")
                if check_gzip:
                    if not is_valid_gzip(part):
                        raise RuntimeError("gzip 完整性校验失败或文件截断")
                elif not has_magic(part, prefixes):
                    raise RuntimeError("文件头校验失败或文件为空")
                part.replace(target)
                return size
            except ValueError:
                raise
            except (requests.RequestException, OSError, RuntimeError) as exc:
                last_err = str(exc) or type(exc).__name__
            finally:
                part.unlink(missing_ok=True)
            if attempt < RETRIES and (stop is None or not stop.is_set()):
                delay = min(2 ** attempt, 30) + random.uniform(0, 1)
                if stop is not None:
                    stop.wait(delay)
                else:
                    time.sleep(delay)
        raise RuntimeError(last_err)
    finally:
        part.unlink(missing_ok=True)


def read_index(cache: Path, bbox: tuple[float, float, float, float],
               years: set[int] | None, mode: str) -> list[Profile]:
    west, east, south, north = bbox
    selected: list[Profile] = []
    with gzip.open(cache, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#") or line.startswith("file,"):
                continue
            f = line.rstrip("\n").split(",")
            if len(f) < 7 or not f[2] or not f[3]:
                continue
            try:
                lat, lon = float(f[2]), float(f[3])
            except ValueError:
                continue
            lon_adj = lon + 360.0 if east > 180.0 and lon < west else lon
            if not (south <= lat <= north and west <= lon_adj <= east):
                continue
            dt, path = f[1], f[0]
            if years is not None and (len(dt) < 4 or not dt[:4].isdigit() or int(dt[:4]) not in years):
                continue
            if mode != "all" and not path.rsplit("/", 1)[-1].startswith(mode):
                continue
            selected.append(Profile(path, dt, lat, lon, f[6]))
    selected.sort(key=lambda p: (p.date, p.path))
    return selected


def summarize(profiles: list[Profile], bbox: tuple[float, float, float, float]) -> None:
    w, e, s, n = bbox
    print(f"\n范围: {w}..{e}°E, {s}..{n}°N | 剖面: {len(profiles)} 条")
    if not profiles:
        return
    floats = {fid for p in profiles if (fid := float_id(p.path))}
    dated = [p for p in profiles if len(p.date) >= 4 and p.date[:4].isdigit()]
    modes = Counter("D" if p.path.rsplit("/", 1)[-1].startswith("D") else "R" for p in profiles)
    print(f"浮标: {len(floats)} 个 | 预计体积: {fmt_bytes(len(profiles) * AVG_PROFILE_BYTES)} "
          f"| 延时 D: {modes['D']} ({modes['D'] * 100 / len(profiles):.1f}%) | 实时 R: {modes['R']}")
    if dated:
        per_year = Counter(int(p.date[:4]) for p in dated)
        print(f"时间跨度: {dated[0].date[:8]} .. {dated[-1].date[:8]} | 年份分布: "
              + ", ".join(f"{yr}:{per_year[yr]}" for yr in sorted(per_year)))


def download_all(profiles: list[Profile], out_dir: Path, jobs: int, overwrite: bool) -> tuple[int, int, list[str], bool]:
    root, done, skipped, failures, stop, interrupted = out_dir / "dac", 0, 0, [], threading.Event(), False

    def worker(prof: Profile) -> tuple[str, str]:
        if stop.is_set():
            return "aborted", ""
        target = root / prof.path
        try:
            if not overwrite and has_magic(target, NC_MAGIC):
                return "exists", ""
            target.parent.mkdir(parents=True, exist_ok=True)
            http_download(f"{BASE_URL}/dac/{prof.path}", target, NC_MAGIC, stop=stop)
            return ("aborted", "") if stop.is_set() else ("done", "")
        except Exception as exc:
            return "failed", str(exc) or type(exc).__name__

    it, in_flight = iter(profiles), {}
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=jobs)
    still: set[concurrent.futures.Future[tuple[str, str]]] = set()
    try:
        with tqdm(total=len(profiles), unit="个", desc="剖面", disable=None) as pbar:
            while True:
                while len(in_flight) < jobs * 8 and (prof := next(it, None)) is not None:
                    in_flight[pool.submit(worker, prof)] = prof
                if not in_flight:
                    break
                ready, _ = concurrent.futures.wait(in_flight, return_when=concurrent.futures.FIRST_COMPLETED)
                for fut in ready:
                    prof = in_flight.pop(fut)
                    status, detail = fut.result()
                    done, skipped = done + (status == "done"), skipped + (status == "exists")
                    if status == "failed":
                        failures.append(f"{prof.path}\t{detail}")
                    pbar.update(1)
    except KeyboardInterrupt:
        interrupted = True
        stop.set()
        for fut in in_flight:
            fut.cancel()
        running = [fut for fut in in_flight if not fut.done()]
        if running:
            _, still = concurrent.futures.wait(running, timeout=5.0)
        raise
    finally:
        pool.shutdown(wait=not (interrupted and still), cancel_futures=True)
    return done, skipped, failures, bool(still)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="按经纬度范围从 Argo GDAC 下载剖面 NetCDF（默认南海）。")
    p.add_argument("--bbox", nargs=4, type=float, default=list(DEFAULT_BBOX), metavar=("W", "E", "S", "N"),
                   help="经纬度范围 W E S N（默认 105 121 2 25）")
    p.add_argument("--years", type=parse_years, help="限定年份，如 2010-2020 或 2010,2013-2015")
    p.add_argument("--mode", choices=("all", "D", "R"), default="all", help="模式：D 延时、R 实时、all 全部")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/argo"), help="输出目录（默认 data/argo）")
    p.add_argument("-j", "--jobs", type=int, default=4, help=f"并发数，1..{MAX_JOBS}（默认 4）")
    p.add_argument("--refresh-index", action="store_true", help="强制重新下载全局索引")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的有效剖面")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅筛选统计，不创建目录或下载剖面")
    args = p.parse_args(argv)
    w, e, s, n = args.bbox
    if not all(math.isfinite(v) for v in args.bbox) or not (-180.0 <= w < e <= 360.0 and (e - w) <= 360.0 and -90.0 <= s < n <= 90.0):
        p.error("bbox 须满足 -180 <= W < E <= 360、E - W <= 360 且 -90 <= S < N <= 90")
    if not 1 <= args.jobs <= MAX_JOBS:
        p.error(f"--jobs 须在 1..{MAX_JOBS} 之间")
    keep_sessions = False
    try:
        bbox, out_dir = (w, e, s, n), args.output.expanduser().resolve()
        cache = out_dir / INDEX_NAME
        use_cached = (not args.refresh_index and cache.is_file()
                      and (time.time() - cache.stat().st_mtime) < INDEX_MAX_AGE and is_valid_gzip(cache))

        if args.dry_run:
            if use_cached:
                profiles = read_index(cache, bbox, args.years, args.mode)
            else:
                with tempfile.TemporaryDirectory(prefix="argo-idx-") as tmp:
                    tmp_idx = Path(tmp) / INDEX_NAME
                    print(f"临时拉取索引（不创建输出目录）: {BASE_URL}/{INDEX_NAME}")
                    http_download(f"{BASE_URL}/{INDEX_NAME}", tmp_idx, GZ_MAGIC, check_gzip=True)
                    profiles = read_index(tmp_idx, bbox, args.years, args.mode)
            summarize(profiles, bbox)
            print("\n--dry-run：未创建目录，未下载剖面")
            return 0

        out_dir.mkdir(parents=True, exist_ok=True)
        if not use_cached:
            print(f"下载索引 {BASE_URL}/{INDEX_NAME}")
            print(f"索引就绪（{fmt_bytes(http_download(f'{BASE_URL}/{INDEX_NAME}', cache, GZ_MAGIC, check_gzip=True))}）")
        profiles = read_index(cache, bbox, args.years, args.mode)
        summarize(profiles, bbox)
        sel_target, sel_part = out_dir / SELECTED_NAME, out_dir / f"{SELECTED_NAME}.part"
        try:
            with sel_part.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write("file,date,latitude,longitude,institution,mode,float_id\n")
                for x in profiles:
                    tag = "D" if x.path.rsplit("/", 1)[-1].startswith("D") else "R"
                    fh.write(f"{x.path},{x.date},{x.lat},{x.lon},{x.institution},{tag},{float_id(x.path)}\n")
            sel_part.replace(sel_target)
        finally:
            sel_part.unlink(missing_ok=True)
        if not profiles:
            return 0

        print(f"\n开始下载 {len(profiles)} 个剖面到 {out_dir / 'dac'}，并发 {args.jobs}")
        done, skipped, failures, keep_sessions = download_all(profiles, out_dir, args.jobs, args.overwrite)
        print(f"\n汇总：新下载 {done}，跳过 {skipped}，失败 {len(failures)}")
        report = out_dir / FAILED_NAME
        if failures:
            report.write_text("\n".join(failures) + "\n", encoding="utf-8")
            print(f"失败清单已写入 {report}", file=sys.stderr)
            return 1
        report.unlink(missing_ok=True)
        return 0
    except KeyboardInterrupt:
        keep_sessions = True
        print("\n已中断，重跑相同命令可继续。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    finally:
        if not keep_sessions:
            with _LOCK:
                for s in _SESSIONS:
                    s.close()
                _SESSIONS.clear()


if __name__ == "__main__":
    raise SystemExit(main())
