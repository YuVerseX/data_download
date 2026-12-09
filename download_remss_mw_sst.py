#!/usr/bin/env python3
"""下载并裁剪 PO.DAAC GHRSST REMSS 微波 L3U SST（AMSR2 v8.2 & GMI v8.2a）。"""
from __future__ import annotations

import argparse, base64, concurrent.futures as futures, datetime as dt, importlib.util, json, math, os, random, re, sys, tempfile, threading, time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from tqdm import tqdm

SENSORS = {"amsr2": ("C2600786104-POCLOUD", "AMSR2-REMSS-L3U-v8.2"), "gmi": ("C2036877762-POCLOUD", "GMI-REMSS-L3U-v8.2a")}
CMR_URL = "https://cmr.earthdata.nasa.gov/search/granules.json"
DATA_REL = "http://esipfed.org/ns/fedsearch/1.1/data#"
DEFAULT_TOKEN = Path.home() / ".edl_token"
_NC_LOCK, _SESS_LOCK, _LOCAL = threading.Lock(), threading.Lock(), threading.local()
_SESSIONS: list[requests.Session] = []
_SECRET_RE = re.compile(r"(?i)((?:token|apikey|api_key|key|password|secret|signature|authorization)\s*[=:]\s*(?:bearer\s+|basic\s+)?|bearer\s+|basic\s+)[^\s&'\";]+")


class EarthdataSession(requests.Session):
    def rebuild_auth(self, prepared_request, response):  # type: ignore[override]
        host = (urlsplit(prepared_request.url or "").hostname or "").lower()
        if host != "earthdata.nasa.gov" and not host.endswith(".earthdata.nasa.gov"):
            prepared_request.headers.pop("Authorization", None)


def mask(err: object) -> str:
    return _SECRET_RE.sub(r"\1***", str(err))


def get_session(token: str) -> EarthdataSession:
    if (s := getattr(_LOCAL, "s", None)) is None:
        s = EarthdataSession()
        s.headers["Authorization"] = f"Bearer {token}"
        _LOCAL.s = s
        with _SESS_LOCK:
            _SESSIONS.append(s)
    return s


def validate_bbox(b: list[float]) -> tuple[float, float, float, float]:
    w, e, s, n = b
    if not all(math.isfinite(v) for v in b) or not (-180 <= w < e <= 360 and -90 <= s < n <= 90) or (e - w > 360):
        raise ValueError("bbox 须为 W E S N，满足 -180<=W<E<=360、E-W<=360 且 -90<=S<N<=90")
    return w, e, s, n


def resolve_ranges(years_str: str | None, start_date: str | None, end_date: str | None) -> list[tuple[dt.date, dt.date]]:
    if start_date or end_date:
        if years_str or not (start_date and end_date):
            raise ValueError("--start-date 与 --end-date 须成对使用且不能与年份同用")
        s, e = dt.date.fromisoformat(start_date), dt.date.fromisoformat(end_date)
        if s > e or s < dt.date(2012, 1, 1):
            raise ValueError("日期范围无效或早于 2012-01-01")
        return [(s, e)]
    if not years_str:
        raise ValueError("请指定年份（如 2024 或 2020-2024）或 --start-date/--end-date")
    years: set[int] = set()
    for part in years_str.split(","):
        if not (m := re.fullmatch(r"\s*(\d{4})(?:\s*-\s*(\d{4}))?\s*", part)):
            raise ValueError("年份格式应为 YYYY、YYYY-YYYY 或 YYYY,YYYY")
        a, b = int(m[1]), int(m[2] or m[1])
        if not 2012 <= a <= b <= 2100:
            raise ValueError("年份需有序且 >= 2012")
        years.update(range(a, b + 1))
    return [(dt.date(y, 1, 1), dt.date(y, 12, 31)) for y in sorted(years)]


def load_token(explicit: Path | None) -> str:
    if explicit is not None:
        explicit = explicit.expanduser()
        if not explicit.is_file():
            raise RuntimeError(f"指定的 token 文件不存在：{explicit}")
    env = "" if explicit else os.environ.get("EARTHDATA_TOKEN", "").strip()
    path = explicit or DEFAULT_TOKEN
    token = env or (path.read_text(encoding="utf-8").strip() if path.is_file() else "")
    if not token:
        raise RuntimeError(f"未找到有效 Earthdata token：{path}（或设置 EARTHDATA_TOKEN）")
    try:
        p = token.split(".")[1]
        exp = dt.datetime.fromtimestamp(json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))["exp"], dt.timezone.utc)
        if exp <= dt.datetime.now(dt.timezone.utc):
            raise RuntimeError(f"Earthdata token 已于 {exp:%Y-%m-%d %H:%M} UTC 过期，请到 https://urs.earthdata.nasa.gov 重新生成")
    except RuntimeError:
        raise
    except Exception:
        pass
    return token


def search_granules(sess: requests.Session, cid: str, s: dt.date, e: dt.date, retries: int, timeout: int) -> list[tuple[str, str]]:
    found, s_str, e_str, page = {}, s.strftime("%Y%m%d"), e.strftime("%Y%m%d"), 1
    while True:
        params = {"collection_concept_id": cid, "temporal": f"{s}T00:00:00Z,{e}T23:59:59Z", "page_size": 500, "page_num": page}
        for i in range(1, retries + 1):
            try:
                r = sess.get(CMR_URL, params=params, timeout=timeout)
                if r.status_code in (400, 401, 403, 404):
                    raise ValueError(f"CMR 查询失败：HTTP {r.status_code}")
                r.raise_for_status()
                entries = r.json().get("feed", {}).get("entry", [])
                break
            except ValueError:
                raise
            except Exception as exc:
                if i == retries:
                    raise RuntimeError(f"CMR 查询失败：{mask(exc)}") from exc
                time.sleep(min(20, 2 ** i) + random.uniform(0, 0.5))
        if not entries:
            break
        for ent in entries:
            if not (m := re.match(r"(\d{8})", str(ent.get("title", "")))) or not (s_str <= m[1] <= e_str):
                continue
            url = next((l.get("href") for l in ent.get("links", []) if l.get("rel") == DATA_REL and str(l.get("href", "")).startswith("https://") and str(l.get("href", "")).endswith(".nc")), None)
            if url:
                found[m[1]] = url
        if len(entries) < 500:
            break
        page += 1
    return sorted(found.items())


def verify_nc(path: Path) -> bool:
    import xarray as xr
    with _NC_LOCK:
        try:
            with xr.open_dataset(path, decode_timedelta=False) as ds:
                da = ds.data_vars.get("sea_surface_temperature")
                return da is not None and da.size > 0 and all(d > 0 for d in da.shape)
        except Exception:
            return False


def build_encoding(ds) -> dict[str, dict[str, object]]:
    keep = ("dtype", "scale_factor", "add_offset", "_FillValue")
    for var in ds.variables.values():
        var.attrs.pop("_ChunkSizes", None)
        for k in ("chunksizes", "preferred_chunks", "original_shape", "source"):
            var.encoding.pop(k, None)
    enc: dict[str, dict[str, object]] = {}
    for v in ds.data_vars:
        e = {k: ds[v].encoding[k] for k in keep if k in ds[v].encoding}
        e.update(zlib=True, complevel=1)
        enc[v] = e
    return enc


def download_one(url: str, target: Path, bbox: tuple[float, float, float, float], token: str, overwrite: bool, retries: int, timeout: int, stop: threading.Event) -> tuple[str, int]:
    import numpy as np, xarray as xr
    if stop.is_set():
        return "aborted", 0
    if not overwrite and target.exists() and verify_nc(target):
        return "skipped", 0
    target.parent.mkdir(parents=True, exist_ok=True)
    w, e, s, n = bbox
    sess, last_err = get_session(token), "unknown error"
    for i in range(1, retries + 1):
        if stop.is_set():
            return "aborted", 0
        try:
            with tempfile.TemporaryDirectory(prefix=".mw-", dir=target.parent) as tmp:
                raw_nc = Path(tmp) / "global.nc"
                with sess.get(url, stream=True, timeout=timeout, allow_redirects=True) as r:
                    if r.status_code in (401, 403):
                        stop.set()
                        raise PermissionError(f"HTTP {r.status_code} 认证失败，请检查 token / PO.DAAC EULA")
                    if r.status_code in (400, 404):
                        raise ValueError(f"HTTP {r.status_code}")
                    r.raise_for_status()
                    with raw_nc.open("wb") as f:
                        for chunk in r.iter_content(256 * 1024):
                            if stop.is_set():
                                return "aborted", 0
                            if chunk:
                                f.write(chunk)
                with _NC_LOCK:
                    with xr.open_dataset(raw_nc, decode_timedelta=False) as ds:
                        lat_n, lon_n = ("lat" if "lat" in ds.coords else "latitude"), ("lon" if "lon" in ds.coords else "longitude")
                        lon64 = ds[lon_n].values.astype(np.float64, copy=False)
                        lon_min = float(np.nanmin(lon64))
                        new_lon = None
                        if lon_min < 0 and e > 180:
                            if w >= 0:
                                new_lon = lon64 % 360.0
                                new_lon = np.where(new_lon >= 360.0, 0.0, new_lon)
                            else:
                                new_lon = ((lon64 - w) % 360.0) + w
                                new_lon = np.where(new_lon >= w + 360.0, w, new_lon)
                        elif lon_min >= 0 and w < 0:
                            if e <= 180:
                                new_lon = ((lon64 + 180.0) % 360.0) - 180.0
                                new_lon = np.where(new_lon >= 180.0, -180.0, new_lon)
                            else:
                                new_lon = ((lon64 - w) % 360.0) + w
                                new_lon = np.where(new_lon >= w + 360.0, w, new_lon)
                        if new_lon is not None:
                            ds = ds.assign_coords({lon_n: (ds[lon_n].dims, new_lon, dict(ds[lon_n].attrs))}).sortby(lon_n)
                        lat_v = ds[lat_n].values
                        sub = ds.sel({lat_n: slice(s, n) if lat_v[0] < lat_v[-1] else slice(n, s), lon_n: slice(w, e)}).load()
                        if "sea_surface_temperature" not in sub.data_vars or sub["sea_surface_temperature"].size == 0:
                            raise ValueError(f"裁剪结果为空（bbox={bbox}）")
                        part = Path(tmp) / f"{target.name}.part"
                        sub.to_netcdf(part, engine="netcdf4", encoding=build_encoding(sub))
                    size = part.stat().st_size
                    part.replace(target)
                return "done", size
        except (PermissionError, ValueError):
            raise
        except Exception as exc:
            last_err = mask(exc)
        if i < retries and not stop.is_set():
            stop.wait(min(30, 2 ** i) + random.uniform(0, 1))
    raise RuntimeError(last_err)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="下载并裁剪 PO.DAAC REMSS 微波 L3U SST（AMSR2/GMI）。")
    p.add_argument("years", nargs="?", help="年份，如 2024 或 2016-2025")
    p.add_argument("--start-date", help="起始日期 YYYY-MM-DD（含）")
    p.add_argument("--end-date", help="结束日期 YYYY-MM-DD（含）")
    p.add_argument("--sensors", nargs="+", choices=list(SENSORS), default=list(SENSORS), help="传感器（默认 amsr2 gmi）")
    p.add_argument("--bbox", nargs=4, type=float, metavar=("W", "E", "S", "N"), default=[136.0, 161.0, 22.0, 42.0], help="裁剪区域 W E S N")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/remss_mw_sst"), help="输出目录（默认 data/remss_mw_sst）")
    p.add_argument("--token-file", type=Path, default=None, help="Earthdata token 文件（默认 ~/.edl_token）")
    p.add_argument("-j", "--jobs", type=int, default=4, help="并发下载数（1-12，默认 4）")
    p.add_argument("--retries", type=int, default=4, help="重试次数（默认 4）")
    p.add_argument("--timeout", type=int, default=60, help="单次请求超时秒数（默认 60）")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的有效文件")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅查 CMR 目录并输出计划，不下载、不建目录")
    args = p.parse_args(argv)
    try:
        bbox, ranges = validate_bbox(args.bbox), resolve_ranges(args.years, args.start_date, args.end_date)
        if args.retries < 1 or args.timeout < 1:
            raise ValueError("--retries 和 --timeout 须 >= 1")
        if not 1 <= args.jobs <= 12:
            raise ValueError("--jobs 须在 1-12 之间")
    except ValueError as exc:
        p.error(str(exc))

    output = args.output.expanduser().resolve()
    sensors = list(dict.fromkeys(args.sensors))
    tasks: list[tuple[str, str, str]] = []
    try:
        with requests.Session() as cmr:
            for sen in sensors:
                cid, short = SENSORS[sen]
                for s, e in ranges:
                    items = search_granules(cmr, cid, s, e, args.retries, args.timeout)
                    print(f"  CMR {short:22s} {s}..{e}: {len(items)} 天")
                    tasks.extend((sen, d, url) for d, url in items)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"错误：{mask(exc)}", file=sys.stderr)
        return 1
    if not tasks:
        print("未找到匹配的 granule。", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"DRY-RUN 合计：{len(tasks)} 个文件 | bbox={list(bbox)} | 输出目录={output}")
        return 0
    for pkg in ("numpy", "xarray", "netCDF4"):
        if importlib.util.find_spec(pkg) is None:
            print(f"缺少依赖 {pkg}，请安装：python -m pip install -r requirements.txt", file=sys.stderr)
            return 1
    try:
        token = load_token(args.token_file)
    except RuntimeError as exc:
        print(f"认证错误：{exc}", file=sys.stderr)
        return 1

    stop, counts, total_bytes, aborted, auth_err = threading.Event(), {"done": 0, "skipped": 0, "failed": 0, "aborted": 0}, 0, False, None
    ex = futures.ThreadPoolExecutor(max_workers=args.jobs)
    fmap: dict[futures.Future[tuple[str, int]], str] = {}
    try:
        fmap = {ex.submit(download_one, url, output / sen / d[:4] / f"{sen.upper()}_L3U_{d}.nc", bbox, token, args.overwrite, args.retries, args.timeout, stop): f"{sen}:{d}" for sen, d, url in tasks}
        for fut in tqdm(futures.as_completed(fmap), total=len(fmap), unit="day", disable=None):
            try:
                st, nb = fut.result()
                counts[st] += 1
                total_bytes += nb
            except PermissionError as exc:
                auth_err, aborted = str(exc), True
                stop.set()
                tqdm.write(f"[FATAL] {fmap[fut]}: {exc}", file=sys.stderr)
                break
            except Exception as exc:
                counts["failed"] += 1
                tqdm.write(f"[ERR] {fmap[fut]}: {mask(exc)}", file=sys.stderr)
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
    print(f"完成：{counts}，已保存 {total_bytes / 1e6:.1f} MB")
    return 1 if (auth_err or counts["failed"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
