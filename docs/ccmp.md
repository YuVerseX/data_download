# RSS CCMP V3.1 海表风场

脚本：[download_ccmp.py](../download_ccmp.py)。从 RSS 公开 HTTPS 下载 CCMP V3.1（0.25°，1993 年起）全球 6 小时分析场（00/06/12/18 UTC），本地裁剪至 `--bbox`，可选额外输出 UTC 四时次等权日均。

## 默认配置

- 数据源：[RSS V3.1 目录](https://data.remss.com/ccmp/v03.1/)，无需账号；产品说明见 [RSS CCMP](https://www.remss.com/measurements/ccmp/)，DOI：[10.5067/CCMP-6HW10M-L4V31](https://doi.org/10.5067/CCMP-6HW10M-L4V31)。
- 区域：默认南海 `105 125 0 25`（`W E S N`），原生经度为 `0.125..359.875`，传入负经度时自动换算。
- 变量：固定保留 `uwnd`、`vwnd`（10 m 风分量，单位 `m s-1`）与 `nobs`（观测支持数）。
- 输出：`data/ccmp/ccmp_v3.1_<YYYYMMDD>_6hourly.nc`，启用 `--daily-mean` 时另存 `ccmp_v3.1_<YYYYMMDD>_daily.nc`（含 `uwnd`、`vwnd`、`nobs_sum`、`valid_sample_count`）。
- 依赖：`requests`、`tqdm`、`numpy`、`xarray`、`netCDF4`。

## 用法

需显式提供年份（如 `2023`、`2020-2023`、`2020,2022`，传入当年时自动截断至昨日）或 `--start-date`/`--end-date`。

```powershell
# 预检查（仅查 RSS 月目录，不下载、不建目录）
python download_ccmp.py 2023 -n

# 下载指定日期区间并生成 UTC 日均
python download_ccmp.py --start-date 2023-01-01 --end-date 2023-01-31 --daily-mean -j 4 -o data/ccmp

# 下载整年并保留全球原件至 <output>/raw
python download_ccmp.py 2023 --bbox 100 180 0 60 --keep-global -o data/ccmp
```

常用参数：`--daily-mean`、`--keep-global`、`-j/--jobs`（1–8，默认 4）、`--overwrite`、`-n/--dry-run`。

## 校验、恢复与替代方案

- 区域裁剪不减少全球单日文件下载量；HTTP 下载可并发，NetCDF 读写由模块级锁串行保护，写入同卷临时文件后原子替换。
- 源站缺失个别日期时打印警告并继续下载其余日期，结束时返回退出码 `1`；重跑自动跳过已通过校验的文件，若仅缺日均文件则直接复用已有区域 6 小时文件计算。退出码：`0` 成功，`1` 缺失或失败，`2` 参数错误，`130` 中断。
- 官方替代：也可通过 NASA PO.DAAC 镜像（需 Earthdata 账号）或 `earthaccess` 获取 CCMP V3.1。
