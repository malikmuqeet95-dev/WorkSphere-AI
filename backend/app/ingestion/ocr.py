"""One CPU inference per disposable subprocess. Never persist intermediate pixels."""

import io
import json
import subprocess
import sys

from PIL import ImageOps


def recognize(image, timeout):
    from app.ingestion.parsers import ParseRejected

    image.thumbnail((2100, 2100))
    image = ImageOps.autocontrast(image.convert("L"))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    try:
        process = subprocess.run(
            [sys.executable, "-m", "app.ingestion.ocr"],
            input=buf.getvalue(),
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        lines = json.loads(process.stdout)
    except subprocess.TimeoutExpired:
        raise ParseRejected("OCR_TIMEOUT") from None
    except (ValueError, OSError, subprocess.CalledProcessError):
        raise ParseRejected("OCR_UNAVAILABLE") from None
    return lines


def main():
    import cv2
    from rapidocr_onnxruntime import RapidOCR

    cv2.setNumThreads(1)
    model = RapidOCR(
        intra_op_num_threads=2, inter_op_num_threads=1, print_verbose=False
    )
    lines, _ = model(sys.stdin.buffer.read())
    result = [
        (box, text, round(float(score), 4))
        for box, text, score in lines or []
        if text.strip()
    ]
    sys.stdout.buffer.write(json.dumps(result).encode())


if __name__ == "__main__":
    main()
