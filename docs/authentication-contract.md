# Authentication API Contract

Base path: `/auth`

This contract separates the implemented registration endpoint from the planned
login endpoints. Only `POST /auth/register` is available in the application
today; login and authenticated-user endpoints are design targets, not working
routes yet.

## Shared response conventions

Errors use the API's standard shape:

```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable explanation"
  }
}
```

Request validation failures return `422` and include a `details` array with
field locations and messages. Clients must not rely on exact validation-message
wording.

## `POST /auth/register` — implemented

Create a user account. The password is hashed using Argon2 before it is stored.
The response never contains the password or its hash.

### Request

Content type: `application/json`

```json
{
  "email": "learner@example.com",
  "password": "a password with at least 12 characters"
}
```

| Field | Type | Constraints |
| --- | --- | --- |
| `email` | string | Must be a valid email address; normalized to lowercase |
| `password` | string | 12–128 characters |

Unknown fields are rejected.

### Success — `201 Created`

```json
{
  "id": 42,
  "email": "learner@example.com"
}
```

### Errors

| Status | Error code | Meaning |
| --- | --- | --- |
| `409 Conflict` | `EMAIL_ALREADY_REGISTERED` | An account with this email already exists |
| `422 Unprocessable Content` | `VALIDATION_ERROR` | Email or password failed validation |

## Planned login contract — not implemented

### `POST /auth/login`

Accept JSON credentials and return a short-lived access token.

Request:

```json
{
  "email": "learner@example.com",
  "password": "the account password"
}
```

Success — `200 OK`:

```json
{
  "access_token": "<signed-token>",
  "token_type": "bearer",
  "expires_in": 900
}
```

Invalid email/password combinations return the same `401 Unauthorized` error
(`INVALID_CREDENTIALS`) so the response does not reveal whether an account
exists. Access tokens are intended to expire after 15 minutes.

### Using an access token

Send the token in the standard HTTP authorization header:

```http
Authorization: Bearer <signed-token>
```

Protected endpoints will reject a missing, invalid, or expired token with
`401 Unauthorized`. A valid identity without the required permission will get
`403 Forbidden`.

### Scope boundary

This contract does not define refresh tokens, logout/revocation, roles, or
permissions yet. Those need explicit policy and will be added in later
authentication/authorization steps before those features are implemented.
