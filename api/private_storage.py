"""Server-side access to a private Supabase Storage bucket."""
from __future__ import annotations

import os
from urllib.parse import quote, urlparse

class PrivateStorageError(RuntimeError):
    pass


class SupabasePrivateStorage:
    """Use server-only S3/API credentials; never accept bucket or path from callers."""

    def __init__(self, project_url: str, service_key: str, bucket: str, *, session=None):
        self.project_url = project_url.rstrip("/")
        self.service_key = service_key
        self.bucket = bucket
        self._private_bucket_verified = False
        if session is None:
            try:
                import requests
            except ImportError as exc:
                raise PrivateStorageError("Install the API storage dependencies to use private storage") from exc
            session = requests.Session()
        self.session = session
        parsed_url = urlparse(self.project_url)
        try:
            parsed_url.port  # Validate malformed ports before making credentialed requests.
        except ValueError as exc:
            raise PrivateStorageError("Storage URL must be a valid origin") from exc
        has_origin_only = (
            bool(parsed_url.hostname)
            and parsed_url.username is None
            and parsed_url.password is None
            and parsed_url.path in {"", "/"}
            and not parsed_url.params
            and not parsed_url.query
            and not parsed_url.fragment
        )
        local_development = (
            parsed_url.scheme == "http"
            and parsed_url.hostname.lower() in {"localhost", "127.0.0.1", "::1"}
        ) if parsed_url.hostname else False
        if not has_origin_only or not (parsed_url.scheme == "https" or local_development):
            raise PrivateStorageError("Storage URL must use HTTPS outside local development")
        if not service_key or not bucket:
            raise PrivateStorageError("Private storage is not configured")

    @classmethod
    def from_environment(cls):
        try:
            return cls(
                os.getenv("VC_BRAIN_SUPABASE_URL", "").strip(),
                os.getenv("VC_BRAIN_SUPABASE_SERVICE_KEY", "").strip(),
                os.getenv("VC_BRAIN_STORAGE_BUCKET", "vc-brain-private-decks").strip(),
            )
        except PrivateStorageError as exc:
            raise exc

    def _headers(self) -> dict[str, str]:
        return {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
        }

    def _bucket_path(self) -> str:
        return f"{self.project_url}/storage/v1/bucket/{quote(self.bucket, safe='')}"

    def _object_path(self, key: str) -> str:
        if not key or key.startswith("/") or any(part in {"", ".", ".."} for part in key.split("/")):
            raise PrivateStorageError("Invalid private object key")
        return f"{self.project_url}/storage/v1/object/{quote(self.bucket, safe='')}/{quote(key, safe='/')}"

    def _require_private_bucket(self) -> None:
        if self._private_bucket_verified:
            return
        try:
            response = self.session.get(self._bucket_path(), headers=self._headers(), timeout=8)
            response.raise_for_status()
            bucket = response.json()
        except Exception as exc:  # noqa: BLE001
            raise PrivateStorageError("Private artifact storage is unavailable") from exc
        if not isinstance(bucket, dict) or bucket.get("public") is not False:
            raise PrivateStorageError("The configured artifact bucket must be private")
        self._private_bucket_verified = True

    def upload(self, key: str, data: bytes, content_type: str) -> None:
        self._require_private_bucket()
        headers = self._headers() | {
            "Content-Type": content_type,
            "x-upsert": "true",
        }
        try:
            response = self.session.post(
                self._object_path(key), headers=headers, data=data, timeout=(8, 45),
            )
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            raise PrivateStorageError("Could not save the private artifact") from exc

    def download(self, key: str, *, max_bytes: int = 100 * 1024 * 1024) -> bytes:
        self._require_private_bucket()
        try:
            response = self.session.get(self._object_path(key), headers=self._headers(), timeout=(8, 45), stream=True)
            response.raise_for_status()
            declared = response.headers.get("content-length")
            if declared and int(declared) > max_bytes:
                raise PrivateStorageError("Stored artifact exceeds the configured backup size limit")
            chunks = bytearray()
            for chunk in response.iter_content(64 * 1024):
                if chunk:
                    chunks.extend(chunk)
                    if len(chunks) > max_bytes:
                        raise PrivateStorageError("Stored artifact exceeds the configured backup size limit")
            return bytes(chunks)
        except PrivateStorageError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PrivateStorageError("Could not read the private artifact") from exc

    def list_objects(
        self, *, prefix: str = "", max_objects: int = 500_000, max_depth: int = 20,
    ) -> list[dict]:
        """Recursively enumerate a bucket or a safe namespace prefix."""
        if prefix and (
            prefix.startswith("/") or not prefix.endswith("/")
            or any(part in {"", ".", ".."} for part in prefix[:-1].split("/"))
            or "\\" in prefix
        ):
            raise PrivateStorageError("Invalid private object prefix")
        self._require_private_bucket()
        endpoint = f"{self.project_url}/storage/v1/object/list/{quote(self.bucket, safe='')}"
        found: list[dict] = []
        pending = [(prefix, 0)]
        visited: set[str] = set()
        while pending:
            prefix, depth = pending.pop()
            if prefix in visited:
                raise PrivateStorageError("Storage listing contains a repeated folder")
            visited.add(prefix)
            offset = 0
            while True:
                try:
                    response = self.session.post(
                        endpoint,
                        headers=self._headers() | {"Content-Type": "application/json"},
                        json={"prefix": prefix, "limit": 100, "offset": offset,
                              "sortBy": {"column": "name", "order": "asc"}},
                        timeout=15,
                    )
                    response.raise_for_status()
                    entries = response.json()
                except Exception as exc:  # noqa: BLE001
                    raise PrivateStorageError("Could not list the private artifact bucket") from exc
                if not isinstance(entries, list):
                    raise PrivateStorageError("Storage returned an invalid object listing")
                for entry in entries:
                    if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                        raise PrivateStorageError("Storage returned an invalid object entry")
                    name = entry["name"]
                    if not name or "/" in name or name in {".", ".."} or "\\" in name:
                        raise PrivateStorageError("Storage returned an unsafe object name")
                    metadata = entry.get("metadata")
                    if entry.get("id") is None and metadata is None:
                        if depth >= max_depth:
                            raise PrivateStorageError("Storage folder nesting exceeds the supported depth")
                        pending.append((f"{prefix}{name}/", depth + 1))
                    else:
                        full_key = f"{prefix}{name}"
                        self._object_path(full_key)
                        found.append({"object_key": full_key, "metadata": metadata or {}})
                        if len(found) > max_objects:
                            raise PrivateStorageError("Storage object count exceeds the configured backup limit")
                if len(entries) < 100:
                    break
                offset += len(entries)
        found.sort(key=lambda item: item["object_key"])
        return found

    def delete(self, key: str) -> None:
        self._require_private_bucket()
        try:
            response = self.session.delete(self._object_path(key), headers=self._headers(), timeout=8)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            raise PrivateStorageError("Could not remove the unlinked private artifact") from exc

    def delete_if_exists(self, key: str) -> None:
        """Make stale-reservation recovery safe to retry after a delete/DB crash."""
        self._require_private_bucket()
        try:
            response = self.session.delete(self._object_path(key), headers=self._headers(), timeout=8)
            if response.status_code == 404:
                return
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            raise PrivateStorageError("Could not remove the unlinked private artifact") from exc

    def create_download_url(self, key: str, *, expires_seconds: int = 300) -> str:
        if not 30 <= expires_seconds <= 900:
            raise PrivateStorageError("Download URL expiry must be between 30 and 900 seconds")
        self._require_private_bucket()
        signing_url = self._object_path(key).replace("/object/", "/object/sign/", 1)
        try:
            response = self.session.post(
                signing_url,
                headers=self._headers() | {"Content-Type": "application/json"},
                json={"expiresIn": expires_seconds, "download": True},
                timeout=8,
            )
            response.raise_for_status()
            signed_path = response.json().get("signedURL")
            if not isinstance(signed_path, str) or not signed_path:
                raise ValueError("missing signed URL")
            parsed = urlparse(signed_path)
            base = urlparse(self.project_url)
            if parsed.scheme or parsed.netloc:
                if (
                    parsed.scheme != base.scheme or parsed.netloc != base.netloc
                    or not parsed.path.startswith("/storage/v1/object/sign/")
                    or ".." in parsed.path.split("/")
                ):
                    raise ValueError("unexpected signed URL host")
                url = signed_path
            else:
                path = parsed.path
                if path.startswith("/object/"):
                    path = f"/storage/v1{path}"
                if not path.startswith("/storage/v1/object/sign/") or ".." in path.split("/"):
                    raise ValueError("unexpected signed URL path")
                url = f"{self.project_url}{path}"
                if parsed.query:
                    url = f"{url}?{parsed.query}"
            return url
        except Exception as exc:  # noqa: BLE001
            raise PrivateStorageError("Could not create a private download link") from exc

