#!/usr/bin/env python3
"""使用 Copernicus Marine Toolbox 下载 CMEMS ARMOR3D 三维温盐流与混合层深度（015_012）。"""
from __future__ import annotations

import argparse
import calendar
import logging
import math
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DATASETS = {
    ("daily", "my"): "cmems_obs-mob_glo_phy_my_0.125deg_P1D-m",
    ("daily", "nrt"): "cmems_obs-mob_glo_phy_nrt_0.125deg_P1D-m",
    ("monthly", "my"): "cmems_obs-mob_glo_phy_my_0.125deg_P1M-m",
    ("monthly", "nrt"): "cmems_obs-mob_glo_phy_nrt_0.125deg_P1M-m",
}
PRODUCT_START = date(1993, 1, 1)
DEFAULT_BBOX = (100.0, 180.0, 0.0, 60.0)
DEFAULT_VARIABLES = ("to", "so", "ugo", "vgo", "mlotst")
_SECRET_RE = re.compile(
    r"(?i)((?:token|key|password|secret|signature|authorization)[=:]\s*(?:bearer\s+|basic\s+)?|bearer\s+)[^\s&'\";]+"
)


def mask_error(exc: BaseException) -> str:
    msg = _SECRET_RE.sub(r"\1***", str(exc)).strip()
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


def parse_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("日期格式需为 YYYY-MM-DD") from exc


def fmt_mb(val: float | None) -> str:
    return "未知" if val is None or not math.isfinite(float(val)) else f"{float(val):.2f} MB"


def split_jobs(start: date, end: date, chunk: str, *, my_end: date | None = None) -> list[tuple[date, date]]:
    if chunk == "stream":
        if my_end is not None and start <= my_end < end:
            return [(start, my_end), (my_end + timedelta(days=1), end)]
        return [(start, end)]
    jobs: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        if chunk == "yearly":
            bound = min(end, date(cur.year, 12, 31))
        else:
            last_day = calendar.monthrange(cur.year, cur.month)[1]
            bound = min(end, date(cur.year, cur.month, last_day))
        if my_end is not None and cur <= my_end < bound:
            jobs.append((cur, my_end))
            cur = my_end + timedelta(days=1)
        else:
            jobs.append((cur, bound))
            cur = bound + timedelta(days=1)
    return jobs


def is_coverage_error(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return False
    blob = f"{type(exc).__name__} {exc}".lower()
    if any(
        k in blob
        for k in (
            "connection",
            "timeout",
            "timed out",
            "name resolution",
            "getaddrinfo",
            "dns",
            "unreachable",
            "proxy",
            "ssl",
            "unauthorized",
            "forbidden",
            "invalidusername",
            "password",
            "401",
            "403",
            "500",
            "502",
            "503",
            "504",
        )
    ):
        return False
    return any(
        k in blob
        for k in (
            "coordinatesoutofdatasetbounds",
            "out of bounds",
            "outside",
            "exceed",
            "返回状态 003",
            "no data available",
            "subset is empty",
            "dataset does not cover",
            "time range",
            "temporal",
        )
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="按月或按年裁剪下载 CMEMS ARMOR3D 三维温盐流与混合层深度（0.125°，50 层）。"
    )
    p.add_argument("--start-date", required=True, type=parse_date, metavar="YYYY-MM-DD", help="起始日期（含）")
    p.add_argument("--end-date", required=True, type=parse_date, metavar="YYYY-MM-DD", help="结束日期（含）")
    p.add_argument(
        "--chunk",
        choices=("stream", "yearly", "monthly"),
        default="stream",
        help="分片方式：stream 按 MY/NRT 整段切分（跨多月流量最省，默认），或 yearly / monthly",
    )
    p.add_argument(
        "-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/armor3d"), help="输出目录，默认 data/armor3d"
    )
    p.add_argument(
        "--bbox", type=float, nargs=4, metavar=("W", "E", "S", "N"), default=list(DEFAULT_BBOX), help="区域 W E S N，默认 100 180 0 60"
    )
    p.add_argument(
        "-v", "--variables", nargs="+", default=list(DEFAULT_VARIABLES), help=f"变量列表，默认 {' '.join(DEFAULT_VARIABLES)}（可选加 zo）"
    )
    p.add_argument("-z", "--min-depth", type=float, default=None, help="最小深度（m），默认不限")
    p.add_argument("-Z", "--max-depth", type=float, default=None, help="最大深度（m），默认不限")
    p.add_argument("--frequency", choices=("daily", "monthly"), default="daily", help="时间频率，默认 daily")
    p.add_argument("--source", choices=("auto", "my", "nrt"), default="auto", help="数据流：auto 优先 MY，超出覆盖自动回退 NRT")
    p.add_argument(
        "--service",
        choices=("auto", "arco-time-series", "arco-geo-series"),
        default="auto",
        help="服务端切片接口：auto 在跨度>=90天选 arco-time-series（大幅降流量），否则由 Toolbox 自动选择",
    )
    p.add_argument("--dataset-version", default=None, help="可选：固定数据集版本（需配合 --source my 或 nrt）")
    p.add_argument("--compression", type=int, choices=range(10), default=1, metavar="0-9", help="压缩级别，默认 1")
    p.add_argument("--retries", type=int, default=3, help="单文件最大尝试次数，默认 3")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅联网查询估算，不下载、不建目录")
    p.add_argument("--overwrite", action="store_true", help="覆盖已有非空文件")
    p.add_argument("--stop-on-error", action="store_true", help="任一文件失败即停止")
    p.add_argument("--no-progress", action="store_true", help="关闭进度条")
    return p


def _filename(source: str, frequency: str, start: date, end: date) -> str:
    return f"ARMOR3D_{source}_{frequency}_{start}_{end}.nc"


def _my_last_date(cm, frequency: str) -> date | None:
    """联网查询 MY 数据集真实时间上界，避免跨 MY 截止日的分片被静默截断。"""
    dsid = DATASETS[(frequency, "my")]
    try:
        cat = cm.describe(dataset_id=dsid, disable_progress_bar=True)
        for prod in cat.products:
            for ds in prod.datasets:
                for ver in ds.versions:
                    for part in ver.parts:
                        for svc in part.services:
                            for var in getattr(svc, "variables", []) or []:
                                for coord in getattr(var, "coordinates", []) or []:
                                    if getattr(coord, "coordinate_id", "") == "time" and coord.maximum_value is not None:
                                        mv = coord.maximum_value
                                        if isinstance(mv, (int, float)):
                                            ts = mv / 1000.0 if mv > 1e11 else mv
                                            return datetime.fromtimestamp(ts, tz=timezone.utc).date()
                                        return date.fromisoformat(str(mv)[:10])
    except Exception:
        return None
    return None


def fetch_source(cm, args, output: Path, start: date, end: date, source: str, prefix: str, hide_bar: bool) -> str:
    w, e, s, n = args.bbox
    target = output / _filename(source, args.frequency, start, end)
    span_days = (end - start).days + 1
    svc: str | None = (
        ("arco-time-series" if (args.frequency == "daily" and span_days >= 90) else None)
        if args.service == "auto"
        else args.service
    )
    req = dict(
        dataset_id=DATASETS[(args.frequency, source)],
        dataset_version=args.dataset_version,
        service=svc,
        variables=list(dict.fromkeys(args.variables)),
        minimum_longitude=w,
        maximum_longitude=e,
        minimum_latitude=s,
        maximum_latitude=n,
        minimum_depth=args.min_depth,
        maximum_depth=args.max_depth,
        start_datetime=f"{start}T00:00:00",
        end_datetime=f"{end}T23:59:59",
        coordinates_selection_method="inside",
        netcdf_compression_level=args.compression,
    )
    for attempt in range(1, args.retries + 1):
        temp = output / f".{target.stem}.part.nc"
        try:
            if not args.dry_run:
                print(f"{prefix} [{source.upper()}]: 下载 {target.name}（第 {attempt}/{args.retries} 次）", flush=True)
            resp = (
                cm.subset(**req, dry_run=True, disable_progress_bar=True)
                if args.dry_run
                else cm.subset(
                    **req,
                    output_directory=str(output),
                    output_filename=temp.name,
                    overwrite=True,
                    disable_progress_bar=hide_bar,
                )
            )
            st = str(getattr(resp.status, "value", resp.status))
            if st not in (("000", "001") if args.dry_run else ("000",)):
                raise RuntimeError(f"CMEMS 返回状态 {st}: {getattr(resp, 'message', '')}")
            if args.dry_run:
                print(
                    f"{prefix} [{source.upper()}]: 估算文件 {fmt_mb(getattr(resp, 'file_size', None))}, "
                    f"传输 {fmt_mb(getattr(resp, 'data_transfer_size', None))}",
                    flush=True,
                )
            else:
                if not temp.exists() or temp.stat().st_size == 0:
                    raise RuntimeError(f"临时文件缺失或为空: {temp.name}")
                temp.replace(target)
                other_src = "nrt" if source == "my" else "my"
                (output / _filename(other_src, args.frequency, start, end)).unlink(missing_ok=True)
                print(
                    f"{prefix} [{source.upper()}]: 完成 {target.name} ({target.stat().st_size / 1048576:.2f} MiB)",
                    flush=True,
                )
            return "ok"
        except Exception as exc:
            print(
                f"{prefix} [{source.upper()}]: 第 {attempt}/{args.retries} 次失败: {mask_error(exc)}",
                file=sys.stderr,
                flush=True,
            )
            if args.source == "auto" and source == "my" and is_coverage_error(exc):
                print(f"{prefix}: MY 未覆盖该时段，回退尝试 NRT", file=sys.stderr, flush=True)
                return "fallback"
            if attempt < args.retries:
                time.sleep(min(2**attempt, 30))
        finally:
            if not args.dry_run and temp.exists():
                temp.unlink(missing_ok=True)
    return "failed"


def run(args) -> int:
    import copernicusmarine as cm

    logging.getLogger("copernicusmarine").setLevel(logging.WARNING)
    output = args.output.expanduser().resolve()
    my_end = _my_last_date(cm, args.frequency) if args.source == "auto" else None
    jobs = split_jobs(args.start_date, args.end_date, args.chunk, my_end=my_end)
    w, e, s, n = args.bbox
    depth_desc = f"{args.min_depth if args.min_depth is not None else 'min'}..{args.max_depth if args.max_depth is not None else 'max'} m"
    print(
        f"频率: {args.frequency} | 来源: {args.source} | 分片: {args.chunk} ({len(jobs)} 个) | "
        f"接口: {args.service} | 区域: {w} {e} {s} {n} | 深度: {depth_desc} | 输出: {output}",
        flush=True,
    )
    if my_end is not None:
        print(f"已识别 MY 覆盖截止日: {my_end}（跨截止日区间已自动拆为 MY 与 NRT 分片）", flush=True)

    if not args.dry_run:
        output.mkdir(parents=True, exist_ok=True)

    done = skipped = failed = 0
    hide_bar = args.no_progress or not sys.stderr.isatty()
    for i, (start, end) in enumerate(jobs, 1):
        prefix = f"[{i}/{len(jobs)}] {start}..{end}"
        if args.source == "auto":
            sources: tuple[str, ...] = ("nrt",) if (my_end is not None and end > my_end) else ("my", "nrt")
        else:
            sources = (args.source,)
        hit = next(
            (p for src in sources if (p := output / _filename(src, args.frequency, start, end)).exists() and p.stat().st_size > 0),
            None,
        )
        if hit and not args.overwrite:
            print(f"{prefix}: 已存在，跳过 ({hit.name})", flush=True)
            skipped += 1
            continue
        ok = False
        for src in sources:
            res = fetch_source(cm, args, output, start, end, src, prefix, hide_bar)
            if res != "fallback":
                ok = res == "ok"
                break
        done += int(ok)
        failed += int(not ok)
        if not ok and args.stop_on_error:
            break
    print(f"汇总: {'计划' if args.dry_run else '完成'} {done} | 跳过 {skipped} | 失败 {failed}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    if args.start_date > args.end_date:
        p.error("--start-date 不能晚于 --end-date")
    if args.start_date < PRODUCT_START:
        p.error(f"该产品始于 {PRODUCT_START}")
    if args.dataset_version and args.source == "auto":
        p.error("--dataset-version 请配合 --source my 或 --source nrt 使用")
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
