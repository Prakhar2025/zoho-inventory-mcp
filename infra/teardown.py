"""Delete the hosting stack, buckets, and SSM secret. Confirmation required.

    .venv/Scripts/python infra/teardown.py --yes
"""

from __future__ import annotations

import argparse

import boto3

REGION = "us-east-1"
STACK = "zohomcp-dev"
SSM_PARAM_NAME = "/zohomcp/dev/zoho"


def empty_bucket(s3, bucket: str) -> None:
    paginator = s3.get_paginator("list_object_versions")
    for page in paginator.paginate(Bucket=bucket):
        objects = [
            {"Key": o["Key"], "VersionId": o["VersionId"]}
            for section in ("Versions", "DeleteMarkers")
            for o in page.get(section, [])
        ]
        for chunk_start in range(0, len(objects), 1000):
            s3.delete_objects(
                Bucket=bucket, Delete={"Objects": objects[chunk_start : chunk_start + 1000]}
            )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true", help="skip confirmation")
    args = parser.parse_args()
    if not args.yes:
        raise SystemExit("This deletes the stack, buckets, and SSM parameter. Re-run with --yes to confirm.")

    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    owned_buckets = [f"zohomcp-dev-console-{account}", f"zohomcp-dev-deploy-{account}"]

    cfn = boto3.client("cloudformation", region_name=REGION)
    s3 = boto3.client("s3", region_name=REGION)
    ssm = boto3.client("ssm", region_name=REGION)

    # Empty the console bucket first so CloudFormation can delete it cleanly.
    try:
        s3.head_bucket(Bucket=owned_buckets[0])
        empty_bucket(s3, owned_buckets[0])
    except Exception:  # noqa: BLE001
        print(f"console bucket {owned_buckets[0]} not present before delete")

    try:
        cfn.delete_stack(StackName=STACK)
        print(f"deleting stack {STACK} ...")
        cfn.get_waiter("stack_delete_complete").wait(StackName=STACK)
    except cfn.exceptions.ClientError as exc:
        if "does not exist" in str(exc):
            print("stack already gone")
        else:
            raise

    for bucket in owned_buckets:
        try:
            s3.head_bucket(Bucket=bucket)
            empty_bucket(s3, bucket)
            s3.delete_bucket(Bucket=bucket)
            print(f"deleted bucket {bucket}")
        except Exception:  # noqa: BLE001
            print(f"bucket {bucket} already gone")

    try:
        ssm.delete_parameter(Name=SSM_PARAM_NAME)
        print(f"deleted SSM parameter {SSM_PARAM_NAME}")
    except ssm.exceptions.ParameterNotFound:
        print(f"SSM parameter {SSM_PARAM_NAME} already gone")

    print("teardown complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
