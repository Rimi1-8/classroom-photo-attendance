"""Bounded image decoding and quality checks for server-side uploads."""

import io
import warnings

import cv2
import numpy as np
from PIL import Image, ImageOps


def decode_image(data, settings):
    if not data or len(data) > settings.max_upload_mb * 1024 * 1024:
        raise ValueError(f"Choose an image up to {settings.max_upload_mb} MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"}:
                    raise ValueError("Only JPEG, PNG and WebP photographs are supported.")
                if image.width * image.height > settings.max_image_pixels:
                    raise ValueError(
                        "The photograph exceeds the pixel limit. Export a smaller copy."
                    )
                rgb = ImageOps.exif_transpose(image).convert("RGB")
                rgb.thumbnail((settings.max_image_side, settings.max_image_side))
                return cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ValueError("The image is too large to process safely.") from error
    except (OSError, SyntaxError) as error:
        raise ValueError("This file is not a readable photograph.") from error


def encode_png(rgb, max_side=None):
    image = Image.fromarray(rgb)
    if max_side:
        image.thumbnail((max_side, max_side))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def quality_issue(sample, settings):
    x1, y1, x2, y2 = sample.box
    if min(x2 - x1, y2 - y1) < settings.minimum_face_size:
        return "Face too small"
    gray = cv2.cvtColor(sample.rgb, cv2.COLOR_RGB2GRAY)
    brightness = float(gray.mean())
    if not settings.minimum_brightness <= brightness <= settings.maximum_brightness:
        return "Uneven or insufficient lighting"
    if float(cv2.Laplacian(gray, cv2.CV_64F).var()) < settings.minimum_blur_score:
        return "Face too blurry"
    return None
