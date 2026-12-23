---
name: "Pulse · Groww support desk"
description: "Modern, calm, and confident dark-mode design system for Pulse, an internal support desk and weekly review intelligence tool."
---

## Overview

Pulse · Groww support desk is an internal operational tool where a support team reviews AI-drafted investor answers and a product team reads a weekly report built from app-store reviews. The interface must feel modern, calm, and confident—like a premium product that can be understood in 30 seconds.

- **Aesthetic:** Minimalist, low-contrast dark surfaces separated by 1px inset hairlines rather than heavy borders or shadows.
- **Clarity first:** Every number, chart segment, and status tag is interactive and backed by plain-spoken supporting copy.
- **No logos, no emoji, sentence case everywhere.**

## Colors

The palette is anchored on a deep obsidian page background (`#0A0A0B`) with stepped dark neutral surfaces (`#121214` panels, `#18181B` raised, `#202024` highest, `#131318` section bands). One purple family is used with strict restraint: `brand-purple` (`#453DD3`) marks the single most important step or element on a screen, while `lavender` (`#A9A4FF`) highlights links, the active navigation dot, chart series, and focus rings. If two elements are purple, one of them should not be.

- **Primary action:** `cta-cream` (`#F7F5F1`) with `on-cta-cream` (`#121214`), pill-shaped with a soft glow. Strictly one per screen.
- **Hairlines & sunken fields:** Panels use a `1px` inset hairline (`rgba(255,255,255,0.08)`), secondary ghost buttons use `rgba(255,255,255,0.14)`, and form fields use sunken `rgba(0,0,0,0.26)`.
- **Supporting & quietest text:** Supporting copy uses `text-body` at 72% opacity; quietest captions use `text-body` at 60% opacity.
- **Status tags:** Always pair color with a word—never color alone.

```yaml
colors:
  page: "#0A0A0B"
  on-page: "#F5F3EF"
  panel: "#121214"
  on-panel: "#F5F3EF"
  surface-raised: "#18181B"
  on-surface-raised: "#FFFFFF"
  surface-highest: "#202024"
  on-surface-highest: "#FFFFFF"
  surface-band: "#131318"
  on-surface-band: "#F5F3EF"
  chip-neutral: "#232327"
  on-chip-neutral: "#F5F3EF"
  brand-purple: "#453DD3"
  on-brand-purple: "#FFFFFF"
  lavender: "#A9A4FF"
  on-lavender: "#121214"
  cta-cream: "#F7F5F1"
  on-cta-cream: "#121214"
  text-headline: "#FFFFFF"
  text-body: "#F5F3EF"
  status-success: "#5AD08A"
  status-warning: "#FFD48A"
  status-info: "#C9C6FF"
  status-danger: "#FF8A8A"
  chart-waiting: "#F9A8D4"
```

## Typography

Inter is the sole typeface across the entire application. Nothing is heavier than weight `600`. Sentence case is used everywhere, including buttons, navigation items, and table headers. Tabular figures (`tabular-nums`) are applied to all metrics, counts, dates, and chart values.

Icons: Inline SVG (24px line icons, `1.8px` round stroke, always paired with a word; never use emoji).

```yaml
typography:
  display-lg:
    fontFamily: "Inter"
    fontSize: 60px
    fontWeight: 400
    lineHeight: 64px
    letterSpacing: -0.05em
    fontFeature: "tnum"
  display-lg-mobile:
    fontFamily: "Inter"
    fontSize: 32px
    fontWeight: 400
    lineHeight: 36px
    letterSpacing: -0.04em
    fontFeature: "tnum"
  headline-lg:
    fontFamily: "Inter"
    fontSize: 44px
    fontWeight: 400
    lineHeight: 50px
    letterSpacing: -0.035em
  headline-lg-mobile:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 400
    lineHeight: 34px
    letterSpacing: -0.03em
  card-title:
    fontFamily: "Inter"
    fontSize: 24px
    fontWeight: 500
    lineHeight: 30px
    letterSpacing: -0.03em
  body-lg:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
  body-sm:
    fontFamily: "Inter"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 22px
  caption:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
  tag:
    fontFamily: "Inter"
    fontSize: 12.5px
    fontWeight: 600
    lineHeight: 16px
```

## Layout & Spacing

Designed for a `1440px` desktop web app with a persistent `232px` left navigation rail (`#0A0A0B` with a hairline right edge) and a fluid main canvas. Layouts must remain cleanly buildable in Streamlit using columns, tabs, cards, tables, expanders, and inline disclosure—no floating overlays or modals.

Prefer open lists with hairline dividers over grids of boxes. Mix layouts deliberately: pair a heading beside a list, or a big number beside a sentence.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 40px
  rail: 232px
  page-margin: 36px
```

## Elevation & Depth

Surfaces communicate hierarchy through tonal stepping (`page` → `panel` → `surface-raised` → `surface-highest`) and `1px` inset hairlines (`rgba(255,255,255,0.08)`). Shadows are rare—reserved only for the subtle soft glow on the single cream primary CTA pill.

## Shapes

Panels use `22px` radius, inner cards use `12px`, form fields use `8px`, status tags use `6px`, and buttons, search inputs, and active navigation items are fully round pills.

```yaml
rounded:
  tag: 6px
  field: 8px
  card: 12px
  panel: 22px
  full: 9999px
```

## Motion & Micro-interaction

Blocks rise in gently on load; interactive list rows slide `12px` on hover; tab indicators use a smooth sliding pill. Keep transitions crisp and honor `prefers-reduced-motion`.

```yaml
motion:
  row-hover:
    duration: 180ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  block-enter:
    duration: 280ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  pill-slide:
    duration: 200ms
    delay: 0ms
    timingFunction: ease-out
```

## Voice & Content Strategy

- **Tone:** Calm, factual, direct, and plain-spoken. Avoid marketing buzzwords or technical jargon.
- **Capitalisation:** Sentence case everywhere—page titles, card titles, buttons, tags, and nav items.
- **Numbers & dates:** Use tabular numerals, short date formats (`21 Dec, 17:36`), and explicit counts (`9 questions this week`, `0 of 100`).
- **Do's and Don'ts:**
  - Do use inline 24px line icons (`1.8px` round stroke) paired with a word.
  - Do make every number, chart segment, and status tag clickable for inline drill-down.
  - Don't use floating overlays, borders instead of inset hairlines, or more than one cream CTA per screen.
  - Don't use purple for decorative elements; reserve `brand-purple` for the single most important step and `lavender` for links, active nav dot, chart highlights, and focus rings.

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
