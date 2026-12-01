"""
Known solutions for each kind of failure point (plain data, no AI).

Every failure type from `failure_checks.FAILURE_TYPES` gets 2 or 3 common ways to
fix it in code (process advice such as "run a scanner" is left out on purpose:
the Fix Writer must be able to write the chosen option as code). The Failure Simulator searches research papers for each solution and
ranks the options with three parameters that are computed in code:

    Research support (50 points): how many of the papers found back this solution (3 or more = full points)
    Paper match      (30 points): how close the best of those papers is to this problem,
                                  compared with the other options (text similarity)
    Work needed      (20 points): small = 20, medium = 10, large = 0 (rule of thumb: lines to change,
                                  new library or not)

A paper "backs" a solution when its title or abstract names the technique
(`words`, regular expressions). For techniques with a general name ("log",
"validate") the paper must also name the failure itself (`need_failure`), so a
paper about logging in general does not count for "ignored errors".

`settings` are starting values used when the AI is not available; they are
labelled as common starting values, not as research results.
"""

import re
from typing import Any, Dict, List

WEIGHTS = {"support": 50, "match": 30, "work": 20}
WORK_POINTS = {"small": 1.0, "medium": 0.5, "large": 0.0}
FULL_SUPPORT_AT = 3  # papers needed for full research-support points

SOLUTIONS: Dict[str, List[Dict[str, Any]]] = {
    "no_timeout": [
        {"key": "timeout", "name": "Add a time limit", "work": "small",
         "how": "Stop waiting after a few seconds and show a clear error instead of hanging.",
         "query": "timeout bugs fixing cloud systems", "words": [r"timeout"], "need_failure": False,
         "settings": [{"name": "timeout", "value": "5", "why": "seconds; a common starting value, tune it to the other server"}]},
        {"key": "retry", "name": "Time limit plus retry with backoff", "work": "medium",
         "how": "Try again a few times, waiting longer each time, then give up with an error.",
         "query": "retry exponential backoff distributed systems", "words": [r"\bretr(y|ies|ying)\b", r"exponential backoff"], "need_failure": False,
         "settings": [{"name": "retries", "value": "3", "why": "a common starting value"},
                      {"name": "backoff", "value": "0.5", "why": "seconds before the first retry, doubled each time"}]},
        {"key": "breaker", "name": "Circuit breaker", "work": "large",
         "how": "After repeated failures, stop calling the slow server for a while and answer with a default.",
         "query": "circuit breaker pattern microservices resilience", "words": [r"circuit.?breaker"], "need_failure": False,
         "settings": [{"name": "failure_threshold", "value": "5", "why": "failures in a row before calls are paused"},
                      {"name": "reset_timeout", "value": "30", "why": "seconds before trying the server again"}]},
    ],
    "ignored_error": [
        {"key": "log", "name": "Log the error", "work": "small",
         "how": "Write the error to the log so someone sees that it happened.",
         "query": "logging practices exception handling empirical study", "words": [r"\blog(s|ging|ged)?\b"], "need_failure": True},
        {"key": "raise", "name": "Fail loudly", "work": "medium",
         "how": "Let the error reach the caller, or return a clear error message to the user.",
         "query": "error handling code failures distributed systems", "words": [r"error.handling", r"exception.handling"], "need_failure": True},
        {"key": "retry", "name": "Retry, then report", "work": "medium",
         "how": "Try the step again a few times, and report the error if it still fails.",
         "query": "retry error recovery software failures", "words": [r"\bretr(y|ies|ying)\b", r"recover"], "need_failure": True},
    ],
    "bare_except": [
        {"key": "specific", "name": "Catch only the expected errors", "work": "small",
         "how": "Name the errors you expect (for example ValueError) so real bugs are not hidden.",
         "query": "exception handling anti-patterns generic catch", "words": [r"anti.?pattern", r"generic", r"specific exception", r"catch"], "need_failure": True},
        {"key": "reraise", "name": "Catch, log and raise again", "work": "small",
         "how": "Keep the broad catch only to log the error, then raise it again.",
         "query": "exception logging practices", "words": [r"\blog(s|ging|ged)?\b"], "need_failure": True},
    ],
    "sql_injection": [
        {"key": "params", "name": "Placeholders (parameterized query)", "work": "small",
         "how": "Keep the SQL text fixed and pass the user's values separately with ? or %s.",
         "query": "parameterized queries prepared statements SQL injection prevention",
         "words": [r"parameteri[sz]ed", r"prepared statement"], "need_failure": False},
        {"key": "validate", "name": "Check input against an allow-list", "work": "medium",
         "how": "Accept only values of the expected shape (for example digits for an id).",
         "query": "input validation SQL injection prevention", "words": [r"input validation", r"sanitiz", r"allow.?list|whitelist"], "need_failure": True},
        {"key": "orm", "name": "Use an ORM", "work": "large",
         "how": "Let a library such as SQLAlchemy build the SQL for you.",
         "query": "object relational mapping ORM SQL injection", "words": [r"\borm\b", r"object.relational"], "need_failure": True},
    ],
    "hardcoded_secret": [
        {"key": "env", "name": "Read it from an environment variable", "work": "small",
         "how": "Keep the key outside the code and read it with os.environ when the app starts.",
         "query": "secrets in source code environment variables configuration",
         "words": [r"environment variable", r"\benv\b", r"configuration"], "need_failure": True},
        {"key": "vault", "name": "Use a secrets manager", "work": "large",
         "how": "Store keys in a secrets manager (a vault) that hands them to the app at run time.",
         "query": "secrets management vault credentials", "words": [r"secrets? manag", r"vault"], "need_failure": True},
    ],
    "unsafe_deserialization": [
        {"key": "json", "name": "Use a data-only format (JSON)", "work": "small",
         "how": "Store plain data as JSON (or safetensors for AI models), which can hold data but never code.",
         "query": "pickle deserialization attacks safetensors",
         "words": [r"\bjson\b", r"safetensors", r"safe (de)?serializ", r"secure deserializ"], "need_failure": True},
        {"key": "allowlist", "name": "Allow only known classes", "work": "medium",
         "how": "Load with a restricted unpickler that rebuilds only a short list of safe classes.",
         "query": "secure deserialization restricted unpickler allowlist",
         "words": [r"allow.?list|whitelist|look.?ahead", r"restrict"], "need_failure": True},
        {"key": "sign", "name": "Verify the data before loading", "work": "medium",
         "how": "Add a signature (HMAC) when saving and refuse data whose signature does not match.",
         "query": "pre-deserialization verification integrity signature",
         "words": [r"\bhmac\b", r"integrity (check|verification)", r"digital(ly)? sign", r"verif"], "need_failure": True},
    ],
    "code_injection": [
        {"key": "parse", "name": "Parse the value instead of running it", "work": "small",
         "how": "Use json.loads or ast.literal_eval, which read data but never run code.",
         "query": "eval misuse replacement safe parsing", "words": [r"literal_eval", r"pars(e|ing|er)", r"replac"], "need_failure": True},
        {"key": "sandbox", "name": "Run it in a sandbox", "work": "large",
         "how": "If code really must run, run it in a locked-down process with no access to the server.",
         "query": "sandboxing untrusted code execution", "words": [r"sandbox"], "need_failure": False},
    ],
    "shell_injection": [
        {"key": "list", "name": "Pass arguments as a list (no shell)", "work": "small",
         "how": "Call subprocess.run with a list of arguments so no shell reads the text.",
         "query": "command injection prevention avoid shell argument escaping",
         "words": [r"argument", r"escap", r"sanitiz", r"without (a |the )?shell"], "need_failure": True},
        {"key": "allowlist", "name": "Allow only known commands", "work": "medium",
         "how": "Accept only commands and values from a fixed list.",
         "query": "command injection input validation", "words": [r"input validation", r"allow.?list|whitelist"], "need_failure": True},
    ],
    "resource_leak": [
        {"key": "with", "name": "Open it in a with-block", "work": "small",
         "how": "Python closes the file at the end of the with-block, even after an error.",
         "query": "resource leak fixing try-with-resources", "words": [r"try.with.resources", r"with.statement", r"context manager", r"automatic resource"], "need_failure": False},
        {"key": "finally", "name": "Close it in a finally block", "work": "small",
         "how": "Call close() in a finally block so it runs on every path.",
         "query": "resource leak repair close", "words": [r"\bclose", r"finally", r"release"], "need_failure": True},
    ],
    "debug_mode": [
        {"key": "env", "name": "Switch debug on only from a setting", "work": "small",
         "how": "Read the debug flag from an environment variable that is off in production.",
         "query": "configuration management environment production settings", "words": [r"environment", r"configuration management"], "need_failure": True},
        {"key": "prodfile", "name": "Separate settings for production", "work": "medium",
         "how": "Keep a production settings file with debug off and load it when the app is deployed.",
         "query": "configuration management production environment misconfiguration", "words": [r"production"], "need_failure": True},
    ],
    "assert_check": [
        {"key": "raise", "name": "Use if plus raise", "work": "small",
         "how": "Write the check as an if-statement that raises a clear error; it is never removed.",
         "query": "assertions production code runtime checks", "words": [r"runtime check", r"exception", r"raise"], "need_failure": True},
        {"key": "validate", "name": "Validate input with a schema", "work": "medium",
         "how": "Check incoming data with a schema library (for example pydantic) at the entry point.",
         "query": "input validation assertions contracts", "words": [r"validat", r"contract"], "need_failure": True},
    ],
}


def options(failure_type: str) -> List[Dict[str, Any]]:
    return SOLUTIONS.get(failure_type, [])


def queries(failure_type: str) -> List[str]:
    return [o["query"] for o in options(failure_type)]


def backs(text: str, option: Dict[str, Any], names_failure: bool) -> bool:
    """True when a paper's title + abstract names this solution (and the failure, when required)."""
    text = (text or "").lower()
    if option.get("need_failure", True) and not names_failure:
        return False
    return any(re.search(pattern, text) for pattern in option["words"])


def score(papers: int, match: float, best_match: float, work: str) -> Dict[str, Any]:
    """Solution score out of 100 from the three parameters (see the module docstring)."""
    support = min(papers, FULL_SUPPORT_AT) / FULL_SUPPORT_AT
    match_rel = (match / best_match) if best_match > 0 else 0.0
    parts = {
        "support": round(WEIGHTS["support"] * support),
        "match": round(WEIGHTS["match"] * match_rel),
        "work": round(WEIGHTS["work"] * WORK_POINTS[work]),
    }
    return {"score": sum(parts.values()), "parts": parts}


FORMULA = (f"Score out of 100 = research support ({WEIGHTS['support']} points, full at {FULL_SUPPORT_AT} papers) "
           f"+ paper match ({WEIGHTS['match']} points, compared with the other options) "
           f"+ work needed ({WEIGHTS['work']} small, {int(WEIGHTS['work'] * WORK_POINTS['medium'])} medium, 0 large). "
           "The highest score is chosen; on a tie, the option with less work wins.")
