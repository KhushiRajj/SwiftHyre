# SwiftHyre Dark Responsive Styling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a consistent minimal dark Tailwind design to the existing SwiftHyre pages, with mobile-responsive layouts and white primary buttons.

**Architecture:** Configure Tailwind CSS 3 with PostCSS for the existing Vite app. Import a shared base stylesheet once, and import dedicated feature stylesheets for auth, jobs, applications, coding, assessments, and reporting; use semantic classes with Tailwind `@apply` for shared visual patterns.

**Tech Stack:** React 18, TypeScript, Vite 5, Tailwind CSS 3, PostCSS, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-01-frontend-dark-responsive-styling.md`

## Global Constraints

- Keep React/TypeScript and Vite; add Tailwind CSS using a Vite-compatible setup.
- User-selected direction: minimal dark UI, responsive on mobile, white buttons, and soft white borders. Separate feature/page stylesheets are preferred.
- User-selected styling tool: Tailwind CSS.
- Background: `#090B0E`; cards and forms: `#11151A`; raised surfaces: `#171C22`.
- Primary text: `#F5F7FA`; muted text: `#A6AFBB`; borders: white at roughly 12% opacity.
- Primary buttons: white with dark text; secondary buttons: dark/transparent with soft white borders.
- Use fluid widths and spacing, then adjust layouts around tablet and phone widths (approximately 768px and 480px) so navigation, grids, tables, and forms do not overflow.
- Do not redesign workflows, change copy, or add UI features.
- Do not add a component library or other framework.

## Review Focus

- Narrow screens at 320px and 375px: page content, controls, and text must not cause horizontal overflow — add responsive component tests in Tasks 2–3 and verify in the browser in Task 4.
- Keyboard navigation: interactive controls must retain a visible focus indicator — test a focused primary/secondary button in Task 1.
- Long source code and JSON test-case input: textareas must stay within the page width and remain usable — test the coding editor layout hooks in Task 2.
- Recruiter dashboard on mobile: candidate cards and result data must remain readable without forcing a wide table — test its responsive layout hooks in Task 3.
- Loading, disabled, and error states: styling must preserve visible status/error content and disabled affordances — assert existing states remain rendered in Tasks 2–3.

---

### Task 1: Configure Tailwind and establish the shared visual foundation

**Files:**
- Modify: `frontend/package.json`
- Create: `frontend/tailwind.config.cjs`
- Create: `frontend/postcss.config.cjs`
- Create: `frontend/src/styles/base.css`
- Create: `frontend/src/features/auth/auth.css`
- Modify: `frontend/src/main.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/features/auth/AuthPage.tsx`
- Modify: `frontend/src/App.test.tsx`
- Create: `frontend/src/styles/BaseStyles.test.tsx`

**Interfaces:**
- `base.css` defines Tailwind layers, palette tokens, document defaults, shared `.page-shell`, `.surface-card`, `.form-field`, `.primary-button`, `.secondary-button`, `.status-error`, and visible focus styles.
- Tailwind content scanning includes `./index.html` and `./src/**/*.{js,ts,jsx,tsx}`.
- Tailwind breakpoints are `sm: 480px`, `md: 768px`, and `lg: 1024px`.
- Feature stylesheets in later tasks consume the shared semantic classes and palette.

- [ ] **Step 1: Write a failing home/auth styling test** named `renders_home_page_with_dark_layout_and_high_contrast_actions`; assert the home page exposes `app-shell`, `page-shell`, and `primary-button` classes. Add `shows_visible_keyboard_focus_for_primary_actions`; assert the shared primary-button focus style is declared in the loaded stylesheet.
- [ ] **Step 2: Run the tests and verify failure** with `npm test -- --run src/App.test.tsx src/styles/BaseStyles.test.tsx` from `frontend`; expect the new styling assertions to fail because no stylesheet or class hooks exist.
- [ ] **Step 3: Add Tailwind 3 configuration and shared base styles.** Add `tailwindcss`, `postcss`, and `autoprefixer`; configure Tailwind layers, the exact colors from the spec, and breakpoints `sm: 480px`, `md: 768px`, `lg: 1024px`; import `base.css` once from `main.tsx`.
- [ ] **Step 4: Add semantic class hooks to the home and auth pages** and style the page shell, centered content width, headings, links, forms, fields, primary/secondary buttons, errors, and focus states; import `auth.css` from `AuthPage.tsx`.
- [ ] **Step 5: Run the focused tests** with the same command; expect the new assertions and existing App tests to pass.
- [ ] **Step 6: Commit** as `feat: add Tailwind dark styling foundation`.

### Task 2: Style jobs, applications, and coding pages

**Files:**
- Create: `frontend/src/features/jobs/jobs.css`
- Create: `frontend/src/features/applications/applications.css`
- Create: `frontend/src/features/coding/coding.css`
- Modify: `frontend/src/features/jobs/JobListPage.tsx`
- Modify: `frontend/src/features/jobs/JobEditor.tsx`
- Modify: `frontend/src/features/jobs/PublicJobPage.tsx`
- Modify: `frontend/src/features/applications/ApplicationForm.tsx`
- Modify: `frontend/src/features/applications/ApplicationReviewPage.tsx`
- Modify: `frontend/src/features/coding/ChallengeEditor.tsx`
- Modify: `frontend/src/features/coding/CandidateCodingPage.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/features/jobs/JobPages.test.tsx`
- Modify: `frontend/src/features/applications/ApplicationForm.test.tsx`
- Modify: `frontend/src/features/coding/CodingPages.test.tsx`

**Interfaces:**
- The shared base stylesheet is loaded once from `main.tsx`; each feature stylesheet is imported by its feature page and uses shared semantic classes plus feature-specific layout classes.
- No routes, form fields, validation, event handlers, or request payloads change.

- [ ] **Step 1: Add failing responsive layout assertions** to the named tests for job cards/editor, application form, and coding editor; assert feature class hooks exist on the relevant page roots, textareas, and cards.
- [ ] **Step 2: Run the focused tests and verify failure** with `npm test -- --run src/features/jobs/JobPages.test.tsx src/features/applications/ApplicationForm.test.tsx src/features/coding/CodingPages.test.tsx`; expect the new class-hook assertions to fail.
- [ ] **Step 3: Add feature stylesheet imports and class hooks** for public/recruiter job views, application/review forms, and coding challenge/editor pages; add route wrapper classes in `App.tsx` where the page markup lives there.
- [ ] **Step 4: Style page layouts and controls** with constrained content widths, responsive cards/forms, full-width mobile controls, wrapping long text, and scrollable/resizable code/JSON textareas that do not exceed the viewport.
- [ ] **Step 5: Run the focused tests** with the same command; expect all existing behavior and new layout assertions to pass.
- [ ] **Step 6: Commit** as `feat: style job application and coding pages`.

### Task 3: Style assessments and recruiter reporting

**Files:**
- Create: `frontend/src/features/assessments/assessments.css`
- Create: `frontend/src/features/reporting/reporting.css`
- Modify: `frontend/src/features/assessments/CandidateAssessmentPage.tsx`
- Modify: `frontend/src/features/assessments/AssessmentRoutePage.tsx`
- Modify: `frontend/src/features/assessments/AssessmentEditor.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboard.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboardPage.tsx`
- Modify: `frontend/src/features/assessments/AssessmentPages.test.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboard.test.tsx`
- Modify: `frontend/src/features/reporting/RecruiterDashboardPage.test.tsx`

**Interfaces:**
- Assessment and reporting styles consume the shared base classes and use separate feature stylesheets.
- Existing assessment submission, invite/decision, loading, error, and completion behavior remains unchanged.

- [ ] **Step 1: Add failing responsive assertions** for assessment question cards/radio groups and recruiter candidate/result cards; include an assertion that the mobile dashboard uses card-style layout rather than requiring a wide table.
- [ ] **Step 2: Run the focused tests and verify failure** with `npm test -- --run src/features/assessments/AssessmentPages.test.tsx src/features/reporting/RecruiterDashboard.test.tsx src/features/reporting/RecruiterDashboardPage.test.tsx`; expect new class-hook assertions to fail.
- [ ] **Step 3: Add feature stylesheet imports and semantic class hooks** to assessment and recruiter reporting pages, including loading/error/completed route states.
- [ ] **Step 4: Style assessments and reporting** with readable question/result surfaces, responsive candidate cards, wrapped actions, touch-sized radio/button controls, and visible accepted/failed/submitted/loading states.
- [ ] **Step 5: Run the focused tests** with the same command; expect all existing and new tests to pass.
- [ ] **Step 6: Commit** as `feat: style assessment and recruiter reporting pages`.

### Task 4: Verify responsive behavior across routes

**Files:**
- Modify: `frontend/src/App.test.tsx`
- Modify: `frontend/src/styles/BaseStyles.test.tsx`
- Verify: all frontend feature stylesheets and page routes from Tasks 1–3.

**Interfaces:**
- All route pages render under the shared base style and their dedicated feature stylesheet.
- Breakpoints remain approximately 768px and 480px; layout remains fluid down to a 320px viewport.

- [ ] **Step 1: Run the full frontend suite** with `npm test -- --run` from `frontend`; expect all tests to pass.
- [ ] **Step 2: Run the production build** with `npm run build` from `frontend`; expect Tailwind/PostCSS, TypeScript, and Vite to succeed.
- [ ] **Step 3: Inspect rendered routes at 1440px, 768px, 390px, and 320px**; verify readable contrast, no horizontal overflow, visible keyboard focus, and mobile layouts for home, auth, jobs, applications, coding, assessments, and reporting.
- [ ] **Step 4: Run `git diff --check`**; expect no whitespace errors.
- [ ] **Step 5: Commit any required final test-only corrections** as `test: verify responsive dark styling`.
