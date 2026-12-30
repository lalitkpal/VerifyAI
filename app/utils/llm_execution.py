from verifyai.personal import outgoing
from app.utils.store import setting
import httpx
from typing import Optional

async def execute_llm_prompt(
    provider: str,
    model_name: str,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    prompt: str = ""
) -> str:
    """
    Asynchronously queries the selected LLM provider.
    """
    prompt = outgoing(prompt)
    provider = provider.lower().strip()
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        # 1. OLLAMA LOCAL
        if provider == "ollama":
            url = f"{base_url or 'http://localhost:11434'}/api/chat"
            payload = {
                "model": model_name,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False
            }
            try:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
                return data["message"]["content"].strip()
            except Exception as e:
                raise RuntimeError("Ollama execution failed") from None

        # 2. OPENAI CLOUD
        elif provider == "openai":
            key = api_key or (setting("OPENAI_API_KEY") if not base_url or base_url == "https://api.openai.com/v1" else None)
            if not key:
                raise ValueError("OpenAI API Key is missing. Provide it in model config or set OPENAI_API_KEY environment variable.")
            url = f"{base_url or 'https://api.openai.com/v1'}/chat/completions"
            headers = {
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json"
            }
            payload = {
                "model": model_name,
                "messages": [{"role": "user", "content": prompt}]
            }
            try:
                response = await client.post(url, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
                return data["choices"][0]["message"]["content"].strip()
            except Exception as e:
                raise RuntimeError("OpenAI execution failed") from None

        # 3. ANTHROPIC CLOUD
        elif provider == "anthropic":
            key = api_key or (setting("ANTHROPIC_API_KEY") if not base_url or base_url == "https://api.anthropic.com/v1" else None)
            if not key:
                raise ValueError("Anthropic API Key is missing. Provide it in model config or set ANTHROPIC_API_KEY environment variable.")
            url = f"{base_url or 'https://api.anthropic.com/v1'}/messages"
            headers = {
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json"
            }
            payload = {
                "model": model_name,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 1500
            }
            try:
                response = await client.post(url, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
                return data["content"][0]["text"].strip()
            except Exception as e:
                raise RuntimeError("Anthropic execution failed") from None

        # 4. GOOGLE GEMINI
        elif provider == "gemini":
            key = api_key or setting("GEMINI_API_KEY")
            if not key:
                raise ValueError("Gemini API Key is missing. Provide it in model config or set GEMINI_API_KEY environment variable.")
            # Google AI Studio endpoint
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            payload = {
                "contents": [
                    {
                        "parts": [{"text": prompt}]
                    }
                ]
            }
            try:
                response = await client.post(url, json=payload, headers={"x-goog-api-key": key})
                response.raise_for_status()
                data = response.json()
                return data["candidates"][0]["content"]["parts"][0]["text"].strip()
            except Exception as e:
                raise RuntimeError("Gemini execution failed") from None

        # 5. OPENAI-COMPATIBLE (vLLM, LM Studio, llama.cpp, LocalAI, etc.)
        elif provider in ("openai-compatible", "local", "custom"):
            url = f"{base_url or 'http://localhost:8000/v1'}/chat/completions"
            headers = {"Content-Type": "application/json"}
            key = api_key
            if key:
                headers["Authorization"] = f"Bearer {key}"
                
            payload = {
                "model": model_name,
                "messages": [{"role": "user", "content": prompt}]
            }
            try:
                response = await client.post(url, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
                return data["choices"][0]["message"]["content"].strip()
            except Exception as e:
                raise RuntimeError("Custom OpenAI-compatible execution failed") from None

        else:
            raise ValueError(f"Unsupported LLM provider: {provider}")
