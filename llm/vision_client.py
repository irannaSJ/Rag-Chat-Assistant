import base64
import os

from dotenv import load_dotenv
import fitz  # PyMuPDF
from groq import Groq

load_dotenv()


def _prepare_image_bytes(image_bytes: bytes, max_dim: int = 1600) -> tuple[bytes, str]:
    """Downscale large screenshots and encode as JPEG so base64 stays well under Groq's 4MB limit."""
    try:
        doc = fitz.open(stream=image_bytes, filetype="png")
        page = doc[0]
        rect = page.rect
        longest = max(rect.width, rect.height)
        scale = min(1.0, max_dim / longest) if longest > 0 else 1.0
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        jpeg_bytes = pix.tobytes("jpeg", jpg_quality=85)
        doc.close()
        return jpeg_bytes, "image/jpeg"
    except Exception:
        return image_bytes, "image/png"


class VisionClient:
    def __init__(self):
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise ValueError("GROQ_API_KEY is not set in environment variables.")
        self.client = Groq(api_key=api_key)

    def _get_vision_models(self) -> list[str]:
        """Discover active vision-capable models on Groq dynamically."""
        candidates: list[str] = []

        env_model = os.getenv("GROQ_VISION_MODEL", "").strip()
        if env_model:
            candidates.append(env_model)

        try:
            available = self.client.models.list().data
            vision_keywords = ("vision", "scout", "maverick", "llava", "vl", "multimodal")
            for m in available:
                mid = m.id
                lower_id = mid.lower()
                if any(kw in lower_id for kw in vision_keywords):
                    if mid not in candidates:
                        candidates.append(mid)
        except Exception as exc:
            print(f"[VisionClient] Could not list Groq models: {exc}")

        return candidates

    def extract_text_from_image(
        self,
        image_bytes: bytes,
        mime_type: str = "image/png",
        context_hint: str = "",
        raise_on_error: bool = False,
    ) -> str:
        optimized_bytes, final_mime = _prepare_image_bytes(image_bytes)
        b64_data = base64.b64encode(optimized_bytes).decode("utf-8")
        data_url = f"data:{final_mime};base64,{b64_data}"

        prompt = (
            "Extract ALL readable text, numbers, UI labels, form fields, tables, and chart/card data "
            "from this image accurately. Preserve rows, columns, and section headings in clean Markdown "
            "or key-value format so every value stays linked to its label. "
            "Only if the image is completely blank or contains zero text/data, reply with 'NO_TEXT_FOUND'."
        )
        if context_hint:
            prompt += f"\nContext: {context_hint}"

        vision_models = self._get_vision_models()
        if not vision_models:
            msg = "No active vision models are currently enabled on your Groq API account."
            if raise_on_error:
                raise RuntimeError(msg)
            return ""

        last_error: Exception | None = None

        for model_name in vision_models:
            try:
                response = self.client.chat.completions.create(
                    model=model_name,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": data_url}},
                            ],
                        }
                    ],
                    temperature=0.1,
                    max_tokens=2048,
                )
                result = (response.choices[0].message.content or "").strip()
                if result == "NO_TEXT_FOUND":
                    return ""
                return result
            except Exception as exc:
                last_error = exc
                print(f"[VisionClient] Model '{model_name}' failed: {exc}")

        if raise_on_error and last_error is not None:
            raise RuntimeError(f"Vision extraction failed: {last_error}")

        return ""