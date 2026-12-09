# OSTIA REP 海表温度（010_011）

脚本：[download_ostia_rep.py](../download_ostia_rep.py)。通过 Copernicus Marine Toolbox 服务端裁剪获取逐日 foundation SST，默认按月保存 NetCDF。需先运行 `copernicusmarine login`。

## 默认配置

- 产品：`SST_GLO_SST_L4_REP_OBSERVATIONS_010_011`，数据集：`METOFFICE-GLO-SST-L4-REP-OBS-SST`（1981-10-01 起，0.05° 网格）。
- 区域：`100 180 0 60`（西北太平洋，`W E S N`）。
- 变量：`analysed_sst analysis_error`（另可按需加选 `sea_ice_fraction`、`mask`）。
- 输出：`--chunk monthly`（默认），保存至 `data/ostia_rep/OSTIA_REP_daily_<开始日>_<结束日>.nc`。

## 常用命令

```powershell
# 联网估算单月大小（不下载、不建目录）
python download_ostia_rep.py --start-date 2024-01-01 --end-date 2024-01-31 -n

# 按月下载 2024 全年默认变量
python download_ostia_rep.py --start-date 2024-01-01 --end-date 2024-12-31 -o data/ostia_rep

# 仅下载 SST 并按年保存
python download_ostia_rep.py --start-date 2020-01-01 --end-date 2020-12-31 -v analysed_sst --chunk yearly -o data/ostia_rep
```

常用特有参数：`--start-date`、`--end-date`（必填，首尾含）、`--chunk monthly|yearly`、`-v/--variables`、`--dataset-version`。其余通用参数见 `python download_ostia_rep.py --help`。

## 数据说明与参考

- `analysed_sst` 为 foundation SST（无日间暖层的基础海表温度），单位为开尔文（K），换算摄氏度用 `SST_C = SST_K - 273.15`；`analysis_error` 单位同为 K。
- `sea_ice_fraction` 为 0–1 海冰覆盖比例，`mask` 为海/陆/冰掩膜。
- 官方产品：[SST_GLO_SST_L4_REP_OBSERVATIONS_010_011](https://data.marine.copernicus.eu/product/SST_GLO_SST_L4_REP_OBSERVATIONS_010_011/description)（DOI: [10.48670/moi-00168](https://doi.org/10.48670/moi-00168)）
- 用户手册：[CMEMS-SST-PUM-010-011.pdf](https://documentation.marine.copernicus.eu/PUM/CMEMS-SST-PUM-010-011.pdf) ｜ 质量文档：[CMEMS-SST-QUID-010-011.pdf](https://documentation.marine.copernicus.eu/QUID/CMEMS-SST-QUID-010-011.pdf)
