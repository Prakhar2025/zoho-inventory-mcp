"""Deploy (or update) the hardened console hosting stack and verify it live.

    .venv/Scripts/python infra/deploy.py [--region ap-south-1]

Security posture:
  - Reads Zoho credentials from local .env and writes them directly into an
    SSM Parameter Store SecureString (Standard tier, $0/month). Secrets never
    appear in CloudFormation parameters, template files, or Lambda env vars.
  - Deploy bucket is kept private with public access blocked and AES256 SSE.
  - Console S3 bucket is private behind CloudFront Origin Access Control (OAC).
  - DynamoDB atomic quota caps daily total and per-hashed-IP hourly calls.
  - Lambda ReservedConcurrentExecutions=2 and CloudWatch RetentionInDays=7.
  - Globally unique resource names include the AWS region for zero-downtime
    blue-green migrations across regions.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import urllib.request
from pathlib import Path

import boto3

INFRA_DIR = Path(__file__).resolve().parent
REPO_ROOT = INFRA_DIR.parent
STACK = "zohomcp-dev"
DEFAULT_REGION = os.environ.get("AWS_REGION", "ap-south-1")
SSM_PARAM_NAME = "/zohomcp/dev/zoho"
PLACEHOLDER_DOMAIN = "aws.amazon.com"

STATIC_FILES = {
    "index.html": "text/html; charset=utf-8",
    "console.css": "text/css; charset=utf-8",
    "console.js": "application/javascript; charset=utf-8",
}


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (REPO_ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            values[key.strip()] = val.strip()
    return values


def ensure_private_bucket(s3, name: str, region: str) -> None:
    try:
        s3.head_bucket(Bucket=name)
    except Exception:  # noqa: BLE001
        print(f"creating private bucket {name} in {region}")
        kwargs: dict = {"Bucket": name}
        if region != "us-east-1":
            kwargs["CreateBucketConfiguration"] = {"LocationConstraint": region}
        s3.create_bucket(**kwargs)
        s3.get_waiter("bucket_exists").wait(Bucket=name)
    s3.put_public_access_block(
        Bucket=name,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )


def upload_ssm_secrets(ssm, env: dict[str, str]) -> None:
    """Store read-only Zoho credentials in SSM Standard SecureString ($0/mo)."""
    payload = json.dumps(
        {
            "ZOHO_CLIENT_ID": env["ZOHO_CLIENT_ID"],
            "ZOHO_CLIENT_SECRET": env["ZOHO_CLIENT_SECRET"],
            "ZOHO_REFRESH_TOKEN": env["ZOHO_REFRESH_TOKEN"],
            "ZOHO_ORG_ID": env["ZOHO_ORG_ID"],
            "ZOHO_DC": env.get("ZOHO_DC", "in"),
        }
    )
    ssm.put_parameter(
        Name=SSM_PARAM_NAME,
        Value=payload,
        Type="SecureString",
        Tier="Standard",
        Overwrite=True,
        Description="Read-only Zoho Inventory OAuth config for zohomcp-dev",
    )
    print(f"SSM SecureString updated: {SSM_PARAM_NAME} (values not logged)")


def upload_static(s3, bucket: str) -> None:
    static_dir = REPO_ROOT / "console" / "static"
    for name, content_type in STATIC_FILES.items():
        s3.put_object(
            Bucket=bucket,
            Key=name,
            Body=(static_dir / name).read_bytes(),
            ContentType=content_type,
            CacheControl="no-cache",
        )
    print("console static uploaded to private S3 bucket")


def cfn_parameters(
    deploy_bucket: str,
    zip_key: str,
    api_domain: str,
    bedrock_model_id: str,
    quota_ip_salt: str,
) -> list[dict]:
    return [
        {"ParameterKey": "DeployBucketName", "ParameterValue": deploy_bucket},
        {"ParameterKey": "ZipObjectKey", "ParameterValue": zip_key},
        {"ParameterKey": "SsmParamName", "ParameterValue": SSM_PARAM_NAME},
        {"ParameterKey": "BedrockModelId", "ParameterValue": bedrock_model_id},
        {"ParameterKey": "QuotaIpSalt", "ParameterValue": quota_ip_salt},
        {"ParameterKey": "MaxDailyRequests", "ParameterValue": "40"},
        {"ParameterKey": "MaxIpHourlyRequests", "ParameterValue": "10"},
        {"ParameterKey": "ApiOriginDomain", "ParameterValue": api_domain},
    ]


def _stack_status(cfn) -> str | None:
    try:
        return cfn.describe_stacks(StackName=STACK)["Stacks"][0]["StackStatus"]
    except cfn.exceptions.ClientError:
        return None


def deploy_changeset(cfn, template_body: str, parameters: list[dict], *, created: bool) -> None:
    change_set_name = f"{STACK}-cs-{int(time.time())}"
    cfn.create_change_set(
        StackName=STACK,
        TemplateBody=template_body,
        Parameters=parameters,
        Capabilities=["CAPABILITY_NAMED_IAM"],
        ChangeSetType="CREATE" if created else "UPDATE",
        ChangeSetName=change_set_name,
    )
    cfn.get_waiter("change_set_create_complete").wait(
        ChangeSetName=change_set_name, StackName=STACK
    )
    cfn.execute_change_set(ChangeSetName=change_set_name, StackName=STACK)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=DEFAULT_REGION, help="AWS region (default: ap-south-1)")
    args = parser.parse_args()
    region = args.region

    env = load_env()
    for key in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN", "ZOHO_ORG_ID"):
        if not env.get(key):
            raise SystemExit(f"{key} missing in .env")

    account_id = boto3.client("sts", region_name=region).get_caller_identity()["Account"]
    s3 = boto3.client("s3", region_name=region)
    ssm = boto3.client("ssm", region_name=region)
    cfn = boto3.client("cloudformation", region_name=region)

    print(f"deploying {STACK} to region {region} ...")
    upload_ssm_secrets(ssm, env)

    zip_key = "lambda-bundle.zip"
    if str(INFRA_DIR) not in sys.path:
        sys.path.insert(0, str(INFRA_DIR))
    from build_lambda import build

    zip_path = build(fresh=False)
    deploy_bucket = f"zohomcp-dev-deploy-{account_id}-{region}"
    ensure_private_bucket(s3, deploy_bucket, region)
    s3.put_object(
        Bucket=deploy_bucket,
        Key=zip_key,
        Body=zip_path.read_bytes(),
        ServerSideEncryption="AES256",
    )
    print(f"bundle uploaded ({zip_path.stat().st_size / 1e6:.2f} MB) to {deploy_bucket}")

    bedrock_model_id = env.get("BEDROCK_MODEL_ID") or "global.amazon.nova-2-lite-v1:0"
    quota_ip_salt = secrets.token_hex(16)
    template_body = (INFRA_DIR / "template.yaml").read_text(encoding="utf-8")

    # Early-validation hook requires resolvable custom origin domains at creation.
    stack_exists = _stack_status(cfn) is not None
    if not stack_exists:
        print(f"phase 1: creating stack {STACK} in {region} ...")
        params = cfn_parameters(deploy_bucket, zip_key, PLACEHOLDER_DOMAIN, bedrock_model_id, quota_ip_salt)
        deploy_changeset(cfn, template_body, params, created=True)
        cfn.get_waiter("stack_create_complete").wait(StackName=STACK)
        print("stack created")
    else:
        print("stack exists; proceeding to phase 2 update")

    outputs = {
        o["OutputKey"]: o["OutputValue"]
        for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]
    }
    api_domain = outputs["ApiBaseUrl"].split("https://")[1].split("/")[0]

    print(f"phase 2: repointing CloudFront /api/* origin at {api_domain} ...")
    params = cfn_parameters(deploy_bucket, zip_key, api_domain, bedrock_model_id, quota_ip_salt)
    deploy_changeset(cfn, template_body, params, created=False)
    cfn.get_waiter("stack_update_complete").wait(StackName=STACK)
    outputs = {
        o["OutputKey"]: o["OutputValue"]
        for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]
    }

    # Ensure Lambda picks up updated zip bytes when the key name is reused.
    lam = boto3.client("lambda", region_name=region)
    lam.update_function_code(
        FunctionName="zohomcp-dev-backend",
        S3Bucket=deploy_bucket,
        S3Key=zip_key,
    )
    lam.get_waiter("function_updated").wait(FunctionName="zohomcp-dev-backend")
    print("lambda code updated")

    console_bucket = outputs["ConsoleBucketName"]
    upload_static(s3, console_bucket)

    rest_api_id = api_domain.split(".")[0]
    apigw = boto3.client("apigateway", region_name=region)
    apigw.create_deployment(restApiId=rest_api_id, stageName="dev")
    print("api gateway restaged")

    cf = boto3.client("cloudfront", region_name=region)
    cf.create_invalidation(
        DistributionId=outputs["DistributionId"],
        InvalidationBatch={
            "Paths": {"Quantity": 1, "Items": ["/*"]},
            "CallerReference": f"zohomcp-{int(time.time())}",
        },
    )

    public_url = outputs["PublicUrl"]
    for attempt in range(12):
        try:
            with urllib.request.urlopen(f"{public_url}/api/health", timeout=20) as resp:
                health = json.loads(resp.read().decode())
            print(f"health: {health}")
            break
        except Exception as exc:  # noqa: BLE001
            print(f"waiting for backend ({attempt + 1}/12): {exc}")
            time.sleep(10)
    else:
        print("health check did not pass yet; check CloudWatch logs for /aws/lambda/zohomcp-dev-backend")
        return 1

    print(f"\nLIVE ({region}): {public_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
