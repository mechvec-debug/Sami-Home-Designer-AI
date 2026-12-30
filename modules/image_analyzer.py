import json
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional, Union
import random
import time
from google.genai.errors import APIError


import cv2
import numpy as np
from google import genai
from google.genai import types

from config.settings import Settings

SUPPORTED_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

DEFAULT_PLAN_PROMPT = """
Analyze this architectural floor plan image and extract structured 3D building data in valid JSON.

Return a JSON object with EXACTLY these top-level keys:
1. "rooms": list of objects, each with:
   - "name": string (e.g., "Living Room", "Bedroom 1", "Kitchen")
   - "width": number (width along X-axis in meters)
   - "height": number (depth/length along Y-axis in meters)
   - "position": [x, y] (EXACT BOTTOM-LEFT corner of the room in meters, NOT the center)
2. "walls": list of objects, each with:
   - "start": [x, y] (meters)
   - "end": [x, y] (meters)
   - "thickness": number (meters; 0.23 for exterior walls, 0.12 for interior partitions)
3. "doors": list of objects, each with:
   - "position": [x, y] (center of doorway in meters, lying directly ON a wall segment)
   - "width": number (meters, typically 0.9 to 1.2)
4. "windows": list of objects, each with:
   - "position": [x, y] (center of window in meters, lying directly ON an exterior wall segment)
   - "width": number (meters, typically 1.0 to 2.0)
5. "total_area": number (estimated total built-up area in square meters)

Strict geometry rules:
- Use a single coordinate origin [0, 0] at the bottom-left exterior corner of the building, with width along X in [0, W] and depth along Y in [0, H].
- Read printed dimensions carefully (convert feet/inches to meters using 1 ft = 0.3048 m if needed).
- Room boxes MUST NOT overlap each other. Treat rooms as a clean grid of non-overlapping rectangles.
- Adjacent rooms MUST share the exact same boundary coordinate (if Room A runs from x=0.0 to x=4.5, the room next to it starts at x=4.5—no 0.2 m to 0.6 m gaps).
- Outer rooms MUST snap flush to the exterior boundary (x=0.0, y=0.0, x+width=W, or y+height=H).
- Every exterior wall coordinate in "walls" must match [0, W] and [0, H], and include interior partition walls if clearly visible.
- Every door and window position must lie directly on one of the wall segments (no floating points inside rooms).
- Return ONLY valid JSON with no markdown or extra commentary.
""".strip()



class ImageAnalyzer:
    def __init__(self, max_dimension: int = 2048) -> None:
        api_key = (
                getattr(Settings, "GEMINI_API_KEY", "") or os.getenv("GEMINI_API_KEY", "")
        ).strip()
        primary_model = (
                getattr(Settings, "GEMINI_MODEL", "") or os.getenv("GEMINI_MODEL", "")
        ).strip()

        if not api_key:
            raise ValueError("GEMINI_API_KEY is missing in config/settings.py or .env.")
        if not primary_model:
            raise ValueError("GEMINI_MODEL is missing in config/settings.py or .env.")

        fallback_raw = (
                getattr(Settings, "GEMINI_FALLBACK_MODELS", "")
                or os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.6-flash,gemini-3.8-flash")
        )
        fallbacks = [m.strip() for m in fallback_raw.split(",") if m.strip()]

        # Primary first, then fallbacks, deduplicated in order
        self.model = primary_model
        self.model_candidates = list(dict.fromkeys([primary_model, *fallbacks]))

        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(
                    attempts=2,
                    initial_delay=1.0,
                    http_status_codes=[408, 429, 500, 502, 503, 504],
                ),
                timeout=180 * 1000,
            ),
        )
        self.max_dimension = max_dimension
        self.output_dir = Path(getattr(Settings, "OUTPUT_DIR", "output"))

    def preprocess_image(self, image_path: Union[str, Path]) -> str:
        """
        Generates a binary wall-line mask using OpenCV (Otsu thresholding)
        and saves it to OUTPUT_DIR/preprocessed_plan.png for inspection or masking.
        """
        path = Path(image_path)
        img = self._read_normalized_bgr(path)[0]

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        _, thresh = cv2.threshold(
            blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )

        self.output_dir.mkdir(parents=True, exist_ok=True)
        preprocessed_path = self.output_dir / "preprocessed_plan.png"
        if not cv2.imwrite(str(preprocessed_path), thresh):
            raise IOError(f"Failed to save preprocessed image to: {preprocessed_path}")

        return str(preprocessed_path)

    def extract_plan_data(
        self,
        image_path: Union[str, Path],
        save_preprocessed: bool = True,
        include_wall_mask: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """
        Sends the floor plan image to Gemini and returns validated plan data as a dict.
        """
        path = Path(image_path)
        if not path.is_file():
            print(f"Error: Image file not found: {path}")
            return None

        try:
            original_part = self._load_image_part(path)
        except Exception as exc:
            print(f"Failed to load image '{path}': {exc}")
            return None

        contents: list[Any] = [original_part]
        prompt = DEFAULT_PLAN_PROMPT

        if save_preprocessed or include_wall_mask:
            try:
                mask_path = self.preprocess_image(path)
                if include_wall_mask:
                    contents.append(self._load_image_part(Path(mask_path)))
                    prompt += (
                        "\n\nNote: The first image is the original floor plan (use it for text, "
                        "labels, and dimensions). The second image is a high-contrast binary mask "
                        "highlighting wall geometry."
                    )
            except Exception as exc:
                if include_wall_mask:
                    print(f"Failed to create wall mask: {exc}")
                    return None
                print(f"[WARN] Could not save debug preprocessed image: {exc}")

        contents.append(prompt)

        try:
            try:
                response = self._generate_with_fallback(contents)
            except Exception as exc:
                self._log_api_error(exc)
                return None

        except Exception as exc:
            self._log_api_error(exc)
            return None

        raw_text = response.text
        if not raw_text:
            print("Empty or blocked response received from Gemini.")
            return None

        try:
            parsed = self._parse_json_response(raw_text)
            plan_data = self._validate_plan_data(parsed)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"Failed to parse or validate JSON from Gemini: {exc}")
            print(f"Raw output (first 500 chars): {raw_text[:500]}")
            return None

        print(
            f"Extracted summary: {len(plan_data['rooms'])} rooms, "
            f"{len(plan_data['walls'])} walls, "
            f"{len(plan_data['doors'])} doors, "
            f"{len(plan_data['windows'])} windows | "
            f"total_area: {plan_data['total_area']} m²"
        )
        return plan_data

    def _generate_with_fallback(self, contents: list[Any], rounds: int = 2):
        """Tries each candidate model on 503/429/5xx errors with jittered backoff between rounds."""
        retryable_codes = {408, 429, 500, 502, 503, 504}
        active_models = list(self.model_candidates)
        last_exc: Optional[Exception] = None

        for round_idx in range(rounds):
            if not active_models:
                break
            next_round_models: list[str] = []

            for model_name in active_models:
                try:
                    print(f"Analyzing with model: {model_name} (attempt {round_idx + 1}/{rounds})...")
                    return self.client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                        ),
                    )
                except APIError as exc:
                    last_exc = exc
                    code = getattr(exc, "code", None)
                    if code == 404:
                        print(f"[WARN] {model_name} returned 404 NOT_FOUND; skipping.")
                        continue
                    if code in retryable_codes:
                        print(f"[WARN] {model_name} unavailable ({code}); trying next model...")
                        next_round_models.append(model_name)
                        continue
                    # Non-retryable client/auth errors (400, 401, 403, etc.)
                    raise

            active_models = next_round_models
            if active_models and round_idx < rounds - 1:
                wait_s = (3.0 * (2 ** round_idx)) + random.uniform(0.3, 1.2)
                print(f"All models busy; retrying in {wait_s:.1f}s...")
                time.sleep(wait_s)

        if last_exc:
            raise last_exc
        raise RuntimeError("No usable Gemini models remained in model_candidates.")

    def _read_normalized_bgr(self, path: Path) -> tuple[np.ndarray, bool]:
        """Reads an image and returns (BGR uint8 array, needs_reencode)."""
        raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if raw is None:
            raise ValueError(f"Could not decode image: {path}")

        @staticmethod
        def _is_timeout_error(exc: Exception) -> bool:
            if isinstance(exc, TimeoutError):
                return True
            name = type(exc).__name__.lower()
            msg = str(exc).lower()
            return "timeout" in name or "timed out" in msg

        def _generate_with_fallback(self, contents: list[Any], rounds: int = 2):
            """Tries each candidate model on 503/429/5xx errors or read timeouts."""
            retryable_codes = {408, 429, 500, 502, 503, 504}
            active_models = list(self.model_candidates)
            last_exc: Optional[Exception] = None

            for round_idx in range(rounds):
                if not active_models:
                    break
                next_round_models: list[str] = []

                for model_name in active_models:
                    try:
                        print(f"Analyzing with model: {model_name} (attempt {round_idx + 1}/{rounds})...")
                        return self.client.models.generate_content(
                            model=model_name,
                            contents=contents,
                            config=types.GenerateContentConfig(
                                response_mime_type="application/json",
                            ),
                        )
                    except APIError as exc:
                        last_exc = exc
                        code = getattr(exc, "code", None)
                        if code == 404:
                            print(f"[WARN] {model_name} returned 404 NOT_FOUND; skipping.")
                            continue
                        if code in retryable_codes:
                            print(f"[WARN] {model_name} unavailable ({code}); trying next model...")
                            next_round_models.append(model_name)
                            continue
                        raise
                    except Exception as exc:
                        if self._is_timeout_error(exc):
                            last_exc = exc
                            print(f"[WARN] {model_name} timed out; trying next model...")
                            continue
                        raise

                active_models = next_round_models
                if active_models and round_idx < rounds - 1:
                    wait_s = (3.0 * (2 ** round_idx)) + random.uniform(0.3, 1.2)
                    print(f"All models busy; retrying in {wait_s:.1f}s...")
                    time.sleep(wait_s)

            if last_exc:
                raise last_exc
            raise RuntimeError("No usable Gemini models remained in model_candidates.")

        needs_reencode = False
        if raw.dtype == np.uint16:
            raw = (raw / 256).astype(np.uint8)
            needs_reencode = True

        if raw.ndim == 3 and raw.shape[2] == 4:
            # Composite transparent PNGs onto white so dark wall lines stay readable
            alpha = raw[:, :, 3:4].astype(np.float32) / 255.0
            bgr = raw[:, :, :3].astype(np.float32)
            white = np.full_like(bgr, 255.0)
            img = (bgr * alpha + white * (1.0 - alpha)).astype(np.uint8)
            needs_reencode = True
        elif raw.ndim == 2:
            img = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
            needs_reencode = True
        else:
            img = raw

        return img, needs_reencode

    def _load_image_part(self, path: Path) -> types.Part:
        """Builds a Gemini image Part, resizing only when larger than max_dimension."""
        img, needs_reencode = self._read_normalized_bgr(path)
        h, w = img.shape[:2]

        if max(h, w) > self.max_dimension:
            scale = self.max_dimension / float(max(h, w))
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
            needs_reencode = True

        if needs_reencode:
            ok, encoded = cv2.imencode(".png", img)
            if not ok:
                raise RuntimeError(f"Failed to encode image as PNG: {path}")
            return types.Part.from_bytes(data=encoded.tobytes(), mime_type="image/png")

        mime_type = SUPPORTED_MIME_TYPES.get(
            path.suffix.lower(),
            mimetypes.guess_type(str(path))[0] or "image/png",
        )
        return types.Part.from_bytes(data=path.read_bytes(), mime_type=mime_type)

    @staticmethod
    def _parse_json_response(raw_text: str) -> Any:
        cleaned = raw_text.strip()
        fence_match = re.search(
            r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE
        )
        if fence_match:
            cleaned = fence_match.group(1).strip()
        return json.loads(cleaned)

    @staticmethod
    def _validate_plan_data(data: Any) -> Dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError(
                f"Expected a JSON object from Gemini, got {type(data).__name__}."
            )

        for key in ("rooms", "walls", "doors", "windows"):
            if not isinstance(data.get(key), list):
                print(f"[WARN] Missing or non-list '{key}'; defaulting to [].")
                data[key] = []

        total_area = data.get("total_area")
        if not isinstance(total_area, (int, float)) or isinstance(total_area, bool):
            estimated = 0.0
            for room in data["rooms"]:
                if isinstance(room, dict):
                    w = room.get("width", 0)
                    h = room.get("height", 0)
                    if (
                        isinstance(w, (int, float))
                        and not isinstance(w, bool)
                        and isinstance(h, (int, float))
                        and not isinstance(h, bool)
                    ):
                        estimated += float(w) * float(h)
            data["total_area"] = round(estimated, 2)
            print(
                f"[WARN] Missing 'total_area'; estimated {data['total_area']} m² from rooms."
            )

        return data

    def _log_api_error(self, exc: Exception) -> None:
        msg = str(exc)
        print(f"Gemini analysis error: {msg}")
        if "404" in msg or "NOT_FOUND" in msg:
            print(
                f"Hint: Model '{self.model}' was not found on the active API version. "
                "Verify GEMINI_MODEL in .env using client.models.list()."
            )
        elif "401" in msg or "403" in msg or "API_KEY" in msg.upper():
            print("Hint: Verify GEMINI_API_KEY in .env or environment variables.")
        elif "429" in msg or "RESOURCE_EXHAUSTED" in msg:
            print("Hint: Rate limit or quota exceeded. Wait briefly and retry.")
        elif self._is_timeout_error(exc):
            print(
                "Hint: Request timed out. Increase HttpOptions timeout or switch "
                "GEMINI_MODEL in .env to a faster model (e.g., gemini-3.1-flash-lite)."
            )

