---
name: backend-security
description: Use when a spec includes authentication, authorization, roles, protected data, audit, or secrets
---

# Backend Security

## Principle

The backend is the only authority for authentication and authorization.

The frontend may hide or show controls for UX, but it must never be trusted to
decide access.

## Authentication

- Hash passwords with bcrypt or argon2. Never store or log plain passwords.
- Create a server-side session or a signed, expiring token after valid credentials.
- Validate the session/token and load the authenticated user on every protected request.
- Read the role and permissions from the database/user record, not from a request header.
- If an upstream authentication module exists, consume its authenticated principal.

## Forbidden patterns

Never authorize with:

- `X-Actor-Rol`, `X-Actor-Id`, `X-Role`, or similar client-controlled headers
- a role copied from `localStorage`
- a frontend role selector
- a user id supplied only by the client

Those values may be display hints, never access-control evidence.

## Authorization

- Return 401 when there is no valid authenticated session.
- Return 403 when the authenticated user's role lacks permission.
- Enforce permissions again in the backend for every protected endpoint.
- Keep destructive, administrative, and audit operations owner/admin-only.
- Scope queries to the authenticated user or tenant where applicable.

## Audit and secrets

- Audit the authenticated actor, action, entity, timestamp, and result.
- Never put tokens, passwords, API keys, or secrets in logs or responses.
- Read secrets from environment variables; do not hardcode production secrets.

## Tests

For an authenticated module include:

- valid login and authenticated access;
- missing credentials -> 401;
- insufficient role -> 403;
- forged role/header/localStorage cannot elevate privileges;
- suspended/deactivated account behavior;
- audit entry contains the authenticated actor.
