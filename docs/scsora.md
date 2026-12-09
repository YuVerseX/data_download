# SCSORA 逐日再分析

脚本：[download_scsora.py](../download_scsora.py)。公开下载南海高分辨率海洋再分析（SCSORA）年度逐日 NetCDF 原件，不做区域或变量裁剪，无需账号。

## 用法示例

```powershell
# 仅发送 HEAD 查询远端大小与本地状态（不创建目录）
python download_scsora.py 2001-2003 -n

# 下载单个年份（默认输出 data/scsora）
python download_scsora.py 2001

# 下载多个年份，遇错即停
python download_scsora.py 2001,2003-2005 -o data/scsora --stop-on-error
```

## 参数与恢复说明

- 位置参数 `years` 必填，支持 2001 起单年、区间或逗号组合（具体已发布年份以远端 HEAD 响应为准）；输出文件 `SCSORA_daily_<YYYY>.nc`，默认目录 `data/scsora`。
- 每年原件约 `172 GiB`，下载前请先用 `-n` 核对体积与磁盘可用空间。
- 断点续传：按年串行写入 `.part`，中断后重跑相同命令通过 HTTP `Range` + `ETag` 续传；完成后校验字节数并原子替换为正式文件。`--overwrite` 忽略已有正式文件并在下载完成后原子替换，同时保留有效 `.part` 续传（仅在 `.part` 超长或远端变更返回 HTTP 200 时自动从零重下）。
- 命令行单行替代（无需 Python 脚本，单年直下并支持续传）：
  - `curl -C - -O https://www.hellosea.org.cn/SCSORA/SCSORA_daily_2001.nc`
  - `aria2c -c -x 4 -s 4 https://www.hellosea.org.cn/SCSORA/SCSORA_daily_2001.nc`

## 文献与数据来源

- 数据目录：<https://www.hellosea.org.cn/SCSORA/>
- 数据论文（ESSD 2026）：<https://doi.org/10.5194/essd-18-8471-2026>
- ScienceDB 官方归档 DOI：<https://doi.org/10.12378/geodb.2026.2.005.V1>
