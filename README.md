# Server pack sync

Simple Mod Sync setup for the Fabric 26.3 **Server** client pack at `G:\Minecraft\Server`.

Schema URL:

```
https://raw.githubusercontent.com/MrLabRat/server-pack-sync/master/pack.json
```

## Player setup

1. Create or keep a Fabric 26.3 instance with Fabric Loader 0.20.1 and Java 25.
2. Put `simplemodsync-fabric-26.3-1.4.2.jar` in the instance `mods` folder.
3. Launch once, open Simple Mod Sync, and paste the schema URL above.
4. Restart when the mod asks. After that, launch the game to pull pack updates.

Personal files stay local: `options.txt`, `config/`, shader choice, Xaero waypoints, and extra mods you added yourself.

The first sync downloads pack mods and resource packs under `sv-` names, then removes the old pack filenames. Extra mods with different filenames are left alone.

## Updating the pack

1. Change mods in `G:\Minecraft\Server\minecraft\mods`, or resource packs in `G:\Minecraft\Server\minecraft\resourcepacks`.
2. Run `python generate_schema.py`.
3. Commit and push `pack.json`.
4. Tell players to launch the game.

Disabled jars such as Essential are skipped. When a pack file is removed, keep a removal entry for it until every player has launched once.
