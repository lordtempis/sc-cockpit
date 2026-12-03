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

## Storage, trust and updates

The tracker tails the active log about once a second, imports archives on first launch and checks the archive directory again every five minutes. **Scan logs** requests an immediate incremental pass. **Rebuild from logs** resets the environment’s checkpoints, reparses available files and rechecks catalogue matches. Original logs are opened read-only. An interrupted scan can resume at the last committed chunk. An unreadable file stays eligible on a subsequent pass.

SQLite stores acquisition events, their source occurrences, file checkpoints, catalogue snapshots, confirmed aliases, manual assessments, wishlist flags, wipe dates and an activity journal. One transaction commits each chunk’s new awards with its byte offset. The scanner rechecks file identity, header, prefix, offset and trailing bytes to recognize replacement or truncation. Identical environment, profile, time, original name and supplied identifiers deduplicate an event across copied logs. Separate occurrences remain inspectable. A later original log can supply the raw evidence for an earlier imported summary.

A structured current-character login supplies a local, deterministic key derived from the account and character handle. Each environment has its own namespace. A custom log path without a recognized channel directory starts in UNIDENTIFIED. Choose the correct monitoring environment in settings to scan it into that collection. Files without reliable identity receive a separate unidentified session. The **Local manual collection** lets you track items before the game supplies a profile. Name changes or missing login records can leave evidence in separate profiles. Check the selector before making corrections. Exported native profile keys are pseudonymous and can link two exports to the same profile.

**My blueprints** derives ownership for the selected player and environment. A matched award counts once from the latest recorded wipe onward. With no recorded wipe, the tracker uses all available awards. A manual owned or unowned decision takes precedence until cleared. Current catalogue entries marked available by default appear under **Default access** when the player has no stronger evidence. **Before wipe** holds entries supported only by older awards. The catalogue shows progress toward the obtainable set when the edition declares that set complete.

Unmatched awards appear in the library under their original names. Repeated occurrences with the same name and supplied IDs share a row. Open it to read the evidence or confirm a match. Updating the catalogue automatically moves resolved awards to their blueprint. **Confirm from game list** accepts up to 500 names copied or transcribed from the Fabricator. Preview lists unique catalogue matches, skipped manual decisions and names requiring review. Confirming adds manual ownership records to the selected profile. Omitted names keep their previous state.

The first launch includes three offline identity references. **Download LIVE catalogue** requests the public Wiki game-version record, then pinned blueprint pages. Test channels require an explicit version. A channel mismatch, invalid page, failed request or failed validation leaves the current snapshot available. A blueprint from a Wiki edition can fetch its versioned mission and recipe detail on demand. Later visits use the cached detail. A mission link supports an association. A verified roll, reputation threshold or current obtainability needs its own evidence. Optional Wiki requests contain the public version code, page parameters or blueprint UUID. The provider credits game files, RSI and community contributors, asks projects to credit the API, and specifies noncommercial use. [Star Citizen Wiki developer guide](https://api.star-citizen.wiki/developers)

The local schema is version 2. Opening a supported older database creates a sibling SQLite backup before migration. An unreadable or newer database leaves the dashboard operational and reports an error in Crafting. **Preserve database and recover** moves the database and its sidecars into a dated or uniquely named preservation directory before creating a fresh collection. Keep a full backup of the crafting directory with the app closed if you need raw evidence, checkpoints and catalogue snapshots on another computer.

## Catalogue files

A catalogue is an independently installable UTF-8 JSON document. Import it under **Tracker settings → Local catalogue JSON** in its stated environment. The following is a minimal format example using one of the reference records.

```json
{
  "format": "sc-cockpit.catalogue/1",
  "environment": "LIVE",
  "version": "reference-example",
  "source": "https://github.com/Sinedrone-Sentinel/dumpers_repo/blob/main/src/data/game-blueprints.json",
  "updated": "2026-11-20",
  "complete": false,
  "entries": [{
    "id": "4c5a8d37-1eb2-4395-8c3e-54b8f738639d",
    "name": "Attrition-1 Repeater",
    "size": 1,
    "classification": "E",
    "obtainability": "unverified"
  }]
}
```

An edition requires format, environment, version, source, updated date and unique entries with an ID and name. Optional metadata includes separate string values for the human patch and exact build. Supported entry metadata includes output item ID and class, aliases, category, subcategory, manufacturer, size, classification, description, acquisition sources, missions, contractor, faction, reputation, probability, recipe, materials, quality, craft_time_label and the boolean is_available_by_default. Supply localized or former names as explicit aliases. Omit unknown fields. The supported obtainability values are `obtainable`, `internal`, `deprecated`, `unobtainable` and `unverified`. Set `complete` only when a source establishes the complete obtainable set for that edition.

The active version includes a digest of the content. Earlier snapshots preserve renames and evidence for removed records. Matching considers blueprint IDs, reviewed aliases, unique output item IDs, exact names, aliases and normalized names. It preserves variant words and numbers, recognizes weapon and ship-component display prefixes such as `[E-S1]` and `[MIL-S2-A]`, checks known classification and equipment size, and uses build evidence to disambiguate. An unknown explicit identifier or a tie stays unresolved. A reviewed alias applies to the chosen profile and environment. The default scope is the observed build. The user can explicitly extend it across builds.

## Exchange formats

**Collection import and export** supports all records or separate ownership, event, unresolved and wishlist exports. A native JSON file has `format: "sc-cockpit.collection/1"`, `environment`, `profile` and a `rows` array. CSV uses the header `format,environment,profile,kind,data`, with the row encoded as JSON in the final cell. Event times use ISO 8601 with an offset.

| Row kind | Contents |
| --- | --- |
| `event` | Original award name and timestamp, source filename, optional item and blueprint IDs, build and patch |
| `ownership` | Stable catalogue ID and manual `owned` or `unowned` decision |
| `wishlist` | Stable catalogue ID |
| `alias` | Confirmed original name, catalogue ID and build scope |
| `reset` | Effective time of the profile’s latest recorded wipe |

Native exports omit raw log lines, absolute paths and account numbers. They carry the information needed to rebuild the collection against a local catalogue. Use **Restore original profile from native backup** to recreate that profile in the selected environment on a new PC. Preview validates the entire file and rolls back its provisional changes. Apply validates it again and inserts nonconflicting rows in one transaction. Existing conflicting manual decisions, confirmed aliases and wipe dates are reported and skipped.

The host also accepts Blueprint Finder’s documented `Time Acquired,Blueprint Acquired` CSV and the optional `PlayerName` column. Select the destination environment and profile and explicitly enable Finder assignment. Mixed handles or a mismatch with a known handle are rejected. That format can contain only the earliest award retained by the originating tracker. Other community formats need a documented sample or specification before an importer can reliably support them. [Blueprint Finder](https://github.com/Gcat1425/sc-blueprint-finder)

## Validation and development status

| Evidence | Result |
| --- | --- |
| Actual local LIVE installation, 1 active log and 521 backups | 140 recognized award candidates, all 140 parsed, 137 distinct original award names, one identified profile, 14 exact builds, zero file errors or duplicate occurrences. Initial scan about 22 seconds, incremental restart about 1.5 seconds on this machine. |
| Independent offline catalogue | Three of the 140 events matched. All three classification-prefixed examples matched the expected blueprint IDs. The other 137 award events retained original evidence for reconciliation. |
| Downloaded Wiki catalogue, 4.10.3-LIVE.13165946, 1,633 entries | The same 140 local award records identified 133 distinct blueprints. Eight additional entries had default access. Four distinct award names remained available for review. |
| Sanitized fixtures based on genuine login and HUD notification lines | Live append, multiple quoted names, incomplete/malformed lines, replacement, copied log rotation, truncation, repeated reads, unknown identity, distinct accounts and channels. The mixed fixture header illustrates independent branch, file version and build fields. |
| Database and catalogue tests | 300 historical files, 3,001 catalogue entries, duplicate rebuild, manual and historical states across a wipe, restarts, conservative identity matching, catalogue rollback, versioned cached details, v1 migration and explicit damaged-database recovery. |
| Application boundary | Production dashboard routes, host-only writes, paired-display rejection, JSON/CSV round trips, dry-run previews and conflict preservation. Windows browser checks exercised library navigation, award evidence, pasted-name preview and confirmation, catalogue search, wishlist changes and tablet isolation. |

Run `python -m unittest discover -s tests` from the repository root. On a Windows machine with Chrome or Edge, `py -3.12 tests/check_browser.py` exercises the rendered dashboard at desktop, narrow and landscape sizes. The December 3 checks included a real Wiki refresh, archived LIVE awards, and rendered layouts at 1440×940, 390×844 and 1024×600. Live appends were tested with sanitized fixtures. The owned count is an inference from available awards and player confirmations.

The next acquisition-planning increment can index versioned mission rewards by blueprint ID and join them to the selected profile’s missing or wishlisted entries. Validate mission IDs, contractor, reputation thresholds and probabilities against one exact build before making route recommendations. Recipe planning can consume the versioned ingredients, tiers, material quality and alternatives after validation against the crafting UI. Inventory and logistics need independent quantity, quality and location evidence. Future crew sharing should use explicit, revocable opt-in projections of stable blueprint IDs and player-selected ownership claims.
