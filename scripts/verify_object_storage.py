import sys
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]
ENV = dotenv_values(ROOT / ".env")


def create_client(access_key, secret_key):
    return boto3.client(
        "s3",
        endpoint_url=ENV["S3_ENDPOINT_URL"],
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=ENV["S3_REGION"],
        config=Config(
            signature_version="s3v4",
            connect_timeout=5,
            read_timeout=10,
            retries={"max_attempts": 1},
            s3={"addressing_style": "path"},
        ),
    )


def main():
    print("=" * 60)
    print("WORKSPHERE AI - OBJECT STORAGE VERIFICATION")
    print("=" * 60)

    try:
        client = create_client(
            ENV["S3_ACCESS_KEY"],
            ENV["S3_SECRET_KEY"],
        )

        response = client.list_buckets()

        status = response["ResponseMetadata"]["HTTPStatusCode"]

        if status != 200:
            raise RuntimeError("Unexpected S3 response")

        print("[PASS] SeaweedFS S3 endpoint reachable")
        print("[PASS] Authenticated S3 request successful")
        print("HTTP status:", status)
        print("Existing buckets:", len(response.get("Buckets", [])))

        invalid_client = create_client(
            "invalid-access-key",
            "invalid-secret-key",
        )

        try:
            invalid_client.list_buckets()
        except ClientError as exc:
            status = exc.response["ResponseMetadata"][
                "HTTPStatusCode"
            ]

            if status not in (401, 403):
                raise

            print("[PASS] Invalid credentials rejected")
        else:
            raise RuntimeError(
                "Storage accepted invalid credentials"
            )

    except Exception as exc:
        print("[FAIL]", type(exc).__name__)
        return 1

    print("-" * 60)
    print("[SUCCESS] Object storage verification passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
