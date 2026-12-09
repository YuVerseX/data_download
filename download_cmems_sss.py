#!/usr/bin/env python3
"""使用 Copernicus Marine Toolbox 下载 CMEMS L4 海表盐度与密度（015_013）。"""
from __future__ import annotations

import argparse, logging, math, re, sys, time
from datetime import date, timedelta
from pathlib import Path

DATASETS = {
    ("daily", "my"): "cmems_obs-mob_glo_phy-sss_my_multi_P1D-m",
    ("daily", "nrt"): "cmems_obs-mob_glo_phy-sss_nrt_multi_P1D-m",
    ("monthly", "my"): "cmems_obs-mob_glo_phy-sss_my_multi_P1M-m",
    ("monthly", "nrt"): "cmems_obs-mob_glo_phy-sss_nrt_multi_P1M-m",
}
PRODUCT_START = date(1993, 1, 1)
DEFAULT_BBOX = (100.0, 180.0, 0.0, 60.0)
DEFAULT_VARIABLES = ("sos", "sos_error", "dos", "dos_error", "sea_ice_fraction")
_SECRET_RE = re.compile(r"(?i)((?:token|key|password|secret|signature|authorization)[=:]\s*(?:bearer\s+|basic\s+)?|bearer\s+)[^\s&'\";]+")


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


def split_years(start: date, end: date) -> list[tuple[date, date]]:
    jobs, cur = [], start
    while cur <= end:
        bound = min(end, date(cur.year, 12, 31))
        jobs.append((cur, bound))
        cur = bound + timedelta(days=1)
    return jobs


def is_coverage_error(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return False
    blob = f"{type(exc).__name__} {exc}".lower()
    if any(k in blob for k in (
        "connection", "timeout", "timed out", "name resolution", "getaddrinfo",
        "dns", "unreachable", "proxy", "ssl", "unauthorized", "forbidden",
        "invalidusername", "password", "401", "403", "500", "502", "503", "504",
    )):
        return False
    return any(k in blob for k in (
        "coordinatesoutofdatasetbounds", "out of bounds", "outside",
        "exceed", "返回状态 003", "no data available", "subset is empty",
        "dataset does not cover", "time range", "temporal",
    ))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="按年裁剪下载 CMEMS 多源融合 L4 海表盐度与密度（0.125°）。")
    p.add_argument("--start-date", required=True, type=parse_date, metavar="YYYY-MM-DD", help="起始日期（含）")
    p.add_argument("--end-date", required=True, type=parse_date, metavar="YYYY-MM-DD", help="结束日期（含）")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/cmems_sss"), help="输出目录，默认 data/cmems_sss")
    p.add_argument("--bbox", type=float, nargs=4, metavar=("W", "E", "S", "N"), default=list(DEFAULT_BBOX), help="区域 W E S N，默认 100 180 0 60")
    p.add_argument("-v", "--variables", nargs="+", default=list(DEFAULT_VARIABLES), help=f"变量列表，默认 {' '.join(DEFAULT_VARIABLES)}")
    p.add_argument("--frequency", choices=("daily", "monthly"), default="daily", help="时间频率，默认 daily")
    p.add_argument("--source", choices=("auto", "my", "nrt"), default="auto", help="数据流：auto 优先 MY，超出覆盖自动回退 NRT")
    p.add_argument("--dataset-version", default=None, help="可选：固定数据集版本（需配合 --source my 或 nrt）")
    p.add_argument("--compression", type=int, choices=range(10), default=1, metavar="0-9", help="压缩级别，默认 1")
    p.add_argument("--retries", type=int, default=3, help="单文件最大尝试次数，默认 3")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅联网查询估算，不下载、不建目录")
    p.add_argument("--overwrite", action="store_true", help="覆盖已有非空文件")
    p.add_argument("--stop-on-error", action="store_true", help="任一文件失败即停止")
    p.add_argument("--no-progress", action="store_true", help="关闭进度条")
    return p


def fetch_source(cm, args, output: Path, start: date, end: date, source: str, prefix: str, hide_bar: bool) -> str:
    w, e, s, n = args.bbox
    target = output / f"CMEMS_SSS_SSD_{source}_{args.frequency}_{start}_{end}.nc"
    req = dict(dataset_id=DATASETS[(args.frequency, source)], dataset_version=args.dataset_version,
               variables=args.variables, minimum_longitude=w, maximum_longitude=e, minimum_latitude=s, maximum_latitude=n,
               start_datetime=f"{start}T00:00:00", end_datetime=f"{end}T23:59:59",
               coordinates_selection_method="inside", netcdf_compression_level=args.compression)
    for attempt in range(1, args.retries + 1):
        temp = output / f".{target.stem}.part.nc"
        try:
            if not args.dry_run:
                print(f"{prefix} [{source.upper()}]: 下载 {target.name}（第 {attempt}/{args.retries} 次）", flush=True)
            resp = (cm.subset(**req, dry_run=True, disable_progress_bar=True) if args.dry_run else
                    cm.subset(**req, output_directory=str(output), output_filename=temp.name, overwrite=True, disable_progress_bar=hide_bar))
            st = str(getattr(resp.status, "value", resp.status))
            if st not in (("000", "001") if args.dry_run else ("000",)):
                raise RuntimeError(f"CMEMS 返回状态 {st}: {getattr(resp, 'message', '')}")
            if args.dry_run:
                print(f"{prefix} [{source.upper()}]: 估算文件 {fmt_mb(getattr(resp, 'file_size', None))}, 传输 {fmt_mb(getattr(resp, 'data_transfer_size', None))}", flush=True)
            else:
                if not temp.exists() or temp.stat().st_size == 0:
                    raise RuntimeError(f"临时文件缺失或为空: {temp.name}")
                temp.replace(target)
                other_src = "nrt" if source == "my" else "my"
                (output / f"CMEMS_SSS_SSD_{other_src}_{args.frequency}_{start}_{end}.nc").unlink(missing_ok=True)
                print(f"{prefix} [{source.upper()}]: 完成 {target.name} ({target.stat().st_size / 1048576:.2f} MiB)", flush=True)
            return "ok"
        except Exception as exc:
            print(f"{prefix} [{source.upper()}]: 第 {attempt}/{args.retries} 次失败: {mask_error(exc)}", file=sys.stderr, flush=True)
            if args.source == "auto" and source == "my" and is_coverage_error(exc):
                print(f"{prefix}: MY 未覆盖该时段，回退尝试 NRT", file=sys.stderr, flush=True)
                return "fallback"
            if attempt < args.retries:
                time.sleep(min(2 ** attempt, 30))
        finally:
            if not args.dry_run and temp.exists():
                temp.unlink(missing_ok=True)
    return "failed"


def run(args) -> int:
    import copernicusmarine as cm

    logging.getLogger("copernicusmarine").setLevel(logging.WARNING)
    output = args.output.expanduser().resolve()
    jobs = split_years(args.start_date, args.end_date)
    w, e, s, n = args.bbox
    print(f"频率: {args.frequency} | 来源: {args.source} | 区域: {w} {e} {s} {n} | 文件: {len(jobs)} 个 | 输出: {output}", flush=True)
    if not args.dry_run:
        output.mkdir(parents=True, exist_ok=True)
    done = skipped = failed = 0
    hide_bar = args.no_progress or not sys.stderr.isatty()
    sources = ("my", "nrt") if args.source == "auto" else (args.source,)
    for i, (start, end) in enumerate(jobs, 1):
        prefix = f"[{i}/{len(jobs)}] {start}..{end}"
        hit = next((p for src in sources if (p := output / f"CMEMS_SSS_SSD_{src}_{args.frequency}_{start}_{end}.nc").exists() and p.stat().st_size > 0), None)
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
