"""Delete the hosting stack, buckets, and SSM secret. Confirmation required.

    .venv/Scripts/python infra/teardown.py --yes [--region ap-south-1]
"""

from __future__ import annotations

import argparse
import os

import boto3

DEFAULT_REGION = os.environ.get("AWS_REGION", "ap-south-1")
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


def _bucket_candidates(account: str, region: str) -> list[str]:
    return [
        f"zohomcp-dev-console-{account}-{region}",
        f"zohomcp-dev-deploy-{account}-{region}",
        # Legacy unsuffixed bucket names used by the initial us-east-1 deploy.
        f"zohomcp-dev-console-{account}",
        f"zohomcp-dev-deploy-{account}",
    ]


def _delete_bucket_if_in_region(s3, bucket: str, region: str) -> None:
    try:
        s3.head_bucket(Bucket=bucket)
    except Exception:  # noqa: BLE001
        return
    try:
        loc = s3.get_bucket_location(Bucket=bucket).get("LocationConstraint") or "us-east-1"
    except Exception:  # noqa: BLE001
        return
    if loc != region:
        return
    empty_bucket(s3, bucket)
    s3.delete_bucket(Bucket=bucket)
    print(f"deleted bucket {bucket} ({region})")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="skip confirmation")
    parser.add_argument("--region", default=DEFAULT_REGION, help="AWS region (default: ap-south-1)")
    args = parser.parse_args()
    if not args.yes:
        raise SystemExit("This deletes the stack, buckets, and SSM parameter. Re-run with --yes to confirm.")

    region = args.region
    account = boto3.client("sts", region_name=region).get_caller_identity()["Account"]
    cfn = boto3.client("cloudformation", region_name=region)
    s3 = boto3.client("s3", region_name=region)
    ssm = boto3.client("ssm", region_name=region)

    # Empty the stack's console bucket first so CloudFormation can delete it cleanly.
    try:
        outputs = {
            o["OutputKey"]: o["OutputValue"]
            for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0].get("Outputs", [])
        }
        console_bucket = outputs.get("ConsoleBucketName")
        if console_bucket:
            empty_bucket(s3, console_bucket)
    except Exception:  # noqa: BLE001
        print(f"no existing console bucket output found for {STACK} in {region}")

    try:
        cfn.delete_stack(StackName=STACK)
        print(f"deleting stack {STACK} in {region} ...")
        cfn.get_waiter("stack_delete_complete").wait(StackName=STACK)
    except cfn.exceptions.ClientError as exc:
        if "does not exist" in str(exc):
            print(f"stack already gone in {region}")
        else:
            raise

    for bucket in _bucket_candidates(account, region):
        _delete_bucket_if_in_region(s3, bucket, region)

    try:
        ssm.delete_parameter(Name=SSM_PARAM_NAME)
        print(f"deleted SSM parameter {SSM_PARAM_NAME} ({region})")
    except ssm.exceptions.ParameterNotFound:
        print(f"SSM parameter {SSM_PARAM_NAME} already gone in {region}")

    print(f"teardown complete ({region})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
