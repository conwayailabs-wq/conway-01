# Catalog client authentication

## Purpose

`X-Client-ID` is an identifier, not proof of identity. Catalog clients must
present both `X-Client-ID` and `X-Client-Token`. The service stores only the
SHA-256 digest of the token, not the raw token.

## Register a client

Send a JSON POST to `/api/catalog/clients/register`. The response contains a
server-assigned `client_id` and a random `client_token`. Save the returned
token securely at the client; it is returned only during registration or
operator-driven rotation. Never place it in logs, URLs, task descriptions, or
support tickets.

Example request:

```http
POST /api/catalog/clients/register
Content-Type: application/json

{}
```

## Request research

Attach the identity headers to `POST /api/catalog/research/request` and send
the same `client_id` in the JSON body. A mismatch is rejected.

```http
POST /api/catalog/research/request
Content-Type: application/json
X-Client-ID: <client_id>
X-Client-Token: <client_token>
```

The token also protects client-owned task routes, including task details,
audit log, acceptance, rejection, cancellation, expiration, and delivery. A
valid client token cannot read or mutate a different client's task.

`/api/catalog` capability discovery remains public. Client registration is
public by design; the resulting random token is the credential and the API's
rate-limit middleware remains in force.

## Authorization and execution

Client authentication is separate from operator authorization. The client
token does **not** permit `/authorize` or `/execute`; those routes still
require the operator token and their policy gates. Clients must not receive
operator credentials.

SOL-denominated requests preserve lamports, but the current catalog authorization
budget is denominated in USD/USDC. Authorization returns HTTP 409 for a SOL task
until a verified USD valuation is available; the task remains pending.

## Rotate a client token

An authenticated operator can rotate a client's token with
`POST /api/catalog/clients/{client_id}/credentials` and the
`X-Operator-Token` header. Rotation immediately invalidates the previous token.
The operator must securely deliver the new token to that client through an
approved channel; the endpoint does not send it automatically.

## Validation

Regression coverage lives in `tests/test_catalog_client_auth.py`,
`tests/test_catalog_truth.py`, `tests/test_authorized_real_work.py`, and
`tests/test_catalog_operator_auth_h1.py`. CI must pass before this change is
considered ready. The history secret scan is deliberately fail-closed and can
block merging until previously exposed credentials have been rotated/revoked
and their Git history exposure remediated.
