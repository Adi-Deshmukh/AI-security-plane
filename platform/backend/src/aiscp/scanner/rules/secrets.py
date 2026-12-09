"""Section 2 secret and credential pattern rules (each defines named group `secret`)."""

from __future__ import annotations

from aiscp.scanner.rules._build import rule
from aiscp.scanner.types import Rule, RuleCategory

_CLOUDS = (
    ("aws", "AWS"),
    ("gcp", "GCP"),
    ("azure", "Azure"),
    ("aliyun", "Alibaba Cloud"),
    ("oci", "OCI"),
    ("digitalocean", "DigitalOcean"),
    ("linode", "Linode"),
    ("heroku", "Heroku"),
    ("vercel", "Vercel"),
    ("netlify", "Netlify"),
)

_DBS = (
    ("mysql", "MySQL"),
    ("postgres", "PostgreSQL"),
    ("sqlite", "SQLite"),
    ("oracle", "Oracle"),
    ("sqlserver", "SQL Server"),
    ("mongodb", "MongoDB"),
    ("cassandra", "Cassandra"),
    ("redis", "Redis"),
    ("memcached", "Memcached"),
    ("neo4j", "Neo4j"),
    ("dynamodb", "DynamoDB"),
    ("couchbase", "Couchbase"),
)


def _wb(word: str) -> str:
    return f"{word[0]}(?<=\\b{word[0]}){word[1:]}"


def _build_secret_rules() -> tuple[Rule, ...]:
    rules: list[Rule] = [
        rule(
            id="SEC-AWS-KEY",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded AWS access key ID",
            severity="critical",
            patterns=(
                r"(?P<secret>A(?<=\bA)(?:3T[A-Z0-9]|KIA|GPA|IDA|ROA|IPA|NPA|NVA|SIA)[A-Z0-9]{16})\b",
            ),
            extensions=("*",),
            description="Pattern may indicate a hardcoded AWS access key ID.",
            remediation="Move AWS credentials to IAM roles, KMS, or environment variables.",
            examples=('aws_key = "AKIACANARYTEST000001"',),
            counter_examples=(
                'aws_key = "akiacanarytest000001"',
                'aws_key = os.environ["AWS_ACCESS_KEY_ID"]',
            ),
        ),
        rule(
            id="SEC-AWS-SECRET",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded AWS secret access key",
            severity="critical",
            patterns=(
                r"a(?<=\ba)ws_secret_access_key\b\s*[:=]\s*[\"'](?P<secret>[A-Za-z0-9/+=]{40})[\"']",
            ),
            extensions=("*",),
            description="Pattern may indicate a hardcoded AWS secret access key.",
            remediation="Store AWS secrets in AWS Secrets Manager or environment injection.",
            examples=('aws_secret_access_key = "' + "A" * 40 + '"',),
            counter_examples=('aws_secret_access_key = os.getenv("AWS_SECRET_ACCESS_KEY")',),
            ignore_case=True,
        ),
        rule(
            id="SEC-GCP-KEY",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded GCP API key",
            severity="critical",
            patterns=(r"(?P<secret>A(?<=\bA)Iza[0-9A-Za-z\-_]{35})\b",),
            extensions=("*",),
            description="Pattern may indicate a hardcoded Google Cloud API key.",
            remediation="Rotate and manage keys through Secret Manager.",
            examples=('gcp_key = "AIzaCanaryKey00000000000000000000000000"',),
            counter_examples=('gcp_key = "aiza00000000000000000000000000000000000"',),
        ),
        rule(
            id="SEC-AZURE-KEY",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded JWT or bearer token",
            severity="critical",
            patterns=(
                r"(?P<secret>e(?<=\be)yJ[A-Za-z0-9_-]{10,512}\."
                r"[A-Za-z0-9_-]{10,512}\.[A-Za-z0-9_-]{10,512})\b",
            ),
            extensions=("*",),
            description="Pattern may indicate an embedded signed JWT token.",
            remediation="Issue tokens at runtime and never commit bearer credentials.",
            examples=(
                'token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.CANARYSIGNATURESAMPLE"',
            ),
            counter_examples=('token = request.headers["Authorization"]',),
        ),
        rule(
            id="SEC-STRIPE-KEY",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded Stripe API key",
            severity="critical",
            patterns=(
                r"(?P<secret>s(?<=\bs)k_(?:test|live)_[0-9A-Za-z]{24,99})\b",
                r"(?P<secret>r(?<=\br)k_(?:test|live)_[0-9A-Za-z]{24,99})\b",
            ),
            extensions=("*",),
            description="Pattern may indicate a hardcoded Stripe secret or restricted key.",
            remediation="Load Stripe keys from environment configuration or secrets vault.",
            examples=('stripe_key = "sk_live_' + "0" * 24 + '"',),
            counter_examples=('stripe_key = "SK_LIVE_000000000000000000000000"',),
        ),
        rule(
            id="SEC-TWILIO-KEY",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded Twilio API key",
            severity="critical",
            patterns=(r"(?P<secret>S(?<=\bS)K[0-9a-fA-F]{32})\b",),
            extensions=("*",),
            description="Pattern may indicate a hardcoded Twilio API key SID.",
            remediation="Store Twilio credentials outside version control.",
            examples=('twilio_sid = "SK' + "0123456789abcdef" * 2 + '"',),
            counter_examples=('twilio_sid = "sk0123456789abcdef0123456789abcdef"',),
        ),
        rule(
            id="SEC-SENDGRID-KEY",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded SendGrid API key",
            severity="critical",
            patterns=(r"(?P<secret>S(?<=\bS)G\.[0-9A-Za-z_-]{22}\.[0-9A-Za-z_-]{43})\b",),
            extensions=("*",),
            description="Pattern may indicate a hardcoded SendGrid API key.",
            remediation="Revoke and inject SendGrid keys at deployment time.",
            examples=('sendgrid_key = "SG.' + "a" * 22 + "." + "b" * 43 + '"',),
            counter_examples=('sendgrid_key = os.environ["SENDGRID_API_KEY"]',),
        ),
        rule(
            id="SEC-SLACK-TOKEN",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded Slack token",
            severity="critical",
            patterns=(r"(?P<secret>x(?<=\bx)ox[baprs]-[0-9A-Za-z-]{10,64})\b",),
            extensions=("*",),
            description="Pattern may indicate a hardcoded Slack workspace token.",
            remediation="Revoke the token and load Slack credentials via secret storage.",
            examples=(
                'slack_token = "xoxb-'
                + "0" * 10
                + "-"
                + "0" * 10
                + "-canarytoken1234\"",
            ),
            counter_examples=('slack_token = "XOXB-0000000000-0000000000-canary"',),
        ),
        rule(
            id="SEC-GITHUB-TOKEN",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded GitHub token",
            severity="critical",
            patterns=(
                r"(?P<secret>g(?<=\bg)(?:hp|ho|hu|hs|hr)_[0-9A-Za-z]{36})\b",
                r"(?P<secret>g(?<=\bg)ithub_pat_[0-9A-Za-z_]{22,82})\b",
            ),
            extensions=("*",),
            description="Pattern may indicate a hardcoded GitHub personal or app token.",
            remediation="Revoke the token and inject credentials via runtime secrets.",
            examples=('gh_token = "ghp_' + "A" * 36 + '"',),
            counter_examples=('gh_token = "GHP_' + "A" * 36 + '"',),
        ),
        rule(
            id="SEC-PASSWORD",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded password literal",
            severity="high",
            patterns=(
                r"p(?<=\bp)(?:assword|asswd|wd)\b\s*[:=]\s*[\"'](?P<secret>[^\"'\s]{1,200})[\"']",
            ),
            extensions=("*",),
            description="Assigning a string literal to a password field may expose a credential.",
            remediation="Read passwords from environment variables or a secret store.",
            examples=('password = "canary-password-value"',),
            counter_examples=('password = os.environ["DB_PASSWORD"]', 'password = ""'),
            ignore_case=True,
        ),
        rule(
            id="SEC-CONN-STR",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Database URL with embedded password",
            severity="high",
            patterns=(
                r"(?:mysql|postgresql|postgres|mongodb|redis)://[a-zA-Z0-9_.-]{1,64}:(?P<secret>[^@\s\"']{1,128})@",
            ),
            extensions=("*",),
            description="Database URI containing inline credentials may expose DB access.",
            remediation="Load database connection URIs from secret configuration.",
            examples=('db_url = "postgresql://appuser:CanaryPass123@db.internal:5432/app"',),
            counter_examples=('db_url = os.environ["DATABASE_URL"]',),
            ignore_case=True,
        ),
        rule(
            id="SEC-PRIVATE-KEY",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Embedded PEM private key header",
            severity="critical",
            patterns=(
                r"(?P<secret>-----BEGIN (?:(?:RSA|DSA|EC|OPENSSH|PGP)\s+)?PRIVATE KEY-----)",
            ),
            extensions=("*",),
            description="PEM private key marker may indicate committed cryptographic keys.",
            remediation="Remove private keys from source and manage them in KMS or HSM.",
            examples=('pem = "-----BEGIN RSA PRIVATE KEY-----"',),
            counter_examples=('pem = "-----BEGIN PUBLIC KEY-----"',),
        ),
        rule(
            id="SEC-JWT-SECRET",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded JWT signing secret",
            severity="critical",
            patterns=(r"j(?<=\bj)wt_secret\b\s*[:=]\s*[\"'](?P<secret>[^\"'\s]{1,200})[\"']",),
            extensions=("*",),
            description="Assigning a string literal to jwt_secret may expose signing material.",
            remediation="Inject JWT signing secrets from a secret manager.",
            examples=('jwt_secret = "canary-jwt-signing-secret"',),
            counter_examples=("jwt_secret = settings.jwt_secret.get_secret_value()",),
            ignore_case=True,
        ),
        rule(
            id="SEC-BASIC-AUTH",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded HTTP Basic authorization header",
            severity="high",
            patterns=(r"Authorization:\s*Basic\s+(?P<secret>[A-Za-z0-9+/=]{4,256})",),
            extensions=("*",),
            description="Hardcoded HTTP Basic authorization header may expose encoded secrets.",
            remediation="Compute authorization headers dynamically from secret storage.",
            examples=('header = "Authorization: Basic YWRtaW46Y2FuYXJ5cGFzcw=="',),
            counter_examples=('header = f"Authorization: Basic {encoded_creds}"',),
            ignore_case=True,
        ),
        rule(
            id="SEC-API-KEY-GEN",
            cwe="798",
            category=RuleCategory.SECRETS,
            name="Hardcoded generic API key literal",
            severity="high",
            patterns=(r"a(?<=\ba)pi_key\b\s*[:=]\s*[\"'](?P<secret>[a-zA-Z0-9\-_]{16,200})[\"']",),
            extensions=("*",),
            description="Assigning a long literal to api_key may expose an API credential.",
            remediation="Provide API keys via environment configuration or secrets management.",
            examples=('api_key = "canary_generic_api_key_123456"',),
            counter_examples=('api_key = os.environ.get("API_KEY")',),
            ignore_case=True,
        ),
    ]

    for slug, display in _CLOUDS:
        pref = _wb(slug)
        rules.append(
            rule(
                id=f"SEC-{slug.upper()}-HARDCODED",
                cwe="798",
                category=RuleCategory.SECRETS,
                name=f"Hardcoded {display} credential",
                severity="high",
                patterns=(
                    rf"{pref}_(?:key|secret|token)\b\s*[:=]\s*[\"'](?P<secret>[a-zA-Z0-9_\-]{{8,200}})[\"']",
                ),
                extensions=("*",),
                description=f"Hardcoded literal in a {display} key/token field may expose access.",
                remediation=f"Load {display} credentials from a secrets manager.",
                examples=(f'{slug}_token = "canary_{slug}_token_value"',),
                counter_examples=(f'{slug}_token = os.environ["{slug.upper()}_TOKEN"]',),
                ignore_case=True,
            )
        )

    for slug, display in _DBS:
        pref = _wb(slug)
        rules.append(
            rule(
                id=f"SEC-{slug.upper()}-CREDS",
                cwe="798",
                category=RuleCategory.SECRETS,
                name=f"Hardcoded {display} credential",
                severity="high",
                patterns=(
                    rf"{pref}_[a-z0-9_]{{0,24}}(?:password|pwd|secret)\b\s*[:=]\s*[\"'](?P<secret>[^\"'\s]{{1,200}})[\"']",
                ),
                extensions=("*",),
                description=f"Hardcoded {display} password variable may expose DB credentials.",
                remediation=f"Store {display} credentials outside version control.",
                examples=(f'{slug}_password = "canary_db_password"',),
                counter_examples=(f'{slug}_password = os.environ["DB_PASSWORD"]',),
                ignore_case=True,
            )
        )

    return tuple(rules)


RULES: tuple[Rule, ...] = _build_secret_rules()
