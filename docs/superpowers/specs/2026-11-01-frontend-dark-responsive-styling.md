# SwiftHyre Frontend Styling Design

## Intent

Give SwiftHyre's currently unstyled React pages a consistent, minimal dark
appearance that remains usable on desktop and mobile.

## Goals

- Use a near-black page background, dark surfaces, soft white borders, readable
  light text, and high-contrast white primary buttons.
- Style the home, authentication, recruiter jobs/results, candidate
  application, coding, and online-assessment routes.
- Keep forms, tables, cards, navigation, status messages, and controls usable
  with touch input and narrow screens.
- Preserve existing route behavior, content, and interactions.

## Non-goals

- Redesigning workflows, changing copy, or adding UI features.
- Adding a CSS framework, component library, or other dependency.
- Replacing the existing app structure or routing.

## Approaches

1. **Feature-level stylesheets with shared foundations (selected).** Add one
   small global stylesheet for reset, design tokens, typography, and shared
   controls; import separate stylesheets for page/feature layouts. This follows
   the requested separate-stylesheet approach while keeping colors and common
   controls consistent.
2. **One global stylesheet.** Less setup, but all route-specific rules become
   coupled in one file and harder to maintain as pages grow.
3. **Tailwind utility classes with page-level stylesheets (selected after user
   request).** Adds Tailwind and its build configuration, but provides
   consistent responsive utilities and supports the requested page-level
   separation without inventing a large component system.

## Visual and responsive direction

- Background: `#090B0E`; cards and forms: `#11151A`; raised surfaces:
  `#171C22`.
- Primary text: `#F5F7FA`; muted text: `#A6AFBB`; borders: white at roughly
  12% opacity.
- Primary buttons: white with dark text; secondary buttons: dark/transparent
  with soft white borders.
- Use a restrained monochrome palette, clear type hierarchy, visible keyboard
  focus, and comfortable button/input targets.
- Use fluid widths and spacing, then adjust layouts around tablet and phone
  widths (approximately 768px and 480px) so navigation, grids, tables, and
  forms do not overflow.

## Constraints

- The frontend currently has no CSS files or stylesheet imports.
- Keep React/TypeScript and Vite; add Tailwind CSS using a Vite-compatible
  setup.
- User-selected direction: minimal dark UI, responsive on mobile, white
  buttons, and soft white borders. Separate feature/page stylesheets are
  preferred.
- User-selected styling tool: Tailwind CSS.

## Builder decisions

- Use Tailwind utilities and shared base tokens; create separate stylesheet
  files for authentication, jobs, applications, coding, assessments, and
  reporting page groups.
- Preserve the current component markup unless a small semantic class hook is
  necessary for styling.
