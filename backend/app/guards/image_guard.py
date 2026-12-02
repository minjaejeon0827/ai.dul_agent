"""업로드 이미지 검증·정제 가드.

KISA Python 시큐어코딩 가이드 "위험한 형식 파일 업로드" 대응:
    - 화이트리스트(JPEG·PNG)만 허용하고, 확장자·Content-Type 이 아니라 **파일 시그니처(매직 바이트)** 로 판별
    - 크기·해상도 제한, 압축 폭탄(decompression bomb) 방지
    - 파일 시스템에 저장하지 않음(메모리에서만 처리) → 웹쉘 업로드 경로 자체가 없음
    - EXIF(촬영 위치 등) 메타데이터 제거를 위해 픽셀만 남겨 PNG 로 재인코딩
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

Image.MAX_IMAGE_PIXELS = 25_000_000  # 약 5000x5000 초과 시 DecompressionBombError

JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class ImageValidationError(ValueError):
    """이미지 검증 실패(사용자에게 보여 줄 안전한 메시지 포함)."""


@dataclass
class CleanImage:
    """정제된 이미지."""

    png_bytes: bytes
    width: int
    height: int
    source_format: str
    image: Image.Image


def detect_format(data: bytes) -> str | None:
    """매직 바이트로 형식을 판별합니다."""
    if data.startswith(JPEG_MAGIC):
        return "JPEG"
    if data.startswith(PNG_MAGIC):
        return "PNG"
    return None


def validate_and_clean(data: bytes, max_bytes: int, max_side: int, llm_side: int) -> CleanImage:
    """이미지를 검증하고 메타데이터를 제거한 PNG 로 재인코딩합니다.

    Args:
        data: 업로드 원본 바이트.
        max_bytes: 최대 바이트.
        max_side: 원본 허용 최대 변 길이.
        llm_side: LLM 전송용 축소 크기.

    Returns:
        CleanImage.

    Raises:
        ImageValidationError: 형식·크기·손상 문제.
    """
    if not data:
        raise ImageValidationError("빈 파일이에요.")
    if len(data) > max_bytes:
        raise ImageValidationError(f"파일이 너무 커요. {max_bytes // (1024 * 1024)}MB 이하로 올려 주세요.")
    fmt = detect_format(data)
    if fmt is None:
        raise ImageValidationError("JPG 또는 PNG 그림만 올릴 수 있어요.")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()  # 손상·위조 파일 검출
        image = Image.open(io.BytesIO(data))
        if image.format not in ("JPEG", "PNG") or image.format != fmt:
            raise ImageValidationError("파일 형식이 확장자와 달라요.")
        if max(image.size) > max_side or min(image.size) < 32:
            raise ImageValidationError("그림 크기가 너무 크거나 작아요.")
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA", "P"):
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.split()[-1])
            image = background
        else:
            image = image.convert("RGB")
        image.thumbnail((llm_side, llm_side))
        clean = Image.new("RGB", image.size)
        clean.putdata(list(image.getdata()))  # 픽셀만 복사 → 메타데이터 완전 제거
        buffer = io.BytesIO()
        clean.save(buffer, format="PNG", optimize=True)
        return CleanImage(buffer.getvalue(), clean.width, clean.height, fmt, clean)
    except ImageValidationError:
        raise
    except Image.DecompressionBombError as exc:
        raise ImageValidationError("그림 해상도가 너무 커요.") from exc
    except Exception as exc:
        logger.warning("이미지 디코딩 실패: %s", type(exc).__name__)
        raise ImageValidationError("그림 파일을 읽을 수 없어요. 다른 파일로 시도해 주세요.") from exc
