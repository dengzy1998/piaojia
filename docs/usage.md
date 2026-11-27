# 命令行使用手册

先安装主程序；PDF、Excel 和图片二维码依赖可以按需安装，也可以一次安装全部可选依赖：

~~~bash
python3 -m pip install "piaojia[full]"
piaojia --help
~~~

所有需要扫描发票的命令都接受一个或多个文件或目录。目录默认递归扫描。支持的扩展名为 PDF、OFD、XML、PNG、JPG、JPEG、BMP、WEBP；也可以传 ZIP 文件读取其中的支持格式。

## scan：扫描和校验

~~~bash
piaojia scan [选项] 路径 [路径 ...]
~~~

| 参数 | 必需 | 说明 |
| --- | --- | --- |
| 路径 | 是 | 发票文件或目录，可传多个 |
| --no-recursive | 否 | 对目录只扫描当前层，不进入子目录 |
| --json | 否 | 以 JSON 输出发票记录，适合交给其他脚本处理 |
| -h, --help | 否 | 显示帮助 |

示例：

~~~bash
piaojia scan ./2026-11
piaojia scan ./微信发票 ./邮箱下载 --no-recursive
piaojia scan ./发票 --json > scan.json
~~~

普通模式在终端表格后显示扫描汇总，包括票数、重复数、有错误 issue 的票数及价税合计。JSON 模式只输出扫描到的发票记录数组，不附加文本摘要。无法读取的文件会给出路径和错误信息。

## export：导出台账

~~~bash
piaojia export [选项] 路径 [路径 ...]
~~~

| 参数 | 必需 | 说明 |
| --- | --- | --- |
| 路径 | 是 | 发票文件或目录，可传多个 |
| -o | 是 | 输出文件，扩展名必须是 .xlsx 或 .csv |
| --buyer-name 名称 | 否 | 预期购买方名称；名称比较忽略空白，并统一全角括号 |
| --buyer-tax-id 税号 | 否 | 预期购买方税号；比较时忽略英文字母大小写 |
| --include-duplicates | 否 | 将重复票也写入明细；合计仍排除重复票 |
| -h, --help | 否 | 显示帮助 |

示例：

~~~bash
piaojia export ./2026-11 -o ./2026-11-台账.xlsx
piaojia export ./2026-11 -o ./2026-11-台账.csv \
  --buyer-name "示例科技有限公司" --buyer-tax-id "91310000XXXXXXXXXX"
piaojia export ./2026-11 -o ./含重复记录.xlsx --include-duplicates
~~~

Excel 工作簿含“发票台账”和“汇总”工作表。发票代码、号码、购买方税号和销售方税号以文本单元格保存，金额以数值保存。CSV 使用 UTF-8 BOM；CSV 本身不保存单元格类型，若用 Excel 打开 CSV 并担心号码被自动转换，请通过“从文本/CSV 导入”把号码列指定为文本，或直接使用 XLSX。

## rename：预览、归档、撤销

~~~bash
piaojia rename [选项] [路径 ...]
~~~

| 参数 | 必需 | 说明 |
| --- | --- | --- |
| 路径 | 除撤销外必需 | 发票文件或目录，可传多个 |
| --template 模板 | 否 | 文件名模板；默认 {date}_{seller}_{total}元_{number} |
| --by-month | 否 | 在原目录下按开票月份创建 YYYY-MM 子目录；没有日期时用“无日期” |
| --apply | 否 | 真正移动/重命名文件；默认只显示计划 |
| --undo 日志 | 否 | 根据执行时生成的 CSV 日志撤销操作，不需要提供路径 |
| -h, --help | 否 | 显示帮助 |

模板可用字段：date（YYYYMMDD）、month（YYYY-MM）、number、code、seller、buyer、total、amount、type 和 ext。非法文件名字符会替换成下划线；遇到重名目标时会增加编号。压缩包内文件、缺少发票号码的文件和已符合模板的文件会跳过。

~~~bash
# 先看预览
piaojia rename ./2026-11 --by-month
# 确认计划后执行；终端会显示可用于撤销的日志路径
piaojia rename ./2026-11 --by-month --apply
# 按日志撤销
piaojia rename --undo ./piaojia-rename-20261130103000.csv
~~~

## report：生成报销汇总单

~~~bash
piaojia report [选项] 路径 [路径 ...]
~~~

| 参数 | 必需 | 说明 |
| --- | --- | --- |
| 路径 | 是 | 发票文件或目录，可传多个 |
| -o | 是 | 输出文件；.html / .htm 生成 HTML，其他扩展名按 Markdown 输出，建议用 .md |
| --title 标题 | 否 | 报告标题，默认“报销发票汇总单” |
| --buyer-name 名称 | 否 | 报告中展示预期购买方名称，并列出名称不符项 |
| --buyer-tax-id 税号 | 否 | 报告中展示预期购买方税号，并列出税号不符项 |
| -h, --help | 否 | 显示帮助 |

汇总金额不计重复票，明细和问题清单仍会展示重复记录。

~~~bash
piaojia report ./2026-11 -o ./报销汇总.md --title "11 月报销"
piaojia report ./2026-11 -o ./报销汇总.html \
  --buyer-name "示例科技有限公司" --buyer-tax-id "91310000XXXXXXXXXX"
~~~

## printpack：制作 A4 PDF 打印包

~~~bash
piaojia printpack [选项] PDF [PDF ...]
~~~

| 参数 | 必需 | 说明 |
| --- | --- | --- |
| PDF | 是 | 一个或多个 PDF 文件 |
| -o | 是 | 输出 PDF 路径 |
| --per-page {1,2,4} | 否 | 每张 A4 页面排入的发票数，默认 1 |
| -h, --help | 否 | 显示帮助 |

每个输入 PDF 只取第一页，按比例缩放到 A4 页面网格；不可读或非 PDF 文件会跳过并显示警告。

~~~bash
piaojia printpack ./2026-11/*.pdf -o ./打印包.pdf --per-page 4
~~~

## serve：启动本地网页界面

~~~bash
piaojia serve [选项]
~~~

| 参数 | 必需 | 说明 |
| --- | --- | --- |
| --host HOST | 否 | 监听地址，默认 127.0.0.1 |
| --port PORT | 否 | 监听端口，默认 8765 |
| --allow-lan | 否 | 允许监听非本机地址；其他局域网设备可能访问，请仅在可信网络使用 |
| -h, --help | 否 | 显示帮助 |

~~~bash
piaojia serve
# 浏览器访问 http://127.0.0.1:8765/
~~~

网页可扫描本机文件夹路径或接收浏览器选取的发票文件，并下载 XLSX、CSV 和 HTML 汇总单。默认只接受本机访问。浏览器上传文件会发给本机服务；上传文件临时处理后删除，扫描记录保留在服务进程内存中，退出服务即清除。当前网页单文件大小上限为 20 MB，单次请求上限为 50 MB。

## 月末报销全流程

1. 把微信、邮箱等来源下载的发票文件放进一个文件夹，例如 ./2026-11。
2. 先扫描确认识别结果和问题：

   ~~~bash
   piaojia scan ./2026-11
   ~~~

3. 核对预期购买方名称和税号，导出 Excel 台账：

   ~~~bash
   piaojia export ./2026-11 -o ./2026-11-台账.xlsx \
     --buyer-name "示例科技有限公司" --buyer-tax-id "91310000XXXXXXXXXX"
   ~~~

4. 先预览文件归档计划，再执行：

   ~~~bash
   piaojia rename ./2026-11 --by-month
   piaojia rename ./2026-11 --by-month --apply
   ~~~

   执行后记录终端显示的日志路径，以便需要时撤销。

5. 生成汇总单：

   ~~~bash
   piaojia report ./2026-11 -o ./2026-11-报销汇总.html \
     --buyer-name "示例科技有限公司" --buyer-tax-id "91310000XXXXXXXXXX"
   ~~~

6. 如需纸质材料，把 PDF 发票拼成打印包：

   ~~~bash
   piaojia printpack ./2026-11/*.pdf -o ./2026-11-打印包.pdf --per-page 2
   ~~~

   若文件分布在子目录，可通过 find 生成文件列表后传给命令，或逐个指定 PDF 路径。
