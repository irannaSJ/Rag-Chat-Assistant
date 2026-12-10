import base64
import os
from dotenv import load_dotenv
from groq import Groq

load_dotenv()


class VisionClient:
    def __init__(self):
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise ValueError("GROQ_API_KEY is not set.")
        self.client = Groq(api_key=api_key)
        self.model = os.getenv(
            "GROQ_VISION_MODEL",
            "meta-llama/llama-4-scout-17b-16e-instruct",
        )

    def extract_text_from_image(
        self,
        image_bytes: bytes,
        mime_type: str = "image/png",
        context_hint: str = "",
    ) -> str:
        b64_data = base64.b64encode(image_bytes).decode("utf-8")
        data_url = f"data:{mime_type};base64,{b64_data}"

        prompt = (
            "Extract ALL readable text, numbers, form fields, tables, and chart/diagram data "
            "from this image accurately. Preserve table rows/columns in clean Markdown or "
            "key-value format so every number stays linked to its label. "
            "If there is no meaningful text or data, reply with 'NO_TEXT_FOUND'."
        )
        if context_hint:
            prompt += f"\nContext: {context_hint}"

        try:
            response = self.client.chat.completions.create(
                model=self.model,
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
            if "NO_TEXT_FOUND" in result:
                return ""
            return result
        except Exception as exc:
            print(f"[VisionClient] Warning: vision extraction skipped ({exc})")
            return ""