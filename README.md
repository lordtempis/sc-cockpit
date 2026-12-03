# SC Cockpit

SC Cockpit is a Windows tray app that displays live Star Citizen telemetry in your browser on the same PC. Use it to monitor player vitals on foot or in EVA, check flight instruments from a ship, and record a session for later playback.

**[Download SC Cockpit v1.2.0 for Windows x64](https://github.com/lordtempis/sc-cockpit/releases/download/v1.2.0/SC-Cockpit-Windows-x64.exe)** · [All releases](https://github.com/lordtempis/sc-cockpit/releases)

## First launch

1. On Windows 10 or 11 (x64), save the EXE in a folder you plan to keep. Python is bundled.
2. Double-click **SC-Cockpit-Windows-x64.exe**. The **Overview** page opens in your default browser. Look for the navy-and-teal cockpit icon near the Windows clock, under the overflow arrow if necessary.
3. To try it with the game closed, right-click the tray icon and choose **Use demo telemetry**. The dashboard shows **DEMO · SIMULATED**. Choose **Use live telemetry** in the same menu when you’re ready to connect.

## Connect to Star Citizen LIVE

1. Close Star Citizen and fully quit the RSI Launcher, including its tray icon.
2. Open PowerShell and run this one-time command for your Windows account.

   ```powershell
   setx GRPC_CLIENT_SERVER_ENABLED true
   ```

3. Reopen the RSI Launcher, start Star Citizen LIVE, and enter the game. Open the in-game console (the key below Esc on a US keyboard) and enter this command.

   ```text
   server.game.telemetry.enabled 1
   ```

4. In SC Cockpit, click **LIVE SOURCE** beside the Light/Dark switch. **Telemetry diagnostics** should show **Receiving telemetry** and a recent packet. Check Health and Oxygen on foot, then take the pilot seat to see which flight instruments your ship reports.

**Custom game location.** SC Cockpit checks the running game and the RSI Launcher’s recent install location. If detection misses your installation, right-click the tray icon, choose **Locate game**, and select `LIVE\Bin64\StarCitizen.exe` inside your Star Citizen folder. The app remembers your selection.

## Use the dashboard

The dashboard opens on **Overview**.

| Tab | What you can see |
| --- | --- |
| **Overview** | Player and flight instruments, active warnings and recent events. Use the cards to open Player, Flight Deck or Ship Systems. Open Event Log from Recent events. |
| **Controls** | Pilot, Ship Systems and On Foot / EVA panels show reported states. Game input is unavailable. |
| **Operations** | Room availability, assignment and check-in status. Local contract objectives appear when reported. Multiplayer rooms are pending. |
| **Sessions** | Record, bookmark and review sessions on the host PC. Seek to a bookmark or recorded event to inspect readings and speed history. |
| **Crafting** | See your blueprint library from game logs, check recipe materials, browse the catalogue and maintain a wishlist on the host PC. |

The Light/Dark switch applies across tabs and remembers your choice. Closing the browser leaves the reader running. Double-click the tray icon to reopen the dashboard. To run quietly at sign-in, enable **Start with Windows** in the tray menu and keep the EXE in its chosen folder. **Quit SC Cockpit** finishes any active recording and exits the app.

## Track blueprints

Open **Crafting → My blueprints** on the PC. The tracker reads the game's active log and backups as soon as it has an installation path. The game can be closed for a historical scan. Blueprint tracking works independently of the telemetry console command.

1. In **Tracker settings**, check the active log path, environment and scan progress. For a custom installation enter the folder containing `LIVE` or `PTU`, choose the monitoring environment and save.
2. Select your player and environment. **Download LIVE catalogue** expands the three offline references using Star Citizen Wiki and automatically matches existing awards. For a test channel, enter its exact Wiki version code in settings. Cached records work offline.
3. **My blueprints** counts each identified blueprint once. Open a row to see the award or manual confirmation behind it. The library also shows default-access recipes and unmatched awards. Open an unmatched name to inspect the original log and select a catalogue match.
4. For unlocks missing from your logs, use **Confirm from game list**. Paste names from your in-game Fabricator, review the unique matches, and confirm them together. You can change individual ownership and wishlist entries from a blueprint’s detail view.
5. After a wipe, record it in **Tracker settings**. Older awards move to **Before wipe** until you earn or confirm the blueprint again. Manual ownership decisions take precedence. **Activity** records imports, matches and corrections.

Windows stores the collection under `%LOCALAPPDATA%\SC-Cockpit\crafting`. Acquisitions prove that an award appeared in a game log at a particular time. Server-side inventory and the complete obtainable total are unknown from these logs. See the [tracker guide, formats and validation results](docs/CRAFTING.md).

## Check for updates

Starting with the 1.2.0 beta, the Windows tray checks this repository’s latest stable GitHub release shortly after startup and once a day while running. You can also choose **Check for updates…** in the tray menu. If a newer stable version is available, choose **Download** and confirm.

SC Cockpit verifies the file size and SHA-256 digest supplied by GitHub and opens the downloaded file’s folder under `%LOCALAPPDATA%\SC-Cockpit\updates`. When you’re ready to install, quit the tray app, replace your EXE in its usual location (extract a ZIP first if applicable), and start it again. Earlier versions get their first updater-enabled build from the releases page once published.

## Understand a missing reading

Click the feed badge beside the theme switch to check the source, connection, last packet age and individual fields. **Waiting for first sample** means the reader has yet to receive a frame. After five seconds without an update, a retained section is labeled **Last known**. A disconnect clears the live instrument panels.

The dashboard hides fields until the reader receives a usable value. A previously seen field can show a dash or a hollow gray light when its current value is unavailable. Explicit zero and false values count as readings. For status lights, green means the labeled condition is true and red means false. Under **System Indicators**, green means no warning and red means a warning. Hover over a light for its exact state.

Field delivery varies with the game build, ship and seat. Hydrogen fill is shown as a percentage when reported. The scale of the quantum fuel reading is unverified, and a ship can omit it entirely. If a door, transformation or fuel reading is missing, **Decoder field delivery** in Diagnostics shows which fields the reader has actually observed.

## Record and replay a session

1. Open **Sessions** and choose **Start Recording**. A recording indicator appears in the header.
2. To mark a moment, use **Add Bookmark** in the header, or enter a label in Sessions and choose **Add Bookmark**. Choose **Stop Recording** to save the session. Windows recordings are stored in `%LOCALAPPDATA%\SC-Cockpit\recordings`.
3. Under **Saved recording**, select the session and choose **Open replay**. It opens paused and works with the game closed. Play, seek or jump to a bookmark to inspect readings and feed interruptions across the dashboard tabs.
4. Choose **Return to Live** or **Return to Demo** to leave replay.

## Use a tablet as a read-only display

Windows builds from v1.1.0 support private network sharing.

1. On the PC, right-click the SC Cockpit tray icon and choose **Share dashboard on local network**. In the development dashboard, you can also choose **Paired Displays** in the header. Use **Open on another display** from Flight Deck or Controls for a link and QR code to that view.
2. Select your PC’s Wi-Fi or Ethernet IPv4 address and click **Start sharing**. If Windows Firewall prompts you, allow access on your trusted **Private** network.
3. On a tablet connected to the same network, scan the QR code or open the full display link, including the trailing slash. Keep the PC reader running. The tablet can choose its own tab and theme.
4. Click **Stop sharing** on the PC to expire the link. Sharing starts off each time the reader starts. A new sharing session gets a new link.

The tablet displays live or explicitly labeled demo instruments and telemetry events. Recording, alert settings, raw diagnostics, and Game.log details stay on the PC. A game feed interruption appears as a feed status. If the tablet loses Wi-Fi, it shows **Connection to PC lost** and retries automatically.

If the display cannot connect, confirm the PC address, allow the reader through the Windows Private firewall profile on TCP port 8745, and check that the router allows communication between devices. Guest Wi-Fi often isolates clients.

## Run from source

With Python 3.12 installed, run these commands from the repository root to open a simulated dashboard and run the unit tests.

```sh
python cockpit.py --demo --open-browser
```

Close the reader with Ctrl+C, then run the tests.

```sh
python -m unittest discover -s tests
```

For a live source run on Windows, install the dependencies with `python -m pip install -r requirements.txt`. Enable telemetry as described above and pass the path to your installed game executable.

```powershell
python cockpit.py --game-exe "D:\StarCitizen\LIVE\Bin64\StarCitizen.exe" --open-browser
```

The Windows tray launcher, icon and release builder are in [packaging](packaging/). The builder writes the current local build to `dist/SC-Cockpit-Windows-x64.exe` by default. When building a release, pass its tag without the leading `v` to `packaging/build_windows.py --version` so installed copies can compare versions.
