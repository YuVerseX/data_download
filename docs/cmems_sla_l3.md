# CMEMS 沿轨 1 Hz L3 SLA（008_062）

脚本：[download_cmems_sla_l3.py](../download_cmems_sla_l3.py)。通过 Copernicus Marine Toolbox 按卫星与年份拉取全球沿轨 1 Hz 逐日 NetCDF 至临时目录，按 `--bbox` 裁剪后合并为轻量 `Parquet`（zstd 压缩）并自动清理临时文件。需先运行 `copernicusmarine login`，额外依赖 `xarray`、`numpy`、`pandas`、`pyarrow`、`tqdm`。

## 默认配置

- 产品：`SEALEVEL_GLO_PHY_L3_MY_008_062`（数据集模板 `cmems_obs-sl_glo_phy-ssh_my_<mission>-l3-duacs_PT1S`）。
- 卫星：`alg c2 c2n h2a h2ag h2b j2 j2g j2n j3 j3n s3a s3b s6a-lr swon`。
- 区域：`137 160 23 41`（黑潮延伸体，`W E S N`，支持 `-180..360` 跨日界线范围）。
- 输出：`data/cmems_sla_l3/SLA_L3_<mission>_<YYYY>.parquet`。

## 常用命令

```powershell
# 联网查询 2024 年指定卫星文件清单（不下载、不建目录）
python download_cmems_sla_l3.py 2024 --missions c2n s3a -n

# 下载并裁剪 2020-2024 年全部默认卫星
python download_cmems_sla_l3.py 2020-2024 --bbox 137 160 23 41 -o data/cmems_sla_l3
```

常用特有参数：`--missions`、`--dataset-version`、`--stop-on-error`。其余通用参数见 `python download_cmems_sla_l3.py --help`。

## 数据说明与参考

- Parquet 包含核心列 `time`、`latitude`、`longitude`、`mission`，以及源文件中存在的 `sla_filtered`、`sla_unfiltered`、`mdt`、`lwe`、`dac`、`ocean_tide`、`internal_tide`、`track`、`cycle`（浮点列存为 `float32`）。
- 某卫星在某年无轨道数据或区域内无点时记为 `empty` 不报错；下载返回非 `000`/`003` 状态或存在未获取文件时按失败处理，不会写出残缺 Parquet。
- 已存在的 Parquet 重跑时校验核心列非空可读后跳过，加 `--overwrite` 可重下。
- 官方产品：[SEALEVEL_GLO_PHY_L3_MY_008_062](https://data.marine.copernicus.eu/product/SEALEVEL_GLO_PHY_L3_MY_008_062/description)
- 用户手册：[CMEMS-SL-PUM-008-046-047-060-068.pdf](https://documentation.marine.copernicus.eu/PUM/CMEMS-SL-PUM-008-046-047-060-068.pdf)
