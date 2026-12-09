# REMSS 微波 L3U SST（AMSR2 v8.2 & GMI v8.2a，PO.DAAC）

脚本：[download_remss_mw_sst.py](../download_remss_mw_sst.py)。从 NASA PO.DAAC 下载透云微波 L3U SST（0.25°），下载后在本地即时裁剪至 `--bbox` 并保存压缩 NetCDF4。

## 默认配置

- Collections：
  - `amsr2`：`C2600786104-POCLOUD`（`AMSR2-REMSS-L3U-v8.2`，2012-07 起）；
  - `gmi`：`C2036877762-POCLOUD`（`GMI-REMSS-L3U-v8.2a`，2014-03 起）。
- 区域：默认 `136 161 22 42`（`W E S N`），支持负经度及 `[0, 360]` 自动换算。
- 输出：`data/remss_mw_sst/<sensor>/<YYYY>/<SENSOR>_L3U_<YYYYMMDD>.nc`。
- 依赖：`requests`、`tqdm`、`numpy`、`xarray`、`netCDF4`。

## 认证与用法

需配置 NASA Earthdata Bearer token（优先级：`--token-file` > 环境变量 `EARTHDATA_TOKEN` > `~/.edl_token`），可在 [Earthdata Login](https://urs.earthdata.nasa.gov) 生成。

```powershell
# 预检查（仅查公开 CMR 目录，不校验 token、不建目录）
python download_remss_mw_sst.py 2024 -n

# 按年份或日期区间并发下载并裁剪
python download_remss_mw_sst.py 2020-2024 --bbox 136 161 22 42 -j 4 -o data/remss_mw_sst
python download_remss_mw_sst.py --start-date 2024-01-01 --end-date 2024-01-31 --sensors amsr2
```

常用参数：`--sensors`（默认 `amsr2 gmi`）、`-j/--jobs`（1–12，默认 4）、`--overwrite`、`-n/--dry-run`。

## 校验、恢复与替代方案

- HTTP 下载并发执行，NetCDF 读取与写入通过模块级锁串行保护；临时文件写入同卷临时目录，保留源变量的打包编码与缺测值并校验 `sea_surface_temperature` 非空后原子替换目标文件。
- 重跑自动跳过已通过校验的日期；遇到 HTTP 401/403 认证失败立即中止剩余任务。退出码：`0` 成功，`1` 失败，`2` 参数错误，`130` 中断。
- 官方替代：可使用 NASA `earthaccess` 或直接从 [REMSS 官网](https://www.remss.com/) 获取原始轨道/格点文件。
