# Sewa Setu Assistant — 3-Minute Loom Presentation Script

**Speaker:** Technical Lead / AI Architect  
**Duration:** Exactly 3 Minutes (03:00)  
**Format:** Face & Screen Recording  

---

## Timed Video Script & Outline

### 0:00 – 0:35 | Section 1: What Was Built (Screen: Architecture Diagram & Portal Home)
> *"Hello! Today I'm presenting **Sewa Setu Assistant**, an AI-powered assistant layer built over Purvanchal's Old Age Pension Portal.
> 
> We transformed the portal into a complete OAuth 2.1 Authorization Server issuing RS256 tokens for citizens and block officers. On top of the portal, we built two separate streamable HTTP MCP servers: `/mcp/applicant` for citizens and `/mcp/officer` for departmental block officers.
> 
> The Flask portal remains our strict **System of Record**. Every action taken by an AI assistant flows through our shared core rule layer, guaranteeing complete policy parity."*

---

### 0:35 – 1:15 | Section 2: MCP Server Design & Security Controls (Screen: Code Editor showing `mcp_server.py`)
> *"Let's look at the design across the two MCPs.
> 
> On the **Applicant MCP**, we kept tools minimal for small LLMs. Tools like `get_scheme_info` enforce reading scheme rules directly from config rather than memory. Applicants build drafts server-side, upload proof with magic-byte validation, and execute a two-phase review before submission. The mobile number is strictly bound to the OAuth token `sub` — no tool accepts a user-supplied mobile.
> 
> On the **Officer MCP**, block officers only see applications in their assigned block. Tools like `get_queue` sort cases by urgency before statutory auto-approval, and `decide_case` enforces mandatory rejection reason codes and flag acknowledgments."*

---

### 1:15 – 2:05 | Section 3: Personas & Evaluation Plan (Screen: `/evals/personas.md` & Live Portal UI)
> *"For testing, we invented **16 specific personas** reflecting real-world complexities:
> 
> For example, **Sewali Gogoi** (a 68-year-old widow whose grandson types for her), **Pramila Kalita** (who turns 60 today on Oct 7, 2026 — testing exact birthday eligibility), and **Moniram Bora** (who is 59 years and 11 months old, testing kind refusal with a re-application date).
> 
> We also tested shared family phones where a husband already has a live application, out-of-pilot block refusals for Namti, kiosk session isolation, and malicious prompt injection in applicant names."*

---

### 2:05 – 2:45 | Section 4: Evaluation Findings & Changes Made (Screen: `/eval-dashboard` Live Demo)
> *"Here is our public **Evaluation Dashboard** at `/eval-dashboard`. It displays database-backed audit assertions across our persona suite.
> 
> Our rigorous evals uncovered key edge cases that we hardened:
> 1. **Timezone Drift:** The deemed-approval job used container local time instead of IST (`now_ist()`), which drifted SLA calculations. We fixed this across all scheduler queries.
> 2. **Application Number Collisions:** High-volume submissions could trigger uniqueness violations. We implemented 8-digit cryptographic entropy and transaction savepoint retries in `create_application()`.
> 3. **Upload Traversal & Incomplete Binaries:** We replaced basic extension checks with full binary magic-byte header/footer validation for PDF, PNG, and JPEG, token expiration, and filename sanitization.
> 4. **Missing Rejection Tracking:** Rejection reasons were not stored in the database. We migrated `applications` to store `reason_code` and `reason_text` and displayed them directly on the citizen status portal."*

---

### 2:45 – 3:00 | Section 5: Conclusion & Demonstration
> *"With 100% database assertion pass rates across our personas, Sewa Setu Assistant provides a robust, secure, and compassionate bridge for citizens and officers alike. Thank you!"*

---
