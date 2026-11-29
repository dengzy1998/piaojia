# 票夹 piaojia

把散落的电子发票（PDF / OFD / XML / 图片）一键整理成 Excel 台账 — 本地运行，不限数量，不上传。

> 每到月底报销，把一堆电子发票 PDF 一张张抄进 Excel；微信里收的、邮箱里躺的、OFD 打不开的、重复报销怕被财务打回的……票夹把这些文件放在一起扫描，帮你提取信息、标出问题，再导出台账。

## 功能

- **多格式解析**：PDF 内嵌 XML 或可搜索文本、OFD 附件 XML 或文本节点、数电票 XML、图片中的发票二维码。
- **重复识别**：按发票代码和号码，或数电票号码识别重复票；同票多格式时选字段更完整的记录作为有效记录。重复记录仍会显示为重复，导出默认排除，可用参数包含。
- **勾稽校验**：金额勾稽、大写金额核对、税号字符与校验位检查，以及按预期购买方名称和税号比对。
- **台账和汇总**：导出 Excel / CSV；Excel 中发票代码、号码、税号按文本存储。生成 Markdown / HTML 报销汇总单。
- **归档与打印**：按模板重命名、按开票月份归档，操作日志支持撤销；把 PDF 拼成 A4 打印包，每页 1 / 2 / 4 张。
- **命令行和网页界面**：可以在 CLI 批量处理，也可以启动仅监听本机地址的网页界面。
- **本地处理**：CLI 在本机读写文件。网页界面默认由本机服务处理；浏览器上传时，文件发往本机服务，不发往第三方。无需账号。

扫描件 PDF 的文字层不可读时，票夹不会做 OCR，会给出提示；图片识别只读取发票二维码中可用的字段，详情见[格式说明](docs/formats.md)。

## 安装

~~~bash
python3 -m pip install piaojia
~~~

按需安装可选依赖：

~~~bash
python3 -m pip install "piaojia[full]"
~~~

| 额外功能 | 安装项 | 依赖 |
| --- | --- | --- |
| PDF 解析与 PDF 拼版 | piaojia[pdf] | pypdf |
| Excel 导出 | piaojia[xlsx] | openpyxl |
| 图片二维码解析 | piaojia[image] | zxing-cpp、Pillow |
| 安装以上全部 | piaojia[full] | 以上依赖 |

源码运行：将下方的 PIAOJIA_REPO_URL 替换为项目仓库地址。

~~~bash
git clone "$PIAOJIA_REPO_URL" piaojia
cd piaojia
python3 -m pip install -e ".[full]"
~~~

v0.2 的 API、导出约定和可复现本地演示见 [使用说明](docs/usage-v0.2.md)。

## 快速开始

~~~bash
# 扫描目录并检查，默认递归子目录
piaojia scan ./发票

# 导出 Excel，并核对购买方抬头和税号
piaojia export ./发票 -o ./报销台账.xlsx \
  --buyer-name "示例科技有限公司" --buyer-tax-id "91310000XXXXXXXXXX"

# 预览重命名和按月归档方案；确认后加 --apply 执行
piaojia rename ./发票 --by-month
piaojia rename ./发票 --by-month --apply

# 生成 Markdown 或 HTML 汇总单（根据输出扩展名选择格式）
piaojia report ./发票 -o ./报销汇总.html

# 把 PDF 发票拼成每页 2 张的 A4 打印包（使用各 PDF 的第一页）
piaojia printpack ./发票/*.pdf -o ./打印包.pdf --per-page 2

# 启动本地网页界面
piaojia serve
~~~

运行网页界面后，在浏览器打开 <http://127.0.0.1:8765/>。也可以输入本机文件夹路径扫描，或从浏览器选择文件上传到本机服务。**界面截图待补。**

网页上传目前单个文件上限为 20 MB、单次请求上限为 50 MB；CLI 没有应用层的发票张数限制，实际处理能力取决于本机资源。网页扫描结果保存在服务进程内存中，服务退出后清除。不要使用 --allow-lan 暴露到不可信网络。

## 格式支持

| 格式 | 解析方式 | 字段完整度 | 备注 |
| --- | --- | --- | --- |
| PDF | 优先读取内嵌 XML，再读取可搜索文本 | 内嵌 XML 可提供完整结构化字段；文本提取覆盖常见票面字段 | 扫描件若没有文本层会给出警告；本工具不内置 OCR |
| OFD | 优先读取附件 XML，再重组文本节点 | 附件 XML 可提供结构化字段；文本节点路径主要提取常见票面字段 | 无附件 XML 且无文本时给出警告 |
| XML | 同义词标签映射到发票字段 | 可读取识别到的票面字段及明细 | 字段是否有值取决于 XML 内容和标签 |
| 图片（PNG / JPG / JPEG / BMP / WEBP） | 读取发票二维码 payload | 仅类型、代码、号码、金额、日期和校验码字段；其余字段为空 | 图片没有可识别二维码时会报告问题；不做整张图片 OCR |
| ZIP | 逐个读取压缩包成员 | 取决于其中的支持格式 | 不递归处理嵌套 ZIP；压缩包成员不支持重命名 |

详细字段来源见[格式解析说明](docs/formats.md)。

## 校验规则

| 代码 / 状态 | 级别 | 含义 |
| --- | --- | --- |
| AMOUNT_MISMATCH | error | 不含税金额 + 税额与价税合计差额超过 0.01 元 |
| WORDS_MISMATCH | error | 可解析的大写金额与价税合计不一致 |
| TAXID_CHECKSUM | error | 18 位统一社会信用代码校验位不匹配 |
| BUYER_MISMATCH | error | 与传入的预期购买方名称或税号不符 |
| 重复标记 | 状态 | 同一发票的非首选记录标为重复；它不是 DUPLICATE issue 代码 |
| 其他 warning | warning | 包括明细合计差异、大写金额无法解析、字段不完整、号码格式、日期及税号格式等 |

完整错误码、触发条件和容差见[校验规则说明](docs/validation.md)。

## 与其他工具的定位

下表比较的是工具类别，不是对特定在线产品逐款测评；具体服务的限制和功能请以其当前说明为准。

| 维度 | piaojia | ofdkit（OFD 命令行工具） | 在线发票整理网页工具 | 发票管理 App |
| --- | --- | --- | --- | --- |
| 支持格式 | PDF / OFD / XML / 图片二维码 | 仅 OFD | 因产品而异 | 因产品而异 |
| 是否本地 | 是 | 是 | 通常需上传文件 | 通常由账号和云端服务管理 |
| 数量限制 | 无应用层张数限制，受本机资源影响 | 因工具而异 | 免费档常有额度限制 | 取决于产品或套餐 |
| 去重 | 按发票标识去重并保留完整记录 | 通常不提供跨格式发票台账去重 | 因产品而异 | 因产品而异 |
| 台账导出 | Excel / CSV | 通常为文件转换或提取，不是完整台账 | 因产品而异 | 因产品而异 |
| 开源 | 是，MIT | 常见实现为开源命令行项目 | 通常否 | 通常否 |

## 隐私与免责声明

发票含有个人和企业敏感信息。票夹在本机解析和保存文件，不把文件发送到 piaojia 的云端；网页界面默认仅监听 127.0.0.1。使用浏览器上传时，文件通过本机回环地址发给本机服务，处理用的临时文件会清除。若显式设置 --allow-lan，局域网中的其他设备也可能访问服务。

本工具只做整理与勾稽校验，不做发票真伪查验。真伪请到[国家税务总局全国增值税发票查验平台](https://inv-veri.chinatax.gov.cn/)查验。请勿把含敏感信息的发票上传到来历不明的在线工具。

## 开发

~~~bash
python3 -m pip install -e ".[full]"
pytest
~~~

项目结构：src/piaojia/ 放置解析器、校验、去重、导出、归档、汇总、拼版、CLI 和网页服务；tests/ 存放测试；docs/ 提供用户手册和格式、校验说明。

## English

piaojia is a local tool for organizing electronic invoices into an Excel or CSV ledger.
It reads PDF, OFD, XML, and invoice QR codes in images.
It checks totals, uppercase RMB amounts, tax IDs, buyer details, and duplicates.
It can rename and archive files, create reimbursement reports, and prepare A4 print packs.
Use the command line or the local web interface.
Install with pip install piaojia; optional features are available with piaojia[full].
All processing stays on your machine; the web interface defaults to localhost.
Scanned PDFs without a text layer are not OCRed, and image parsing reads QR fields only.
The project is open source under the MIT License.

## License

MIT
