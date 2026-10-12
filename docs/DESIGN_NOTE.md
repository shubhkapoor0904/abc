# Sewa Setu Assistant — One-Page Design Note

**Project:** Sewa Setu (Old Age Pension Assistant & Portal)  
**Date:** 2026-10-07  
**Author:** AI Engineering & Architecture Team  

---

## Executive Overview
Sewa Setu builds an AI assistant ecosystem over an existing government pension portal, serving elderly citizens applying for pension benefits and block officers reviewing claims. The portal remains the strict **System of Record**.

---

## Three Decisions That Mattered Most

### 1. Unified Single Submission & Decision Engine (`submit_application_for` & `decide_application`)
- **Context:** The baseline portal possessed separate inline logic in Flask web routes (`apply`, `_admin_decide`), creating a severe risk of rule drift if the MCP AI tools re-implemented validation rules independently.
- **Decision:** Extracted all validation, active application checks, audit logging, SMS notifications, and DB state mutations into **single shared Python functions** imported by both the Flask web routes and the MCP tool endpoints. Hardened `create_application()` with cryptographically unpredictable numbering, bounded uniqueness collision retries (`max_retries=5`) with PostgreSQL savepoint rollbacks (`create_app_savepoint`), and strict binary magic-byte validation (`verify_file_magic`) for proofs.
- **Impact:** Guaranteed 100% policy parity across Web UI and AI Agent channels. Rejections, eligibility logic, collision recovery, and audit trails remain identical regardless of entry point.

### 2. Strict RFC 9728 & RFC 8707 JWT Audience Boundary Isolation
- **Context:** Third-party AI agents operate on behalf of two distinct roles (citizens vs block officers) requiring strong access control.
- **Decision:** Implemented separate MCP HTTP endpoints (`/mcp/applicant` and `/mcp/officer`) acting as OAuth 2.1 Protected Resources. The token `aud` claim is strictly bound to the target endpoint's canonical URL.
- **Impact:** An applicant token minted for `/mcp/applicant` is rejected at `/mcp/officer` with HTTP 401/403. Mobile numbers and officer block assignments are derived strictly from token claims (`sub`), preventing tool argument tampering or cross-user data leaks.

### 3. Server-Side Draft & Two-Phase Tokenized Confirmation (`review_application` -> `submit_application`)
- **Context:** Elderly applicants fill details slowly, often needing help from family or kiosk operators. Small LLM models may hallucinate or attempt premature form submissions.
- **Decision:** Form drafts are maintained server-side keyed by mobile number. Submitting an application requires a short-lived `confirmation_token` generated during `review_application()`, which locks the exact draft content hash.
- **Impact:** Prevented unconfirmed or tampered submissions. If the draft is edited after review, the confirmation token becomes invalid, forcing a fresh read-back before submission.

---

## The One Decision I Would Change With More Time

### Replacing Weak Password Default (DOB `DDMMYYYY`) with Passwordless OTP / WebAuthn for Portal Login
- **Current Limitation:** The departmental design circular mandates setting the status portal password to the applicant's Date of Birth (`DDMMYYYY`). This password scheme is weak and predictable.
- **Future Architecture:** With additional time, I would replace static password authentication on the status portal (`/status`) with a passwordless OTP verification or OAuth PKCE passkey flow, aligning the status portal security posture with the MCP token standards.

---
