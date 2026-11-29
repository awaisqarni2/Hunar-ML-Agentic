"""Small HTTP client for llama-server.

Every call has a timeout. If the model server is down, callers catch
ModelUnavailable and use Hunar's local fallback path.
"""
import json
import urllib.request


class ModelUnavailable(RuntimeError):
    pass


class LlamaServerClient:
    def __init__(self, base_url="http://127.0.0.1:8080", timeout=20):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def complete(self, prompt, max_tokens=256):
        body = json.dumps({"prompt": prompt, "n_predict": max_tokens}).encode()
        request = urllib.request.Request(self.base_url + "/completion", data=body,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode())
        except Exception as exc:
            raise ModelUnavailable(str(exc)) from exc
        return data.get("content", "")
