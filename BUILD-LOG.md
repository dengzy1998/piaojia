# BUILD-LOG — piaojia（票夹）0.1.0

构建日期：2026-11-27。执行：星驰（Xingchi, gpt-6.1-sol）分块实现 + Muse 总控与逐块独立验证。
需求来源：`~/workspace/research_notes/domestic-demand-oss-20261127/demand-research.md`（10 个候选需求实证调研，本项目为第 1 名，19/20 分）。

## 功能清单（全部已实现）

- 解析：PDF（内嵌 XML 附件优先 → 文本层 → 无文本层警告）、OFD（附件 XML → TextCode 文本重组）、数电/传统 XML（同义词标签映射）、图片（发票二维码字段）、zip 压缩包内文件
- 去重：代码+号码 / 20 位数电号码 / 文件 sha256 三级判定；同票多格式保留字段最完整一份
- 校验：金额勾稽（容差 0.01）、大写金额解析与核对、统一社会信用代码校验位（GB 32100）、抬头比对（BUYER_MISMATCH，名称归一化 + 税号精确比对）、号码/日期格式
- 导出：Excel 台账（号码/税号按文本存储、重复行标灰、汇总 sheet）+ CSV（UTF-8 BOM + 合计行）
- 归档：模板重命名（{date}_{seller}_{total}元_{number} 等令牌）、按月归档、冲突自动加后缀、CSV 日志 + 一键撤销
- 报销单：Markdown / HTML 汇总单（合计、明细、问题清单、免责声明）
- 打印：PDF 发票拼 A4（每页 1/2/4 张）
- 界面：CLI 六子命令（scan/export/rename/report/printpack/serve）+ 本地网页 GUI（stdlib http.server，仅回环地址，路径扫描 + multipart 上传，台账/报销单下载）

## 测试（Muse 每块亲自复跑 pytest 验证）

| 阶段 | 内容 | 累计通过 |
| --- | --- | --- |
| 1 | 骨架 + 数据模型 | 10 |
| 2 | 校验引擎（大写金额/税号/勾稽） | 45 |
| 3 | 文本层提取器 | 70 |
| 4 | XML 解析 | 90 |
| 5 | OFD 解析 + 去重 + 扫描 | 130 |
| 6 | PDF + 二维码/图片解析 | 148 |
| 7a | 台账导出 + 重命名 | 185 |
| 7b | 报销单 + 打印拼版 + extras | 201 |
| 8 | CLI + 抬头校验 | 229 |
| 9 | 网页 GUI | 266 |
| 10 | README + docs + CHANGELOG | 266（无回归） |

最终：**266 passed, 0 failed**（pytest -q，venv 含 pypdf/zxing-cpp/Pillow/openpyxl）。

端到端冒烟（脱离 pytest，2026-11-27）：4 个夹具文件（同票 XML×2 + OFD×2）→ scan 正确判 1 有效 + 3 重复、价税合计 ¥212.00 只计一次；export 生成 xlsx；report 生成汇总单；虚构税号被 TAXID_CHECKSUM 正确标出。

## 构建过程备注（诚实记录）

- 星驰中继当晚多次出现 SSE 流断开：整块大 prompt 失败 3 次后改为「模块级小块 + prompt 内联规格 + nohup 脱离启动」，7a 起全部一次通过。
- 失败的尝试未产生任何文件，未污染仓库。

## 已知边界（README/docs 已如实标注）

- 图片只解析发票二维码字段（销方、明细等为空）；扫描件 PDF 无文本层时只给警告，不做 OCR
- 不做发票真伪查验（仅整理 + 勾稽校验），README 有免责声明
- 网页 GUI 截图待补；尚未发布 PyPI（README 以源码安装为实际路径；`pip install piaojia` 为发布后目标）
- 夹具中的企业名/税号均为虚构示例
