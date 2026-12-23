import secrets
import subprocess
import sys
import time
from pathlib import Path

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
CONFIG = dotenv_values(ROOT / ".env")

ENDPOINT_URL = CONFIG.get("S3_ENDPOINT_URL", "http://127.0.0.1:8333")
ACCESS_KEY = CONFIG.get("S3_ACCESS_KEY", "worksphere")
SECRET_KEY = CONFIG.get("S3_SECRET_KEY", "")
REGION = CONFIG.get("S3_REGION", "us-east-1")
BUCKET = CONFIG.get("S3_BUCKET", "worksphere-documents")

TEST_KEY = f"_persistence_check/test-{secrets.token_hex(6)}.txt"
TEST_PAYLOAD = f"worksphere-persistence-check:{secrets.token_hex(16)}".encode("utf-8")


def get_s3_client():
    return boto3.client(
        "s3",
        endpoint_url=ENDPOINT_URL,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
        region_name=REGION,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def wait_for_s3(client, timeout_seconds=45):
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            client.list_buckets()
            return
        except Exception:
            time.sleep(1.5)
    raise RuntimeError("SeaweedFS S3 endpoint did not recover in time")


def main() -> int:
    print("=" * 60)
    print("WORKSPHERE AI - SEAWEEDFS PERSISTENCE VERIFICATION")
    print("=" * 60)

    client = get_s3_client()
    created_bucket = False

    try:
        # 1. Ensure bucket exists
        try:
            client.head_bucket(Bucket=BUCKET)
            print(f"[PASS] Existing bucket found: {BUCKET}")
        except ClientError:
            client.create_bucket(Bucket=BUCKET)
            created_bucket = True
            print(f"[PASS] Created temporary bucket: {BUCKET}")

        # 2. Upload test object
        client.put_object(Bucket=BUCKET, Key=TEST_KEY, Body=TEST_PAYLOAD)
        print(f"[PASS] Uploaded test object: {TEST_KEY}")

        # 3. Restart SeaweedFS container
        print("[INFO] Restarting worksphere-seaweedfs container...")
        subprocess.run(
            ["docker", "compose", "restart", "seaweedfs"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        wait_for_s3(client)
        print("[PASS] SeaweedFS restarted and S3 endpoint recovered")

        # 4. Read back and compare bytes
        response = client.get_object(Bucket=BUCKET, Key=TEST_KEY)
        retrieved = response["Body"].read()

        if retrieved != TEST_PAYLOAD:
            raise RuntimeError("Retrieved object content does not match uploaded payload")
        print("[PASS] Object persisted across container restart (bytes matched)")

        return 0

    except Exception as exc:
        print(f"[FAIL] Persistence verification failed: {exc}")
        return 1

    finally:
        # 5. Cleanup
        try:
            client.delete_object(Bucket=BUCKET, Key=TEST_KEY)
            print("[PASS] Cleaned up test object")
            if created_bucket:
                client.delete_bucket(Bucket=BUCKET)
                print(f"[PASS] Removed temporary bucket: {BUCKET}")
        except Exception as cleanup_exc:
            print(f"[WARN] Cleanup issue: {cleanup_exc}")

        print("-" * 60)


if __name__ == "__main__":
    sys.exit(main())
