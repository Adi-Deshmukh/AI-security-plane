"""Section 1 injection pattern rules."""

from __future__ import annotations

from aiscp.scanner.rules._build import rule
from aiscp.scanner.types import Rule, RuleCategory

_DB_ENGINES = (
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


def _wb_prefix(word: str) -> str:
    return f"{word[0]}(?<=\\b{word[0]}){word[1:]}"


def _build_injection_rules() -> tuple[Rule, ...]:
    base_rules: list[Rule] = [
        rule(
            id="INJ-SQL-PY",
            cwe="89",
            category=RuleCategory.INJECTION,
            name="SQL query interpolation (Python)",
            severity="critical",
            patterns=(
                r"execute\s*\(\s*f[\"'][^\"'\n]{0,160}\{\s*\w+\s*\}[^\"'\n]{0,80}[\"']\s*\)",
                r"execute\s*\(\s*[\"'][^\"'\n]{0,160}%\s*s[^\"'\n]{0,80}[\"']\s*%",
            ),
            extensions=(".py",),
            description="String interpolation in a Python SQL call may indicate SQL injection.",
            remediation="Use parameterized query bindings instead of formatting SQL strings.",
            examples=(
                'cursor.execute(f"SELECT * FROM users WHERE id = {user_id}")',
                'cursor.execute("SELECT * FROM users WHERE name = %s" % username)',
            ),
            counter_examples=('cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))',),
            ignore_case=True,
        ),
        rule(
            id="INJ-SQL-JS",
            cwe="89",
            category=RuleCategory.INJECTION,
            name="SQL query interpolation (JavaScript/TypeScript)",
            severity="critical",
            patterns=(
                r"q(?<=\bq)uery\s*\(\s*`[^`\n]{0,200}\$\{",
                r"`\s*SELECT\s+[^`\n]{0,200}\$\{",
                r"q(?<=\bq)uery\s*\(\s*[\"'][^\"'\n]{0,160}[\"']\s*\+\s*\w+",
            ),
            extensions=(".js", ".ts"),
            description="Template or string concatenation in SQL calls may indicate SQL injection.",
            remediation="Pass bound parameters separately instead of interpolating values.",
            examples=(
                "db.query(`SELECT * FROM users WHERE id = ${req.params.id}`)",
                'db.query("SELECT * FROM users WHERE id = " + req.params.id)',
            ),
            counter_examples=(
                "db.query(query)",
                'db.query("SELECT * FROM users WHERE id = $1", [userId])',
            ),
            ignore_case=True,
        ),
        rule(
            id="INJ-SQL-JAVA",
            cwe="89",
            category=RuleCategory.INJECTION,
            name="SQL query concatenation (Java)",
            severity="critical",
            patterns=(r"executeQuery\s*\(\s*[\"'][^\"'\n]{0,160}[\"']\s*\+\s*\w+",),
            extensions=(".java",),
            description="String concatenation inside executeQuery may indicate SQL injection.",
            remediation="Use PreparedStatement with bound parameters.",
            examples=('stmt.executeQuery("SELECT * FROM users WHERE id = " + userId);',),
            counter_examples=('PreparedStatement ps = conn.prepareStatement("SELECT ? ");',),
            ignore_case=True,
        ),
        rule(
            id="INJ-SQL-PHP",
            cwe="89",
            category=RuleCategory.INJECTION,
            name="SQL variable interpolation (PHP)",
            severity="critical",
            patterns=(r"mysql_query\s*\(\s*\"[^\"\n]{0,160}\$[a-zA-Z_]",),
            extensions=(".php",),
            description="Direct variable interpolation in mysql_query may indicate SQL injection.",
            remediation="Use PDO with prepared statements.",
            examples=('mysql_query("SELECT * FROM users WHERE id = $id");',),
            counter_examples=('$stmt = $pdo->prepare("SELECT * FROM users WHERE id = ?");',),
            ignore_case=True,
        ),
        rule(
            id="INJ-CMD-PY",
            cwe="78",
            category=RuleCategory.INJECTION,
            name="OS command formatting (Python)",
            severity="critical",
            patterns=(
                r"os\.system\s*\([^\n)]{0,160}(?:\+|%|\.format\b|\{)",
                r"subprocess\.(?:Popen|run|call)\s*\([^\n)]{0,160}shell\s*=\s*True",
            ),
            extensions=(".py",),
            description="Dynamic OS command execution may indicate command injection.",
            remediation="Pass an argument list without shell=True.",
            examples=(
                'os.system("ls " + user_dir)',
                "subprocess.Popen(cmd, shell=True)",
            ),
            counter_examples=('subprocess.run(["ls", user_dir], check=True)',),
        ),
        rule(
            id="INJ-CMD-JS",
            cwe="78",
            category=RuleCategory.INJECTION,
            name="OS command formatting (Node.js)",
            severity="critical",
            patterns=(
                r"e(?<=\be)xec\s*\(\s*`[^`\n]{0,160}\$\{",
                r"e(?<=\be)xec\s*\(\s*[\"'][^\"'\n]{0,160}[\"']\s*\+",
                r"require\s*\(\s*[\"']child_process[\"']\s*\)\.exec\b",
            ),
            extensions=(".js", ".ts"),
            description="Dynamic shell execution in child_process may indicate command injection.",
            remediation="Use execFile or spawn with an explicit argument array.",
            examples=("exec(`grep ${term} file.txt`)", 'exec("ls " + userDir)'),
            counter_examples=('execFile("ls", [userDir])',),
        ),
        rule(
            id="INJ-EVAL-PY",
            cwe="94",
            category=RuleCategory.INJECTION,
            name="Dynamic code evaluation (Python)",
            severity="critical",
            patterns=(
                r"e(?<=\be)val\s*\(\s*[^)\s]",
                r"e(?<=\be)xec\s*\(\s*[^)\s]",
            ),
            extensions=(".py",),
            description="Calling eval or exec on non-empty input may indicate code injection.",
            remediation="Use ast.literal_eval for data parsing or avoid dynamic execution.",
            examples=("eval(user_expr)", "exec(payload)"),
            counter_examples=("ast.literal_eval(user_expr)", "model.eval()"),
        ),
        rule(
            id="INJ-EVAL-JS",
            cwe="94",
            category=RuleCategory.INJECTION,
            name="Dynamic code evaluation (JavaScript/TypeScript)",
            severity="critical",
            patterns=(
                r"e(?<=\be)val\s*\(\s*[^)\s]",
                r"s(?<=\bs)etTimeout\s*\(\s*[\"'][^\"'\n]{1,160}[\"']\s*,",
                r"n(?<=\bn)ew\s+Function\s*\(",
            ),
            extensions=(".js", ".ts"),
            description="Evaluating code strings via eval, setTimeout, or Function risks XSS/RCE.",
            remediation="Pass callbacks instead of code strings and avoid eval/new Function.",
            examples=("eval(input)", 'setTimeout("alert(1)", 100)', 'new Function("return 1")'),
            counter_examples=("setTimeout(() => tick(), 100)",),
        ),
        rule(
            id="INJ-EVAL-PHP",
            cwe="94",
            category=RuleCategory.INJECTION,
            name="Dynamic code evaluation (PHP)",
            severity="critical",
            patterns=(r"e(?<=\be)val\s*\(\s*\$",),
            extensions=(".php",),
            description="Passing a PHP variable to eval may indicate code injection.",
            remediation="Remove eval and dispatch via explicit allowlisted handlers.",
            examples=("eval($code);",),
            counter_examples=("json_decode($payload, true);",),
        ),
        rule(
            id="INJ-NOSQL-JS",
            cwe="943",
            category=RuleCategory.INJECTION,
            name="MongoDB $where operator (JS)",
            severity="high",
            patterns=(r"f(?<=\bf)ind\s*\(\s*\{\s*\$where\s*:",),
            extensions=(".js", ".ts"),
            description="Using $where in MongoDB queries may allow JavaScript injection.",
            remediation="Replace $where with standard structured query operators.",
            examples=("Users.find({ $where: userExpr })",),
            counter_examples=("Users.find({ username: String(input) })",),
        ),
        rule(
            id="INJ-LDAP",
            cwe="90",
            category=RuleCategory.INJECTION,
            name="LDAP search construction",
            severity="high",
            patterns=(
                r"S(?<=\bS)earchControls\s*\(",
                r"I(?<=\bI)nitialDirContext\s*\(",
            ),
            extensions=(".java", ".cs", ".py"),
            description="Direct LDAP search API usage may indicate LDAP filter injection risk.",
            remediation="Escape LDAP distinguished names and search filters using library helpers.",
            examples=("new InitialDirContext(env)",),
            counter_examples=("filter = escape_filter_chars(user_input)",),
        ),
        rule(
            id="INJ-XPATH",
            cwe="643",
            category=RuleCategory.INJECTION,
            name="XPath string concatenation",
            severity="high",
            patterns=(r"xpath\.compile\s*\(\s*[\"'][^\"'\n]{0,160}[\"']\s*\+",),
            extensions=(".java", ".py", ".cs"),
            description="Concatenating strings in XPath compilation may indicate XPath injection.",
            remediation="Use parameterized XPath variables or precompiled queries.",
            examples=('xpath.compile("//user[name=" + input)',),
            counter_examples=('xpath.compile("//user[name=$name]")',),
        ),
        rule(
            id="INJ-XSS-REACT",
            cwe="79",
            category=RuleCategory.INJECTION,
            name="React dangerouslySetInnerHTML usage",
            severity="high",
            patterns=(r"dangerouslySetInnerHTML\s*=\s*\{\s*\{\s*__html\b",),
            extensions=(".jsx", ".tsx"),
            description="Rendering raw HTML via dangerouslySetInnerHTML may indicate XSS risk.",
            remediation="Render JSX elements directly or sanitize HTML with DOMPurify.",
            examples=("<div dangerouslySetInnerHTML={{ __html: bio }} />",),
            counter_examples=("<div>{bio}</div>",),
        ),
        rule(
            id="INJ-TPL-JINJA",
            cwe="1336",
            category=RuleCategory.INJECTION,
            name="Jinja template string rendering",
            severity="critical",
            patterns=(r"r(?<=\br)ender_template_string\s*\(",),
            extensions=(".py",),
            description="Calling render_template_string may risk server-side template injection.",
            remediation="Use render_template with static template files on disk.",
            examples=("return render_template_string(user_tpl)",),
            counter_examples=('return render_template("profile.html", name=user)',),
        ),
        rule(
            id="INJ-CRLF",
            cwe="113",
            category=RuleCategory.INJECTION,
            name="HTTP header injection / CRLF sequence",
            severity="medium",
            patterns=(r"setHeader\s*\(\s*[\"'][^\"'\n]{1,80}[\"']\s*,\s*[^)\n]{0,120}\\r\\n",),
            extensions=(".java", ".js", ".ts", ".py", ".cs"),
            description="CRLF characters passed to HTTP headers may indicate header injection.",
            remediation="Strip CR and LF characters from untrusted values used in headers.",
            examples=('res.setHeader("X-Custom", val + "\\r\\nInjected: 1")',),
            counter_examples=('res.setHeader("X-Custom", cleanHeader(val))',),
        ),
        rule(
            id="INJ-GRAPHQL",
            cwe="943",
            category=RuleCategory.INJECTION,
            name="GraphQL template interpolation",
            severity="high",
            patterns=(r"g(?<=\bg)raphql\s*\(\s*`[^`\n]{0,160}\$\{",),
            extensions=(".js", ".ts"),
            description="Template interpolation inside graphql calls may indicate query injection.",
            remediation="Pass dynamic inputs via GraphQL variables instead of interpolation.",
            examples=("graphql(`query { user(id: ${id}) { name } }`)",),
            counter_examples=("graphql(USER_QUERY, { id })",),
        ),
        rule(
            id="INJ-ELASTIC",
            cwe="943",
            category=RuleCategory.INJECTION,
            name="Elasticsearch string-interpolated search body",
            severity="high",
            patterns=(r"es\.search\s*\(\s*body\s*=\s*f[\"'][^\"'\n]{0,160}\{",),
            extensions=(".py", ".js"),
            description="Interpolating strings into Elasticsearch queries may alter query logic.",
            remediation="Pass native structured dictionaries or objects as query bodies.",
            examples=('es.search(body=f"{\\"query\\": {raw}}")',),
            counter_examples=('es.search(body={"query": {"match": {"name": name}}})',),
        ),
    ]

    for slug, display in _DB_ENGINES:
        prefix = _wb_prefix(slug)
        base_rules.append(
            rule(
                id=f"INJ-{slug.upper()}-INJ",
                cwe="89",
                category=RuleCategory.INJECTION,
                name=f"{display} interpolated query",
                severity="critical",
                patterns=(
                    rf"{prefix}[a-z0-9_]{{0,24}}\b[^\n]{{0,80}}"
                    r"\b(?:query|execute|run)\s*\(\s*f[\"'][^\"'\n]{0,120}\{",
                ),
                extensions=("*",),
                description=f"Interpolated query syntax near {display} calls may risk injection.",
                remediation="Use parameterized query bindings or driver placeholders.",
                # Static pattern-rule example/counter-example strings, never executed SQL.
                examples=(
                    f'{slug}_client.execute(f"SELECT * FROM t WHERE x = {{user_val}}")',  # noqa: S608
                ),
                counter_examples=(
                    f'{slug}_client.execute("SELECT * FROM t WHERE x = %s", (val,))',  # noqa: S608
                ),
                ignore_case=True,
            )
        )
    return tuple(base_rules)


RULES: tuple[Rule, ...] = _build_injection_rules()
