"""A phone picture of a page, made ready to read: edges, tilt, contrast (ARCHITECTURE 8.3)."""

from __future__ import annotations

import cv2
import numpy as np

LONGEST = 2200  # ARCHITECTURE 4.6


def _corners(image: np.ndarray) -> np.ndarray | None:
    """The page's four corners, when one clear page is in the picture."""
    scale = 700 / max(image.shape[:2])
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    edges = cv2.dilate(cv2.Canny(gray, 50, 150), np.ones((5, 5), np.uint8))
    outlines, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area = small.shape[0] * small.shape[1]
    for outline in sorted(outlines, key=cv2.contourArea, reverse=True)[:3]:
        shape = cv2.approxPolyDP(outline, 0.02 * cv2.arcLength(outline, True), True)
        # Less than half the picture is more likely a table or a photo inside the page: cutting would lose text.
        if len(shape) == 4 and cv2.isContourConvex(shape) and 0.5 * area < cv2.contourArea(shape) < 0.98 * area:
            return shape.reshape(4, 2).astype(np.float32) / scale
    return None


def _flatten(image: np.ndarray, corners: np.ndarray) -> np.ndarray:
    total, difference = corners.sum(1), np.diff(corners, axis=1).ravel()
    tl, br = corners[total.argmin()], corners[total.argmax()]
    tr, bl = corners[difference.argmin()], corners[difference.argmax()]
    width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    target = np.array([[0, 0], [width, 0], [width, height], [0, height]], np.float32)
    grid = cv2.getPerspectiveTransform(np.array([tl, tr, br, bl], np.float32), target)
    return cv2.warpPerspective(image, grid, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def tilt(image: np.ndarray) -> float:
    """Degrees to turn so that lines of text lie flat. 0 when unsure."""
    scale = 800 / max(image.shape[:2])
    gray = cv2.cvtColor(cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    if ink.mean() < 1:
        return 0.0
    h, w = ink.shape

    def sharpness(angle: float) -> float:
        turned = cv2.warpAffine(ink, cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1), (w, h))
        rows = turned.sum(1, dtype=np.float64)
        return float(((rows[1:] - rows[:-1]) ** 2).sum())

    rough = max(np.arange(-8, 8.1, 1.0), key=sharpness)
    best = max(np.arange(rough - 0.8, rough + 0.81, 0.2), key=sharpness)
    return float(best) if sharpness(best) > 1.15 * sharpness(0) else 0.0


def prepare(content: bytes) -> bytes:
    """JPEG in, JPEG out."""
    image = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("not an image")
    if (corners := _corners(image)) is not None:
        image = _flatten(image, corners)
    if abs(angle := tilt(image)) >= 0.3:
        h, w = image.shape[:2]
        turn = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
        image = cv2.warpAffine(image, turn, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if (longest := max(image.shape[:2])) > LONGEST:
        scale = LONGEST / longest
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    # Even out shadows. Colour stays: stamps and signatures matter to the person reviewing.
    light, a, b = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2LAB))
    light = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(light)
    image = cv2.cvtColor(cv2.merge([light, a, b]), cv2.COLOR_LAB2BGR)
    return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
