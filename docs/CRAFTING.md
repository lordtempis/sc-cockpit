# Crafting in SC Cockpit

## Integration and evidence

The desktop reader uses a Python standard-library HTTP server, SQLite session recordings and a vanilla JavaScript Operations Desk. Its tray selects an installation and passes the game executable to the reader. The existing death/activity reader follows the current file and resets its in-memory session on rotation. Blueprint recovery needs durable, transactional file offsets and access to backups. Crafting therefore uses an independent journal cursor, the existing structured login and HUD notification formats, the selected installation and the existing local application-data directory. It does not depend on a live gRPC connection. The read-only tablet listener has its own route allowlist. Personal collections and mutation endpoints belong exclusively to the host.

On 2026-12-02 a read-only inspection of the local LIVE backups found 140 English award notifications. The tag was SHUDEvent_OnNotification and the quoted message began with Received Blueprint. Queue numbers are notification metadata. Some records have an all-zero MissionId. The log provides neither a blueprint UUID in this message nor an inventory enumeration. A connection to BlueprintLibraryService alone is not an award. Build numbers in BackupNameAttachment and patch strings in FileVersion are independent evidence.

## Community research

Repository metadata and READMEs checked 2026-12-02. Dates below are last pushes observed, not guarantees of support. No tracker implementation or third-party catalogue dump is vendored.

| Project | Last push | Observations and licensing |
| --- | --- | --- |
| [BP Extractor](https://github.com/fectoid/bpextractor) | May 25 | Live tail, rotation, backups and persistent CSV. GPL-3.0. |
| [SC Blueprint Finder](https://github.com/Gcat1425/sc-blueprint-finder) | May 4 | Canonical HUD notification, earliest-by-name CSV and optional player column. No declared repository license. |
| [Basetool extractor](https://github.com/krt-profit/basetool-sc-extractor) | Nov 8 | Log extraction and optional uploads. Archived in favor of VerseKit. GPL-3.0. |
| [SC Toolkit](https://github.com/D3adly/sc-toolkit) | Nov 30 | Session logs and grouped blueprints, optional account sync. GPL-3.0. |
| [NexusApp](https://github.com/T3SoD/NexusApp) | Dec 1 | Offline catalogue, log unlocks and exchangeable personal libraries. MIT source. |
| [Fabrication Kiosk](https://github.com/Shogy-hr/sc-blueprint-tracker) | Dec 2 | Patch-updated kiosk and data generation. GPL-3.0 source. |
| [VerseKit](https://github.com/Xharig/VerseKit) | Dec 2 | German and English award messages, mission and ingredient data. GPL-3.0 code. Upstream documents separate restrictions on its data provider. |
| [Dumper](https://github.com/Sinedrone-Sentinel/dumpers_repo/blob/main/docs/DATA_SOURCES.md) | Dec 2 | Game-extracted record IDs, recipes, mission links and ambiguous-name audit. Apache-2.0 source, separate proprietary engine and trademark terms. |
| [SCLogMate](https://github.com/gOOvER/SCLogMate) | Nov 28 | Live logs, promotions, contracts and blueprint progress. README declares AGPL-3.0. |
| [Forge](https://github.com/SeekND/Forge) | Nov 17 | Patch-specific crafting JSON, mission probabilities and manual local ownership. No declared repository license. |

The three offline reference records identify the example weapons by individual factual identifiers cross-referenced against [game blueprint records](https://github.com/Sinedrone-Sentinel/dumpers_repo/blob/main/src/data/game-blueprints.json). They are a partial reference, not a census of obtainable rewards. The optional catalogue refresh reads the public [Star Citizen Wiki blueprint API](https://docs.star-citizen.wiki/) directly on the user's computer. Its [resource definition](https://github.com/StarCitizenWiki/API/blob/develop/app/Http/Resources/Game/Blueprint/BlueprintResource.php) distinguishes output-item and blueprint UUIDs, default access, mission links and recipe components. Store provenance with each version. Game data belongs to its respective owners. Upload only catalogue files you are entitled to use.
