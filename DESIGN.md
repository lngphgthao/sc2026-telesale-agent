---
name: Vectoriis
description: Telesale workspace with cross-session customer memory, rendered as a luminous glass switchboard.
colors:
  signal-indigo: "#4a58f2"
  signal-indigo-deep: "#3a45d6"
  signal-indigo-bright: "#6574ff"
  indigo-wash: "#eef1ff"
  indigo-mist: "#e2e6ff"
  lotus-pink: "#ff4f9a"
  lotus-ink: "#c21e6b"
  jade: "#0fbd8f"
  jade-ink: "#066f55"
  brass: "#f5a524"
  brass-ink: "#8a5a00"
  violet: "#7c4dff"
  alarm-red: "#e5384f"
  alarm-ink: "#c0283d"
  sky-paper: "#eaf1ff"
  glass-panel: "rgba(255, 255, 255, 0.66)"
  glass-pop: "rgba(255, 255, 255, 0.88)"
  glass-hover: "rgba(255, 255, 255, 0.6)"
  night-ink: "#12163a"
  body-ink: "#3b4170"
  dusk-muted: "#545a83"
  haze-faint: "#62688f"
  hairline: "rgba(88, 100, 175, 0.15)"
  hairline-strong: "rgba(88, 100, 175, 0.28)"
  frost-edge: "rgba(255, 255, 255, 0.8)"
  night-paper: "#060a22"
  night-panel: "rgba(22, 28, 82, 0.5)"
  night-text: "#eef0ff"
typography:
  display:
    fontFamily: "Bricolage Grotesque, Be Vietnam Pro, ui-sans-serif, system-ui, sans-serif"
    fontSize: "44px"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: "-0.04em"
    fontFeature: "tnum"
  headline:
    fontFamily: "Bricolage Grotesque, Be Vietnam Pro, ui-sans-serif, system-ui, sans-serif"
    fontSize: "34px"
    fontWeight: 600
    lineHeight: 1.08
    letterSpacing: "-0.035em"
  title:
    fontFamily: "Bricolage Grotesque, Be Vietnam Pro, ui-sans-serif, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.015em"
  body:
    fontFamily: "Be Vietnam Pro, ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
  body-chat:
    fontFamily: "Be Vietnam Pro, ui-sans-serif, system-ui, sans-serif"
    fontSize: "13.5px"
    fontWeight: 400
    lineHeight: 1.55
  label:
    fontFamily: "Be Vietnam Pro, ui-sans-serif, system-ui, sans-serif"
    fontSize: "12.5px"
    fontWeight: 600
    lineHeight: 1.3
  accent-serif:
    fontFamily: "Playfair Display, Georgia, serif"
    fontSize: "1.03em"
    fontWeight: 500
    lineHeight: 1
    letterSpacing: "-0.025em"
rounded:
  xs: "5px"
  sm: "10px"
  md: "14px"
  nav: "16px"
  bubble: "18px"
  lg: "20px"
  card: "26px"
  rail: "32px"
  pill: "99px"
spacing:
  hair: "3px"
  xs: "6px"
  sm: "9px"
  md: "14px"
  lg: "24px"
  xl: "30px"
components:
  button-primary:
    backgroundColor: "{colors.signal-indigo}"
    textColor: "#ffffff"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "9px 15px"
  button-secondary:
    backgroundColor: "{colors.glass-hover}"
    textColor: "{colors.night-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "9px 15px"
  button-secondary-hover:
    backgroundColor: "{colors.glass-pop}"
  button-soft:
    backgroundColor: "{colors.indigo-wash}"
    textColor: "{colors.signal-indigo-deep}"
    rounded: "{rounded.md}"
    padding: "9px 15px"
  button-small:
    rounded: "{rounded.sm}"
    padding: "6px 11px"
  chip:
    backgroundColor: "rgba(110, 125, 215, 0.12)"
    textColor: "{colors.dusk-muted}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "5px 11px"
  chip-active:
    backgroundColor: "{colors.signal-indigo}"
    textColor: "#ffffff"
  tag:
    backgroundColor: "rgba(110, 125, 215, 0.12)"
    textColor: "{colors.body-ink}"
    rounded: "{rounded.pill}"
    padding: "3px 10px"
  card:
    backgroundColor: "{colors.glass-panel}"
    rounded: "{rounded.card}"
  input:
    backgroundColor: "{colors.glass-hover}"
    textColor: "{colors.night-ink}"
    rounded: "{rounded.md}"
  nav-item:
    textColor: "{colors.dusk-muted}"
    rounded: "{rounded.nav}"
    padding: "11px 12px"
  nav-item-active:
    backgroundColor: "{colors.signal-indigo}"
    textColor: "#ffffff"
  bubble-customer:
    backgroundColor: "{colors.glass-pop}"
    textColor: "{colors.night-ink}"
    typography: "{typography.body-chat}"
    rounded: "{rounded.bubble}"
    padding: "11px 14px"
  bubble-agent:
    backgroundColor: "{colors.signal-indigo}"
    textColor: "#ffffff"
    typography: "{typography.body-chat}"
    rounded: "{rounded.bubble}"
    padding: "11px 14px"
---

# Design System: Vectoriis

## Overview

**Creative North Star: "The Luminous Switchboard"**

Vectoriis is a call-center switchboard rebuilt out of light. The furniture is frosted glass: translucent white panels with a bright top edge, floating over a slow-drifting aurora of mint, lilac, pink, sky and butter washes. Lines that are live (the active nav item, the primary action, the agent's own messages, the selected filter) glow in an indigo-to-violet gradient; everything idle stays frosted and quiet. An agent mid-call should be able to find "what's lit" in a glance.

The tone is soft, luminous and rounded. Radii are generous (14px controls, 26px cards, 32px floating rail), shadows are long, diffuse and tinted indigo, and type pairs a characterful grotesque (Bricolage Grotesque) for headings and numbers with Be Vietnam Pro, chosen for complete Vietnamese diacritic coverage, for everything people read. Density is that of an operating console: 14px body, 13.5px chat, compact pills, a three-column workspace that fits one screen.

Dark mode is a full sibling, not an inversion: a near-black indigo night (#060a22) with deeper, more saturated aurora blobs and a faint starfield, panels turning to translucent indigo.

**Key Characteristics:**
- Frosted translucent panels over a drifting aurora canvas; no backdrop blur, translucency alone carries the glass.
- Gradient light (`#4457f0 → #7547f0`) marks active and primary state; it is the switchboard's "line is live" signal.
- Generous, nested radii: 32 rail › 26 card › 18 bubble › 14 control › pill.
- Indigo-tinted, long-falloff shadows plus a 1px inner top highlight on every glass surface.
- Bilingual (VI first) typography with self-hosted Vietnamese subsets.
- Full light/dark parity via `data-theme` on `:root`; reduced motion collapses all animation.

## Colors

A cool indigo-and-sky palette where hue is light: indigo carries action, lotus pink carries "you", jade, brass and red carry status, and the neutrals are tinted blue rather than grey.

### Primary
- **Signal Indigo** (#4a58f2): the brand voice. Solid fallback for primary buttons, active chips, agent bubbles and active nav; in practice these render the **Live Line gradient** (`linear-gradient(135deg, #4457f0, #7547f0)`). Also the theme color.
- **Deep Signal Indigo** (#3a45d6): link and text-on-light role (`--link`), focused search border, blue tags' text.
- **Bright Indigo** (#6574ff): focus ring color (`--focus`: 3px glass-white gap, then 2px indigo).
- **Indigo Wash / Indigo Mist** (#eef1ff / #e2e6ff): soft-button and blue-tag backgrounds.

### Secondary
- **Lotus Pink** (#ff4f9a) with **Lotus Ink** (#c21e6b): the "self" and emphasis accent: the agent's own avatar, toast edge, the pop gradient (`#2db7ff → #4f6bff → #ff5fa2`) used once on the portal headline. Soft and line variants at 14% / 42% alpha.

### Tertiary
- **Jade** (#0fbd8f / ink #066f55): success, open/confirmed status.
- **Brass** (#f5a524 / ink #8a5a00): warnings, demo/illustrative pills, needs-verification.
- **Violet** (#7c4dff): secondary category tint.
- **Alarm Red** (#e5384f, text ink #c0283d): fills, borders and icons for errors; error text always uses the ink (`--red-ink`), danger buttons sit on a 10% red wash.

### Neutral
- **Sky Paper** (#eaf1ff): page background under the aurora.
- **Glass Panel / Glass Pop / Glass Hover** (white at 66% / 88% / 60%): resting surfaces, raised surfaces (modals, command palette, customer bubbles, focused inputs), and hover/inset fills.
- **Frost Edge** (white at 80%): the 1px border on every glass surface.
- **Night Ink** (#12163a): primary text. **Body Ink** (#3b4170): tag and long-form text. **Dusk Muted** (#545a83): secondary text. **Haze Faint** (#62688f): timestamps, nav section labels.
- **Hairline / Hairline Strong** (indigo at 15% / 28%): dividers and input strokes.
- **Night** (dark theme): paper #060a22, panel indigo at 50%, text #eef0ff, muted #aab0e0, link #a6afff.

### Named Rules
**The Live Line Rule.** The indigo-violet gradient means "this is live / this is yours / do this next". Use it only for active nav, active chip, primary button, agent bubble and the profile avatar. A gradient on anything idle breaks the switchboard's one signal.

**The Customer's Words Rule.** Lotus pink on text means "the customer said this": the highlighter behind a remembered fact (`--said`, lotus at 24%, 30% in dark, 42% on the Call Brief) and the strike through a value they changed. Every highlighted fact carries a citation to its session and turn; a fact with no source turn says so ("không rõ lượt nguồn") and is never linked.

**The Status Is Ink Rule.** Status colors appear as soft-wash backgrounds with their `-ink` text (jade-ink on jade-soft, brass-ink on brass-soft), never as saturated fills behind body text.

## Typography

**Display Font:** Bricolage Grotesque (with Be Vietnam Pro, system sans)
**Body Font:** Be Vietnam Pro (with ui-sans-serif, system-ui, Segoe UI)
**Accent Font:** Playfair Display italic (with Georgia), portal headline only

**Character:** a quirky, optically-sized grotesque for anything you scan (headings, KPI numbers, avatars) over a sturdy Vietnamese-native sans for anything you read. All three families are self-hosted woff2 with Vietnamese, Latin-ext and Latin subsets.

### Hierarchy
- **Display** (600, 44px, line-height 1, -0.04em, tabular numerals): KPI and evaluation figures.
- **Headline** (600, 34px, 1.08, -0.035em, balanced wrap): page titles.
- **Title** (600, 14–18px, 1–1.3, -0.015em): card heads, brand, section titles; Bricolage.
- **Body** (400, 14px, 1.5): default UI text. Chat bubbles use 13.5px / 1.55; `.sub` helper copy 13.5px muted with pretty wrap.
- **Label** (500–600, 12–12.5px): buttons (13.5px / 600), chips, tags, eyebrows. Sentence case; no all-caps tracking.

### Named Rules
**The Two Voices Rule.** Bricolage speaks in numbers and headings; Be Vietnam Pro speaks in sentences. Never set paragraphs or Vietnamese body copy in Bricolage.

**The One Serif Moment Rule.** Playfair italic appears once, inside the portal headline's `<em>`, filled with the pop gradient. It is not a general emphasis style.

## Layout

The app shell is a floating glass rail on the left (inset 14px from the viewport, full height minus 28px) beside a translucent topbar and the content area. The rail collapses to a 72px icon column above 1250px with labels fading out (0.3s, `cubic-bezier(0.2, 0.8, 0.2, 1)`).

The workspace is a three-column trio (inbox · conversation · customer context) that fits one screen: height `clamp(640px, 100dvh - 56px, 1400px)`, each column scrolling internally, composer pinned. Above 1250px the columns run `0.75fr / 2fr / 0.75fr` (min 250 / 440 / 250px); with context collapsed, `0.92fr / 2.42fr`. Between 851 and 1250px the context card wraps to its own row; at 850px and below everything stacks.

Breakpoints: 520px, 850px, 1000px, 1250px (max-width). Spacing rhythm is tight and console-like: 3/6/9/14px inside components, 24–30px between rail groups.

## Elevation & Depth

Depth is a hybrid of translucency and long, indigo-tinted shadows. Every glass surface carries a 1px Frost Edge border and an inset 1px top highlight (`inset 0 1px 0 rgba(255,255,255,0.7)`) so it reads as a pane catching light. Behind everything, five radial aurora blobs drift on a 28s alternate loop; in dark mode a sparse starfield twinkles above them.

### Shadow Vocabulary
- **Resting glass** (`0 1px 2px rgba(40,60,140,0.06), 0 10px 30px -12px rgba(60,80,190,0.22)`): cards, rail, topbar, KPI tiles.
- **Lifted glass** (`0 2px 4px rgba(40,60,140,0.06), 0 34px 70px -28px rgba(60,80,190,0.4)`): the conversation column, the focus of the workspace.
- **Live glow** (`0 14px 26px -12px rgba(79,107,255,0.9)`): under gradient-filled active and primary elements.
- **Dark theme**: same geometry in black (`rgba(0,0,0,0.35–0.85)`).

### Named Rules
**The Lit Pane Rule.** A glass surface always has all three: translucent fill, Frost Edge border, inner top highlight. Dropping one makes it read as a grey box.

## Shapes

Everything is rounded, and radii nest: the floating rail (32px) holds nav items (16px); cards (26px) hold buttons and inputs (14px), small buttons (10px) and pills (99px). Chat bubbles are 18px with the tail corner pinched to 5px on the speaker's side. Avatars are circles. There are no sharp corners in the shipped UI.

## Components

### Buttons
Soft, luminous, pressable.
- **Shape:** gently rounded (14px); small variant 10px.
- **Primary:** Live Line gradient, white 13.5px/600 label, 9px 15px padding, live-glow shadow, inner highlight. On hover it brightens (`brightness(1.07) saturate(1.1)`) and a white sheen sweeps across (0.8s).
- **Secondary (default):** Glass Hover fill, Frost Edge border, faint shadow; hover raises to Glass Pop with a stronger hairline.
- **Soft:** Indigo Wash fill, Deep Indigo text.
- **Danger:** red text on a 10% red wash.
- **Pressed / Disabled:** 1px downward nudge on active; 45% opacity and no shadow when disabled.

### Chips
- **Style:** pill (99px), indigo-12% wash, Dusk Muted 12.5px/600 text, 5px 11px.
- **State:** active chip fills with the Live Line gradient, white text, small glow. Hover only darkens text.

### Tags / Status
Pill (99px), 12px/600, 3px 10px, soft-wash background with matching ink text: blue (indigo), green (jade), amber (brass), red. Brass gradient pills mark demo or illustrative data.

### Cards / Containers
- **Corner Style:** 26px.
- **Background:** Glass Panel; modals and command palette use Glass Pop.
- **Shadow Strategy:** resting glass, lifted glass for the conversation (see Elevation).
- **Border:** 1px Frost Edge; internal dividers in Hairline.
- **Internal sections** (key-value blocks, briefs, cases): Glass Hover fill with Frost Edge.

### Inputs / Fields
- **Style:** Glass Hover fill, 1px Hairline Strong stroke, rounded to match buttons.
- **Focus:** fill rises to Glass Pop; search border turns Deep Indigo; keyboard focus shows the double ring (glass-white 3px, indigo 2px).

### Navigation
Floating glass rail, 32px corners. Items are 14px/500 Dusk Muted, 11px 12px padding, 16px radius, 13px icon gap; hover fills Glass Hover with Night Ink text; active fills with the Live Line gradient, white text, live glow and a white indicator. Section labels in Haze Faint. Collapses to an icon rail on wide screens, becomes a drawer below 1250px.

### Conversation Bubbles (signature)
Customer messages sit in Glass Pop bubbles on the left; agent messages glow in the Live Line gradient on the right with white text, 18px corners pinched to 5px at the tail, 13.5px/1.55. Each carries a 28px circular mini avatar (the agent's own uses the pop gradient). The transcript sits on a faint 18px dot grid.

### Memory Moments (signature)
The product's proof that it remembers, played once, never looping:
- **Brief assembly:** when a session opens, the Call Brief's lines rise 6px and fade in on a 70ms stagger (0.42s, `cubic-bezier(0.16, 1, 0.3, 1)`); its conic edge sweeps once (1.6s) and then rests.
- **Cited fact:** label, then the value under a lotus highlighter that sweeps left-to-right (0.6s), then a citation ("phiên 13/10 · lượt 2") led by a small hand-drawn thread that draws itself (0.5s). A citation to another session is a button that opens it.
- **Changed fact:** the old value in muted text with a 1.5px lotus-ink line drawn across it (0.36s), the new value highlighted after it.
- **Live note (customer page):** a fact written during the chat gets the highlighter plus a margin note in lotus ink, "vừa ghi nhớ · lượt N".
- Reduced motion shows every final state immediately.

### Product Image
Square, rounded thumbnail of a product photo from `public/products/<SKU>.webp` (800px studio shot on a pale cool-blue sweep, no logos or text; conversion rules in `frontend/docs/product-photos.md`). A discontinued SKU shows its successor's photo. With no photo the tile falls back to the industry glyph on the soft gradient, so a partial photo set never breaks a grid. Sizes: 56px in chat cards, 60px in the customer advice panel, 72px on catalog cards, 96px in the product sheet.

### Handoff Queue
Left card of the row under the four KPI tiles on the staff overview (channel mix sits beside it, both 340px tall; the queue scrolls) when the assistant has handed sessions to a person: a small red-ink dot and a count in the title, then one row per session, longest wait first, with name, channel, last message and "chờ N phút/giờ/ngày". The wait turns red-ink after 5 minutes. Read-only: rows open the conversation; the note says taking a case is not connected.

### Overview Charts
Channel mix is a donut (16-unit ring, 2-unit gaps between segments, total and "recent sessions" in the centre) beside a legend ranked by count, each row with count, share and a thin bar in the channel colour; channel colours come from the validated `--series-1…5` palette and stay fixed per channel, never cycled. Card bodies start 16px under the card head and share its 20px side padding.

### Cursor Glow
A 240px soft light under the pointer (lotus pink, brighter at the core, `--glow-a`/`--glow-b`), between the aurora and the content, easing at half the distance per frame so it moves with the cursor. Off for touch and reduced motion.

### Metric Gauge
Evaluation metrics sit in groups that follow the brief (M1, baseline A.6, ASR A.5, performance C.2, M2). Each tile shows the target from the brief as a tick on a thin track; a measured value fills the track in green when it meets the target, red when not, with an icon and "Đạt/Chưa đạt". Unmeasured metrics keep a dashed track and read "Chưa đo"; no placeholder numbers. Latency shows p50 (hollow dot) and p95 (solid dot) on one track against the p95 target.

### Storefront Shell
The public pages (`/` home, `/products` with `/products/[sku]`, `/policies`) share one floating glass header: brand left, page tabs centred with a 2.5px Live Line underline under the current page (hover previews it at 40%), language, theme and a "Staff" button right. Staff sign-in is a modal `<dialog>` over the storefront, never a separate page; staff pages reached without a session land on `/?signin=staff` with it open.

### Storefront Contact Dock and Chat Window
A stack of round channel buttons (Zalo, Facebook, hotline) fixed bottom-right with a text pill beside each; on small screens it folds behind one gradient chat button. Every contact button, "Chat now" and "Ask about this product" open the chat window in place: a 420px right-hand panel (full screen on phones) that first asks one field for the chosen channel (Zalo ID, Facebook ID or phone; web chat needs none), then runs the real assistant chat with the advised product cards and a "remembered from last time" block. Minimising keeps the session and counts new replies on the dock button; "Full page" continues the same session at `/chat`.

### Background
The aurora canvas is five large translucent blobs (mint top left, lilac top right, pink and sky along the bottom, butter centre) drifting on the 28s loop, overscanned so the slow rotation never shows an edge.

### Toasts
Deep indigo (`rgba(22,26,84,0.94)`) with a Lotus Pink left edge; errors swap to a red edge and persist longer. Dismissable.

## Do's and Don'ts

### Do:
- **Do** build every surface as a lit pane: Glass Panel fill, 1px Frost Edge, inner top highlight, indigo-tinted shadow.
- **Do** reserve the Live Line gradient (`#4457f0 → #7547f0`) for active, primary and agent-authored elements.
- **Do** define every new color for both themes under `:root` and `:root[data-theme="dark"]`.
- **Do** use Be Vietnam Pro for any Vietnamese running text and keep self-hosted subsets; add fonts only with Vietnamese coverage.
- **Do** keep radii nested (rail 32 › card 26 › bubble 18 › control 14 › pill) and focus rings visible via `--focus`.
- **Do** respect `prefers-reduced-motion`; the global rule already zeroes animation and transition durations.

### Don't:
- **Don't** put the gradient on idle or decorative elements; it would dilute the one "live" signal.
- **Don't** use neutral grey; neutrals are indigo-tinted (Hairline is indigo at 15%, not black).
- **Don't** set body copy or Vietnamese paragraphs in Bricolage Grotesque or Playfair Display.
- **Don't** introduce square corners or hard 1px dark borders on glass.
- **Don't** use saturated status colors as fills behind text; use the soft wash with its `-ink` text.
- **Don't** loop decorative motion in the workspace; each animation marks one event (a session opening, a fact written, a fact changed) and then rests.
