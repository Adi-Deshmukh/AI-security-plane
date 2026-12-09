# Phase 03 Plan 04: Built-in Pattern Ruleset & ReDoS Latency Harness Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`platform\scripts\backend-gates.ps1`: ruff, ruff format, mypy strict, alembic check, 1,084 passed pytest suite including 383 ruleset & ReDoS tests)

## What Was Built

1. **Typed Rule Builder & Ruleset Modules (`platform/backend/src/aiscp/scanner/rules/`)**
   - `_build.py`: `rule(...)` validating rule IDs (`^[A-Z0-9]+(?:-[A-Z0-9]+)+$`), normalized `CWE-` identifiers, `SeverityName`, `.ext`/`*` extensions, mandatory `examples` and `counter_examples`, and `ignore_case` flag handling.
   - Split across 5 focused modules: `injection.py` (Section 1 + 12 DB interpolated query rules), `secrets.py` (Section 2 + 10 cloud + 12 DB credential rules, every pattern defining named group `(?P<secret>...)`), `crypto_auth.py` (Sections 3–5 + 5 weak hash rules), `web_api.py` (Sections 6, 10, 11, 12), and `platform_misc.py` (Sections 7, 8, 9, 13, 14 + 8 framework debug + 5 memory safety rules).
   - `__init__.py`: Exports `ALL_RULES` (123 rules), `default_ruleset()`, `RULESET_VERSION = "2026.12.1"`, and `RULESET_HASH = ruleset_hash(ALL_RULES)`.

2. **Prefix-Anchored Optimization & ReDoS Latency Verification**
   - Preserved Python `_sre` C `FAST_SEARCH` optimization across patterns by placing lookbehind word-boundary assertions after the first literal character (`x(?<=\bx)`) and moving inline `(?i:...)` modifiers into `re.IGNORECASE` only where language syntax is case-insensitive.
   - Verified in `tests/unit/scanner/test_ruleset.py` (strict `-W error::DeprecationWarning -W error::FutureWarning`) that every rule matches every example, rejects every counter-example, and masks only `(?P<secret>...)` on secret rules.
   - Verified in `tests/unit/scanner/test_ruleset_latency.py` that every pattern completes in `< 100 ms` across 9 adversarial `MAX_LINE_CHARS` inputs and full 2,000-line adversarial files complete well within `DEFAULT_FILE_BUDGET_SECONDS`.

## Reference Rule Review Table (Keep / Narrow / Drop)

All 126 rules from `reference/Pre-Prod-Orchestrator/scanner/rules.py` were audited:

| Rule ID(s) | Decision | Reason |
|------------|----------|--------|
| `INJ-SQL-PY`, `INJ-SQL-JAVA`, `INJ-SQL-PHP`, `INJ-CMD-PY`, `INJ-CMD-JS`, `INJ-EVAL-JS`, `INJ-XPATH`, `INJ-GRAPHQL`, `INJ-ELASTIC`, `INJ-*-INJ` (12 rules) | **Narrow** | Bounded `.*?` quantifiers to `{0,80}`/`{0,160}` to eliminate ReDoS backtracking; anchored DB identifiers with `_wb_prefix` + explicit `execute`/`query`/`run` SQL string interpolation |
| `INJ-SQL-JS` | **Narrow** | Removed misfiring `query\s*\(\s*query\b` pattern (`db.query(query)` counter-example); bounded template/concatenation spans |
| `INJ-EVAL-PY` | **Narrow** | Required non-empty first argument (`\s*[^)\s]`) so `model.eval()` does not misfire; word boundary prevents `ast.literal_eval(` false positive |
| `INJ-CRLF` | **Narrow** | Matched literal `\r\n` escape sequences on single lines (matching `splitlines()` input) and bounded header args |
| `INJ-EVAL-PHP`, `INJ-NOSQL-JS`, `INJ-LDAP`, `INJ-XSS-REACT`, `INJ-TPL-JINJA` | **Keep** | Single-line syntax patterns match accurately with `may indicate` wording |
| `SEC-AWS-KEY`, `SEC-GCP-KEY`, `SEC-STRIPE-KEY`, `SEC-TWILIO-KEY`, `SEC-SENDGRID-KEY`, `SEC-SLACK-TOKEN`, `SEC-GITHUB-TOKEN` | **Narrow** | Disabled global `re.IGNORECASE` (preventing lowercase key misfires), added `github_pat_` to `SEC-GITHUB-TOKEN`, wrapped keys in `(?P<secret>...)`, fixed GCP `\-_` escape |
| `SEC-AWS-SECRET`, `SEC-AZURE-KEY`, `SEC-PASSWORD`, `SEC-CONN-STR`, `SEC-PRIVATE-KEY`, `SEC-JWT-SECRET`, `SEC-BASIC-AUTH`, `SEC-API-KEY-GEN`, `SEC-*-HARDCODED` (10), `SEC-*-CREDS` (12) | **Narrow** | Wrapped secret value only inside `(?P<secret>...)` so variable names remain intact in redacted evidence; moved `(?i)` flags safely to avoid Python 3.14 global-flag warnings; bounded `.*?` between DB name and credential key |
| `CRY-STATIC-IV` | **Narrow** | Changed multi-line `\n` pattern to single-line literal IV assignment (`iv = "..."`) so `PatternRuleEngine` evaluates it per line |
| `CRY-WEAK-PASS-HASH`, `CRY-WEAK-{MD2,MD4,RIPEMD160,WHIRLPOOL,SHA224}` | **Narrow** | Added word-boundary assertion (`x(?<=\bx)`) so identifier substrings do not misfire |
| `CRY-MD5`, `CRY-SHA1`, `CRY-ECB`, `CRY-INSECURE-RAND`, `CRY-INSECURE-RAND-JS`, `CRY-DISABLED-TLS`, `CRY-DES`, `CRY-RC4`, `CRY-PYCRYPTO` | **Keep** | Fast literal prefixes + clear remediation |
| `AUT-JWT-UNVERIFIED`, `AUT-PASS-URL`, `AUT-BASIC-AUTH-PLAIN`, `AUT-OAUTH-STATE` | **Narrow** | Replaced unbounded `.*?` / `.*` negative lookaheads with bounded character classes to guarantee linear scan time |
| `AUT-JWT-NONE`, `AUT-INSECURE-COOKIE`, `AUT-HTTPONLY-COOKIE`, `AUT-SESSION-FIXATION`, `AUT-NO-CSRF`, `AUT-WEAK-JWT-SECRET` | **Keep** | Clear single-line auth misconfiguration indicators |
| `ACC-PATH-TRAVERSAL-PY`, `ACC-PATH-TRAVERSAL-JS`, `ACC-CORS-WILDCARD`, `ACC-PRIV-ESC` | **Narrow** | Bounded `.*?` and tightened `Access-Control-Allow-Origin` key syntax (`[\"'\]]{0,2}`) |
| `ACC-IDOR`, `ACC-MASS-ASSIGN-JS`, `ACC-MASS-ASSIGN-RB`, `ACC-OPEN-REDIRECT`, `ACC-DIR-LISTING` | **Keep** | Preserved reference patterns with concrete examples |
| `NET-YAML`, `NET-ZIP-SLIP`, `NET-REDOS` | **Narrow** | Bounded `.*?` in YAML/ZipFile calls; replaced nested quantifier inside `NET-REDOS` (`(...+\+)+\+`) with safe non-backtracking match `\)+\` |
| `NET-PICKLE`, `NET-JAVA-DESERIALIZATION`, `NET-SSRF-PY`, `NET-SSRF-JS`, `NET-XXE`, `NET-XXE-JAVA`, `NET-UPLOAD` | **Keep** | Reliable single-line sink indicators |
| `BUS-RACE-COND` | **Drop** | Multi-line TOCTOU (`if not os.path.exists(...):\n open(...)`) cannot be matched reliably by a single-line regex engine |
| `BUS-RATE-LIMIT`, `BUS-INT-TRUNC`, `BUS-TIMEZONE`, `BUS-MASS-OP` | **Keep** | Preserved with word boundaries on `datetime.now()` and casts |
| `CLI-PROTO-POLLUTION` | **Narrow** | Narrowed from `a[b] = c` (which matched normal array indexing) to prototype-pollution keys (`__proto__`, `constructor`, or `req.body/query/params`) |
| `CLI-DOM-CLOBBERING` | **Drop** | Matching every `document.getElementById(` cannot distinguish safe DOM queries from DOM clobbering on a single line |
| `CLI-POSTMESSAGE`, `CLI-EVAL-EVENT`, `CLI-REACT-HREF` | **Narrow** | Bounded `window.addEventListener('message', ...)` lookahead and attribute lengths |
| `CLI-OPEN-WS`, `CLI-LOCALSTORAGE-TOKEN` | **Keep** | Precise single-line indicators |
| `API-GQL-INTROSPECTION`, `API-PAGINATION`, `API-EXCESS-DATA`, `API-SIZE-LIMIT`, `API-BOLA` | **Keep** | Preserved with bounded identifiers and JS boolean parity |
| `MEM-USE-AFTER-FREE`, `MEM-BUFFER-OVERFLOW`, `MEM-FORMAT-STRING`, `MEM-NULL-DEREF`, `MEM-INT-OVERFLOW`, `MEM-RUST-UNSAFE`, `MEM-BCOPY`, `MEM-ALLOCA`, `MEM-UNSAFE-*` (5) | **Narrow** | Added word-boundary assertions and bounded same-line dereference scan in `MEM-USE-AFTER-FREE` |
| `CFG-DOCKER-ROOT`, `CFG-UNPINNED-DEPS`, `CFG-DEBUG-JS`, `CFG-CICD-INJECTION`, `CFG-*-DEBUG` (8) | **Narrow** | Normalized filename patterns (`Dockerfile`, `requirements.txt`) onto `.txt`/`.in`/`*` extensions per `03-04` contract; bounded `.*?` |
| `CFG-DEBUG-PY`, `CFG-TERRAFORM-OPEN`, `CFG-K8S-PRIVILEGED`, `CFG-TRACE-METHOD`, `CFG-K8S-ROOT` | **Keep** | Clear infra/config pattern indicators |
| `INF-VERBOSE-ERR-PY` | **Drop** | Multi-line `except Exception as e:\n return str(e)` cannot match cleanly in a single-line scanner without high false positives |
| `INF-SERVER-VERSION`, `INF-GIT-EXPOSURE`, `INF-HARDCODED-IP`, `INF-TODO-SECRET`, `INF-SOURCE-MAPS`, `INF-PRINT-DATA`, `INF-VERBOSE-ERR-JS` | **Narrow** | Mapped extensionless names onto `.conf`/`.ini` and added word boundaries around RFC1918 IP octets and `print(` |
| `LOG-MISSING-AUDIT` | **Drop** | Flagging every `def delete_user` cannot determine whether auditing occurs inside the function body |
| `LOG-SENSITIVE`, `LOG-DEBUG-PROD`, `LOG-FORGING`, `LOG-TRACE` | **Keep / Narrow** | Bounded `logger.*` argument spans (`{0,120}`) |
| `FS-WORLD-WRITABLE`, `FS-TEMP-RACE`, `FS-SYMLINK`, `FS-UNSAFE-PERMS`, `FS-HARDCODED-PATH` | **Keep / Narrow** | Word boundaries and `.py`/`.sh`/`*` extensions |
