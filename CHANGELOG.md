# Changelog

User-facing changes of PhaseSix, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), the version numbers follow
[Semantic Versioning](https://semver.org/) as described in [RELEASING.md](RELEASING.md).

## [Unreleased]

## [0.5.2] - 2026-12-06

### Table
- Pass-1 image for the Taflor switch, not deployed on its own. Its migrations move the table's data
  into the shape Taflor expects: one game per campaign and per plot with tables, links from table
  objects to characters, foes, pets, vehicles, handouts and locations, and the dice and table
  preferences merged into one set of preferences per user. The table itself does not work in this
  image. The switch image that follows replaces it with Taflor.

### Worlds
- The Sternlos redirect only changes world URLs, so wiki page URLs keep their slugs.
- The unused address `/world/additional_images/<slug>/` is gone. A world's additional images work
  as before.

### Vehicles
- English vehicle texts say "speed" and "lorry" like the English rulebook. German keeps "Tempo".
- German vehicle texts say "aktuelles Tempo" and "Höchsttempo" like the German rulebook.

### Characters and sheets
- The condition of gear stays a note. The Damage and Repair buttons of weapons and armour keep the
  condition between 0 and 100, and the condition field of a weapon shows its label.

## [0.5.1] - 2026-12-05

### Worlds
- The Sternlos world now lives at `/world/sternlos`. Old links with `projekt-2070` (world, wiki
  pages, chronicles and the LLM paths `/worlds/projekt-2070…`) lead there permanently.

## [0.5.0] - 2026-12-05

### Table
- Dice: dozens of new dice skins, dice placed on the table from a dice bag, tossing dice and 3D
  objects, and a dice log beside the panels.
- Fog of war on battlemaps, snap to grid per map, GM info that players never receive, and text
  labels.
- Many new looks: dice skins, token and image frames, table and image effects, pings, cursors,
  movement trails, and a seafaring set; a Performance tab switches effects off per device.
- Touch and keyboard control (gestures, a bottom-sheet inspector, arrow keys and WASD), a public
  sandbox table to try, and read-only viewing of public campaigns and published master plots.

### Characters and sheets
- Redesigned sheet, combat and status tabs; every value opens a sidebar that lists where it comes
  from.
- Vehicles as a full extension with blueprints, mounts and machinery; reworked body
  modifications, spell modifications, weapon modifications and brewing.
- Predefined characters for master plots, archiving of your own characters and campaigns, and the
  Sternlos civic score.

### Campaigns and plots
- Master plots with plot lore, canon, a play order per world and a table preview; a kickoff
  wizard and a plot register for your own plots.
- Content warnings with lines and veils, plot chronicles that read as a story, and foes with
  roles, tiers, motives and tactics.

### Worlds and brands
- The Sternlos brand theme, brand-styled error pages and share images, a rulebook shelf of world
  books, and the WrapUp, your year in review.

### MCP
- An MCP server for language models: read and write characters, plots, worlds, wikis, foes,
  homebrew and tables, with image uploads and site search.

### Infrastructure
- Site search with a command palette, background jobs (Celery), lazily loaded card lists, faster
  pages, security fixes for visibility leaks, and the release version in the footer.

## [0.4.0] - 2026-10-17
- Master plots, campaign epochs and extensions, table rulers and grid measurement, and tokens
  that move with their battlemap.

## [0.3.0] - 2026-10-13
- First tagged release.

[Unreleased]: https://lorebase.eu/sven/phasesix/compare/0.5.2...main
[0.5.2]: https://lorebase.eu/sven/phasesix/compare/0.5.1...0.5.2
[0.5.1]: https://lorebase.eu/sven/phasesix/compare/0.5.0...0.5.1
[0.5.0]: https://lorebase.eu/sven/phasesix/compare/0.4.0...0.5.0
[0.4.0]: https://lorebase.eu/sven/phasesix/compare/0.3.0...0.4.0
[0.3.0]: https://lorebase.eu/sven/phasesix/src/tag/0.3.0
