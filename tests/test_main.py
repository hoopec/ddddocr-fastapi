import base64
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.engine import EngineBusyError
from app.main import create_app


IMAGE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class FakeEngine:
    def __init__(self):
        self.ready = False
        self.classify_result = "a7B2"
        self.busy = False

    async def start(self):
        self.ready = True

    async def close(self):
        self.ready = False

    async def classify(self, image, probability=False, charset=None, png_fix=False):
        if self.busy:
            raise EngineBusyError("OCR capacity is exhausted")
        if probability:
            return {"charsets": ["a"], "probability": [[1.0]]}
        return self.classify_result

    async def slide_match(self, target, background, simple_target=False):
        return {"target": [12, 4, 32, 24]}

    async def detect(self, image):
        return [[1, 2, 3, 4]]


class APITests(unittest.TestCase):
    def setUp(self):
        self.engine = FakeEngine()
        settings = Settings(max_request_bytes=1024, max_image_bytes=128)
        self.client_context = TestClient(create_app(settings, self.engine))
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)

    def test_health_checks(self):
        self.assertEqual(self.client.get("/health/live").status_code, 200)
        response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ready"])

    def test_binary_ocr_contract_and_legacy_alias(self):
        for path in ("/v1/ocr", "/ocr"):
            response = self.client.post(path, files={"file": ("captcha.png", IMAGE)})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"code": "ok", "data": {"text": "a7B2"}})

    def test_base64_and_probability(self):
        response = self.client.post(
            "/v1/ocr",
            data={"image": base64.b64encode(IMAGE).decode(), "probability": "true"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("probability", response.json()["data"])

    def test_invalid_input_uses_stable_error_contract(self):
        missing = self.client.post("/v1/ocr")
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.json()["error"]["code"], "image_required")

        invalid = self.client.post("/v1/ocr", data={"image": "%%%"})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json()["error"]["code"], "invalid_base64")

    def test_image_limit_and_busy_response(self):
        too_large = self.client.post(
            "/v1/ocr", files={"file": ("large.png", b"x" * 129)}
        )
        self.assertEqual(too_large.status_code, 413)
        self.assertEqual(too_large.json()["error"]["code"], "image_too_large")

        self.engine.busy = True
        busy = self.client.post("/v1/ocr", files={"file": ("x.png", IMAGE)})
        self.assertEqual(busy.status_code, 503)
        self.assertEqual(busy.json()["error"]["code"], "ocr_busy")

    def test_slide_and_detection_contracts(self):
        slide = self.client.post(
            "/v1/slide-match",
            files={
                "target_file": ("piece.png", IMAGE),
                "background_file": ("background.png", IMAGE),
            },
        )
        self.assertEqual(slide.status_code, 200)
        self.assertEqual(slide.json()["data"]["match"]["target"][0], 12)

        detection = self.client.post(
            "/v1/detection", files={"file": ("image.png", IMAGE)}
        )
        self.assertEqual(detection.status_code, 200)
        self.assertEqual(detection.json()["data"]["boxes"], [[1, 2, 3, 4]])

    def test_environment_configuration_is_validated(self):
        with patch.dict("os.environ", {"LOG_LEVEL": "verbose"}):
            with self.assertRaisesRegex(ValueError, "LOG_LEVEL"):
                Settings.from_env()


if __name__ == "__main__":
    unittest.main()
