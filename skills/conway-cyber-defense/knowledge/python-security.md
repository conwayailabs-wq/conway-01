# Python Security Best Practices for Autonomous Systems

## 1. Secure Coding Standards in Python 3.12+
- **Input Sanitization**: Never trust external strings from HTTP headers, request bodies, or WebSocket streams.
- **Strict Typing**: Enforce type hints and runtime validation using Pydantic v2.
- **Fail-Closed Error Handling**: Avoid bare `except: pass` in security-critical paths. If an authorization check encounters an error, it MUST abort rather than permit execution.

## 2. Dangerous Python Primitives to Avoid
| Function / Module | Associated Vulnerability | Approved Conway-01 Alternative |
| :--- | :--- | :--- |
| `pickle.loads()` | Arbitrary Code Execution (RCE) | `json.loads()` with schema validation |
| `eval()`, `exec()` | Dynamic code execution injection | Safe lookup tables / dispatch dictionaries |
| `yaml.load()` (unsafe) | Python object instantiation exploit | `yaml.safe_load()` |
| `os.system()` / `subprocess(shell=True)` | Command injection / shell breakouts | Native Python library APIs |
| `urllib.request.urlopen()` without SSRF guard | Internal network probing / SSRF | `security/network.py:urlopen_no_redirect` |
| `random` module for cryptographic secrets | Predictable PRNG seeds | `secrets.token_hex()` / `os.urandom()` |

## 3. Dependency Integrity & Virtual Environment Isolation
- Lockfile pinning with SHA-256 integrity hashes (`requirements.lock`).
- Separation of development/test dependencies (`hypothesis`, `pytest`) from lean production deployment.
- Isolation of Python virtual environments to prevent global package pollution.

