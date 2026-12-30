import base64
import json
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv
from google import genai
from google.genai import types as genai_types
from openai import OpenAI

load_dotenv()

PROVIDERS_CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "providers.json"


class ModelRouter:
    """
    Provider-agnostic router supporting Google Gemini (native SDK) and any
    OpenAI-compatible provider (Groq, Cohere, NVIDIA NIM, OpenRouter, Ollama, etc.).
    """

    def __init__(self, config_path: Path = PROVIDERS_CONFIG_PATH) -> None:
        self.config_path = Path(config_path)
        self.config = self._load_config()

    def _load_config(self) -> Dict[str, Any]:
        if not self.config_path.exists():
            raise FileNotFoundError(f"Provider registry not found: {self.config_path}")
        return json.loads(self.config_path.read_text(encoding="utf-8"))

    def save_config(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

    def register_provider(
        self,
        provider_id: str,
        label: str,
        base_url: str,
        api_key_env: str,
        default_model: str,
        models: Optional[List[str]] = None,
        supports_vision: bool = False,
    ) -> None:
        """Dynamically registers any new OpenAI-compatible provider into config/providers.json."""
        pid = re.sub(r"[^a-z0-9_-]", "", provider_id.lower().strip())
        if not pid:
            raise ValueError("Provider ID must contain letters or numbers.")
        model_list = list(dict.fromkeys([default_model, *(models or [])]))
        self.config.setdefault("providers", {})[pid] = {
            "label": label.strip() or pid,
            "adapter": "openai_compat",
            "base_url": base_url.strip(),
            "api_key_env": api_key_env.strip(),
            "supports_vision": supports_vision,
            "default_model": default_model.strip(),
            "models": [m for m in model_list if m],
        }
        self.save_config()

    def get_providers(self) -> Dict[str, Dict[str, Any]]:
        return self.config.get("providers", {})

    def get_api_key(self, provider_id: str) -> str:
        prov = self.get_providers().get(provider_id, {})
        env_var = prov.get("api_key_env", "")
        if not env_var:
            return "not-required"  # e.g., local Ollama
        return os.getenv(env_var, "").strip()

    def is_configured(self, provider_id: str) -> bool:
        prov = self.get_providers().get(provider_id)
        if not prov:
            return False
        env_var = prov.get("api_key_env", "")
        if not env_var:
            return True
        val = os.getenv(env_var, "").strip()
        return bool(val) and not val.lower().startswith("your_")

    def configured_providers(self, require_vision: bool = False) -> List[str]:
        out = []
        for pid, prov in self.get_providers().items():
            if not self.is_configured(pid):
                continue
            if require_vision and not prov.get("supports_vision", False):
                continue
            out.append(pid)
        return out

    def list_live_models(self, provider_id: str, limit: int = 50) -> List[str]:
        """Fetches live model IDs from the provider's /models endpoint."""
        prov = self.get_providers()[provider_id]
        api_key = self.get_api_key(provider_id)
        if not api_key:
            raise ValueError(f"Missing {prov.get('api_key_env')} in .env")

        if prov["adapter"] == "gemini":
            client = genai.Client(api_key=api_key)
            names = [m.name.replace("models/", "") for m in client.models.list()]
            return sorted(names)[:limit]

        client = OpenAI(base_url=prov["base_url"], api_key=api_key, timeout=25.0)
        models = client.models.list()
        return sorted(m.id for m in models.data)[:limit]

    def generate_text(
        self,
        prompt: str,
        system_prompt: str = "",
        task: str = "planning",
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
        expect_json: bool = False,
        timeout: float = 90.0,
    ) -> Tuple[str, str, str]:
        """
        Generates text/JSON with automatic failover across configured providers.
        Returns (response_text, provider_used, model_used).
        """
        candidates = self._resolve_candidates(task, provider_id, model, require_vision=False)
        if not candidates:
            raise RuntimeError("No configured AI providers available. Check your .env API keys.")

        errors = []
        for pid, mdl in candidates:
            try:
                text = self._call_provider(
                    provider_id=pid,
                    model=mdl,
                    prompt=prompt,
                    system_prompt=system_prompt,
                    expect_json=expect_json,
                    timeout=timeout,
                )
                if text and text.strip():
                    return text.strip(), pid, mdl
                errors.append(f"{pid}/{mdl}: empty response")
            except Exception as exc:
                errors.append(f"{pid}/{mdl}: {exc}")

        raise RuntimeError("All candidate models failed:\n" + "\n".join(errors))

    def generate_json(
        self,
        prompt: str,
        system_prompt: str = "",
        task: str = "planning",
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 90.0,
    ) -> Tuple[Any, str, str]:
        raw_text, pid, mdl = self.generate_text(
            prompt=prompt,
            system_prompt=system_prompt,
            task=task,
            provider_id=provider_id,
            model=model,
            expect_json=True,
            timeout=timeout,
        )
        return self.parse_json(raw_text), pid, mdl

    def _resolve_candidates(
        self,
        task: str,
        provider_id: Optional[str],
        model: Optional[str],
        require_vision: bool = False,
    ) -> List[Tuple[str, str]]:
        providers = self.get_providers()
        ordered: List[Tuple[str, str]] = []

        if provider_id and provider_id != "auto" and self.is_configured(provider_id):
            chosen_model = model or providers[provider_id]["default_model"]
            ordered.append((provider_id, chosen_model))

        route_order = self.config.get("task_routing", {}).get(task, list(providers.keys()))
        for pid in route_order:
            if not self.is_configured(pid):
                continue
            prov = providers[pid]
            if require_vision and not prov.get("supports_vision", False):
                continue
            mdl = prov["default_model"]
            if (pid, mdl) not in ordered:
                ordered.append((pid, mdl))
        return ordered

    def _call_provider(
        self,
        provider_id: str,
        model: str,
        prompt: str,
        system_prompt: str,
        expect_json: bool,
        timeout: float,
        image_path: Optional[Path] = None,
    ) -> str:
        prov = self.get_providers()[provider_id]
        api_key = self.get_api_key(provider_id)

        if prov["adapter"] == "gemini":
            client = genai.Client(
                api_key=api_key,
                http_options=genai_types.HttpOptions(timeout=int(timeout * 1000)),
            )
            contents: List[Any] = []
            if image_path:
                mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
                contents.append(
                    genai_types.Part.from_bytes(data=image_path.read_bytes(), mime_type=mime)
                )
            full_prompt = f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt
            contents.append(full_prompt)
            cfg = genai_types.GenerateContentConfig(
                response_mime_type="application/json" if expect_json else "text/plain"
            )
            resp = client.models.generate_content(model=model, contents=contents, config=cfg)
            return resp.text or ""

        # OpenAI-compatible path (Groq, Cohere, NVIDIA NIM, OpenRouter, Ollama, etc.)
        client = OpenAI(base_url=prov["base_url"], api_key=api_key, timeout=timeout)
        messages: List[Dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        if image_path:
            mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
            b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }
            )
        else:
            messages.append({"role": "user", "content": prompt})

        kwargs: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
        }
        if expect_json:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            resp = client.chat.completions.create(**kwargs)
        except Exception:
            # Some OpenAI-compatible models reject response_format; retry without it
            if "response_format" in kwargs:
                kwargs.pop("response_format")
                resp = client.chat.completions.create(**kwargs)
            else:
                raise
        return (resp.choices[0].message.content or "") if resp.choices else ""

    @staticmethod
    def parse_json(raw_text: str) -> Any:
        cleaned = raw_text.strip()
        fence = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
        if fence:
            cleaned = fence.group(1).strip()
        return json.loads(cleaned)
