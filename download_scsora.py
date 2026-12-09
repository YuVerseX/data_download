#!/usr/bin/env python3
"""下载 SCSORA 逐日再分析年度 NetCDF 原件，支持断点续传与大小校验。"""
from __future__ import annotations

import argparse
import os
import random
import re
import shutil
import sys
import time
from datetime import date
from pathlib import Path

import requests
from tqdm import tqdm

BASE_URL = "https://www.hellosea.org.cn/SCSORA"
FILENAME, MIN_YEAR, CHUNK_SIZE, RETRIES, TIMEOUT = "SCSORA_daily_{year}.nc", 2001, 256 * 1024, 10, 60
FATAL_HTTP = frozenset({400, 401, 403, 404, 405, 410, 416, 451})


def parse_years(spec: str) -> list[int]:
    max_year, years = date.today().year, set()
    for part in (p.strip() for p in spec.split(",") if p.strip()):
        m = re.fullmatch(r"(\d{4})(?:\s*-\s*(\d{4}))?", part)
        if not m:
            raise argparse.ArgumentTypeError(f"无法解析年份 {part!r}，如 2001 / 2001-2005")
        a, b = int(m[1]), int(m[2] or m[1])
        if a > b or a < MIN_YEAR or b > max_year:
            raise argparse.ArgumentTypeError(f"年份 {part!r} 须有序且在 {MIN_YEAR}-{max_year} 内")
        years.update(range(a, b + 1))
    if not years:
        raise argparse.ArgumentTypeError("未指定任何年份")
    return sorted(years)


def fmt_bytes(val: float) -> str:
    for u in ("B", "KiB", "MiB", "GiB"):
        if abs(val) < 1024:
            return f"{val:.2f} {u}"
        val /= 1024
    return f"{val:.2f} TiB"


def head_remote(session: requests.Session, url: str) -> tuple[int, str | None]:
    last_err = "未知错误"
    for attempt in range(1, RETRIES + 1):
        try:
            r = session.head(url, timeout=TIMEOUT, allow_redirects=True)
            if r.status_code in FATAL_HTTP:
                raise ValueError(f"HTTP {r.status_code} {r.reason}")
            r.raise_for_status()
            if (length := r.headers.get("Content-Length")) is None:
                raise ValueError("服务器未返回 Content-Length，无法校验大小")
            return int(length), r.headers.get("ETag")
        except ValueError:
            raise
        except requests.RequestException as exc:
            last_err = str(exc) or type(exc).__name__
        if attempt < RETRIES:
            time.sleep(min(2 ** attempt, 30) + random.uniform(0, 1))
    raise RuntimeError(f"HEAD 查询失败：{last_err}")


def validate_range(resp: requests.Response, offset: int, total: int) -> None:
    if offset == 0:
        if resp.status_code != 200:
            raise ValueError(f"期望 HTTP 200，实际 {resp.status_code}")
        return
    if resp.status_code != 206:
        raise ValueError(f"服务器未接受断点续传（HTTP {resp.status_code}），可加 --overwrite 重下")
    cr = resp.headers.get("Content-Range", "").strip()
    m = re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+)", cr)
    if not m or int(m[1]) != offset or int(m[3]) != total:
        raise ValueError(f"Content-Range 不匹配（期望 offset={offset} total={total}，实际 {cr!r}）")


def download_one(session: requests.Session, year: int, out_dir: Path, overwrite: bool, label: str) -> str:
    name = FILENAME.format(year=year)
    url, target, part = f"{BASE_URL}/{name}", out_dir / name, out_dir / f"{name}.part"
    remote_size, etag = head_remote(session, url)

    if target.exists() and not overwrite:
        size = target.stat().st_size
        if size == remote_size:
            print(f"{label} [SKIP] {name} ({fmt_bytes(size)})")
            return "exists"
        raise RuntimeError(f"{name} 已存在但大小不符（本地 {size} / 远端 {remote_size}），请加 --overwrite 重下")
    out_dir.mkdir(parents=True, exist_ok=True)
    offset = part.stat().st_size if part.exists() else 0
    if offset > remote_size:
        if overwrite:
            part.unlink(missing_ok=True)
            offset = 0
        else:
            raise RuntimeError(f"{part.name} 超过远端大小（{offset} > {remote_size}），请加 --overwrite 重下")
    print(f"{label} [GET]  {name} ({fmt_bytes(remote_size)}" + (f"，续传自 {fmt_bytes(offset)}" if offset else "") + ")")

    part.open("ab").close()
    consecutive = 0
    with tqdm(total=remote_size, initial=offset, unit="B", unit_scale=True, unit_divisor=1024,
              desc=label, disable=None) as pbar, part.open("r+b") as fh:
        fh.seek(0, os.SEEK_END)
        while offset < remote_size:
            headers = {"Range": f"bytes={offset}-", **({"If-Range": etag} if etag else {})} if offset > 0 else {}
            err = ""
            try:
                with session.get(url, headers=headers, stream=True, timeout=TIMEOUT) as resp:
                    if resp.status_code in FATAL_HTTP:
                        raise ValueError(f"HTTP {resp.status_code} {resp.reason}")
                    resp.raise_for_status()
                    if offset > 0 and resp.status_code == 200 and overwrite:
                        tqdm.write(f"{label} 远端文件已变更或不支持续传（HTTP 200），--overwrite 从零重下", file=sys.stderr)
                        fh.seek(0)
                        fh.truncate(0)
                        offset = 0
                        pbar.reset(total=remote_size)
                    else:
                        validate_range(resp, offset, remote_size)
                    for chunk in resp.iter_content(CHUNK_SIZE):
                        if chunk:
                            fh.write(chunk)
                            pbar.update(len(chunk))
            except ValueError:
                raise
            except (requests.RequestException, OSError) as exc:
                err = str(exc) or type(exc).__name__
            fh.flush()
            current = os.fstat(fh.fileno()).st_size
            consecutive, offset = (0 if current > offset else consecutive + 1), current
            if offset >= remote_size:
                break
            if consecutive >= RETRIES:
                raise RuntimeError(f"连续 {RETRIES} 次无进展（{err or '连接中断'}），已保留 {fmt_bytes(offset)}")
            delay = min(2 ** consecutive, 30) + random.uniform(0, 1)
            tqdm.write(f"{label} {err or '连接中断'}，已就绪 {fmt_bytes(offset)}，{delay:.0f}s 后重试", file=sys.stderr)
            time.sleep(delay)

    if part.stat().st_size != remote_size:
        raise RuntimeError(f"大小校验失败：期望 {remote_size}，实际 {part.stat().st_size}")
    part.replace(target)
    print(f"{label} [DONE] {name} ({fmt_bytes(remote_size)})")
    return "done"


def show_plan(session: requests.Session, years: list[int], out_dir: Path, overwrite: bool = False) -> int:
    print(f"目标目录：{out_dir} | 年份数：{len(years)}\n{'年份':<6}{'远端大小':>12}  本地状态")
    pending = failures = 0
    for year in years:
        name = FILENAME.format(year=year)
        target, part = out_dir / name, out_dir / f"{name}.part"
        try:
            remote_size, _ = head_remote(session, f"{BASE_URL}/{name}")
        except Exception as exc:
            print(f"{year:<6}{'-':>12}  查询失败：{exc}")
            failures += 1
            continue
        part_size = part.stat().st_size if part.exists() else 0
        if target.exists() and not overwrite:
            size = target.stat().st_size
            state = "已完整" if size == remote_size else f"大小不符（本地 {size} B）"
            pending += 0 if size == remote_size else (remote_size - part_size if 0 < part_size <= remote_size else remote_size)
        elif 0 < part_size <= remote_size:
            rem = remote_size - part_size
            prefix = "覆盖续传，" if target.exists() and overwrite else ""
            state, pending = f"{prefix}已下 {fmt_bytes(part_size)}，待下 {fmt_bytes(rem)}", pending + rem
        else:
            state, pending = ("待覆盖重下" if target.exists() and overwrite else "未开始"), pending + remote_size
        print(f"{year:<6}{fmt_bytes(remote_size):>12}  {state}")
    probe = out_dir
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    print(f"\n合计待下载 {fmt_bytes(pending)}，磁盘可用 {fmt_bytes(shutil.disk_usage(probe).free)}")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="下载 SCSORA 逐日再分析年度 NetCDF 原件。")
    p.add_argument("years", type=parse_years, help="年份或区间，如 2001 / 2001-2005 / 2001,2003-2005")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/scsora"), help="输出目录（默认 data/scsora）")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅 HEAD 查询远端大小与本地状态，不创建目录或下载")
    p.add_argument("--overwrite", action="store_true", help="忽略已有正式文件并在下载完成后原子替换（保留有效 .part 续传，超长或远端变更时重下）")
    p.add_argument("--stop-on-error", action="store_true", help="任一年份失败后立即停止")
    args = p.parse_args(argv)
    out_dir = args.output.expanduser().resolve()
    try:
        with requests.Session() as session:
            session.headers.update({"User-Agent": "SCSORA-downloader/2.0", "Accept-Encoding": "identity"})
            if args.dry_run:
                return show_plan(session, args.years, out_dir, args.overwrite)
            done = skipped = failed = 0
            for idx, year in enumerate(args.years, start=1):
                label = f"[{idx}/{len(args.years)}]"
                try:
                    status = download_one(session, year, out_dir, args.overwrite, label)
                    done, skipped = done + (status == "done"), skipped + (status == "exists")
                except Exception as exc:
                    failed += 1
                    print(f"{label} {year} 失败：{exc}", file=sys.stderr)
                    if args.stop_on_error:
                        break
            if len(args.years) > 1 or failed:
                print(f"\n汇总：完成 {done}，跳过 {skipped}，失败 {failed}")
            return 1 if failed else 0
    except KeyboardInterrupt:
        print("\n已中断，重跑相同命令可继续续传。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
