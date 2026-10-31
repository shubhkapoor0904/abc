# Sewa Setu Founder Walkthrough

**Target length:** About 3 minutes

**Format:** Screen recording with narration

**Recording setup:** Use the current local build and synthetic data. The existing Vercel deployment may not yet include the latest draft-dashboard changes. Keep real applicant details, OTPs, passwords, bank details, and access tokens off screen.

## 0:00–0:20 — Start at the home page

**Show:** Open the Sewa Setu home page. Point out the apply and status options.

**Say:**

“Hello. I’m giving you a short tour of Sewa Setu, a pension-service portal built around two needs: making it straightforward for residents to start an application, and giving department staff a clear place to review work. I’ll use synthetic information in this walkthrough. This demo is in validation-only mode, so it does not create a submitted application.”

## 0:20–0:50 — Begin a citizen application

**Show:** Select **Apply for Pension**, use an allowed synthetic demo identity, then move through mobile verification and the personal, address, and bank sections. Do not show the demo code itself.

**Say:**

“The citizen flow begins with mobile verification, then collects personal, address, and payment details. In demo mode, verification uses the evaluator-provided code for configured synthetic identities; no SMS is sent. As each section is saved, the form details are kept as an applicant draft.”

## 0:50–1:20 — Review and change one section

**Show:** On the preview page, choose **Need to change** for one section, change one synthetic value, and select **Save changes & return to preview**. Point to another field that stayed the same.

**Say:**

“The preview gives the applicant a chance to correct a specific section. I’ll change one bank detail and return to the preview. The updated value is saved, and the personal and address details remain filled in. Applicants can resume their saved form later instead of entering everything again.”

## 1:20–1:40 — Explain document validation

**Show:** Open the document step or preview notice. If uploading a synthetic test file, show only the validation result and the “not stored” message.

**Say:**

“The current demo checks the document’s type and file signature, but it does not retain the upload. The preview says this clearly. Since an age-proof document is not stored, this mode does not submit a pension application.”

## 1:40–2:10 — Show the admin dashboard

**Show:** Sign in with local demo admin credentials. Point to **Applicant Drafts (Not Submitted)** and the synthetic applicant row. Show the label that separates drafts from application totals.

**Say:**

“From the staff side, the dashboard now makes saved applicant drafts visible by name, mobile, block, and last-saved time. These are clearly marked as drafts. They are not counted as applications, do not have application numbers, and cannot be approved or rejected as submitted cases.”

## 2:10–2:30 — Show application review

**Show:** Open the pending applications list only if it contains synthetic records; otherwise show the empty state. If present, open one synthetic record and point to its status and audit details.

**Say:**

“Submitted applications appear in their own status lists. Staff can search by mobile, review an application, and record an authorized decision. Block officers are limited to their assigned block. For this demo, I’m showing only synthetic records; a draft never appears here as a submitted application.”

## 2:30–2:48 — Show the assistant integration

**Show:** Show the applicant and officer MCP endpoint names in the project’s API or client configuration. If a local MCP client is ready, show `tools/list`; do not display bearer tokens.

**Say:**

“The assistant integration is split by role. The applicant MCP supports scheme questions, eligibility checks, and the applicant’s own draft and application tasks. The officer MCP supports block-scoped queues and case decisions. OAuth tokens establish the role before either server accepts tool requests.”

## 2:48–3:00 — Close on evaluation

**Show:** Open `/eval-dashboard`. Show persisted results if present; if it is empty, leave the empty state visible.

**Say:**

“Finally, the evaluation dashboard reads persisted runs from the separate evaluation database. It reports actual results and stays empty when no runs have been recorded. This walkthrough shows the current demo boundary; enabling real submissions requires approved durable document storage and production verification. Thank you.”

## Before recording

- Run the current local checkout so the saved-draft behavior matches the screens.
- Use synthetic identities and synthetic values only.
- Do not show OTPs, passwords, bearer tokens, database URLs, or real applicant data.
- Do not describe a draft as submitted or use unverified evaluation metrics.
