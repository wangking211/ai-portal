# PRODUCT.md — AI Portal / 知习行

## Register

brand

Primary surfaces are the corporate and education marketing sites. Workspace and admin are product surfaces served by the same Next.js app on separate hosts.

## Users and purpose

- Anonymous visitors on `www` and `edu` need a trustworthy public introduction to 知习行 products, courses, and consultation.
- Signed-in staff and learners use `app` to open only entitled products.
- Editors, reviewers, and operators use `admin` to draft, review, publish, and follow leads.

The portal owns sites, published content, lead intake, workspace launch projection, and BFF sessions. Login authority stays in the Auth process. Course, enrollment, tutoring, and admissions records stay in their product systems.

## Brand personality

Measured. Institutional. Specific.

Chinese display name: 知习行. Do not invent logos, customer cases, enrollment results, refund promises, or “already live” product claims.

## Anti-references

- Generic cream/serif AI landing pages with fake metrics
- Shared parent-domain SSO cookies
- A second password store in Portal or Next.js
- Presenting local test RPs as production AICourse or DeepTutor

## Accessibility

WCAG AA contrast, keyboard navigation, visible focus, skip link, reduced-motion fallback, mobile layouts at 390px without horizontal overflow.

## Strategic principles

- Unknown hosts fail closed.
- Drafts are never anonymous.
- Admin permission is enforced on the server.
- Course catalog pages distinguish published AICourse records from planned curriculum.
- Local OIDC is a development fixture, not a production IdP claim.
