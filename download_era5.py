#!/usr/bin/env python3
"""按日历月从 Copernicus CDS 下载区域 ERA5 单层数据（小时或官方逐日平均）。"""
from __future__ import annotations

import argparse
import calendar
import json
import math
import re
import shutil
import sys
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

DATASETS = {"hourly": "reanalysis-era5-single-levels", "daily": "derived-era5-single-levels-daily-statistics"}
DEFAULT_BBOX = (100.0, 180.0, 0.0, 60.0)
HOURLY_ALIASES = {
    "u10": "10m_u_component_of_wind", "v10": "10m_v_component_of_wind", "msl": "mean_sea_level_pressure",
    "sshf": "surface_sensible_heat_flux", "slhf": "surface_latent_heat_flux",
    "ssr": "surface_net_solar_radiation", "str": "surface_net_thermal_radiation",
    "ewss": "eastward_turbulent_surface_stress", "nsss": "northward_turbulent_surface_stress",
    "e": "evaporation", "tp": "total_precipitation",
}
DAILY_ALIASES = {
    "u10": "10m_u_component_of_wind", "v10": "10m_v_component_of_wind",
    "t2m": "2m_temperature", "d2m": "2m_dewpoint_temperature",
    "msl": "mean_sea_level_pressure",
    "tp": "mean_total_precipitation_rate", "e": "mean_evaporation_rate",
    "sshf": "mean_surface_sensible_heat_flux", "slhf": "mean_surface_latent_heat_flux",
    "ssr": "mean_surface_net_short_wave_radiation_flux", "str": "mean_surface_net_long_wave_radiation_flux",
    "siconc": "sea_ice_cover",
}
HOURLY_DEFAULT_VARS = ("u10", "v10", "msl", "sshf", "slhf", "ssr", "str")
DAILY_DEFAULT_VARS = (
    "10m_u_component_of_wind", "10m_v_component_of_wind", "2m_temperature", "2m_dewpoint_temperature",
    "mean_sea_level_pressure", "mean_total_precipitation_rate", "mean_evaporation_rate",
    "mean_surface_sensible_heat_flux", "mean_surface_latent_heat_flux",
    "mean_surface_net_short_wave_radiation_flux", "mean_surface_net_long_wave_radiation_flux", "sea_ice_cover",
)
FATAL_HTTP = frozenset({400, 401, 403, 404, 422})
SECRET_RE = re.compile(r"(?i)((?:token|apikey|api_key|key|password|secret|signature|authorization)\s*[=:]\s*(?:bearer\s+|basic\s+)?|bearer\s+|basic\s+)[^\s&'\";]+")


def sanitize(text: str) -> str:
    return SECRET_RE.sub(r"\1***", text)


def parse_years(text: str) -> list[int]:
    years: set[int] = set()
    for part in text.split(","):
        m = re.fullmatch(r"\s*(\d{4})(?:\s*-\s*(\d{4}))?\s*", part)
        if not m:
            raise argparse.ArgumentTypeError("年份格式应为 YYYY、YYYY-YYYY 或 YYYY,YYYY")
        a, b = int(m[1]), int(m[2] or m[1])
        if not 1940 <= a <= b <= 2100:
            raise argparse.ArgumentTypeError("年份须有序且不早于 1940")
        years.update(range(a, b + 1))
    return sorted(years)


def month_chunks(periods: list[tuple[date, date]]) -> list[tuple[date, date]]:
    out: list[tuple[date, date]] = []
    for cur, last in periods:
        while cur <= last:
            end = min(last, date(cur.year, cur.month, calendar.monthrange(cur.year, cur.month)[1]))
            out.append((cur, end))
            cur = end + timedelta(days=1)
    return out


def is_valid_nc(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size <= 4:
            return False
        with path.open("rb") as fh:
            head = fh.read(4)
        return head[:3] == b"CDF" or head == b"\x89HDF"
    except OSError:
        return False


def is_valid_zip(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size == 0 or not zipfile.is_zipfile(path):
            return False
        with zipfile.ZipFile(path) as zf:
            return any(i.filename.lower().endswith(".nc") for i in zf.infolist())
    except (zipfile.BadZipFile, OSError):
        return False


def build_request(args: argparse.Namespace, variables: list[str], first: date, last: date) -> dict:
    w, e, s, n = args.bbox
    req = {
        "product_type": "reanalysis", "variable": variables, "year": str(first.year),
        "month": [f"{first.month:02d}"], "day": [f"{d:02d}" for d in range(first.day, last.day + 1)],
        "area": [n, w, s, e], "data_format": "netcdf",
    }
    if args.mode == "daily":
        req.update(daily_statistic="daily_mean", time_zone=args.time_zone, frequency=args.frequency)
    else:
        req.update(time=[f"{h:02d}:00" for h in range(24)], download_format="unarchived")
    return req


def finalize_payload(part: Path, nc_target: Path, zip_target: Path) -> Path:
    if zipfile.is_zipfile(part):
        with zipfile.ZipFile(part) as zf:
            entries = [i for i in zf.infolist() if i.filename.lower().endswith(".nc")]
            if not entries:
                raise RuntimeError("CDS 返回的 ZIP 归档中不含 .nc 文件")
            if len(entries) == 1:
                tmp = nc_target.with_name(nc_target.name + ".part")
                try:
                    with zf.open(entries[0]) as src, tmp.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                    if not is_valid_nc(tmp):
                        raise RuntimeError("解包后的 NetCDF 文件头无效或为空")
                    tmp.replace(nc_target)
                    zip_target.unlink(missing_ok=True)
                    return nc_target
                finally:
                    tmp.unlink(missing_ok=True)
            names = ", ".join(i.filename for i in entries)
        part.replace(zip_target)
        nc_target.unlink(missing_ok=True)
        print(f"  [ZIP] CDS 返回多个 NetCDF（{names}），保存为 {zip_target.name}")
        return zip_target
    if not is_valid_nc(part):
        raise RuntimeError("下载的 NetCDF 文件头无效或为空")
    part.replace(nc_target)
    zip_target.unlink(missing_ok=True)
    return nc_target


def download_month(client, args: argparse.Namespace, dataset: str,
                   variables: list[str], first: date, last: date) -> Path:
    stem = f"era5_{args.mode}_{first}_{last}"
    nc_target, zip_target = args.output / f"{stem}.nc", args.output / f"{stem}.zip"
    if not args.overwrite:
        for existing, check in ((nc_target, is_valid_nc), (zip_target, is_valid_zip)):
            if check(existing):
                print(f"[SKIP] {existing.name}")
                return existing

    req, part = build_request(args, variables, first, last), args.output / f"{stem}.part"
    print(f"[GET]  {first}..{last} ({dataset})")
    for attempt in range(1, args.retries + 1):
        try:
            part.unlink(missing_ok=True)
            client.retrieve(dataset, req, str(part))
            saved = finalize_payload(part, nc_target, zip_target)
            print(f"[DONE] {saved.name} ({saved.stat().st_size / 1024**2:.2f} MiB)")
            return saved
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in FATAL_HTTP or attempt == args.retries:
                raise
            delay = min(30, 2 ** attempt)
            print(f"[RETRY {attempt}/{args.retries}] {sanitize(str(exc))}，{delay}s 后重试", file=sys.stderr)
            time.sleep(delay)
        finally:
            part.unlink(missing_ok=True)
    raise RuntimeError(f"下载失败：{first}..{last}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="按月从 Copernicus CDS 下载 ERA5 单层数据。")
    p.add_argument("years", nargs="?", type=parse_years, metavar="YEARS", help="年份或区间，如 2020、2020-2022")
    p.add_argument("--mode", choices=("hourly", "daily"), default="hourly", help="hourly（默认）或 daily（官方日均）")
    p.add_argument("--start-date", type=date.fromisoformat, help="起始日期 YYYY-MM-DD（含）")
    p.add_argument("--end-date", type=date.fromisoformat, help="结束日期 YYYY-MM-DD（含）")
    p.add_argument("--bbox", nargs=4, type=float, default=list(DEFAULT_BBOX), metavar=("W", "E", "S", "N"),
                   help="经纬度范围 W E S N（默认 100 180 0 60）")
    p.add_argument("-v", "--variables", nargs="+", help="变量列表（支持按模式映射短名 u10/v10/msl/sshf/slhf/ssr/str/tp/e 等或完整 CDS 名）")
    p.add_argument("--time-zone", default="utc+00:00", help="daily 模式日界线（默认 utc+00:00）")
    p.add_argument("--frequency", choices=("1_hourly", "3_hourly", "6_hourly"), default="1_hourly", help="daily 采样频率")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/era5"), help="输出目录（默认 data/era5）")
    p.add_argument("--timeout", type=float, default=120.0, help="HTTP 超时秒数（默认 120）")
    p.add_argument("--retries", type=int, default=3, help="单月最大重试次数（默认 3）")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的有效文件")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅打印计划，不创建目录或提交任务")
    args = p.parse_args(argv)
    w, e, s, n = args.bbox
    if not all(math.isfinite(v) for v in args.bbox) or not (-180.0 <= w < e <= 360.0 and (e - w) <= 360.0 and -90.0 <= s < n <= 90.0):
        p.error("bbox 须满足 -180 <= W < E <= 360、E - W <= 360 且 -90 <= S < N <= 90")
    args.bbox = (w, e, s, n)
    if args.retries < 1 or not math.isfinite(args.timeout) or args.timeout <= 0:
        p.error("--retries 与 --timeout 须为正数")
    if args.start_date or args.end_date:
        if args.years or not (args.start_date and args.end_date) or args.start_date > args.end_date:
            p.error("请成对指定合法的 --start-date 与 --end-date，或改用位置参数年份")
        if args.start_date < date(1940, 1, 1):
            p.error("起始日期不能早于 1940-01-01")
        periods = [(args.start_date, args.end_date)]
    elif args.years:
        periods = [(date(y, 1, 1), date(y, 12, 31)) for y in args.years]
    else:
        p.error("请指定年份或 --start-date / --end-date")

    args.output = args.output.expanduser().resolve()
    try:
        aliases = HOURLY_ALIASES if args.mode == "hourly" else DAILY_ALIASES
        raw_vars = args.variables or (HOURLY_DEFAULT_VARS if args.mode == "hourly" else DAILY_DEFAULT_VARS)
        variables = list(dict.fromkeys(aliases.get(v, v) for v in raw_vars))
        dataset, chunks = DATASETS[args.mode], month_chunks(periods)
        if chunks[-1][1] > date.today() - timedelta(days=95):
            print("提示：请求包含近 3 个月内日期，CDS 可能返回初步 ERA5T 数据。", file=sys.stderr)
        print(f"数据集: {dataset} | 块数: {len(chunks)} ({chunks[0][0]}..{chunks[-1][1]}) | bbox: {args.bbox}")
        print(f"变量({len(variables)}): {', '.join(variables)}")
        if args.dry_run:
            cells = (int(round((e - w) * 4)) + (1 if e - w < 360 else 0)) * (int(round((n - s) * 4)) + 1)
            days = sum((b - a).days + 1 for a, b in chunks)
            gib = days * (1 if args.mode == "daily" else 24) * cells * len(variables) * 4 / 1024**3
            print(f"估算未压缩 float32 体积: {gib:.2f} GiB | 输出目录: {args.output}")
            print("首个请求:", json.dumps(build_request(args, variables, *chunks[0]), ensure_ascii=False))
            return 0

        import cdsapi

        client = cdsapi.Client(timeout=args.timeout)
        args.output.mkdir(parents=True, exist_ok=True)
        for first, last in chunks:
            download_month(client, args, dataset, variables, first, last)
        return 0
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"错误：{sanitize(str(exc))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
