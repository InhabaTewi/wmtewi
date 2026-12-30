import httpx

from packages.providers.base import ProviderHealth


def model_listing_health(response: httpx.Response, model_id: str) -> ProviderHealth:
    if response.status_code == 404:
        return ProviderHealth("degraded", "models endpoint unsupported; inference not verified")
    try:
        payload = response.json()
    except ValueError:
        return ProviderHealth("unavailable", "models response invalid")
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        return ProviderHealth("unavailable", "models response invalid")
    if not any(isinstance(item, dict) and item.get("id") == model_id for item in payload["data"]):
        return ProviderHealth("unavailable", "configured model not listed")
    return ProviderHealth("degraded", "configured model listed; inference not verified")
