from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# 注册系统中可用的中文字体（以Noto Sans CJK SC为例）
pdfmetrics.registerFont(TTFont('NotoSansSC', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttf'))


c = canvas.Canvas("example.pdf")
c.setFont('WenQuanYi', 12)
# c.setFont("NotoSansSC", 12)  # 使用注册的中文字体
c.drawString(100, 750, "你好123荧光原位杂交(FISH)检测报告")
c.save()