# 格式解析与字段来源

票夹按文件扩展名选择解析器。支持 .pdf、.ofd、.xml、.png、.jpg、.jpeg、.bmp 和 .webp。ZIP 文件作为容器读取其中的支持格式；不递归打开嵌套 ZIP。

## PDF：内嵌 XML 优先，再读文本层

1. **内嵌 XML**：遍历 PDF 附件，读取扩展名为 XML 且能解析出发票号码的内容。成功后采用 XML 的字段和明细。
2. **可搜索文本**：没有可用附件 XML 时，提取 PDF 页面文本，再通过票面文本模式提取字段，如类型、代码、号码、日期、购销双方名称与税号、金额、大写金额、校验码、开票人、收款人和复核人。
3. **无法提取**：若没有可用文本，或文本无法提取发票号码，返回空/不完整记录并添加 PDF_NO_TEXT 警告。

扫描件 PDF 若只有页面图像，没有可搜索文字层，不能靠当前解析器读取完整票面；票夹不含 OCR。可用能提供文字层的原始 PDF，或另行 OCR 后再复核。PDF 有文本也不保证所有字段都能被识别。

## OFD：附件 XML 优先，再重组文本节点

1. **附件 XML**：读取 OFD 包中附件列表指向的 XML，以及名称中包含 attach 的 XML；成功解析出号码后使用 XML 字段和明细。
2. **文本节点**：找出文档页的 Content.xml，读取 TextCode 文本，结合节点坐标将相近纵坐标的片段重组成行，再运行票面文本提取。
3. **无文本**：没有附件 XML 且没有文本节点时返回 OFD_NO_TEXT 警告。

文本节点提取依赖票面文字顺序和布局，不等同于完整解析 OFD 图形内容。若有附件 XML，通常能得到更完整的结构化数据。

## XML：同义标签映射

XML 解析器移除命名空间、下划线并忽略标签大小写，再按常见同义标签读取字段。识别到的字段如下（标签不一定全部出现）：

| 发票字段 | 常见标签示例 |
| --- | --- |
| 发票号码 | EInvoiceNumber、InvoiceNumber、FPHM、InvoiceNo、FPNum |
| 发票代码 | InvoiceCode、FPDM、Code |
| 开票日期 | InvoiceDate、IssueDate、RequestTime、KPRQ |
| 购买方名称 / 税号 | BuyerName、PurchaseName、GMFMC；BuyerIdNum、BuyerTaxId、GMFNSRSBH |
| 销售方名称 / 税号 | SellerName、SaleName、XSFMC；SellerIdNum、SellerTaxId、XSFNSRSBH |
| 不含税金额 / 税额 / 价税合计 | TotalAmWithoutTax、AmountWithoutTax、HJJE；TotalTaxAm、HJSE；TotalTaxIncludedAmount、TotalAmountWithTax、JSHJ |
| 大写金额 / 校验码 / 开票人 | TotalTaxIncludedAmountInChinese、JSHJDX；CheckCode、JYM；Drawer、InvoiceDrawer、KPR |
| 明细名称、规格、单位 | ItemName、GoodsName、SPMC；Specification、Model、GGXH；Unit、DW |
| 明细数量、单价、金额、税率、税额 | Quantity、Count、SL；UnitPrice、UnPrice、DJ；Amount、JE；TaxRate、Rate、SLV；TaxAmount、ComTaxAm、SE |

日期可识别 YYYY-MM-DD、带时间的 ISO 日期、YYYYMMDD 和中文年月日。金额去除逗号和空白后按十进制数解析。无法识别的可选字段保持为空。

## 图片：读取发票二维码

支持 PNG、JPG、JPEG、BMP、WEBP。图片解析器使用 zxing-cpp 解码二维码，不识别整张票面，也不做 OCR。

逗号分隔的发票二维码 payload 至少需要前七段：

| 序号 | 常见含义 | 记录方式 |
| --- | --- | --- |
| 1 | 固定标记 01 | 仅用于确认 payload 格式 |
| 2 | 发票类型代码 | 映射为发票类型；未知代码记为“其他” |
| 3 | 发票代码 | 保存为代码；空值记为空 |
| 4 | 发票号码 | 需为 8 位或 20 位数字 |
| 5 | 金额 | 解析为十进制数，写入不含税金额字段 |
| 6 | 开票日期 | 需为 YYYYMMDD |
| 7 | 校验码字段 | 保存二维码提供的校验码（常见为后六位） |

已知类型代码包括 01、02、03、04、10、11、14、15、31、32。有效二维码只携带上述有限信息，因此购买方、销售方、税额、价税合计、大写金额和明细等字段为空，并带有 QR_PARTIAL 警告。没有识别到符合格式的发票二维码时会添加 IMAGE_NO_QR 错误。

## 数电票和传统发票

常见数电票使用 20 位发票号码，通常没有传统发票代码；当前去重逻辑对没有代码的 20 位号码按号码识别。传统票常见 8 位号码以及 10 位或 12 位代码，去重时按“代码 + 号码”识别。没有代码且号码不是 20 位时，按号码识别。

XML 内容中出现“数电”或“全电”字样时，解析器会据内容识别数电专用/普通票种。号码长度本身也用于辅助识别数电票。实际字段仍以源文件提供的信息为准；票夹不校验电子票种的法规效力或真伪。
