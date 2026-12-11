# 数据下载参考与官方替代工具

本文整理本仓库 16 个脚本对应的官方工具、生态替代方案与选型依据。接口版本和目录结构可能随数据中心演进，实际使用前请结合官方文档并用小样本验证。

## CMEMS 产品（GLORYS、GLORYS Static、DUACS、CMEMS L3 SLA、CMEMS SSS/SSD、ARMOR3D、OSTIA REP）

对应脚本：[download_glorys.py](../download_glorys.py)、[download_glorys_static.py](../download_glorys_static.py)、[download_duacs.py](../download_duacs.py)、[download_cmems_sla_l3.py](../download_cmems_sla_l3.py)、[download_cmems_sss.py](../download_cmems_sss.py)、[download_armor3d.py](../download_armor3d.py)、[download_ostia_rep.py](../download_ostia_rep.py)。

- [Copernicus Marine Toolbox](https://github.com/mercator-ocean/copernicus-marine-toolbox)：CMEMS 官方 Python/CLI 接口（已全面取代旧 `motuclient`）。
  - 自 `copernicusmarine>=2.3.0` 起，格点数据集已提供 `subset_split_on()` 支持按时间维度自动分片。
  - 自 `copernicusmarine>=2.4.0` 起，稀疏/沿轨类数据也新增了 `subset()` 与 `read_dataframe()` 支持。
- [ROMS-Tools GLORYS 示例](https://github.com/CWorthy-ocean/roms-tools/blob/main/docs/datasets.ipynb) 与 [NOAA-GFDL CEFI-regional-MOM6](https://github.com/NOAA-GFDL/CEFI-regional-MOM6/blob/main/tools/initial/get_glorys_data.sh)：常见区域海洋模式调用 Toolbox 准备初始/边界场的写法。

**仓库取舍**：
- 格点脚本（GLORYS、GLORYS Static、DUACS、CMEMS SSS/SSD、ARMOR3D、OSTIA REP）直接调用 `copernicusmarine.subset()` 并保留显式按月/按年循环，便于固定文件命名、单文件断点跳过和统一退出码；静态网格（`bathy`/`coords`/`mdt`）单独拆分为 `download_glorys_static.py`，避免与逐日下载耦合。
- `download_cmems_sla_l3.py` 面向 `SEALEVEL_GLO_PHY_L3_MY_008_062` 的多星多年批量归档，采用 `copernicusmarine.get()` 拉取全球 1 Hz 日文件后本地过滤并压缩为 `Parquet`（zstd），重跑校验与下游表格分析开销低；若仅做小范围交互式探索，可直接试用 Toolbox 2.4+ 的 `read_dataframe()`。

## NASA PO.DAAC 产品（MUR SST、ACSPO L3S、REMSS MW L3U）

对应脚本：[download_mur_sst.py](../download_mur_sst.py)、[download_acspo_l3s.py](../download_acspo_l3s.py)、[download_remss_mw_sst.py](../download_remss_mw_sst.py)。

- [earthaccess](https://earthaccess.readthedocs.io/)：NASA 官方认证与云端/HTTPS 数据检索库，支持 CMR 查询、流式读取和 AWS S3 同区访问。
- [harmony-py](https://github.com/nasa/harmony-py)：NASA Harmony 服务端裁剪/重投影异步作业客户端，适合不想自行维护 OPeNDAP 网格索引的场景。
- [podaac-data-subscriber](https://github.com/podaac/data-subscriber)：PO.DAAC 官方命令行批量同步工具，支持按时间/空间发现原件及配合 Harmony 的 `--subset` 裁剪（注意 `--bounds` 仅筛选相交原件，需显式 `--subset` 才裁剪）。
- 云端镜像：MUR v4.1 在 AWS Open Data 提供 Zarr 镜像，分析侧可直接按块切片读取。

**仓库取舍**：
- `download_mur_sst.py` 与 `download_acspo_l3s.py` 通过 CMR 查询每日 granule 并以 OPeNDAP (DAP4) 服务端裁剪直接落盘 `.nc4`，仅传输目标区域子集且无需管理 Harmony 异步作业队列。
- `download_remss_mw_sst.py` 对应的 `AMSR2-REMSS-L3U-v8.2` / `GMI-REMSS-L3U-v8.2a` 单日文件较小，直接走 CMR + 并发 HTTPS 下载后本地裁剪为压缩 NetCDF4；也可直接从 [REMSS 官网](https://www.remss.com/) 或 `earthaccess` 获取原件。

## RSS CCMP V3.1 海表风场

对应脚本：[download_ccmp.py](../download_ccmp.py)。

- [RSS CCMP 产品页](https://www.remss.com/measurements/ccmp/) 与 [公开目录](https://data.remss.com/ccmp/v03.1/)（DOI: [10.5067/CCMP-6HW10M-L4V31](https://doi.org/10.5067/CCMP-6HW10M-L4V31)）。
- **PO.DAAC 镜像**：CCMP V3.1 同时托管在 NASA PO.DAAC（需 Earthdata 账号），可用 `earthaccess` 或 `podaac-data-subscriber` 获取。
- [datamatch `ccmp.R`](https://github.com/chross22/datamatch/blob/master/R/ccmp.R)：同为下载 RSS 全球日文件后本地裁剪并清理原件的实现参考。

**仓库取舍**：RSS 公开 HTTPS 无需账号、不提供服务端区域裁剪，脚本并发拉取全球日文件后即时裁剪并可选计算 UTC 四时次等权日均（注意分量均值的模不等于标量风速均值）。

## ESA CCI SSS v5.5

对应脚本：[download_cci_sss.py](../download_cci_sss.py)。

- [CEDA THREDDS v5.5 目录](https://data.cci.ceda.ac.uk/thredds/catalog/esacci/sea_surface_salinity/data/v05.5/GLOBALv5.5/7days/catalog.html) 与 [ESA CCI Open Data Portal](https://climate.esa.int/)。
- [ESA Climate Toolbox](https://github.com/esa-cci/esa-climate-toolbox)：ESA 官方分析与访问套件，适合多产品联合分析，但依赖较重。

**仓库取舍**：脚本已移除早期的 `pydap` 及其私有 DAP2 解码逻辑，改用原生 `xarray.open_dataset(..., engine="netcdf4")` 直接访问 CEDA THREDDS `dodsC` 执行服务端区域切片，完整保留 v5.5 的 8 个变量及整数默认缺测值。如需全球整文件，可直接访问 CEDA `fileServer`。

## ERA5 单层再分析

对应脚本：[download_era5.py](../download_era5.py)。

- [CDS API v2 文档](https://cds.climate.copernicus.eu/how-to-api) 与 [earthkit-data](https://earthkit-data.readthedocs.io/)（ECMWF 官方统一数据访问与处理库）。
- [ARCO-ERA5](https://github.com/google-research/arco-era5)：Google Cloud 托管的 Analysis-Ready Cloud-Optimized ERA5（Zarr 格式），按长时序/多变量大范围切片时远快于 CDS 排队。
- [atlite ERA5 实现](https://github.com/PyPSA/atlite/blob/master/atlite/datasets/era5.py)：参考其按月分块和请求组织方式。

**仓库取舍**：单脚本统一覆盖 `reanalysis-era5-single-levels`（逐小时）与 `derived-era5-single-levels-daily-statistics`（官方逐日统计），仅依赖 `cdsapi`。

## Argo 剖面观测

对应脚本：[download_argo.py](../download_argo.py)。

- [argopy](https://argopy.readthedocs.io/)：Argo 官方推荐 Python 库，支持直接按经纬度与时间框从 ERDDAP、GDAC 或 AWS S3 公开镜像（`s3://argo-gdac-sandbox/pub`）加载整理后的 `xarray.Dataset`。
- [NOAA-PMEL OneArgoPy](https://github.com/NOAA-PMEL/OneArgoPy) 与 [argoFloats](https://github.com/ArgoCanada/argoFloats)：面向索引筛选与剖面管理的成熟生态工具。

**仓库取舍**：本地需要留存原始 GDAC 单剖面 NetCDF 时，本脚本（仅依赖 `requests` 与 `tqdm`）按压缩全局索引筛选并并发下载最轻量；若后续直接做 QC 筛选与区域合并分析，建议直接切换 `argopy`。

## NOAA GDP 15 m 漂流浮标

对应脚本：[download_gdp_drifters.py](../download_gdp_drifters.py)。

- [NOAA AOML GDP ERDDAP](https://erddap.aoml.noaa.gov/gdp/erddap/index.html)：官方公开 TableDAP 服务，提供 `drifter_hourly_qc`（1h）与 `drifter_6hour_qc`（6h）。
- [clouddrift](https://clouddrift.org/)：与 NOAA AOML 合作的拉格朗日观测生态库，适合按完整浮标轨迹批量加载与计算。
- [erddapy](https://ioos.github.io/erddapy/)：通用 ERDDAP Python 客户端，适合需要动态拼接多数据集查询或复用统一 ERDDAP 会话的场景。

**仓库取舍**：脚本直接查询 AOML ERDDAP 元数据自动在 `hourly` 与 `6hour` 表间路由，完成单位统一、越界清洗与水帆状态筛选后按年输出 `Parquet`。

## SCSORA 南海逐日再分析

对应脚本：[download_scsora.py](../download_scsora.py)。

- 数据论文（ESSD 2026）：[10.5194/essd-18-8471-2026](https://doi.org/10.5194/essd-18-8471-2026)（[资产入口](https://essd.copernicus.org/articles/18/8471/2026/essd-18-8471-2026-assets.html)）。
- ScienceDB 官方归档：[10.12378/geodb.2026.2.005.V1](https://doi.org/10.12378/geodb.2026.2.005.V1)；直连目录：<https://www.hellosea.org.cn/SCSORA/>。

**仓库取舍**：源站仅提供年度整文件（约 172 GiB/年），无服务端裁剪接口。脚本封装了 `HEAD` 体积预检、HTTP `Range` + `ETag` 断点续传与字节数校验；单年快速拉取也可用 `curl -C - -O` 或 `aria2c -c -x 4 -s 4` 替代。
