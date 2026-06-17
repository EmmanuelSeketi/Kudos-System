# Kudos System — Feature Specification

**Version:** 1.0  
**Status:** Approved  
**Author:** AI Architect  
**Date:** 2026-06-18

---

## 1. Overview

The Kudos system allows employees to publicly recognise peers for positive contributions. It is designed for the internal employee portal and must support submission, moderation, and discovery of recognition messages in a safe, inclusive manner.

---

## 2. Goals

- Enable any authenticated employee to send a kudos message to any other employee.
- Display a moderated, paginated feed of recent kudos visible to all employees.
- Provide admins with tools to hide inappropriate kudos without deleting them.
- Prevent misuse through rate limiting and basic input validation.
- Support future extensibility (reactions, categories, notifications).

---

## 3. Out of Scope (v1)

- Email or push notifications on kudos receipt.
- Kudos reactions or emoji responses.
- Leaderboards or gamification scoring.
- Direct messages or private kudos.

---

## 4. Data Model

### 4.1 User (existing, extended)

| Field       | Type    | Notes                        |
|-------------|---------|------------------------------|
| id          | Integer | Primary key                  |
| name        | String  | Display name                 |
| email       | String  | Unique, used for identity    |
| is_admin    | Boolean | Default False, gates /admin  |
| created_at  | DateTime| Account creation timestamp   |

### 4.2 Kudos

| Field        | Type     | Notes                                   |
|--------------|----------|-----------------------------------------|
| id           | Integer  | Primary key                             |
| sender_id    | Integer  | FK to users.id, not nullable            |
| recipient_id | Integer  | FK to users.id, not nullable            |
| message      | String   | Max 280 characters, not nullable        |
| category     | String   | One of: teamwork, innovation, leadership, helpfulness, other |
| created_at   | DateTime | UTC, auto-set on insert                 |
| is_visible   | Boolean  | Default True, toggled by admin          |
| hidden_by    | Integer  | FK to users.id (admin who hid it), nullable |
| hidden_at    | DateTime | UTC timestamp of moderation action, nullable |

---

## 5. Business Rules

**BR-01:** A user may not send kudos to themselves.  
**BR-02:** A user may send a maximum of 5 kudos per 24-hour rolling window.  
**BR-03:** Message length must be between 5 and 280 characters.  
**BR-04:** Category must be one of the defined enum values.  
**BR-05:** Only users with `is_admin = True` may call admin endpoints.  
**BR-06:** Hidden kudos are retained in the database; they are never deleted.  
**BR-07:** The public feed returns only `is_visible = True` records, ordered by `created_at` descending.  
**BR-08:** Pagination is required on all list endpoints; default page size is 20, maximum is 100.

---

## 6. API Endpoints

### POST /kudos
Submit a new kudos entry.

**Request Body:**
```json
{
  "sender_id": 1,
  "recipient_id": 4,
  "message": "Thank you for staying late to help debug the deployment.",
  "category": "helpfulness"
}
```

**Success Response:** `201 Created`
```json
{
  "status": "success",
  "kudos_id": 42
}
```

**Error Responses:**

| Code | Reason                          |
|------|---------------------------------|
| 400  | Missing fields, invalid category, message too short/long |
| 422  | Sender and recipient are the same person |
| 429  | Rate limit exceeded (5 per 24h) |

---

### GET /kudos/recent
Retrieve a paginated feed of visible kudos.

**Query Parameters:**

| Param        | Type    | Default | Description                      |
|--------------|---------|---------|----------------------------------|
| page         | Integer | 1       | Page number                      |
| per_page     | Integer | 20      | Results per page (max 100)       |
| recipient_id | Integer | none    | Filter by recipient              |
| category     | String  | none    | Filter by category               |

**Success Response:** `200 OK`
```json
{
  "kudos": [
    {
      "id": 42,
      "sender": {"id": 1, "name": "Alice Mwale"},
      "recipient": {"id": 4, "name": "Brian Tembo"},
      "message": "Thank you for staying late to help debug the deployment.",
      "category": "helpfulness",
      "created_at": "2026-06-18T10:30:00Z"
    }
  ],
  "pagination": {
    "page": 1,
    "per_page": 20,
    "total": 85,
    "total_pages": 5
  }
}
```

---

### PATCH /admin/kudos/{id}/visibility
Toggle the `is_visible` flag on a kudos record. Admin only.

**Request Body:**
```json
{
  "admin_id": 7,
  "is_visible": false
}
```

**Success Response:** `200 OK`
```json
{
  "status": "updated",
  "kudos_id": 42,
  "is_visible": false
}
```

**Error Responses:**

| Code | Reason                    |
|------|---------------------------|
| 403  | Caller is not an admin    |
| 404  | Kudos record not found    |

---

### GET /kudos/stats (new)
Return a summary count of kudos given and received per user.

**Query Parameters:**

| Param  | Type    | Description           |
|--------|---------|-----------------------|
| user_id | Integer | Required             |

**Success Response:** `200 OK`
```json
{
  "user_id": 4,
  "kudos_received": 18,
  "kudos_sent": 5,
  "breakdown_by_category": {
    "helpfulness": 10,
    "teamwork": 5,
    "innovation": 3
  }
}
```

---

## 7. Validation Rules

| Field       | Rule                                                        |
|-------------|-------------------------------------------------------------|
| sender_id   | Must reference a valid, existing user                       |
| recipient_id| Must reference a valid, existing user; must differ from sender_id |
| message     | String, 5 to 280 characters, stripped of leading/trailing whitespace |
| category    | Must be one of: teamwork, innovation, leadership, helpfulness, other |

---

## 8. Rate Limiting

- Scope: per `sender_id`, rolling 24-hour window.
- Limit: 5 kudos submissions.
- Response on breach: `HTTP 429` with header `Retry-After` indicating seconds until the window resets.

---

## 9. Security Considerations

- All endpoints must require authentication (session token or JWT); unauthenticated requests return `401`.
- Admin endpoints must additionally verify `is_admin = True` on the caller's user record.
- Message content must be stored as plain text; no HTML rendering to prevent XSS.
- `sender_id` should be derived from the authenticated session, not the request body, in production to prevent spoofing.

---

## 10. Acceptance Criteria

| ID   | Criterion                                                                 |
|------|---------------------------------------------------------------------------|
| AC-01 | A user can submit a kudos with a valid message and category; it appears in the feed. |
| AC-02 | A user cannot submit more than 5 kudos within a 24-hour period.          |
| AC-03 | A user cannot send kudos to themselves; API returns 422.                  |
| AC-04 | The public feed returns only visible kudos, newest first.                 |
| AC-05 | An admin can hide a kudos; it no longer appears in the public feed.       |
| AC-06 | An admin can restore a hidden kudos; it reappears in the public feed.     |
| AC-07 | A non-admin calling an admin endpoint receives a 403 response.            |
| AC-08 | Messages shorter than 5 or longer than 280 characters are rejected with 400. |
| AC-09 | The feed endpoint supports pagination and category filtering.             |
| AC-10 | The stats endpoint returns correct sent/received counts per user.         |