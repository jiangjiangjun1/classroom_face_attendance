from __future__ import annotations

import hashlib
import math
import threading
import warnings
from abc import ABC, abstractmethod
from io import BytesIO
from pathlib import Path


MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_DIMENSION = 4096
_ENGINE_CACHE: dict[tuple[str, str, str], FaceEngine] = {}
_ENGINE_CACHE_LOCK = threading.RLock()


class FaceValidationError(ValueError):
    """Raised when a face embedding violates the 128D feature contract."""


class ImageValidationError(ValueError):
    """Raised when an uploaded image is unsafe or outside the image contract."""


class ModelUnavailableError(RuntimeError):
    """Raised when the configured face model cannot process an image."""


class FaceEngine(ABC):
    model_version: str

    @abstractmethod
    def extract(self, image_bytes: bytes) -> list[float]:
        """Extract one 128-dimensional L2-normalized face embedding."""


def normalize_embedding(values: list[float]) -> list[float]:
    if len(values) != 128:
        raise FaceValidationError("face embedding must contain exactly 128 values")
    embedding = [float(value) for value in values]
    if not all(math.isfinite(value) for value in embedding):
        raise FaceValidationError("face embedding must contain finite values")
    norm = math.sqrt(sum(value * value for value in embedding))
    if norm <= 1e-12:
        raise FaceValidationError("face embedding must have a non-zero norm")
    return [value / norm for value in embedding]


def validate_image_bytes(image_bytes: bytes) -> None:
    """Validate format, byte size, and decoded dimensions before inference."""
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ImageValidationError("图片不能超过 5 MB")

    try:
        from PIL import Image, UnidentifiedImageError

        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(image_bytes)) as image:
                if image.format not in {"JPEG", "PNG"}:
                    raise ImageValidationError("仅支持 JPEG 或 PNG")
                width, height = image.size
                if (
                    width <= 0
                    or height <= 0
                    or width > MAX_IMAGE_DIMENSION
                    or height > MAX_IMAGE_DIMENSION
                ):
                    raise ImageValidationError("图片宽高不能超过 4096 像素")
                image.load()
    except ImageValidationError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ImageValidationError("图片尺寸异常") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise ImageValidationError("图片内容无法识别") from exc


class MockFaceEngine(FaceEngine):
    def __init__(self, model_version: str = "mock-v1") -> None:
        self.model_version = model_version

    def extract(self, image_bytes: bytes) -> list[float]:
        digest = hashlib.shake_256(image_bytes).digest(512)
        values = [
            int.from_bytes(digest[index : index + 4], "big", signed=True)
            / 2_147_483_648.0
            for index in range(0, 512, 4)
        ]
        return normalize_embedding(values)


class MobileNetFaceEngine(FaceEngine):
    def __init__(
        self,
        *,
        weights_path: str | None,
        model_version: str = "mobilenetv2-face-128-v1",
    ) -> None:
        if not weights_path or not str(weights_path).strip():
            raise ValueError("MobileNetV2 weights path is required")
        self.weights_path = Path(weights_path)
        self.model_version = model_version
        self._model = None
        self._load_lock = threading.RLock()

    def _load_model(self):
        with self._load_lock:
            if self._model is not None:
                return self._model
            loaded = self._load_model_impl()
            if self._model is None:
                self._model = loaded
            return self._model

    def _load_model_impl(self):
        if not self.weights_path.is_file():
            raise ModelUnavailableError(
                f"MobileNetV2 weights are unavailable: {self.weights_path}"
            )
        try:
            import torch
            from torch import nn
            from torchvision.models import mobilenet_v2

            model = mobilenet_v2(weights=None)
            model.classifier[-1] = nn.Linear(
                model.classifier[-1].in_features, 128
            )
            state = torch.load(
                self.weights_path,
                map_location="cpu",
                weights_only=True,
            )
            if isinstance(state, dict) and "state_dict" in state:
                state = state["state_dict"]
            model.load_state_dict(state, strict=True)
            model.eval()
            self._model = (torch, model)
            return self._model
        except Exception as exc:
            raise ModelUnavailableError(
                "MobileNetV2 weights could not be loaded"
            ) from exc

    def warmup(self) -> None:
        self._load_model()

    def extract(self, image_bytes: bytes) -> list[float]:
        torch, model = self._load_model()
        try:
            from PIL import Image
            from torchvision import transforms

            with Image.open(BytesIO(image_bytes)) as image:
                rgb = image.convert("RGB").resize((112, 112))
                tensor = transforms.Compose(
                    [
                        transforms.ToTensor(),
                        transforms.Normalize(
                            mean=(0.485, 0.456, 0.406),
                            std=(0.229, 0.224, 0.225),
                        ),
                    ]
                )(rgb).unsqueeze(0)
        except Exception as exc:
            raise FaceValidationError("image could not be decoded") from exc
        with torch.inference_mode():
            output = model(tensor)[0].detach().cpu().tolist()
        return normalize_embedding(output)


def create_face_engine(config):
    configured_instance = config.get("FACE_ENGINE_INSTANCE")
    if configured_instance is not None:
        return configured_instance
    engine_name = str(config.get("FACE_ENGINE", "mobilenet")).lower()
    if engine_name == "mock":
        allow_mock = bool(
            config.get("TESTING")
            or config.get("DEBUG")
            or config.get("FACE_ALLOW_MOCK")
        )
        if not allow_mock:
            raise RuntimeError("mock face engine is restricted to tests or local demo")
        model_version = str(config.get("FACE_MODEL_VERSION", "mock-v1"))
        cache_key = ("mock", model_version, "")
        with _ENGINE_CACHE_LOCK:
            if cache_key not in _ENGINE_CACHE:
                _ENGINE_CACHE[cache_key] = MockFaceEngine(
                    model_version=model_version
                )
            return _ENGINE_CACHE[cache_key]
    if engine_name == "mobilenet":
        weights_path = str(config.get("FACE_MODEL_WEIGHTS") or "")
        model_version = str(
            config.get(
                "FACE_MODEL_VERSION", "mobilenetv2-face-128-v1"
            )
        )
        cache_key = ("mobilenet", model_version, weights_path)
        with _ENGINE_CACHE_LOCK:
            if cache_key not in _ENGINE_CACHE:
                _ENGINE_CACHE[cache_key] = MobileNetFaceEngine(
                    weights_path=weights_path or None,
                    model_version=model_version,
                )
            return _ENGINE_CACHE[cache_key]
    raise RuntimeError(f"unknown face engine: {engine_name}")
