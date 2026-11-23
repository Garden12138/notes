"""GPU-free contract tests. `python -m unittest discover -s tests -v`."""
import base64
import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from PIL import Image

os.environ["IMAGE_API_KEY"] = "test-secret-for-unit-tests"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import openai_compat_gateway as gateway


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(gateway.app)
        cls.headers = {"Authorization": "Bearer test-secret-for-unit-tests"}

    def test_requires_bearer(self):
        self.assertEqual(self.client.get("/v1/models").status_code, 401)
        self.assertEqual(self.client.get("/v1/models", headers={"Authorization": "Bearer x"}).status_code, 401)
        self.assertEqual(self.client.get("/v1/models", headers=self.headers).json()["data"][0]["id"],
                         "qwen-image-2.1-turbo")
        self.assertEqual(self.client.get("/v1/models/qwen-image-2.1-turbo", headers=self.headers).status_code, 200)

    def test_generation_sdk_contract(self):
        mock = AsyncMock(return_value={"created": 1, "data": [{"b64_json": "eA=="}]})
        with patch.object(gateway, "forward", mock):
            response = self.client.post("/v1/images/generations", headers=self.headers, json={
                "model": "qwen-image-2.1-turbo", "prompt": "a blue cat", "size": "auto",
                "n": 1, "output_format": "png",
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"][0]["b64_json"], "eA==")
        self.assertEqual(mock.await_args.kwargs["json_body"]["size"], "768x768")
        self.assertEqual(mock.await_args.args[0], "/v1/images/generations")

    def test_unsupported_settings_respond_explicitly(self):
        samples = [
            {"model": "gpt-image-1"},
            {"n": 2},
            {"size": "1536x1024"},
            {"output_format": "jpeg"},
            {"response_format": "url"},
            {"quality": "high"},
        ]
        for bad in samples:
            with self.subTest(bad=bad):
                payload = {"model": "qwen-image-2.1-turbo", "prompt": "test", **bad}
                result = self.client.post("/v1/images/generations", headers=self.headers, json=payload)
                self.assertGreaterEqual(result.status_code, 400)
                self.assertIn("error", result.json())

    def test_edit_without_mask_routes_to_standard_endpoint(self):
        raw = self.image_bytes("RGB")
        mock = AsyncMock(return_value={"created": 1, "data": [{"b64_json": "eA=="}]})
        with patch.object(gateway, "forward", mock):
            result = self.client.post("/v1/images/edits", headers=self.headers,
                data={"prompt": "blue hoodie", "model": "qwen-image-2.1-turbo"},
                files={"image": ("photo.png", raw, "image/png")})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(mock.await_args.args[0], "/v1/images/edits")

    def test_openai_rgba_mask_inverts_transparency_to_white_edit(self):
        original = self.image_bytes("RGB")
        rgba_mask = Image.new("RGBA", (4, 4), (0, 0, 0, 255))
        rgba_mask.putpixel((1, 1), (0, 0, 0, 0))  # transparent -> edit
        out = io.BytesIO()
        rgba_mask.save(out, format="PNG")
        mock = AsyncMock(return_value={"created": 1, "data": [{"b64_json": "eA=="}]})
        with patch.object(gateway, "forward", mock):
            result = self.client.post("/v1/images/edits", headers=self.headers,
                data={"prompt": "blue hoodie"},
                files=[("image", ("photo.png", original, "image/png")),
                       ("mask", ("mask.png", out.getvalue(), "image/png"))])
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(mock.await_args.args[0], "/v1/images/masked-edits")
        mask_bytes = mock.await_args.kwargs["files"][1][1][1]
        with Image.open(io.BytesIO(mask_bytes)) as img:
            self.assertEqual(img.getpixel((1, 1)), 255)
            self.assertEqual(img.getpixel((0, 0)), 0)

    def test_rejects_mask_size_mismatch(self):
        original = self.image_bytes("RGB")
        bad_mask = io.BytesIO()
        Image.new("RGBA", (2, 2), (0, 0, 0, 0)).save(bad_mask, format="PNG")
        response = self.client.post("/v1/images/edits", headers=self.headers,
            data={"prompt": "test"},
            files=[("image", ("photo.png", original, "image/png")),
                   ("mask", ("mask.png", bad_mask.getvalue(), "image/png"))])
        self.assertEqual(response.status_code, 400)
        self.assertIn("dimensions", response.json()["error"]["message"])

    @staticmethod
    def image_bytes(mode):
        img = Image.new(mode, (4, 4), "red")
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()


if __name__ == "__main__":
    unittest.main()
