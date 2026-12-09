# DUACS 海平面与地转流（008_047）

脚本：[download_duacs.py](../download_duacs.py)。通过 Copernicus Marine Toolbox 服务端裁剪获取 All-satellite L4 逐日产品，按年保存 NetCDF。需先运行 `copernicusmarine login`。

## 默认配置

- 数据集：`cmems_obs-sl_glo_phy-ssh_my_allsat-l4-duacs-0.125deg_P1D`（1993 年起，0.125° 网格）。
- 区域：`105 125 0 25`（南海，`W E S N`）。
- 变量：`sla adt ugos vgos ugosa vgosa err_sla`。
- 输出：`data/duacs/DUACS_daily_YYYY.nc`（NetCDF 压缩级别 1）。

## 常用命令

```powershell
# 联网估算 2020 年大小（不下载、不建目录）
python download_duacs.py 2020 -n

# 下载 2020-2024 年默认区域与变量
python download_duacs.py 2020-2024 -o data/duacs

# 自定义区域和变量
python download_duacs.py 2020,2022 -v sla adt --bbox 100 180 0 60 -o data/duacs
```

常用特有参数：`-v/--variables`、`--dataset-version`、`--compression 0-9`、`--stop-on-error`。其余通用参数见 `python download_duacs.py --help`。

## 数据说明与参考

- `sla`（海平面异常）与 `adt`（绝对动力地形）单位为 m；`ugos`/`vgos` 与 `ugosa`/`vgosa` 为地转流及其异常，单位为 m/s（不含 Ekman 等非地转分量）。
- 仅请求最新未完整年份时，服务端返回该年内已发布的全部日期。
- 官方产品：[SEALEVEL_GLO_PHY_L4_MY_008_047](https://data.marine.copernicus.eu/product/SEALEVEL_GLO_PHY_L4_MY_008_047/description)
- 用户手册：[CMEMS-SL-PUM-008-046-047-060-068.pdf](https://documentation.marine.copernicus.eu/PUM/CMEMS-SL-PUM-008-046-047-060-068.pdf)
