# ESA CCI 海表盐度（v5.5）

脚本：[download_cci_sss.py](../download_cci_sss.py)。通过 CEDA THREDDS OPeNDAP 服务端裁剪下载 ESA CCI SSS v5.5（`GLOBALv5.5/7days`，0.25° 网格，**7 天滑动平均逐日采样**，自 **2010 年**起）。

## 默认配置

- 数据源：[CEDA v5.5 目录](https://data.cci.ceda.ac.uk/thredds/catalog/esacci/sea_surface_salinity/data/v05.5/GLOBALv5.5/7days/catalog.html)，无需账号。
- 区域：默认南海 `105 125 0 25`（`W E S N`，OPeNDAP 经度轴为 `[-180, 180]`，单段服务端裁剪不支持 `E > 180`）。
- 变量：固定保留 8 个变量 `sss`、`sss_random_error`、`noutliers`、`total_nobs`、`pct_var`、`sss_qc`、`lsc_qc`、`isc_qc`。
- 输出：`data/cci_sss/<YYYY>/<源文件名>.nc`。
- 依赖：`requests`、`tqdm`、`numpy`、`xarray`、`netCDF4`（走原生 `netCDF4` OPeNDAP，无需 `pydap`）。

## 用法

```powershell
# 预检查所有可用日期（不下载、不建目录）
python download_cci_sss.py -n

# 下载指定日期区间或完整年份
python download_cci_sss.py --start-date 2020-01-01 --end-date 2020-01-10 -o data/cci_sss
python download_cci_sss.py 2015-2020 --bbox 105 125 0 25 -o data/cci_sss
```

日期参数支持位置年份、`--start-date`/`--end-date` 或 `--all-available`（省略日期参数时默认 `--all-available`）。其他常用参数：`--overwrite`、`--retries`、`--timeout`、`-n/--dry-run`。

## 数据说明、恢复与替代方案

- `sss` 与 `sss_random_error` 单位为 `0.001`（PSU），`*_qc` 为质量标识（0=Good，1=Bad）；整数变量未显式声明 `_FillValue`，沿用 NetCDF 默认缺测值（`int16` 为 `-32767`，`int8` 为 `-127`）。
- 逐日串行拉取服务端区域子集，写入同卷临时文件后原子替换目标文件；重跑自动跳过已通过校验的文件。源站缺失部分日期时打印警告并继续其余日期，结束时返回退出码 `1`。退出码：`0` 成功，`1` 缺失或失败，`2` 参数错误，`130` 中断。
- 官方替代：若需全球整文件或并发下载，可直接从 CEDA THREDDS `fileServer` 下载或使用 [ESA CCI Open Data Portal](https://climate.esa.int/)。
