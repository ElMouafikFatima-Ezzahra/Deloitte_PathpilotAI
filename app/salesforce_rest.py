import asyncio
import re
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from app.config import Settings


class SalesforceUnavailable(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def crm_origin(value: str) -> str:
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
    except ValueError:
        raise SalesforceUnavailable("Salesforce returned or received an invalid API domain.") from None
    if (parsed.scheme != "https" or not host.endswith(".salesforce.com") or ".lightning." in host
            or host in {"login.salesforce.com", "test.salesforce.com"} or parsed.netloc != host
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise SalesforceUnavailable("Enter the HTTPS Salesforce My Domain URL from Setup > My Domain.")
    return f"https://{host}"


def record_id(value: str) -> str:
    if not re.fullmatch(r"(?:[A-Za-z0-9]{15}|[A-Za-z0-9]{18})", value):
        raise SalesforceUnavailable("Salesforce returned an invalid record ID.")
    return value


def canonical_id(value: str) -> str:
    record_id(value)
    if len(value) == 15:
        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"
        value += "".join(alphabet[sum(1 << i for i, char in enumerate(value[n:n + 5]) if char.isupper())]
                         for n in (0, 5, 10))
    return value.upper()


class SalesforceOAuthClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.token: str | None = None
        self.instance: str | None = None
        self.expiration = 0.0
        self.lock = asyncio.Lock()

    async def authenticate(self) -> tuple[str, str]:
        async with self.lock:
            if self.token and self.instance and time.monotonic() < self.expiration:
                return self.instance, self.token
            secret = self.settings.salesforce_client_secret.get_secret_value()
            if not self.settings.salesforce_client_id or not secret:
                raise SalesforceUnavailable("Set the Salesforce client ID and secret in .env.")
            login = crm_origin(self.settings.salesforce_instance_url)
            try:
                response = await self.client.post(f"{login}/services/oauth2/token", data={
                    "grant_type": "client_credentials", "client_id": self.settings.salesforce_client_id,
                    "client_secret": secret,
                }, follow_redirects=False)
                response.raise_for_status()
                payload = response.json()
                instance = crm_origin(payload["instance_url"])
                token = payload["access_token"]
                if not isinstance(token, str) or not token:
                    raise ValueError
                lifetime = int(payload.get("expires_in", 300))
            except httpx.HTTPStatusError as error:
                raise SalesforceUnavailable(
                    f"Salesforce OAuth HTTP {error.response.status_code}. Check the External Client App "
                    "credentials, Client Credentials Flow, and Run As policy."
                ) from None
            except httpx.TransportError:
                raise SalesforceUnavailable("Salesforce OAuth could not connect to the My Domain URL.") from None
            except (KeyError, TypeError, ValueError):
                raise SalesforceUnavailable("Salesforce OAuth returned an invalid token response.") from None
            self.instance, self.token = instance, token
            self.expiration = time.monotonic() + max(1, lifetime - 30)
            return instance, token

    async def invalidate(self, token: str):
        async with self.lock:
            if self.token == token:
                self.token = None


class SalesforceRESTClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.oauth = SalesforceOAuthClient(settings, client)
        self.client = client
        self.version = settings.salesforce_api_version
        self.last_success: str | None = None

    @property
    def api(self) -> str:
        if not re.fullmatch(r"v\d{2,3}\.\d", self.version):
            raise SalesforceUnavailable("Set SALESFORCE_API_VERSION to a Salesforce version such as v64.0.")
        return f"/services/data/{self.version}"

    async def request(self, method: str, path: str, **kwargs):
        if not path.startswith(self.api + "/") or "\\" in path or ".." in path:
            raise SalesforceUnavailable("Salesforce API returned an invalid resource path.")
        for attempt in range(2):
            instance, token = await self.oauth.authenticate()
            try:
                response = await self.client.request(method, instance + path, headers={
                    "Authorization": f"Bearer {token}",
                }, follow_redirects=False, **kwargs)
                if response.status_code == 401:
                    await self.oauth.invalidate(token)
                    if not attempt:
                        continue
                if method == "GET" and response.status_code >= 500 and not attempt:
                    continue
                response.raise_for_status()
                data = {} if response.status_code == 204 else response.json()
                if not isinstance(data, dict):
                    raise ValueError
                self.last_success = datetime.now(UTC).isoformat()
                return data
            except httpx.HTTPStatusError as error:
                status = error.response.status_code
                advice = {401: "Check the Run As user and token policy.", 403: "Check API, object and field permissions.",
                          404: "Check the API version, object API name and record access."}
                raise SalesforceUnavailable(f"Salesforce API HTTP {status}. {advice.get(status, '')}".strip(),
                                            status) from None
            except httpx.TransportError:
                if method == "GET" and not attempt:
                    continue
                raise SalesforceUnavailable("Salesforce API could not connect or timed out.") from None
            except ValueError:
                raise SalesforceUnavailable("Salesforce API returned an invalid response.") from None
        raise SalesforceUnavailable("Salesforce API request failed.")

    async def describe(self, object_name: str):
        return await self.request("GET", f"{self.api}/sobjects/{object_name}/describe")

    async def record(self, object_name: str, identifier: str, fields: tuple[str, ...] = ()):
        return await self.request("GET", f"{self.api}/sobjects/{object_name}/{record_id(identifier)}",
                                  params={"fields": ",".join(fields)} if fields else None)

    async def query(self, soql: str, max_pages: int = 5):
        path = f"{self.api}/query"
        params = {"q": soql}
        records = []
        for _ in range(max_pages):
            data = await self.request("GET", path, params=params)
            if not isinstance(data.get("records"), list) or not isinstance(data.get("done"), bool):
                raise SalesforceUnavailable("Salesforce returned an invalid SOQL response.")
            records.extend(data["records"])
            if data["done"]:
                return records
            path, params = data.get("nextRecordsUrl"), None
            if not isinstance(path, str) or not re.fullmatch(re.escape(self.api) + r"/query/[A-Za-z0-9_-]+", path):
                raise SalesforceUnavailable("Salesforce returned an invalid SOQL cursor.")
        raise SalesforceUnavailable("Salesforce exceeded the SOQL page budget.")
