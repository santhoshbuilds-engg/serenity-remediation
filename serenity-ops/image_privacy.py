"""Optional screenshot processing using explicit pixel masks."""
import io
from PIL import Image, ImageDraw, ImageOps


def process(data, masks, max_width=1280, quality=80):
    if not masks or not 1 <= max_width <= 4096 or not 1 <= quality <= 95:
        raise ValueError("At least one mask and valid image settings are required")
    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("Image exceeds pixel limit")
        image = ImageOps.exif_transpose(image).convert("RGB")
        draw = ImageDraw.Draw(image)
        for rect in masks:
            if (len(rect) != 4 or any(type(n) is not int for n in rect)
                    or not (0 <= rect[0] < rect[2] <= image.width
                            and 0 <= rect[1] < rect[3] <= image.height)):
                raise ValueError("Mask must fit within the image")
            draw.rectangle((rect[0], rect[1], rect[2]-1, rect[3]-1), fill="black")
        if image.width > max_width:
            image.thumbnail((max_width, 4096), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, "JPEG", quality=quality, optimize=True)
        return output.getvalue()
