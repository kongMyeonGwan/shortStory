"""Regression: an OpenAI billing/quota hard-limit is an ACCOUNT-level, non-transient
condition. Every scene fails identically and retrying never helps, so image_generator
must fail FAST (no retry) with a clear, actionable message — not burn through
exponential-backoff retries per scene and then surface a misleading
"no reusable fallback" error that hides the real cause.
"""
import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app.models import ScriptScene
from app.services import image_generator


class _BillingLimitError(Exception):
    """Mimics the OpenAI BadRequestError text for a billing hard-limit."""
    def __init__(self):
        super().__init__(
            "Error code: 400 - {'error': {'message': 'Billing hard limit has been "
            "reached.', 'type': 'billing_limit_user_error', 'param': None, "
            "'code': 'billing_hard_limit_reached'}}"
        )


def _image_response():
    data = Mock()
    data.b64_json = base64.b64encode(b"fakepng").decode()
    data.url = None
    resp = Mock()
    resp.data = [data]
    return resp


def _scene(n=3):
    return ScriptScene(scene_number=n, narration="n", image_prompt="a calm forest",
                       duration_hint=6.0, visual_tone="neutral")


class TestBillingLimitFailsFast(unittest.IsolatedAsyncioTestCase):
    async def test_billing_limit_is_not_retried(self):
        # Always billing-blocked; must raise after exactly ONE call (no retries).
        create = AsyncMock(side_effect=_BillingLimitError())
        fake_client = Mock()
        fake_client.images = Mock()
        fake_client.images.generate = create
        with tempfile.TemporaryDirectory() as td, \
             patch.object(image_generator, "client", fake_client), \
             patch.object(image_generator.asyncio, "sleep", new=AsyncMock()) as sleep:
            out = Path(td) / "scene_03.png"
            with self.assertRaises(RuntimeError) as ctx:
                await image_generator.generate_single_image(_scene(), out)
        self.assertEqual(create.await_count, 1)   # fail fast, no retry
        sleep.assert_not_awaited()                # no backoff sleeps
        self.assertIn("billing", str(ctx.exception).lower())

    async def test_generate_scene_images_surfaces_billing_cause(self):
        # In generate_scene_images, a billing error on a later scene must re-raise the
        # billing cause, NOT the misleading "no reusable fallback" message.
        create = AsyncMock(side_effect=_BillingLimitError())
        fake_client = Mock()
        fake_client.images = Mock()
        fake_client.images.generate = create
        with tempfile.TemporaryDirectory() as td, \
             patch.object(image_generator, "client", fake_client), \
             patch.object(image_generator.asyncio, "sleep", new=AsyncMock()):
            with self.assertRaises(Exception) as ctx:
                await image_generator.generate_scene_images(
                    scenes=[_scene(3)],
                    job_dir=Path(td),
                )
        msg = str(ctx.exception).lower()
        self.assertIn("billing", msg)
        self.assertNotIn("no reusable fallback", msg)


if __name__ == "__main__":
    unittest.main()
