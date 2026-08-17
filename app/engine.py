import asyncio
from dataclasses import dataclass
from typing import Any, Callable, Optional


class EngineBusyError(Exception):
    pass


@dataclass
class _ModelSet:
    classifier: Any
    detector: Any
    slider: Any


def _json_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if hasattr(value, "tolist"):
        return _json_value(value.tolist())
    if hasattr(value, "item"):
        return value.item()
    return value


class OCREngine:
    """A bounded pool because ddddocr models are mutable and CPU-bound."""

    def __init__(self, pool_size: int = 1, queue_timeout_seconds: float = 2.0):
        self._pool_size = pool_size
        self._queue_timeout = queue_timeout_seconds
        self._pool: asyncio.Queue[_ModelSet] = asyncio.Queue(maxsize=pool_size)
        self.ready = False

    async def start(self) -> None:
        if self.ready:
            return
        models = await asyncio.gather(
            *(asyncio.to_thread(self._create_models) for _ in range(self._pool_size))
        )
        for model_set in models:
            self._pool.put_nowait(model_set)
        self.ready = True

    async def close(self) -> None:
        self.ready = False
        while not self._pool.empty():
            self._pool.get_nowait()

    @staticmethod
    def _create_models() -> _ModelSet:
        import ddddocr

        return _ModelSet(
            classifier=ddddocr.DdddOcr(show_ad=False),
            detector=ddddocr.DdddOcr(det=True, show_ad=False),
            slider=ddddocr.DdddOcr(det=False, ocr=False, show_ad=False),
        )

    async def _run(self, operation: Callable[[_ModelSet], Any]) -> Any:
        if not self.ready:
            raise RuntimeError("OCR engine is not ready")
        try:
            model_set = await asyncio.wait_for(
                self._pool.get(), timeout=self._queue_timeout
            )
        except asyncio.TimeoutError as exc:
            raise EngineBusyError("OCR capacity is exhausted") from exc
        try:
            return _json_value(await asyncio.to_thread(operation, model_set))
        finally:
            self._pool.put_nowait(model_set)

    async def classify(
        self,
        image: bytes,
        probability: bool = False,
        charset: Optional[str] = None,
        png_fix: bool = False,
    ) -> Any:
        def operation(models: _ModelSet) -> Any:
            range_spec: Any = charset or 0
            if charset is not None and charset in {str(value) for value in range(8)}:
                range_spec = int(charset)
            models.classifier.set_ranges(range_spec)
            return models.classifier.classification(
                image, probability=probability, png_fix=png_fix
            )

        return await self._run(operation)

    async def slide_match(
        self, target: bytes, background: bytes, simple_target: bool = False
    ) -> Any:
        return await self._run(
            lambda models: models.slider.slide_match(
                target, background, simple_target=simple_target
            )
        )

    async def detect(self, image: bytes) -> Any:
        return await self._run(lambda models: models.detector.detection(image))
