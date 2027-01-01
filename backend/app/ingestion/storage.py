"""Private S3 operations. Never expose object keys or credentials to clients."""

import hashlib
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import ValidationError

from app.ingestion.settings import MAX_ARTIFACT, StorageSettings, storage_settings


class StorageUnavailable(Exception):
    def __init__(self, message="Storage unavailable", *, reason="storage_unavailable"):
        super().__init__(message)
        self.reason = reason


def _client():
    try:
        settings = storage_settings()
        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
            region_name=settings.s3_region,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=30,
                retries={"max_attempts": 1, "mode": "standard"},
            ),
        )
        return client, settings.s3_bucket
    except ValidationError as exc:
        # Never log validation inputs, which can include credentials.
        fields = {
            error["loc"][0].upper()
            for error in exc.errors(include_input=False)
            if error["loc"] and error["loc"][0] in StorageSettings.model_fields
        }
        raise StorageUnavailable(
            reason="invalid_config:" + ",".join(sorted(fields))
        ) from None
    except (BotoCoreError, ValueError):
        raise StorageUnavailable(reason="storage_client_configuration") from None


def original_key(wid: UUID, did: UUID) -> str:
    return f"workspaces/{wid}/documents/{did}/original"


def parsed_key(wid: UUID, did: UUID, generation: int) -> str:
    return (
        f"workspaces/{wid}/documents/{did}/phase7/generation/{generation}/parsed.json"
    )


class ObjectStore:
    def __init__(self, client=None, bucket=None):
        if client is not None:
            self.client, self.bucket = client, bucket
        else:
            self.client, self.bucket = _client()

    def initialize(self):
        try:
            try:
                self.client.head_bucket(Bucket=self.bucket)
            except ClientError as exc:
                if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                    raise
                self.client.create_bucket(Bucket=self.bucket)
            self.client.head_bucket(Bucket=self.bucket)
        except Exception:
            raise StorageUnavailable("Bucket unavailable") from None

    def put(self, key, data, mime):
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType=mime,
                Metadata={"sha256": hashlib.sha256(data).hexdigest()},
            )
        except ClientError as exc:
            reason = {
                "NoSuchBucket": "bucket_missing",
                "AccessDenied": "write_denied",
                "InvalidAccessKeyId": "invalid_access_key",
                "SignatureDoesNotMatch": "signature_mismatch",
            }.get(exc.response.get("Error", {}).get("Code"), "write_rejected")
            raise StorageUnavailable("Object write failed", reason=reason) from None
        except BotoCoreError as exc:
            raise StorageUnavailable(
                "Object write failed", reason=type(exc).__name__
            ) from None
        except Exception:
            raise StorageUnavailable("Object write failed") from None

    def get(self, key, *, limit=MAX_ARTIFACT, expected_size=None, expected_sha=None):
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            body = response["Body"]
            try:
                if response["ContentLength"] > limit:
                    raise ValueError("Object too large")
                data = body.read(limit + 1)
            finally:
                body.close()
            if len(data) > limit or len(data) != response["ContentLength"]:
                raise ValueError("Invalid object length")
            if expected_size is not None and len(data) != expected_size:
                raise ValueError("Incorrect object length")
            if (
                expected_sha is not None
                and hashlib.sha256(data).hexdigest() != expected_sha
            ):
                raise ValueError("Incorrect object checksum")
            return data
        except Exception:
            raise StorageUnavailable("Object read failed") from None

    def delete_prefix(self, prefix):
        """Delete all objects under one exact document prefix; no bucket-wide delete."""
        try:
            parts = prefix.split("/")
            if (
                len(parts) != 5
                or parts[0] != "workspaces"
                or parts[2] != "documents"
                or parts[4]
                or str(UUID(parts[1])) != parts[1]
                or str(UUID(parts[3])) != parts[3]
            ):
                raise ValueError
        except ValueError:
            raise StorageUnavailable("Invalid document prefix") from None
        try:
            paginator = self.client.get_paginator("list_objects_v2")
            keys = []
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                for item in page.get("Contents", []):
                    key = item["Key"]
                    if not key.startswith(prefix):
                        raise ValueError("Unsafe prefix response")
                    keys.append(key)
                    if len(keys) > 10000:
                        raise ValueError("Deletion limit")
            for key in keys:
                self.client.delete_object(Bucket=self.bucket, Key=key)
            if self.client.list_objects_v2(
                Bucket=self.bucket, Prefix=prefix, MaxKeys=1
            ).get("Contents"):
                raise ValueError("Object deletion incomplete")
        except Exception:
            raise StorageUnavailable("Scoped object deletion failed") from None

    def delete(self, key):
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except Exception:
            raise StorageUnavailable("Object deletion failed") from None
