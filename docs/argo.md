# Argo 剖面

脚本：[download_argo.py](../download_argo.py)。公开访问 GDAC Coriolis 节点，流式筛选全局核心 Argo 剖面索引并并发下载对应 NetCDF 剖面，无需账号。

## 用法示例

```powershell
# 筛选并统计覆盖（不创建输出目录，不下载剖面）
python download_argo.py --years 2020 -n

# 下载南海 2020 年剖面（默认输出 data/argo，4 并发）
python download_argo.py --years 2020 -j 4

# 西北太平洋延时模式（D）剖面
python download_argo.py --bbox 100 180 0 60 --years 2015-2023 --mode D -j 8 -o data/argo_nwp
```

## 关键参数与行为

- `--bbox W E S N`：空格分隔 4 个浮点数，默认南海 `105 121 2 25`（支持经度 `-180..360`）。
- `--years`：如 `2020`、`2010-2020`、`2010,2013-2015`，省略表示全部年份；`--mode` 可选 `all`（默认）、`D`（延时质控）、`R`（实时）。
- `-j/--jobs`：并发下载线程数（1–16，默认 4），每线程复用 HTTP Keep-Alive 连接并以有界队列提交任务。
- 输出目录默认 `data/argo`，保存索引缓存 `ar_index_global_prof.txt.gz`（7 天内复用，`--refresh-index` 强制更新）、筛选表 `index_selected.csv` 及 `dac/<中心>/<浮标>/profiles/*.nc`。
- 校验与恢复：下载写 `.part` 并校验 `Content-Length`、索引 gzip 完整性或剖面 NetCDF/HDF5 魔数后原子改名；重跑跳过已有有效文件，`--overwrite` 强制重下；失败条目写入 `failed.txt` 并返回退出码 `1`（参数错误返回 `2`，中断返回 `130`）。

## 数据说明与替代方案

- 剖面为离散观测，使用前请按文件内质量标识（QC flag）和 `*_ADJUSTED` 变量筛选；`--mode all` 按索引条目下载，不保证同时保留同一剖面的 R/D 版本。
- 若不需要本地保存原始单剖面 `.nc` 文件，而是直接按时空框加载整理后的 `xarray.Dataset`，推荐使用 [argopy](https://argopy.readthedocs.io/)（支持 ERDDAP / AWS S3）。
- 来源：[Ifremer GDAC](https://data-argo.ifremer.fr/) · DOI：[10.17882/42182](https://doi.org/10.17882/42182)。
