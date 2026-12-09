#!/usr/bin/env python3
"""从 RSS 公开 HTTPS 下载 CCMP V3.1 全球 6 小时海表风场并区域裁剪，可选输出 UTC 日均。"""
from __future__ import annotations

import argparse, concurrent.futures as futures, datetime as dt, importlib.util, math, random, re, sys, tempfile, threading, time
from pathlib import Path

import requests
from tqdm import tqdm

BASE = "https://data.remss.com/ccmp/v03.1/"
VARIABLES, DAILY_VARS = ("uwnd", "vwnd", "nobs"), ("uwnd", "vwnd", "nobs_sum", "valid_sample_count")
FILE_RE = re.compile(r'CCMP_Wind_Analysis_(\d{8})_V03\.1_L4\.nc(?=["<])')
_NC_LOCK, _SESS_LOCK, _LOCAL = threading.Lock(), threading.Lock(), threading.local()
_SESSIONS: list[requests.Session] = []


def get_session() -> requests.Session:
    if (s := getattr(_LOCAL, "s", None)) is None:
        s = requests.Session()
        _LOCAL.s = s
        with _SESS_LOCK:
            _SESSIONS.append(s)
    return s


def validate_bbox(b: list[float]) -> tuple[float, float, float, float]:
    w, e, s, n = b
    if not all(math.isfinite(v) for v in b) or not (-180 <= w < e <= 360 and -90 <= s < n <= 90) or (e - w > 360):
        raise ValueError("bbox 须为 W E S N，满足 -180<=W<E<=360、E-W<=360 且 -90<=S<N<=90")
    return w, e, s, n


def resolve_days(years_str: str | None, start_date: str | None, end_date: str | None) -> list[dt.date]:
    today = dt.date.today()
    yesterday = today - dt.timedelta(days=1)
    if start_date or end_date:
        if years_str or not (start_date and end_date):
            raise ValueError("--start-date 与 --end-date 须成对使用且不能与年份同用")
        ranges = [(dt.date.fromisoformat(start_date), dt.date.fromisoformat(end_date))]
    elif years_str:
        ranges = []
        for part in years_str.split(","):
            if not (m := re.fullmatch(r"\s*(\d{4})(?:\s*-\s*(\d{4}))?\s*", part)):
                raise ValueError("年份格式应为 YYYY、YYYY-YYYY 或 YYYY,YYYY")
            a, b = int(m[1]), int(m[2] or m[1])
            if a > b or a < 1993 or b > today.year:
                raise ValueError(f"年份无效：{part.strip()!r}（须有序且在 1993-{today.year} 内）")
            end = min(dt.date(b, 12, 31), yesterday) if b == today.year else dt.date(b, 12, 31)
            ranges.append((dt.date(a, 1, 1), end))
    else:
        raise ValueError("请指定年份（如 2023 或 2020-2023）或 --start-date/--end-date")
    days = set()
    for start, end in ranges:
        if start > end or start < dt.date(1993, 1, 1) or end >= today:
            raise ValueError("日期范围无效、早于 1993-01-01 或包含今天及未来日期")
        days.update(start + dt.timedelta(days=i) for i in range((end - start).days + 1))
    return sorted(days)


def list_month(sess: requests.Session, year: int, month: int, retries: int, timeout: float) -> dict[dt.date, str]:
    url = f"{BASE}Y{year}/M{month:02d}/"
    for i in range(1, retries + 1):
        try:
            r = sess.get(url, timeout=timeout)
            if r.status_code == 404:
                return {}
            if r.status_code in (400, 401, 403):
                raise RuntimeError(f"RSS 目录请求失败：HTTP {r.status_code} ({url})")
            r.raise_for_status()
            return {dt.datetime.strptime(d, "%Y%m%d").date(): f"{url}CCMP_Wind_Analysis_{d}_V03.1_L4.nc" for d in FILE_RE.findall(r.text)}
        except RuntimeError:
            raise
        except Exception as exc:
            if i == retries:
                raise RuntimeError(f"查询目录 {year}-{month:02d} 失败：{exc}") from exc
            time.sleep(min(20, 2 ** i) + random.uniform(0, 0.5))
    return {}


def verify_nc(path: Path, req: tuple[str, ...]) -> bool:
    import xarray as xr
    with _NC_LOCK:
        try:
            with xr.open_dataset(path) as ds:
                return all(v in ds.data_vars and ds[v].size > 0 and all(d > 0 for d in ds[v].shape) for v in req)
        except Exception:
            return False


def daily_mean(ds):
    import numpy as np, xarray as xr
    stamp = [ds.time.values[0].astype("datetime64[D]").astype("datetime64[ns]") + np.timedelta64(12, "h")]
    out = xr.Dataset(attrs=dict(ds.attrs))
    for name in ("uwnd", "vwnd"):
        out[name] = ds[name].mean("time", skipna=False, keep_attrs=True).expand_dims(time=stamp)
    out["valid_sample_count"] = (ds.uwnd.notnull() & ds.vwnd.notnull()).sum("time").expand_dims(time=stamp).astype("int8")
    out["nobs_sum"] = ds.nobs.sum("time", skipna=False, keep_attrs=True).expand_dims(time=stamp)
    return out


def save_nc(ds, target: Path) -> int:
    keep = ("dtype", "scale_factor", "add_offset", "_FillValue")
    for var in ds.variables.values():
        var.attrs.pop("_ChunkSizes", None)
        for k in ("chunksizes", "preferred_chunks", "original_shape", "source"):
            var.encoding.pop(k, None)
    enc = {v: {**{k: ds[v].encoding[k] for k in keep if k in ds[v].encoding}, "zlib": True, "complevel": 4} for v in ds.data_vars}
    with tempfile.TemporaryDirectory(prefix=".ccmp-", dir=target.parent) as tmp:
        part = Path(tmp) / f"{target.name}.part"
        ds.to_netcdf(part, engine="netcdf4", encoding=enc)
        size = part.stat().st_size
        part.replace(target)
        return size


def process_day(day: dt.date, url: str, args: argparse.Namespace, output: Path, bbox: tuple[float, float, float, float], stop: threading.Event) -> tuple[str, int]:
    import numpy as np, xarray as xr
    if stop.is_set():
        return "aborted", 0
    p6, pd = output / f"ccmp_v3.1_{day:%Y%m%d}_6hourly.nc", output / f"ccmp_v3.1_{day:%Y%m%d}_daily.nc"
    have_6h = not args.overwrite and p6.exists() and verify_nc(p6, VARIABLES)
    have_d = (not args.daily_mean) or (not args.overwrite and pd.exists() and verify_nc(pd, DAILY_VARS))
    if have_6h and have_d:
        return "skipped", 0
    output.mkdir(parents=True, exist_ok=True)
    if have_6h and args.daily_mean and not have_d:
        with _NC_LOCK:
            with xr.open_dataset(p6) as sub:
                return "done", save_nc(daily_mean(sub.load()), pd)
    w, e, s, n = bbox
    sess, last_err = get_session(), "unknown error"
    for i in range(1, args.retries + 1):
        if stop.is_set():
            return "aborted", 0
        try:
            with tempfile.TemporaryDirectory(prefix=".ccmp-", dir=output) as tmp:
                raw_nc = Path(tmp) / url.rsplit("/", 1)[1]
                with sess.get(url, stream=True, timeout=args.timeout) as r:
                    if r.status_code in (400, 401, 403, 404):
                        raise ValueError(f"HTTP {r.status_code} ({url})")
                    r.raise_for_status()
                    with raw_nc.open("wb") as f:
                        for chunk in r.iter_content(256 * 1024):
                            if stop.is_set():
                                return "aborted", 0
                            if chunk:
                                f.write(chunk)
                with _NC_LOCK:
                    with xr.open_dataset(raw_nc) as ds:
                        if w < 0:
                            lon64 = ds["longitude"].values.astype(np.float64, copy=False)
                            if e <= 180:
                                new_lon = ((lon64 + 180.0) % 360.0) - 180.0
                                new_lon = np.where(new_lon >= 180.0, -180.0, new_lon)
                            else:
                                new_lon = ((lon64 - w) % 360.0) + w
                                new_lon = np.where(new_lon >= w + 360.0, w, new_lon)
                            ds = ds.assign_coords(longitude=(ds["longitude"].dims, new_lon, dict(ds["longitude"].attrs))).sortby("longitude")
                        lat_v = ds["latitude"].values
                        lat_slice = slice(s, n) if lat_v[0] < lat_v[-1] else slice(n, s)
                        sub = ds[list(VARIABLES)].sel(longitude=slice(w, e), latitude=lat_slice).load()
                        if sub["uwnd"].size == 0:
                            raise ValueError(f"裁剪结果为空（bbox={bbox}）")
                        saved = save_nc(sub, p6) + (save_nc(daily_mean(sub), pd) if args.daily_mean else 0)
                    if args.keep_global:
                        (output / "raw").mkdir(parents=True, exist_ok=True)
                        raw_nc.replace(output / "raw" / raw_nc.name)
                return "done", saved
        except ValueError:
            raise
        except Exception as exc:
            last_err = str(exc)
        if i < args.retries and not stop.is_set():
            stop.wait(min(20, 2 ** i) + random.uniform(0, 0.5))
    raise RuntimeError(last_err)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="从 RSS 公开 HTTPS 下载 CCMP V3.1 6 小时海表风场并区域裁剪。")
    p.add_argument("years", nargs="?", help="年份，如 2023、2020-2023 或 2020,2022")
    p.add_argument("--start-date", help="起始日期 YYYY-MM-DD（含）")
    p.add_argument("--end-date", help="结束日期 YYYY-MM-DD（含）")
    p.add_argument("--bbox", nargs=4, type=float, metavar=("W", "E", "S", "N"), default=[105.0, 125.0, 0.0, 25.0], help="裁剪区域 W E S N（默认南海 105 125 0 25）")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/ccmp"), help="输出目录（默认 data/ccmp）")
    p.add_argument("--daily-mean", action="store_true", help="额外保存 UTC 四时次等权日均文件")
    p.add_argument("--keep-global", action="store_true", help="保留全球原件至 <output>/raw")
    p.add_argument("-j", "--jobs", type=int, default=4, help="并发下载数（1-8，默认 4）")
    p.add_argument("--retries", type=int, default=3, help="重试次数（默认 3）")
    p.add_argument("--timeout", type=float, default=90.0, help="单次请求超时秒数（默认 90）")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的有效文件")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅查 RSS 月目录并输出计划，不下载、不建目录")
    args = p.parse_args(argv)
    try:
        bbox, days = validate_bbox(args.bbox), resolve_days(args.years, args.start_date, args.end_date)
        if args.retries < 1 or not math.isfinite(args.timeout) or args.timeout <= 0:
            raise ValueError("--retries 须 >= 1，--timeout 须 > 0")
        if not 1 <= args.jobs <= 8:
            raise ValueError("--jobs 须在 1-8 之间")
    except ValueError as exc:
        p.error(str(exc))

    output = args.output.expanduser().resolve()
    files: dict[dt.date, str] = {}
    try:
        with requests.Session() as s_cat:
            for y, m in tqdm(sorted({(d.year, d.month) for d in days}), desc="RSS catalogs", unit="month", disable=None):
                files.update(list_month(s_cat, y, m, args.retries, args.timeout))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"目录查询失败：{exc}", file=sys.stderr)
        return 1
    missing, avail = [d for d in days if d not in files], [d for d in days if d in files]
    if missing:
        print(f"[WARN] 源站缺失 {len(missing)} 天（示例：{', '.join(map(str, missing[:5]))}），将跳过并继续", file=sys.stderr)
    if not avail:
        print("请求的日期在 RSS 源站均无可用文件。", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"DRY-RUN 合计：{len(avail)}/{len(days)} 天可用 | bbox={list(bbox)} | daily_mean={args.daily_mean} | 输出目录={output}")
        return 1 if missing else 0
    for pkg in ("numpy", "xarray", "netCDF4"):
        if importlib.util.find_spec(pkg) is None:
            print(f"缺少依赖 {pkg}，请安装：python -m pip install -r requirements.txt", file=sys.stderr)
            return 1

    stop, counts, total_bytes, aborted = threading.Event(), {"done": 0, "skipped": 0, "failed": 0, "aborted": 0}, 0, False
    ex = futures.ThreadPoolExecutor(max_workers=args.jobs)
    fmap: dict[futures.Future[tuple[str, int]], dt.date] = {}
    try:
        fmap = {ex.submit(process_day, d, files[d], args, output, bbox, stop): d for d in avail}
        for fut in tqdm(futures.as_completed(fmap), total=len(fmap), desc="CCMP", unit="day", disable=None):
            try:
                st, nb = fut.result()
                counts[st] += 1
                total_bytes += nb
            except Exception as exc:
                counts["failed"] += 1
                tqdm.write(f"[ERR] {fmap[fut]}: {exc}", file=sys.stderr)
    except KeyboardInterrupt:
        stop.set()
        aborted = True
        print("\n已中断，重跑可续传。", file=sys.stderr)
        return 130
    finally:
        still: set[futures.Future[tuple[str, int]]] = set()
        if aborted:
            stop.set()
            for fut in fmap:
                fut.cancel()
            running = [fut for fut in fmap if not fut.done()]
            if running:
                _, still = futures.wait(running, timeout=5.0)
            ex.shutdown(wait=not still, cancel_futures=True)
        else:
            ex.shutdown(wait=True)
        if not still:
            with _SESS_LOCK:
                for s in _SESSIONS:
                    s.close()
                _SESSIONS.clear()
    print(f"完成：{counts}，缺失 {len(missing)} 天，已保存 {total_bytes / 1e6:.1f} MB")
    return 1 if (counts["failed"] or missing) else 0


if __name__ == "__main__":
    raise SystemExit(main())
