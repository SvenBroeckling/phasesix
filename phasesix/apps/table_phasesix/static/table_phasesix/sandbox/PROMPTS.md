# The demo table's artwork

The battlemap and the three pictures of the demo table (`scene.js`) are AI-generated with FLUX.3
[klein] in ComfyUI on our own hardware. Each was picked out of several runs by eye: strictly
top-down for the battlemap, the same ink-and-paint look for all four, no text, no people, no
melted objects. They are released under CC0 1.0 by Sven Bröckling (`LICENSES/CC0-1.0.txt`), and
the table says that they are AI-generated.

Workflow: the `flux3_klein_t2i.json` graph of `docs/assets.md`, one image per run.

- diffusion model `flux3-image-klein-int8-convrot.safetensors` (UNETLoader, weight dtype default)
- text encoder `qwen3vl_4b_int8_convrot.safetensors` (CLIPLoader, type `flux3`)
- VAE `flux2-vae.safetensors`
- `EmptyFlux2LatentImage`, KSampler: 16 steps, cfg 1, sampler `euler`, scheduler `simple`,
  denoise 1, an empty negative prompt

The PNGs went to WebP with Pillow (`method=6`): the battlemap at its full 1920 × 1344 with
quality 78, the pictures scaled to 840 × 560 (twice their size on the table) with quality 80.

## sea-cave.webp

The battlemap: 1920 × 1344, seed 1301. It covers 20 × 14 cells of 64 px, so a cell is 96 px of
the image. Barrels, crates and a table came out with their sides showing in most runs, so the
prompt leaves them out: everything on the floor lies flat.

> Top-down tabletop role-playing game battle map of a sea cave used by wreckers, a straight
> vertical bird's-eye view from high above, orthographic, flat like a plan drawn on paper.
> Everything lies flat on the ground and shows only its top. Rough grey rock walls seen from above
> enclose a sandy cave floor with two small tide pools, one at the upper left and one at the
> bottom middle. The right third of the map is dark green sea water that comes into the cave. A
> long straight wooden jetty of planks runs horizontally from the middle of the sand to the right,
> at half the height of the map, and a small rowing boat is moored at the end of the jetty in the
> water, seen straight from above as a symmetric pointed shape with its thwarts across it. Along
> the rock walls lie coils of rope, fishing nets and torn sailcloth spread flat on the sand, and
> broken planks and spars from wrecked ships lying flat. In the middle of the sand lies a square
> wooden hatch cover from a ship, flat on the ground, with a lantern on it that gives warm light.
> At the bottom left a narrow dark passage between the rocks leads out of the map, its sandy floor
> seen from above. Hand-painted digital illustration with fine dark ink outlines, muted natural
> colours of slate grey, sea green and sand, even soft lighting, crisp detail. No grid, no text, no
> people, no creatures, no border, no barrels, no crates, no furniture.

## kesterby.webp

The village at dusk: 1248 × 832, seed 2003.

> A small fishing village of grey stone cottages with slate roofs on a steep cliff above a tiny
> harbour at dusk. A curved stone harbour wall reaches out into the sea and leaves a narrow gap
> where boats come in. Three fishing boats are moored inside, lamps burn warm in many windows, the
> sky is dark blue with storm clouds and the last light of the evening, and the sea outside the
> wall is rough. Hand-painted digital illustration with fine dark ink outlines, muted natural
> colours of slate grey, sea green and sand, warm lantern light. No text, no signature, no border,
> no frame, no people.

## false-light.webp

The lantern on the clifftop: 1248 × 832, seed 3002.

> A stormy night on a grassy clifftop. A single iron storm lantern hangs from the arm of a
> weathered wooden post near the cliff edge and burns bright warm amber, the only warm light in
> the picture. The sky is dark blue with torn storm clouds and a hidden moon, the grass bends in
> the wind. Far below, waves break white on black rocks, and out at sea a dark sailing ship with a
> few small lit windows heads towards the cliffs. Hand-painted digital illustration with fine dark
> ink outlines, muted night colours of slate grey, dark blue and sea green, warm lantern light. No
> text, no signature, no border, no frame, no people.

## cave-mouth.webp

The stair down to the cave: 1248 × 832, seed 4005.

> Seen from a rocky beach at night: a dark cliff of slate in steep vertical layers and long cracks
> rises on the left, and a narrow stair of worn steps carved into the cliff face climbs up and out
> of sight. At the foot of the cliff is the dark arched mouth of a sea cave, with a warm lantern
> glow deep inside. Wet black rocks, seaweed and shallow pools shine in the moonlight, a coil of
> rope and a wooden crate lie at the cave mouth, waves run up the sand on the right. The sky is
> dark blue with storm clouds. Hand-painted digital illustration with fine dark ink outlines, muted
> night colours of slate grey, dark blue and sea green, warm lantern light. No text, no signature,
> no border, no frame, no people.

## tokens/maud-garrow.webp

Added by PhaseSix for its sandbox (`apps/table_phasesix/sandbox.py`): Maud Garrow's token, with
the same workflow at 1024 × 1024, seed 4101, CC0 1.0 by Sven Bröckling like the pictures above.
Cut to her head and shoulders (410 px square around 640, 269) and scaled to 256 × 256, WebP
quality 82.

> Photorealistic portrait of a grim widow in her fifties, the leader of a band of wreckers on a
> stormy coast around 1800. Grey hair tied back under a dark wool shawl, a weathered face with hard
> eyes, a long dark coat, a heavy loaded crossbow held ready in both hands. She stands in a narrow
> rock tunnel of a sea cave, lit warmly from one side by a lantern, wet rock and darkness behind
> her. Moody cinematic lighting, muted colours, sharp detail, full figure from the knees up,
> centred. No text.
