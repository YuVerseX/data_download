#!/usr/bin/env python3
"""通过 CEDA THREDDS OPeNDAP 服务端裁剪下载 ESA CCI v5.5 区域海表盐度（7 天滑动平均逐日产品）。"""
from __future__ import annotations

import argparse, datetime as dt, importlib.util, math, random, re, sys, tempfile, time, xml.etree.ElementTree as ET
from pathlib import Path

import requests
from tqdm import tqdm

ROOT = "https://data.cci.ceda.ac.uk/thredds/"
PRODUCT = "esacci/sea_surface_salinity/data/v05.5/GLOBALv5.5/7days"
VARIABLES = ("sss", "sss_random_error", "noutliers", "total_nobs", "pct_var", "sss_qc", "lsc_qc", "isc_qc")
NS = {"c": "http://www.unidata.ucar.edu/namespaces/thredds/InvCatalog/v1.0"}
XLINK_TITLE, FIRST_YEAR = "{http://www.w3.org/1999/xlink}title", 2010


def validate_bbox(b: list[float]) -> tuple[float, float, float, float]:
    w, e, s, n = b
    if not all(math.isfinite(v) for v in b) or not (-180 <= w < e <= 360 and (e - w) <= 360 and -90 <= s < n <= 90):
        raise ValueError("bbox 须为 W E S N，满足 -180<=W<E<=360、E-W<=360 且 -90<=S<N<=90")
    if e > 180:
        raise ValueError("CCI SSS OPeNDAP 经度轴为 [-180, 180]，单段服务端裁剪不支持 E > 180")
    return w, e, s, n


def parse_years(text: str) -> list[int]:
    years: set[int] = set()
    for part in text.split(","):
        if not (m := re.fullmatch(r"\s*(\d{4})(?:\s*-\s*(\d{4}))?\s*", part)):
            raise argparse.ArgumentTypeError("年份格式应为 YYYY、YYYY-YYYY 或 YYYY,YYYY")
        a, b = int(m[1]), int(m[2] or m[1])
        if not FIRST_YEAR <= a <= b <= 2100:
            raise argparse.ArgumentTypeError(f"年份需有序且 >= {FIRST_YEAR}")
        years.update(range(a, b + 1))
    return sorted(years)


def fetch_catalog(sess: requests.Session, path: str, retries: int, timeout: int) -> ET.Element:
    url = f"{ROOT}catalog/{path}/catalog.xml"
    for i in range(1, retries + 1):
        try:
            r = sess.get(url, timeout=timeout)
            if r.status_code in (400, 401, 403, 404):
                raise RuntimeError(f"CEDA 目录请求失败：HTTP {r.status_code} ({url})")
            r.raise_for_status()
            return ET.fromstring(r.content)
        except RuntimeError:
            raise
        except Exception as exc:
            if i == retries:
                raise RuntimeError(f"CEDA 目录 {path} 查询失败：{exc}") from exc
            time.sleep(min(20, 2 ** i) + random.uniform(0, 0.5))
    raise RuntimeError(f"CEDA 目录 {path} 查询失败")


def verify_nc(path: Path) -> bool:
    import xarray as xr
    try:
        with xr.open_dataset(path, decode_timedelta=False) as ds:
            return all(v in ds.data_vars and ds[v].size > 0 and all(d > 0 for d in ds[v].shape) for v in VARIABLES)
    except Exception:
        return False


def download_day(url_path: str, target: Path, bbox: tuple[float, float, float, float], overwrite: bool, retries: int) -> tuple[str, int]:
    import xarray as xr
    if not overwrite and target.exists() and verify_nc(target):
        return "skipped", 0
    target.parent.mkdir(parents=True, exist_ok=True)
    w, e, s, n = bbox
    dods_url, last_err = f"{ROOT}dodsC/{url_path}", "unknown error"
    for i in range(1, retries + 1):
        try:
            with xr.open_dataset(dods_url, engine="netcdf4", decode_timedelta=False) as ds:
                sub = ds[list(VARIABLES)].sel(lat=slice(s, n), lon=slice(w, e)).load()
                if sub["sss"].size == 0:
                    raise ValueError(f"裁剪结果为空（bbox={bbox}）")
                for var in sub.variables.values():
                    var.attrs.pop("_ChunkSizes", None)
                    for k in ("chunksizes", "preferred_chunks", "original_shape", "source"):
                        var.encoding.pop(k, None)
                with tempfile.TemporaryDirectory(prefix=".cci-", dir=target.parent) as tmp:
                    part = Path(tmp) / f"{target.name}.part"
                    keep = ("dtype", "scale_factor", "add_offset", "_FillValue")
                    enc = {v: {**{k: sub[v].encoding[k] for k in keep if k in sub[v].encoding}, "zlib": True, "complevel": 4} for v in sub.data_vars}
                    sub.to_netcdf(part, engine="netcdf4", encoding=enc)
                    size = part.stat().st_size
                    part.replace(target)
                return "done", size
        except ValueError:
            raise
        except Exception as exc:
            last_err = str(exc)
        if i < retries:
            time.sleep(min(30, 2 ** i) + random.uniform(0, 1))
    raise RuntimeError(last_err)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="通过 CEDA OPeNDAP 区域裁剪下载 ESA CCI v5.5 海表盐度。")
    p.add_argument("years", nargs="?", type=parse_years, help="年份，如 2011-2022 或 2015,2020")
    p.add_argument("--start-date", help="起始日期 YYYY-MM-DD（含）")
    p.add_argument("--end-date", help="结束日期 YYYY-MM-DD（含）")
    p.add_argument("--all-available", action="store_true", help="下载源站所有可用日期（省略日期参数时默认启用）")
    p.add_argument("--bbox", nargs=4, type=float, metavar=("W", "E", "S", "N"), default=[105.0, 125.0, 0.0, 25.0], help="裁剪区域 W E S N（默认南海 105 125 0 25）")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/cci_sss"), help="输出目录（默认 data/cci_sss）")
    p.add_argument("--retries", type=int, default=3, help="重试次数（默认 3）")
    p.add_argument("--timeout", type=int, default=60, help="目录查询超时秒数（默认 60）")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的有效文件")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅查 CEDA 目录并输出计划，不下载、不建目录")
    args = p.parse_args(argv)
    try:
        bbox, has_dates = validate_bbox(args.bbox), bool(args.start_date or args.end_date)
        if args.retries < 1 or args.timeout < 1:
            raise ValueError("--retries 和 --timeout 须 >= 1")
        if sum([bool(args.years), has_dates, args.all_available]) > 1:
            raise ValueError("年份、--start-date/--end-date 与 --all-available 三者互斥")
        if has_dates:
            if not (args.start_date and args.end_date):
                raise ValueError("--start-date 与 --end-date 须成对使用")
            start_d, end_d = dt.date.fromisoformat(args.start_date), dt.date.fromisoformat(args.end_date)
            if start_d > end_d or start_d.year < FIRST_YEAR:
                raise ValueError(f"日期范围无效或早于 {FIRST_YEAR} 年")
        elif not args.years:
            args.all_available = True
    except ValueError as exc:
        p.error(str(exc))

    output = args.output.expanduser().resolve()
    try:
        with requests.Session() as sess:
            root = fetch_catalog(sess, PRODUCT, args.retries, args.timeout)
            avail = sorted(int(t) for x in root.findall(".//c:catalogRef", NS) if re.fullmatch(r"\d{4}", t := x.attrib.get(XLINK_TITLE, "")) and int(t) >= FIRST_YEAR)
            if not avail:
                print("CEDA 源站未发现年份目录。", file=sys.stderr)
                return 1
            req_years = args.years or (list(range(start_d.year, end_d.year + 1)) if has_dates else avail)
            if miss_y := [y for y in req_years if y not in avail]:
                print(f"[WARN] 源站不含年份 {miss_y}（可用：{avail[0]}..{avail[-1]}）", file=sys.stderr)
            items: dict[dt.date, str] = {}
            for y in tqdm([y for y in req_years if y in avail], desc="CEDA catalogs", unit="year", disable=None):
                for node in fetch_catalog(sess, f"{PRODUCT}/{y}", args.retries, args.timeout).findall(".//c:dataset[@urlPath]", NS):
                    if m := re.search(r"-(\d{8})-fv5\.5\.nc$", p_str := node.attrib["urlPath"]):
                        items[dt.datetime.strptime(m[1], "%Y%m%d").date()] = p_str
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"目录查询失败：{exc}", file=sys.stderr)
        return 1

    if args.all_available:
        tasks, missing = sorted(items.items()), []
    else:
        wanted = [start_d + dt.timedelta(days=i) for i in range((end_d - start_d).days + 1)] if has_dates else [dt.date(y, 1, 1) + dt.timedelta(days=i) for y in req_years for i in range((dt.date(y, 12, 31) - dt.date(y, 1, 1)).days + 1)]
        missing, tasks = [d for d in wanted if d not in items], [(d, items[d]) for d in wanted if d in items]
        if missing:
            print(f"[WARN] 源站缺失 {len(missing)} 天（示例：{', '.join(map(str, missing[:5]))}），将跳过并继续", file=sys.stderr)
    if not tasks:
        print("没有匹配的可用日期。", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"DRY-RUN 合计：{len(tasks)} 天（{tasks[0][0]}..{tasks[-1][0]}）| bbox={list(bbox)} | 输出目录={output}")
        return 1 if missing else 0
    for pkg in ("numpy", "xarray", "netCDF4"):
        if importlib.util.find_spec(pkg) is None:
            print(f"缺少依赖 {pkg}，请安装：python -m pip install -r requirements.txt", file=sys.stderr)
            return 1

    counts, total_bytes = {"done": 0, "skipped": 0, "failed": 0}, 0
    try:
        for stamp, url_path in tqdm(tasks, desc="CCI SSS", unit="day", disable=None):
            try:
                st, nb = download_day(url_path, output / str(stamp.year) / Path(url_path).name, bbox, args.overwrite, args.retries)
                counts[st] += 1
                total_bytes += nb
            except Exception as exc:
                counts["failed"] += 1
                tqdm.write(f"[ERR] {stamp}: {exc}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\n已中断，重跑可续传。", file=sys.stderr)
        return 130
    print(f"完成：{counts}，缺失 {len(missing)} 天，已保存 {total_bytes / 1e6:.1f} MB")
    return 1 if (counts["failed"] or missing) else 0


if __name__ == "__main__":
    raise SystemExit(main())
