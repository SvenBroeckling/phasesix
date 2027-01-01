# Kanuba maps in Taflor

This plugin shows maps made with Kanuba on a [Taflor](https://taflor.org) table. It needs Taflor 1.12 or newer.

A map file is a WebP picture that also contains all tiles, places and states. It lies on the table like any other picture. The plugin draws the tiles over it that fit the zoom, so you can zoom in to every street, and you can click on places. It also opens the map in a large window with a search.

## Installing

Only an administrator of the Taflor instance can install the plugin, because it runs code in the table page.

1. Download `kanuba-taflor-<version>.zip` from the [releases of Kanuba](https://lorebase.eu/sven/kanuba/releases).
2. Upload it under Management > Plugins, or run `taflor plugin install kanuba-taflor-<version>.zip --trust-code`.
3. Switch the plugin on in the settings of your game.

## Showing a map

1. In Kanuba, open the export and choose "Virtual tabletop". You get one file that ends in `.webp`. If the map has topics for the game master, there is a second file with `-gm-` in its name.
2. Drop the first file onto the table. You can use it as a battlemap, with grid and fog.
3. Zoom in and click on a place. A card shows its name, a short text and a link.

The globe in the bar at the bottom opens the list of the Kanuba maps on this table. There you can hide info layers and open a map in the large window. You can also right-click the map and choose "Open Kanuba map" or "Layers of the map". Players can do all of this too. The large window opens with the same layers. Hidden layers are stored in your browser and change nothing for the others.

## For the game master

- The list of the maps also has the state of a map, such as the year. The state you choose is shown to everyone.
- Below each layer you can set whether the players can see it. A layer that is off in Kanuba stays hidden from them until you show it.
- The card of a place has "Create a note". This puts a GM info with the name, text and link on the place. Players never receive it. The card still knows the note after you have renamed it or turned it into a normal note.
- If the map is a battlemap, its menu has "Set the distances of the map". The grid then measures real distances. This works for maps in metres or kilometres, if a cell is not larger than 1000 metres.

## Large files

Taflor accepts files of up to 50 MB unless its administrator allows more with `TABLE_MAX_UPLOAD_MB`. In the export, "Limit the file size" leaves out the deepest zoom levels until the file fits. On the command line this is `--max-mb 50`.

## Secrets

The topics for the game master are in the second file. Drop it onto the table and choose "Hide from players" in its menu. The plugin finds the file and shows its topics on the map, but only to you. It warns you when the file is not hidden.

Warning: do this while no player is at the table. Until the file is hidden, every player at the table receives its address, and the address still works afterwards. Anyone who has the file can read the topics. Taflor does not send hidden objects to players who come later.

A layer that you hide from the players, and the other states of the map, are still in the first file. Someone who looks for them on purpose can find them. Mark a topic in Kanuba as "only for the game master" if that must not happen.

The state and the layers for the players are stored with the map on the table. Copies of the map or the table keep them. If you save the map as a handout or a location and put it on a table again later, the defaults from the file apply, also for layers you had hidden.

## Building

```
python3 tools/taflor_plugin.py folder
```

This writes the plugin and a ZIP file into the folder. The version is the one in `meson.build`. The tests need Node, a checkout of Taflor and the two files of an export:

```
TAFLOR=~/taflor PLUGIN=folder/kanuba MAP=map.webp GM=map-gm-0123456789abcdef.webp node --test plugins/taflor/tests/*.mjs
```
