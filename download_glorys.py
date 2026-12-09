#!/usr/bin/env python3
"""使用 Copernicus Marine Toolbox 下载 GLORYS12V1 区域逐日再分析数据。"""
from __future__ import annotations

import argparse
import calendar
import logging
import math
import re
import sys
import time
from datetime import date
from pathlib import Path

DATASET_ID = "cmems_mod_glo_phy_my_0.083deg_P1D-m"
MIN_YEAR = 1993
DEFAULT_BBOX = (105.0, 125.0, 0.0, 25.0)
DEFAULT_VARIABLES = ("thetao", "so", "uo", "vo", "zos")
_SECRET_RE = re.compile(r"(?i)((?:token|key|password|secret|signature|authorization)[=:]\s*(?:bearer\s+|basic\s+)?|bearer\s+)[^\s&'\";]+")


def mask_error(exc: BaseException) -> str:
    msg = _SECRET_RE.sub(r"\1***", str(exc)).strip()
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


def parse_years(text: str) -> list[int]:
    years: set[int] = set()
    for part in (p.strip() for p in text.split(",") if p.strip()):
        m = re.fullmatch(r"(\d{4})(?:\s*-\s*(\d{4}))?", part)
        if not m:
            raise argparse.ArgumentTypeError(f"无法解析年份 {part!r}，示例：2020 / 2020-2024 / 2020,2022")
        first, last = int(m[1]), int(m[2] or m[1])
        if first > last or first < MIN_YEAR:
            raise argparse.ArgumentTypeError(f"年份无效：{part!r}（需 >= {MIN_YEAR} 且起始 <= 结束）")
        years.update(range(first, last + 1))
    if not years:
        raise argparse.ArgumentTypeError("未指定有效年份")
    return sorted(years)


def fmt_mb(val: float | None) -> str:
    return "未知" if val is None or not math.isfinite(float(val)) else f"{float(val):.2f} MB"


def build_jobs(years: list[int], chunk: str) -> list[tuple[str, date, date, str]]:
    if chunk == "yearly":
        return [(str(y), date(y, 1, 1), date(y, 12, 31), f"GLORYS12V1_daily_{y}.nc") for y in years]
    return [
        (f"{y}-{m:02d}", date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1]), f"GLORYS12V1_daily_{y}_{m:02d}.nc")
        for y in years for m in range(1, 13)
    ]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="按月或按年裁剪下载 GLORYS12V1 逐日再分析（0.083°，50 层）。")
    p.add_argument("years", type=parse_years, help="年份，如 2020 / 2020-2024 / 2020,2022")
    p.add_argument("--chunk", choices=("monthly", "yearly"), default="monthly", help="分片方式，默认 monthly")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/glorys"), help="输出目录，默认 data/glorys")
    p.add_argument("--bbox", type=float, nargs=4, metavar=("W", "E", "S", "N"), default=list(DEFAULT_BBOX), help="区域 W E S N，默认 105 125 0 25")
    p.add_argument("-v", "--variables", nargs="+", default=list(DEFAULT_VARIABLES), help=f"变量列表，默认 {' '.join(DEFAULT_VARIABLES)}")
    p.add_argument("-z", "--min-depth", type=float, default=None, help="最小深度（m），默认不限")
    p.add_argument("-Z", "--max-depth", type=float, default=None, help="最大深度（m），默认不限")
    p.add_argument("--dataset-version", default=None, help="可选：固定 CMEMS 数据集版本")
    p.add_argument("--compression", type=int, choices=range(10), default=1, metavar="0-9", help="压缩级别，默认 1")
    p.add_argument("--retries", type=int, default=3, help="单文件最大尝试次数，默认 3")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅联网查询估算，不下载、不建目录")
    p.add_argument("--overwrite", action="store_true", help="覆盖已有非空文件")
    p.add_argument("--stop-on-error", action="store_true", help="任一文件失败即停止")
    p.add_argument("--no-progress", action="store_true", help="关闭进度条")
    return p


def run(args) -> int:
    import copernicusmarine as cm

    logging.getLogger("copernicusmarine").setLevel(logging.WARNING)
    output = args.output.expanduser().resolve()
    jobs = build_jobs(args.years, args.chunk)
    w, e, s, n = args.bbox
    print(f"数据集: {DATASET_ID} | 区域: {w} {e} {s} {n} | 分片: {args.chunk} ({len(jobs)} 个) | 输出: {output}", flush=True)
    if not args.dry_run:
        output.mkdir(parents=True, exist_ok=True)

    done = skipped = failed = 0
    hide_bar = args.no_progress or not sys.stderr.isatty()
    for i, (tag, start, end, filename) in enumerate(jobs, 1):
        target = output / filename
        prefix = f"[{i}/{len(jobs)}] {tag}"
        if target.exists() and target.stat().st_size > 0 and not args.overwrite:
            print(f"{prefix}: 已存在，跳过 ({filename})", flush=True)
            skipped += 1
            continue
        req = dict(dataset_id=DATASET_ID, dataset_version=args.dataset_version, variables=list(dict.fromkeys(args.variables)),
                   minimum_longitude=w, maximum_longitude=e, minimum_latitude=s, maximum_latitude=n,
                   minimum_depth=args.min_depth, maximum_depth=args.max_depth,
                   start_datetime=f"{start}T00:00:00", end_datetime=f"{end}T23:59:59",
                   coordinates_selection_method="inside", netcdf_compression_level=args.compression)
        ok = False
        for attempt in range(1, args.retries + 1):
            temp = output / f".{target.stem}.part.nc"
            try:
                if not args.dry_run:
                    print(f"{prefix}: 下载 {filename}（第 {attempt}/{args.retries} 次）", flush=True)
                resp = (cm.subset(**req, dry_run=True, disable_progress_bar=True) if args.dry_run else
                        cm.subset(**req, output_directory=str(output), output_filename=temp.name, overwrite=True, disable_progress_bar=hide_bar))
                st = str(getattr(resp.status, "value", resp.status))
                if st not in (("000", "001") if args.dry_run else ("000",)):
                    raise RuntimeError(f"CMEMS 返回状态 {st}: {getattr(resp, 'message', '')}")
                if args.dry_run:
                    print(f"{prefix}: 估算文件 {fmt_mb(getattr(resp, 'file_size', None))}, 传输 {fmt_mb(getattr(resp, 'data_transfer_size', None))}", flush=True)
                else:
                    if not temp.exists() or temp.stat().st_size == 0:
                        raise RuntimeError(f"临时文件缺失或为空: {temp.name}")
                    temp.replace(target)
                    print(f"{prefix}: 完成 {filename} ({target.stat().st_size / 1048576:.2f} MiB)", flush=True)
                ok = True
                break
            except Exception as exc:
                print(f"{prefix}: 第 {attempt}/{args.retries} 次失败: {mask_error(exc)}", file=sys.stderr, flush=True)
                if attempt < args.retries:
                    time.sleep(min(2 ** attempt, 30))
            finally:
                if not args.dry_run and temp.exists():
                    temp.unlink(missing_ok=True)
        done += int(ok)
        failed += int(not ok)
        if not ok and args.stop_on_error:
            break
    print(f"汇总: {'计划' if args.dry_run else '完成'} {done} | 跳过 {skipped} | 失败 {failed}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    w, e, s, n = args.bbox
    if not all(math.isfinite(v) for v in args.bbox) or not (-180 <= w < e <= 360 and (e - w) <= 360 and -90 <= s < n <= 90):
        p.error("bbox 要求 -180 <= W < E <= 360、E - W <= 360 且 -90 <= S < N <= 90")
    if any(v is not None and not math.isfinite(v) for v in (args.min_depth, args.max_depth)):
        p.error("深度参数必须为有限数值")
    if args.min_depth is not None and args.max_depth is not None and args.min_depth > args.max_depth:
        p.error(f"深度范围无效：{args.min_depth} > {args.max_depth}")
    if args.retries < 1:
        p.error("--retries 必须 >= 1")
    try:
        return run(args)
    except KeyboardInterrupt:
        print("\n已中断。已完成文件已保留，重跑将自动跳过。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"运行失败: {mask_error(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
