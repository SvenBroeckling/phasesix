# Changelog

User-facing changes of PhaseSix, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), the version numbers follow
[Semantic Versioning](https://semver.org/) as described in [RELEASING.md](RELEASING.md).

## [Unreleased]

## [0.37.0] - 2027-01-01

### Table
- PhaseSix runs on Taflor 1.14.0.
- The upload dialog has "Hide from players". The players at the table get neither the new object nor its file
  until the game master shows it, also when the file is kept as a handout or location.
- The distance per cell of a battlemap can be in kilometres and miles, next to metres and feet.
- Tables that are open during an update reload once afterwards. Only a browser without a connection at that
  moment has to reload the page by hand.
- Checking a large WebP map during the upload takes much less memory.
- The file of a handout or location kept from the table gets a random name. Until now a player could find out
  the address of a hidden image in rare cases.

### Plots
- The images of plots, handouts and locations get a random file name when they are uploaded or copied, so nobody
  can guess the address of a hidden image. `manage.py randomize_plot_image_names` renames the existing ones.

### Infrastructure
- A daily task mails the admins when less than 20 GB are free for uploads (`UPLOAD_MIN_FREE_GB`).
  `manage.py check_upload_space --test-mail` sends the mail at once, as a test.
- `manage.py reload_open_tables` makes all open tables reload once. RELEASING.md says when to run it.

## [0.36.1] - 2027-01-01

### Start page
- The banner for the WrapUp disappears at the end of the year. Until now it stayed until the end of January.

## [0.36.0] - 2027-01-01

### Table
- Every table can show maps made with Kanuba. The map is one WebP file, and the table draws its tiles sharply at
  every zoom level. Its places can be clicked, and a large window has a search and info layers.
- Files on a table may have up to 150 MB, before it was 50 MB.
- The game master can replace the file of an image or battlemap with a new version. Position, grid, fog and the
  explored area stay.
- The table notices a connection that died without being closed and connects again after about 20 seconds.

## [0.35.0] - 2026-12-30

### Worlds
- The old game values of wiki pages, unused since 0.34.0, are deleted from the database.

## [0.34.0] - 2026-12-30

### Worlds
- The old game values of wiki pages are gone from the admin. Foes have had values of their own since July 2025.

## [0.33.1] - 2026-12-30

### Worlds
- `create_person_original` lets an original keep an object from outside its extensions if the copied character
  has it already, and names it in its output. New objects still have to be in the extensions.
- An original made from a character no longer names the author of that character's image, which it doesn't
  take along.
- When a wiki page is deleted, its subpages lose its name in the search results at once. Until now they kept
  it until the next night.

## [0.33.0] - 2026-12-30

### Worlds
- An inactive wiki page is only there for those who may edit the world. Until now everyone who could read the
  world found it in the lists and could open it. Its active subpages stay, and their path leaves it out,
  in the search results too.
- `create_person_original` can take the approved values of a person from a file (`--values`). It creates
  nothing if the finished sheet differs from them.

## [0.32.0] - 2026-12-30

### Campaigns
- Two actions at the same moment no longer get in each other's way. Two brews used the same ingredients, a
  new content warning vanished when another one was moved, homebrew was deleted although a character had
  just taken it, and the second click on the table button could end in an error.

### Worlds
- The page a world names for its persons lists all of them below its text, sorted by name. The cards say who
  has game values.
- Approved openings of several foes and gods can be moved into the wiki from one file
  (`move_texts_to_wiki`, which replaces `move_text_to_wiki`), and `list_entity_openings` compares the texts
  of all gods with their wiki pages. `saved_texts restore` can take back single objects.

## [0.31.0] - 2026-12-30

### Characters
- When you duplicate a character, the copy belongs to you. Until now a game master who duplicated the
  character of a player made a second character for that player.
- A copy of a character starts without the latest initiative roll of the character it was made from.
- A character without a description or an image of its own shows those of the wiki page it is linked to:
  on the sheet and its PDF, in campaigns and plots, on the tables, on the start page and in the search.
  The forms say so at the empty field.

### Worlds
- Deleting a wiki page or a world takes no text or image away any more. A foe and a god hold on to their
  page until their links are released, which the admin does for a page or a whole world at once. They
  and the copies of a character then keep the text and image they showed.
- A text or an image that not everyone could read, as in a private or inactive world, is not written into
  a foe, a god or a character. Such links stay when the others are released. If the page is deleted, the
  copies of its character lose what they showed, and the admin says beforehand how many there are.
- The original of a person is deleted with its wiki page. If a page gets another original, the admin asks
  whether the old one is deleted or becomes a character of its own.
- A wiki page can't be switched off while others show its text or image.
- A foe or a god without a description or an image of its own shows those of its wiki page: the first
  paragraph, at most 80 words, and the page's own image. This holds on the cards and pages, in
  campaigns, on the tables, on the character sheet and in the search. Texts and images
  of a private world only show to those who may read its wiki.
- A character sheet opens again if the character's god has no image.
- The wiki page of a person can show their game values: lineage, occupation, the main values and a link to
  the character sheet. The box is closed at first, because it contains spoilers. On that sheet nobody can
  change counters, spend protection, brew, use a brew or save an initiative roll.
- Game masters copy such a person from the wiki page into one of their own plots, as an NPC. The person on
  the wiki page stays as they are.

### Interfaces
- Wiki pages can be marked as pages about persons (`is_person`), and a world names the page that lists them
  (`persons_page`). `/worlds/<world>/persons/index.md` lists the persons of a world. Who may edit the world
  can create the original of a person there, the character with their game values.
- The document of a character says whether it is an original or a copy (`is_original`, `wiki_page`, `original`).
- The document of a foe names its wiki page (`wiki_page`), and superusers can set it. `inherited` marks
  the description and image that a foe, an entity or a character takes from its wiki page. For a character
  only its editors learn which page that is.

## [0.30.1] - 2026-12-29

### Rules
- The search finds the rules only in the text of the uploaded rulebooks. The old chapter texts are gone, also
  from the admin. A book uploaded without its sections has no hits.

## [0.30.0] - 2026-12-29

### Worlds
- The text of chronicles and of adventures in the library is larger on large screens, so the lines are
  shorter. The edges of the pages stay where they are.
- The columns of a table in a chronicle or an adventure have space between them. On the phone a wide
  table scrolls by itself, the page stays in place.

### Rules
- The search finds the rules in the text of the current rulebooks and opens the PDF at the page of the
  section. Each world's site searches its own book, phasesix.org that of Phase Six. Until a book has been
  uploaded with its sections, the search names the chapter and opens the PDF at the start.
- The old web pages of the rule chapters are gone. Their addresses lead to the downloads of the rulebooks.

### API
- `/api/upload_rulebook` takes the text of the book as `sections` with an online PDF, for the search.
  An online PDF without it removes the stored sections of that world and language.

## [0.29.1] - 2026-12-29

### Security
- The windows for a rest and for weapon modifications opened for everyone who called them by the number
  of a character, even for the characters of a plot whose sheet they may not see. The form for the image
  revealed the name of such a character. All three now refuse access.

### Worlds
- The text of wiki pages, worlds, chronicles and adventures and the chapters of the rulebook are
  left-aligned instead of justified. Only long words are hyphenated. Wiki pages, worlds, chronicles and
  adventures follow the rules of the language they are written in, even if the rest of the page is
  shown in another language.
- The complexity of an adventure is no longer cut off on its page in the library and in a chronicle.

## [0.29.0] - 2026-12-29

### Rules
- A spell with a duration but no unit shows only the duration, without "None" after it. This holds
  on the cards, the detail page, the character sheet and in the rulebook.
- The page of a foe shows its values, features and actions as its card does, only larger, with a
  large image that opens in full size with a click. A portrait image stands beside the text and a
  landscape one above it. Without an image the text runs in two columns.
- On Tirakan the labels and headings in the values of a foe are set in the normal text font, because
  the blackletter capitals were hard to read.

### Worlds
- A wiki page is as wide as its header on large screens. The text runs over two of three columns,
  the image and the values of a foe stand in the third, and the subpages take the same three columns.
  A page without a text shows its subpages beside the image.
- A wiki page with two or more headings has a table of contents beside the text on large screens. It
  stays in view and marks the section you are reading. Every heading has an anchor to link to.
- The page of a world, a chronicle, an adventure in the library and the invitation to write a world
  are as wide as their header on large screens. A world shows its image and a table of contents
  beside its description, and a chronicle its contents beside the story.
- The names of the values of a foe no longer break in the middle of a word beside a wiki page.

## [0.28.2] - 2026-12-29

### Accounts
- After logging in you return to the page you came from. The login link in the navigation remembers
  the page, and a mistyped password no longer loses it.

## [0.28.1] - 2026-12-25

### Security
- Django is updated to 6.1.4, and the server image is built on current base images.

## [0.28.0] - 2026-12-23

### MCP
- Staff users can send any number of requests. Everyone else can still send 120 per minute.

## [0.27.0] - 2026-12-23

### MCP
- Weapon modifications have documents of their own at `/weapon-modifications/<id>.md`, with their
  name, description and rules in German and English, their type, price and keywords, and the weapon
  types they fit. Superusers can change them and create new ones in
  `/extensions/<identifier>/weapon-modifications/index.md`. The weapons of a character link to
  them, and the search finds them.

## [0.26.0] - 2026-12-23

### Homebrew
- The forms for homebrew weapons, riot gear and items say what belongs in the description (looks,
  origin, story) and what in the rules (what it does in play, such as tests, bonus dice or
  conditions). This holds for new homebrew, for editing it in the campaign, for the plot lore of a
  master plot and for the review on the curators desk.

### Rules
- A spell that lasts exactly 1 shows its unit in the singular, such as "1 hour" instead of
  "1 hours". This holds on the cards, the detail page, the character sheet and its PDF, and in the
  rulebook.

### MCP
- Spell templates, the modifications for spells, have documents of their own at
  `/spell-templates/<id>.md`, with their rules, spell points, category, quote and modifiers in
  German and English. Superusers can change them and create new ones in
  `/extensions/<identifier>/spell-templates/index.md`. The lists on a character link to them, and
  the search finds them.
- The unit of a spell's duration can also be written in the singular ("hour", "Stunde").

### API
- The rulebook export gives `duration_unit` in the singular when `duration` is exactly 1. Both
  stay separate keys.

## [0.25.0] - 2026-12-23

### Rules
- The English names of the values a template, quirk, body modification or riot gear changes start
  with a capital, as attributes and skills do: "Rerolls", "Max arcana", "Bonus dice". So do
  "Active" and "Passive" for body modifications.
- Weapons, armour and items have a field for their rules, apart from the description. The rules
  show wherever the description does: on the cards, the detail pages, the character sheet and its
  sidebars. The search finds them, and the homebrew forms have a field for them.

### MCP
- Modifiers are listed with these names. The lower-case ones still work when written.
- The documents of weapons, riot gear and items have a writable field `rules` in German and
  English. It is shown as a section of its own below the description.

### API
- The rulebook export has `rules` beside `description` for weapons, riot gear and items, and
  `ingredient_rules` beside `ingredient_description` for the ingredients of a recipe.
- The rulebook export gives the names of these values in `modifiers` and the `activation` of a body
  modification with a capital in English.

## [0.24.1] - 2026-12-22

### MCP
- The documents of weapons, templates, lineages and other core content, and those of plots, no
  longer name a private world to people who may not see it.

## [0.24.0] - 2026-12-22

### Rules
- A template can have an image of its own for each world. Characters of that world show it on
  every site, and so do the world's own site and its rulebook. Every other world shows the template's own image.

### MCP
- Template documents have an image slot for each world the template can appear in, such as
  `main:tirakan`. `world_images` lists the images there are, and a lineage document links those of
  its variants with their worlds.

### API
- The rulebook export gives `image`, `image_copyright` and `image_copyright_url` of a template for
  the book's world, else those of the template itself.

## [0.23.0] - 2026-12-22

### Rules
- A lineage can have rules of its own that hold for all its variants. They stand once next to the
  lineage in character creation, below the variants to choose from, on the character sheet before
  the variant's rules and on the variant's page.

### MCP
- Lineage documents have the field `rules`. The documents of a lineage's variants and characters
  show it under the lineage's name.

### API
- The rulebook export has `rules` in the `lineage` of a variant, null without any.

## [0.22.0] - 2026-12-22

### Rules
- Templates can have an image. Character creation shows the images of a lineage's variants next to
  the lineage and where you choose the variant, always as the whole figure. The template cards and
  the template's page show it too.
- Where you choose a variant, the cards are shorter and easier to compare: figure, name, quote and
  modifiers. The rules text opens on demand.

### MCP
- Template documents have the image slot `main`, and a lineage document links the images of its
  variants.

### API
- The rulebook export has `image`, `image_copyright` and `image_copyright_url` on every template,
  null without an image.

## [0.21.0] - 2026-12-22

### Rules
- A lineage can have several variants, for example the models of an android. A character has one of
  them, and a lineage with a single variant works as before.
- Character creation asks for the variant in a step of its own if the lineage has several that fit.
  You can change it until you finish the character.
- The admin sets the lineage on the template's page instead of the template on the lineage's page.
  The lineage's page lists its variants, and no template list offers them.
- The admin can hide a template in worlds, as it can hide foes.
- New NPCs and predefined characters ask for the variant if their lineage has several, also over the
  MCP, and the sheet and its PDF show it next to the lineage. A variant only becomes canon if its
  lineage is canon or becomes canon with it.
- A character keeps its variant for good: neither the sheet nor the MCP removes it, only the admin
  changes it.

### MCP
- On a lineage document, the list `variants` replaces `template`. A template document links the
  lineage it is a variant of, and superusers set `hidden_in_worlds` on core templates.

### API
- The rulebook export has `variant_of` on every template: the lineage's id and name, or null.

## [0.20.0] - 2026-12-22

### MCP
- Lineages have documents (`/lineages/<id>.md`) with their values in German and English and the
  template a new character gets, and the search finds them. Superusers change them and create new
  ones in the list of an extension (`/extensions/<identifier>/lineages/index.md`). They cannot be
  deleted there, because their characters would go with them.

## [0.19.0] - 2026-12-19

### Rules
- Staff can hide a foe in single worlds, in the foe's admin page. The foe lists, the pickers of
  characters, plots and tables, the search and the rulebook of those worlds leave it out,
  and everywhere else it stays. Plots and characters that already have the foe keep it, and
  so do its tokens on tables.

## [0.18.0] - 2026-12-16

### Table
- Every table has the new dystopia pack: dice and dice effects, frames for tokens and images,
  table effects, fog, markers, paths, note papers with their fonts, cloths, pings, cursors and
  trails for neon cities, ministries and burnt books. It is always on and needs no installation.

## [0.17.0] - 2026-12-15

### Table
- PhaseSix runs on Taflor 1.7.0. A paper note grows until its whole text shows, and you can
  resize it freely.
- "Try the table" rolls PhaseSix dice, in the test roll in the bar and for initiative. The bar
  above "Try the table" and above the preview of a master plot's table takes the colours of the
  brand's table.

## [0.16.0] - 2026-12-15

### Table
- PhaseSix runs on Taflor 1.6.0.
- The table names a few things the way the rest of it does: the permission for 3D props is now
  called "3D objects" ("3D-Objekte" in German), what players may measure is "Measurements", and
  the English labels use British spelling ("Licence", "centres").
- "Try the table" is back (/table/try/, linked in the footer and on the start page): Taflor's
  demo adventure in the wreckers' sea cave below Kesterby, with PhaseSix characters and foes as
  tokens, in English and German. It runs in the browser without an account, as the game master
  or, with "Player", as a player, and nothing is saved.

## [0.15.0] - 2026-12-12

### Table
- PhaseSix runs on Taflor 1.4.0.
- When a character, a pet, a vehicle or a foe is renamed, its tokens on the tables take the new
  name, live for everyone at the table. A numbered token keeps its number, so "Ghoul 3" becomes
  "Ghast 3". If a foe's tokens show its name in different languages (on German and English
  tables), they keep their names.

## [0.14.1] - 2026-12-12

### Table
- Taflor's audit log is cleaned up every night at 4:45.
- A master plot whose game is archived shows its table as archived in the curators' desk and in
  the chronicle, with a link to restore the game for whoever may edit the plot. Until then no
  new master table is created and the table preview is not offered. A campaign that takes over
  the master plot still gets a copy of its table.

## [0.14.0] - 2026-12-12

### Table
- PhaseSix runs on Taflor 1.3.0.
- Taflor's management pages are at /table/manage/. A game master manages the plugins, the look,
  the documents and the archive of their own games there, with a way back to the campaign or the
  master plot.
- PhaseSix's own table plugins can't be switched off in a game any more.
- A look the game master picks for the game is the one the table shows.
- The tables of an archived game show as archived on the campaign page, in the table list and
  on the start page, and no longer lead to an error page. The game master gets a link to restore
  the game in its settings.
- Taflor's own pages keep Taflor's German words, for example "Zustand" on the dashboard, where
  PhaseSix's "Lebenspunkte" showed before.

### Campaigns
- A campaign page opens again when neither the campaign nor its world or epoch has a picture.

## [0.13.0] - 2026-12-11

### Table
- PhaseSix runs on Taflor 1.1.0.
- Wiki links in table notes and GM info show as links to the wiki page, for worlds the viewer
  may see. Other links show as names.
- Players show as "username (Character)" in the presence list, pings, rulers and cursors.
- Empty pickers tell the game master where tokens, scenes, handouts and wiki pages come from,
  with links to the campaign, the plot or the world.

### MCP
- Wiki links written into table texts and plot texts that come to the table keep their
  `[[slug|Label]]` form instead of being turned into names.

## [0.12.2] - 2026-12-10

### Characters
- NPCs may have any number of contacts. Their sheet shows the number of contacts without a
  limit and always offers "Add a contact", and the MCP no longer refuses more. Player
  characters keep their limit.

## [0.12.1] - 2026-12-10

### Characters
- Wiki links in a character's backstory and in the descriptions of their contacts link to the
  wiki page instead of showing as `[[...]]`. An unknown page shows its name, and so does the
  shortened contact text.
- Wiki links on the character sheet, in its notes too, only link for viewers who may see the
  character's world. Everyone else sees the names without links.

## [0.12.0] - 2026-12-10

### Characters
- Weapons, armour and shields at 0 % condition are broken, as the rulebook's new rule on gear
  condition says. The sheet marks them as broken. A broken weapon offers no attack or parry
  roll, at the table neither. Broken armour gives no protection but still counts for
  encumbrance, and a broken shield gives no cover. Above 0 % the condition changes no value.
- Damaging, repairing or equipping armour updates the protection in the header and the cover
  in the combat tab right away.
- The PDF sheet and the MCP character document show broken gear and leave it out of protection.

## [0.11.3] - 2026-12-09

### Table
- A player who took a pregen owns its token on the campaign's tables: they can move it and roll
  its initiative, and it clears the fog of war.
- Plot texts that come to the table show the names of wiki pages instead of `[[...]]` links.
- When the game master rolls for a foe whose token is hidden, the roll no longer names the foe,
  neither at the table nor on the campaign page, in the roll history or on Discord.
- Roll descriptions at the table no longer show Markdown asterisks, and initiative rolls no
  longer show a success count.

### MCP
- Uploads to a table answer with the path of the new object's document and of the kept handout
  or location.
- Wiki links written into table texts are turned into names.

## [0.11.2] - 2026-12-09

### Campaigns
- A player who already plays in a campaign sees their character when they open the invite link
  again, instead of the join dialog, and can't take a second pregen. A dead or archived
  character doesn't count.
- After taking a pregen, a message names the character and the campaign.
- The campaign page tells visitors that joining needs the game master's invite link.

### Characters
- On a phone, the character wizard keeps the points left and the finish button in view.
- Finishing a character with unspent points asks first and says that the rest becomes
  reputation.

### Accounts
- The activation page fits players who come from an invite, and the sign-up button stays inside
  the form on a phone.

## [0.11.1] - 2026-12-09

The table runs on Taflor 1.0.1.

### Table
- Markers and 3D props no longer sit on a box.

## [0.11.0] - 2026-12-09

The table runs on Taflor 1.0.0. Its new database table for server extensions stays empty on
PhaseSix.

### Table
- The dice log names a player's own roll.
- The dice in the roll card and in the dice log are sorted highest first again.
- Long rows in the dice log wrap their dice.

## [0.10.2] - 2026-12-08

### Characters
- A pet rolls with its own minimum roll (5+) on the character sheet and on the table. It no longer
  takes its owner's minimum roll.

## [0.10.1] - 2026-12-08

The table runs on Taflor 0.12.2.

### Table
- A rotated path, measurement, image or note that the fog of war only partly covers is now hidden
  from players.

## [0.10.0] - 2026-12-08

The table runs on Taflor 0.12.1.

### Table
- The token picker's heading now reads "Tokens".
- While a GM drags an object into the fog of war, players no longer see it move there.

## [0.9.0] - 2026-12-08

The table runs on Taflor 0.11.0. Its new database tables for documents and the roll log stay empty
on PhaseSix.

### Table
- A table roll now takes the minimum roll of the rolling character, as on the character sheet.
  Foes and pets roll with 5+.
- The fog of war also hides long objects that only reach into a fogged area with one end.

## [0.8.2] - 2026-12-08

### Table
- A roll on the table takes its minimum roll from the rolling character, never from what the
  browser sends. With Taflor 0.10.0 nothing changes yet: table rolls keep the minimum roll 5+.

## [0.8.1] - 2026-12-07

The table runs on Taflor 0.10.0. Nothing changes for players or GMs.

## [0.8.0] - 2026-12-07

The table runs on Taflor 0.9.0. Its new database tables stay empty on PhaseSix, and nothing
changes for players or GMs.

## [0.7.0] - 2026-12-07

The table runs on Taflor 0.8.0. PhaseSix now draws its own marks on the tokens (civic stars and
status effects) and the foe badges in the GM's token picker, and they look as before.

### Table
- The status effects on a character's token show their icons again.
- A table opens a little faster: a token's initiative is only looked up when it joins a combat.

## [0.6.2] - 2026-12-07

### Table
- A roll on the table always reaches the table, even when it can't be saved in the campaign's
  roll log. In a combat, every token rolls its initiative.

## [0.6.1] - 2026-12-07

The table runs on Taflor 0.7.1.

### Table
- A table opens faster, above all for the GM of a campaign with many characters and foes.
- Creating a campaign table with many characters, NPCs and foes is faster: its starting
  layout goes onto the table in one step.
- A pet's initiative roll from its sheet counts in the combat again when the pet's token is
  in it. Only the first roll counts, as before the switch to Taflor.
- After a reload, the GM's table still shows which pictures were kept as a handout or location.
- Rolls on the table go to the campaign's Discord again: dice tray rolls and initiative, as
  before the switch to Taflor. A roll for a hidden token stays off Discord.
- No roll waits for Discord any more, on the table or on a character sheet.

## [0.6.0] - 2026-12-06

### Table
- The virtual table runs on Taflor 0.6.0, the table that was split off from PhaseSix as a VTT of
  its own. Campaign tables and master tables keep their maps, tokens, notes, dice and fog of war.
  Tokens still follow their characters, foes, pets and vehicles.
- Each brand domain opens the table in its own skin: PhaseSix, Nexus, Tirakan and Sternlos.
- A roll from a character sheet shows up once in the dice log of every table of the campaign.
- The sheets of characters, foes, pets and vehicles open from their tokens, and a roll from a
  sheet lands on that token. A foe's or pet's protection and health are set on its sheet.
- Staff open a master plot's table on the curators desk. The read-only preview of a master table
  is only for those who may read its chronicle.
- Someone who may not join a table gets a way back to the start page.
- A picture kept as a handout or location follows when the handout or location is renamed or
  deleted.
- A new campaign table starts as before: the campaign's picture as a locked map, the player
  characters' tokens, a welcome note, and a hidden GM note with the plot's NPCs and foes as hidden
  tokens. Master tables start empty.
- Adopting a master plot copies its tables with their tokens, handouts and locations. Deleting a
  campaign or plot deletes its tables and their files.
- Known gap: pets don't join the combat initiative until Taflor 0.7.0.

### Accounts
- Log in with PhaseSix: PhaseSix is an OpenID Connect issuer now. Under `/oidc/clients/` you
  register your own Taflor instances, and people log in there with their PhaseSix account. The
  login page names the instance and says that a user registered it and PhaseSix has not verified
  it.

### MCP
- The MCP's table documents (`/tables/<id>.md`, `sources.md`, new tables with their starting
  layout) work as before.

### Removed
- The sandbox table at `/table/try/` is gone, and so are the links to it on the start page, in
  the footer and on the activation page.

### Operations
- The upgrade needs 0.5.2 (pass 1) first. `migrate.sh` runs `taflor_adopt_tables` before
  `migrate`, which then applies Taflor's own migrations and PhaseSix's links to it.
- Releases install `taflor-server` 0.6.0 from PyPI.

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

[Unreleased]: https://lorebase.eu/sven/phasesix/compare/0.37.0...main
[0.37.0]: https://lorebase.eu/sven/phasesix/compare/0.36.1...0.37.0
[0.36.1]: https://lorebase.eu/sven/phasesix/compare/0.36.0...0.36.1
[0.36.0]: https://lorebase.eu/sven/phasesix/compare/0.35.0...0.36.0
[0.35.0]: https://lorebase.eu/sven/phasesix/compare/0.34.0...0.35.0
[0.34.0]: https://lorebase.eu/sven/phasesix/compare/0.33.1...0.34.0
[0.33.1]: https://lorebase.eu/sven/phasesix/compare/0.33.0...0.33.1
[0.33.0]: https://lorebase.eu/sven/phasesix/compare/0.32.0...0.33.0
[0.32.0]: https://lorebase.eu/sven/phasesix/compare/0.31.0...0.32.0
[0.31.0]: https://lorebase.eu/sven/phasesix/compare/0.30.1...0.31.0
[0.30.1]: https://lorebase.eu/sven/phasesix/compare/0.30.0...0.30.1
[0.30.0]: https://lorebase.eu/sven/phasesix/compare/0.29.1...0.30.0
[0.29.1]: https://lorebase.eu/sven/phasesix/compare/0.29.0...0.29.1
[0.29.0]: https://lorebase.eu/sven/phasesix/compare/0.28.2...0.29.0
[0.28.2]: https://lorebase.eu/sven/phasesix/compare/0.28.1...0.28.2
[0.28.1]: https://lorebase.eu/sven/phasesix/compare/0.28.0...0.28.1
[0.28.0]: https://lorebase.eu/sven/phasesix/compare/0.27.0...0.28.0
[0.27.0]: https://lorebase.eu/sven/phasesix/compare/0.26.0...0.27.0
[0.26.0]: https://lorebase.eu/sven/phasesix/compare/0.25.0...0.26.0
[0.25.0]: https://lorebase.eu/sven/phasesix/compare/0.24.1...0.25.0
[0.24.1]: https://lorebase.eu/sven/phasesix/compare/0.24.0...0.24.1
[0.24.0]: https://lorebase.eu/sven/phasesix/compare/0.23.0...0.24.0
[0.23.0]: https://lorebase.eu/sven/phasesix/compare/0.22.0...0.23.0
[0.22.0]: https://lorebase.eu/sven/phasesix/compare/0.21.0...0.22.0
[0.21.0]: https://lorebase.eu/sven/phasesix/compare/0.20.0...0.21.0
[0.20.0]: https://lorebase.eu/sven/phasesix/compare/0.19.0...0.20.0
[0.19.0]: https://lorebase.eu/sven/phasesix/compare/0.18.0...0.19.0
[0.18.0]: https://lorebase.eu/sven/phasesix/compare/0.17.0...0.18.0
[0.17.0]: https://lorebase.eu/sven/phasesix/compare/0.16.0...0.17.0
[0.16.0]: https://lorebase.eu/sven/phasesix/compare/0.15.0...0.16.0
[0.15.0]: https://lorebase.eu/sven/phasesix/compare/0.14.1...0.15.0
[0.14.1]: https://lorebase.eu/sven/phasesix/compare/0.14.0...0.14.1
[0.14.0]: https://lorebase.eu/sven/phasesix/compare/0.13.0...0.14.0
[0.13.0]: https://lorebase.eu/sven/phasesix/compare/0.12.2...0.13.0
[0.12.2]: https://lorebase.eu/sven/phasesix/compare/0.12.1...0.12.2
[0.12.1]: https://lorebase.eu/sven/phasesix/compare/0.12.0...0.12.1
[0.12.0]: https://lorebase.eu/sven/phasesix/compare/0.11.3...0.12.0
[0.11.3]: https://lorebase.eu/sven/phasesix/compare/0.11.2...0.11.3
[0.11.2]: https://lorebase.eu/sven/phasesix/compare/0.11.1...0.11.2
[0.11.1]: https://lorebase.eu/sven/phasesix/compare/0.11.0...0.11.1
[0.11.0]: https://lorebase.eu/sven/phasesix/compare/0.10.2...0.11.0
[0.10.2]: https://lorebase.eu/sven/phasesix/compare/0.10.1...0.10.2
[0.10.1]: https://lorebase.eu/sven/phasesix/compare/0.10.0...0.10.1
[0.10.0]: https://lorebase.eu/sven/phasesix/compare/0.9.0...0.10.0
[0.9.0]: https://lorebase.eu/sven/phasesix/compare/0.8.2...0.9.0
[0.8.2]: https://lorebase.eu/sven/phasesix/compare/0.8.1...0.8.2
[0.8.1]: https://lorebase.eu/sven/phasesix/compare/0.8.0...0.8.1
[0.8.0]: https://lorebase.eu/sven/phasesix/compare/0.7.0...0.8.0
[0.7.0]: https://lorebase.eu/sven/phasesix/compare/0.6.2...0.7.0
[0.6.2]: https://lorebase.eu/sven/phasesix/compare/0.6.1...0.6.2
[0.6.1]: https://lorebase.eu/sven/phasesix/compare/0.6.0...0.6.1
[0.6.0]: https://lorebase.eu/sven/phasesix/compare/0.5.2...0.6.0
[0.5.2]: https://lorebase.eu/sven/phasesix/compare/0.5.1...0.5.2
[0.5.1]: https://lorebase.eu/sven/phasesix/compare/0.5.0...0.5.1
[0.5.0]: https://lorebase.eu/sven/phasesix/compare/0.4.0...0.5.0
[0.4.0]: https://lorebase.eu/sven/phasesix/compare/0.3.0...0.4.0
[0.3.0]: https://lorebase.eu/sven/phasesix/src/tag/0.3.0
