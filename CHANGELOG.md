# v0.2.0 — 2026-11-29

- Harden XML/path/numeric validation and readable CLI errors.
- Recompute duplicate state; stabilize summary ordering and support fixed report/validation dates.
- Protect spreadsheet text; preflight export amounts.
- Diagnose wrong API identifier/date types and per-path stat failures; reject XLSX float overflow/underflow before saving.
- Add synthetic boundary/error fixtures, offline deterministic demo, API/export guide and regression tests.

# 更新日志

## 0.1.0 (2026-11-27)

- 首版发布：支持 PDF、OFD、XML 和图片发票二维码的本地解析。
- 提供金额、人民币大写金额、税号格式与校验位、购买方抬头等检查，并识别重复记录。
- 支持 Excel / CSV 台账导出、模板重命名、按月归档和基于操作日志撤销。
- 支持 Markdown / HTML 报销汇总单，以及每页 1、2、4 张的 A4 PDF 打印拼版。
- 提供命令行和默认仅绑定本机的网页界面。
