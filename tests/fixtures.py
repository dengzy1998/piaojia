"""Representative invoice text for extraction tests."""


def text_traditional_vat():
    return """增值税专用发票
发票代码：1100203130
发票号码：12345678
开票日期：2026年10月15日
校验码：01234 56789 01234 56789
机器编号：661234567890
购买方 名称：蚌埠市示例科技有限公司 纳税人识别号：91340300MA2XXXXX1A
销售方 名称：合肥市样例商贸有限公司 纳税人识别号：91340100MA2YYYYY2B
*信息技术服务*软件服务 次 1 1,000.00 1,000.00 13% 130.00
合计 ¥1,000.00 ¥130.00
价税合计（大写）壹仟壹佰叁拾元整（小写）¥1,130.00
开票人：张三 收款人：李四 复核：王五
"""


def text_digital_vat():
    return """电子发票（增值税专用发票）
发票号码：26312000000012345678
开票日期：2026年11月2日
购买方 名称：深圳市云帆网络有限公司 纳税人识别号：91440300MA5XXXXX3C
销售方 名称：北京市星野餐饮有限公司 纳税人识别号：91110108MA0YYYYY4D
合计 ¥200.00 ¥12.00
价税合计（大写）贰佰壹拾贰元整（小写）¥212.00
"""


def text_missing_fields():
    return """增值税普通发票
发票号码：87654321
"""


def xml_digital_invoice() -> bytes:
    return """<?xml version="1.0" encoding="utf-8"?>
<EInvoice><EInvoiceData>
  <SellerInformation>
    <SellerName>北京市星野餐饮有限公司</SellerName>
    <SellerIdNum>91110108MA0YYYYY4D</SellerIdNum>
  </SellerInformation>
  <BuyerInformation>
    <BuyerName>深圳市云帆网络有限公司</BuyerName>
    <BuyerIdNum>91440300MA5XXXXX3C</BuyerIdNum>
  </BuyerInformation>
  <BasicInformation>
    <EInvoiceNumber>26312000000012345678</EInvoiceNumber>
    <RequestTime>2026-11-02</RequestTime>
    <TotalAmWithoutTax>200.00</TotalAmWithoutTax>
    <TotalTaxAm>12.00</TotalTaxAm>
    <TotalTax-includedAmount>212.00</TotalTax-includedAmount>
    <TotalTax-includedAmountInChinese>贰佰壹拾贰元整</TotalTax-includedAmountInChinese>
    <Drawer>赵六</Drawer>
  </BasicInformation>
  <Title>电子发票（增值税专用发票）</Title>
  <IssuItemInformation>
    <ItemName>*餐饮服务*餐费</ItemName><Quantity>1</Quantity>
    <UnPrice>150.00</UnPrice><Amount>150.00</Amount>
    <TaxRate>0.06</TaxRate><ComTaxAm>9.00</ComTaxAm>
  </IssuItemInformation>
  <IssuItemInformation>
    <ItemName>*餐饮服务*餐位费</ItemName><Quantity>1</Quantity>
    <UnPrice>50.00</UnPrice><Amount>50.00</Amount>
    <TaxRate>0.06</TaxRate><ComTaxAm>3.00</ComTaxAm>
  </IssuItemInformation>
</EInvoiceData></EInvoice>""".encode("utf-8")


def xml_minimal_invoice() -> bytes:
    return b"<Invoice><InvoiceNumber>87654321</InvoiceNumber><TotalTax-includedAmount>10.00</TotalTax-includedAmount></Invoice>"


def ofd_invoice() -> bytes:
    """A namespaced OFD with a positioned, searchable invoice text layer."""
    from io import BytesIO
    from xml.sax.saxutils import escape
    from zipfile import ZipFile

    output = BytesIO()
    objects = "".join(
        f'<ofd:TextObject Boundary="10 {10 + index * 20} 500 15">'
        f'<ofd:TextCode>{escape(line)}</ofd:TextCode></ofd:TextObject>'
        for index, line in enumerate(text_digital_vat().splitlines())
    )
    with ZipFile(output, "w") as archive:
        archive.writestr("OFD.xml", '<ofd:OFD xmlns:ofd="urn:ofd"><ofd:DocBody><ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot></ofd:DocBody></ofd:OFD>')
        archive.writestr("Doc_0/Document.xml", '<ofd:Document xmlns:ofd="urn:ofd"><ofd:Pages><ofd:Page BaseLoc="Pages/Page_0/Content.xml"/></ofd:Pages></ofd:Document>')
        archive.writestr("Doc_0/Pages/Page_0/Content.xml", f'<ofd:Page xmlns:ofd="urn:ofd"><ofd:Content>{objects}</ofd:Content></ofd:Page>')
    return output.getvalue()


def ofd_with_attachment() -> bytes:
    from io import BytesIO
    from zipfile import ZipFile

    output = BytesIO(ofd_invoice())
    with ZipFile(output, "a") as archive:
        archive.writestr("Doc_0/Attachs/invoice.xml", xml_digital_invoice())
    return output.getvalue()
