import asyncio
from io import BytesIO
import qrcode
from PIL import Image, ImageDraw, ImageFont
from app.core.config import settings

def build_qr_url(table_no: int, sig: str) -> str:
    return f"{settings.FRONTEND_BASE_URL}/?table_no={table_no}&sig={sig}"

def generate_qr_png(table_no: int, sig: str) -> bytes:
    url = build_qr_url(table_no, sig)
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2)
    qr.add_data(url); qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    # caption
    W, H = img.size
    caption_h = 60
    canvas = Image.new("RGB", (W, H + caption_h), "white")
    canvas.paste(img, (0, 0))
    draw = ImageDraw.Draw(canvas)
    text = f"Table {table_no}"
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28)
    except Exception:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    draw.text(((W - tw) // 2, H + 15), text, fill="black", font=font)
    buf = BytesIO(); canvas.save(buf, "PNG")
    return buf.getvalue()

async def generate_qr_png_async(table_no: int, sig: str) -> bytes:
    return await asyncio.to_thread(generate_qr_png, table_no, sig)
