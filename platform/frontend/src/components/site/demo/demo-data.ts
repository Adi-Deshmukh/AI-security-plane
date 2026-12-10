/**
 * Static demonstration data for the marketing walkthrough.
 * Clearly fictional example code and results — this module is never wired
 * to any API, repository, or scan. It mirrors the real workflow (pattern
 * detection, grounded analysis, single-file proposal, deterministic
 * validation, human review, pull request) without claiming to be a live scan.
 */

export type DemoSeverity = "high" | "medium" | "low";
export type Verdict = "PASSED" | "FAILED" | "NOT_APPLICABLE";

export interface DiffLine {
  type: "add" | "del" | "ctx";
  text: string;
}

export interface DemoCheck {
  label: string;
  verdict: Verdict;
  detail: string;
}

export interface DemoFinding {
  id: string;
  severity: DemoSeverity;
  severityLabel: string;
  title: string;
  cwe: string;
  /** 1-based line in the file's lines array */
  line: number;
  summary: string;
  proposal: {
    explanation: string;
    diffLines: DiffLine[];
    proposedLines: string[];
    checks: DemoCheck[];
    prTitle: string;
    branch: string;
  };
}

export interface DemoFile {
  id: string;
  folder: string;
  label: string;
  path: string;
  lines: string[];
  findings: DemoFinding[];
}

export const DEMO_FILES: DemoFile[] = [
  {
    id: "authentication",
    folder: "src/auth",
    label: "authentication.py",
    path: "src/auth/authentication.py",
    lines: [
      "import hashlib",
      "",
      "from src.database.connection import get_connection",
      "",
      "",
      "def authenticate_user(username: str, password: str):",
      "    conn = get_connection()",
      "    cursor = conn.cursor()",
      "",
      "    query = (",
      '        "SELECT id, password_hash FROM users "',
      `        f"WHERE username = '{username}'"`,
      "    )",
      "    cursor.execute(query)",
      "    row = cursor.fetchone()",
      "    if row is None:",
      "        return None",
      "    return verify_password(password, row[1])",
    ],
    findings: [
      {
        id: "f-sql-injection",
        severity: "high",
        severityLabel: "High",
        title: "SQL injection in login query",
        cwe: "CWE-89",
        line: 12,
        summary:
          "User input is interpolated into the SQL string, so a crafted username can change the meaning of the query. The evidence line is stored with the finding for review.",
        proposal: {
          explanation:
            "Bind the username as a query parameter instead of interpolating it into the SQL string.",
          diffLines: [
            { type: "del", text: "    query = (" },
            { type: "del", text: '        "SELECT id, password_hash FROM users "' },
            { type: "del", text: `        f"WHERE username = '{username}'"` },
            { type: "del", text: "    )" },
            { type: "del", text: "    cursor.execute(query)" },
            { type: "add", text: "    cursor.execute(" },
            {
              type: "add",
              text: '        "SELECT id, password_hash FROM users WHERE username = %s",',
            },
            { type: "add", text: "        (username,)," },
            { type: "add", text: "    )" },
            { type: "ctx", text: "    row = cursor.fetchone()" },
          ],
          proposedLines: [
            "    cursor.execute(",
            '        "SELECT id, password_hash FROM users WHERE username = %s",',
            "        (username,),",
            "    )",
          ],
          checks: [
            {
              label: "Scope guard",
              verdict: "PASSED",
              detail: "Single file, bounded replacement, in bounds",
            },
            {
              label: "Static re-scan",
              verdict: "PASSED",
              detail: "No pattern hits remain in the patched content",
            },
            {
              label: "Test execution",
              verdict: "NOT_APPLICABLE",
              detail: "No tests were run by this check — not reported as a pass",
            },
          ],
          prTitle: "Fix SQL injection in login query",
          branch: "aiscp/fix-3f8a1c2e-a1",
        },
      },
    ],
  },
  {
    id: "permissions",
    folder: "src/auth",
    label: "permissions.py",
    path: "src/auth/permissions.py",
    lines: [
      "from functools import wraps",
      "",
      "from src.auth.authentication import get_current_user",
      "",
      "",
      "def require_admin(handler):",
      "    @wraps(handler)",
      "    def wrapper(request, *args, **kwargs):",
      "        result = handler(request, *args, **kwargs)",
      "        user = get_current_user(request)",
      '        if user["role"] != "admin":',
      '            raise PermissionError("Admins only")',
      "        return result",
      "",
      "    return wrapper",
    ],
    findings: [
      {
        id: "f-authz-order",
        severity: "medium",
        severityLabel: "Medium",
        title: "Authorization checked after privileged handler runs",
        cwe: "CWE-862",
        line: 9,
        summary:
          "The wrapped handler executes before the caller's role is checked, so privileged work happens even for unauthorized callers. The check needs to move first.",
        proposal: {
          explanation:
            "Check the caller's role before invoking the privileged handler, and only then run it.",
          diffLines: [
            { type: "del", text: "        result = handler(request, *args, **kwargs)" },
            { type: "ctx", text: "        user = get_current_user(request)" },
            { type: "ctx", text: '        if user["role"] != "admin":' },
            { type: "ctx", text: '            raise PermissionError("Admins only")' },
            { type: "add", text: "        result = handler(request, *args, **kwargs)" },
            { type: "ctx", text: "        return result" },
          ],
          proposedLines: [
            "        user = get_current_user(request)",
            '        if user["role"] != "admin":',
            '            raise PermissionError("Admins only")',
            "        result = handler(request, *args, **kwargs)",
          ],
          checks: [
            {
              label: "Scope guard",
              verdict: "PASSED",
              detail: "Single file, bounded replacement, in bounds",
            },
            {
              label: "Static re-scan",
              verdict: "FAILED",
              detail: "An unchecked privileged path still matches in one wrapper",
            },
            {
              label: "Test execution",
              verdict: "NOT_APPLICABLE",
              detail: "No tests were run by this check — not reported as a pass",
            },
          ],
          prTitle: "Check authorization before privileged handlers",
          branch: "aiscp/fix-7b2d9e41-a1",
        },
      },
    ],
  },
  {
    id: "routes",
    folder: "src/api",
    label: "routes.py",
    path: "src/api/routes.py",
    lines: [
      "from flask import Flask, jsonify, request",
      "",
      "from src.auth.authentication import authenticate_user",
      "",
      "app = Flask(__name__)",
      "",
      "",
      '@app.post("/login")',
      "def login_route():",
      "    data = request.get_json()",
      '    user = authenticate_user(data["username"], data["password"])',
      "    if user is None:",
      '        return jsonify({"error": "Invalid credentials"}), 401',
      "    try:",
      '        return jsonify({"user_id": user["id"]})',
      "    except Exception as exc:",
      '        return jsonify({"error": str(exc)}), 500',
    ],
    findings: [
      {
        id: "f-verbose-error",
        severity: "low",
        severityLabel: "Low",
        title: "Verbose error response may leak internal details",
        cwe: "CWE-209",
        line: 17,
        summary:
          "The raw exception text is returned to the client, which can expose internal paths and driver messages. Log the detail server-side and return a generic error.",
        proposal: {
          explanation:
            "Log the exception on the server and return a generic error message to the client.",
          diffLines: [
            { type: "del", text: '        return jsonify({"error": str(exc)}), 500' },
            { type: "add", text: '        app.logger.exception("login failed")' },
            { type: "add", text: '        return jsonify({"error": "Internal server error"}), 500' },
          ],
          proposedLines: [
            '        app.logger.exception("login failed")',
            '        return jsonify({"error": "Internal server error"}), 500',
          ],
          checks: [
            {
              label: "Scope guard",
              verdict: "PASSED",
              detail: "Single file, bounded replacement, in bounds",
            },
            {
              label: "Static re-scan",
              verdict: "PASSED",
              detail: "No pattern hits remain in the patched content",
            },
            {
              label: "Test execution",
              verdict: "NOT_APPLICABLE",
              detail: "No tests were run by this check — not reported as a pass",
            },
          ],
          prTitle: "Return generic errors on login failure",
          branch: "aiscp/fix-91ac04d7-a1",
        },
      },
    ],
  },
  {
    id: "connection",
    folder: "src/database",
    label: "connection.py",
    path: "src/database/connection.py",
    lines: [
      "import os",
      "",
      "import psycopg",
      "",
      "",
      "def get_connection():",
      "    return psycopg.connect(",
      '        host=os.environ["DB_HOST"],',
      '        dbname=os.environ["DB_NAME"],',
      '        user=os.environ["DB_USER"],',
      '        password=os.environ["DB_PASSWORD"],',
      "    )",
    ],
    findings: [],
  },
];

export const DEMO_STEPS = [
  "Open repository",
  "Scanner highlights",
  "Finding appears",
  "Finding selected",
  "AI proposal",
  "Diff revealed",
  "Validation checks",
  "Human review",
  "Pull request preview",
] as const;

export const DEMO_STEP_STATUS = [
  "Repository opened — example files only",
  "Scanner is walking the tree…",
  "Scan complete — findings below",
  "Finding selected for analysis",
  "Proposal generated for one file",
  "Diff built by the platform",
  "Deterministic checks ran",
  "Waiting on your decision",
  "Pull request preview ready — merge stays yours",
] as const;
