_This instruction was written using Bazzite, however should be similar enough for SteamOS._

In order to support the SteamDeck "natively" for full Forge Desktop mode, we would likely need to have a flatpack installer for the best user install experience, currently Forge has no intention to have a flatpack. The current **best** and recommended way to have Forge on your SteamDeck is to install and run the Android APK version in Waydroid Android Container.

* You will need to have installed Waydroid first, this reddit post may work for you: https://www.reddit.com/r/SteamDeck/comments/1ay7ev8/how_to_install_waydroid_android_on_your_steam_deck/

## Forge on the Steam Deck from source (native, no Waydroid)

`deploy-to-steamdeck.sh` in the repository root builds the Adventure/Classic client on a Linux PC and copies it to the Deck over SSH. It bundles its own Java, so nothing has to be installed on SteamOS.

1. On the Deck, once, in Desktop Mode -> Konsole: run `passwd` to set a password, then `sudo systemctl enable --now sshd`.

1. On the PC: `./deploy-to-steamdeck.sh` (or `./deploy-to-steamdeck.sh <the Deck's IP>`).

1. In Desktop Mode Steam: Games -> Add a Non-Steam Game -> Browse, show All Files, and pick `/home/deck/Games/Forge/Forge.sh`.

1. In the game's controller settings choose "Gamepad with Mouse Trackpad".

Run the script again to update. Saves, decks and card images are in `~/.forge` and `~/.cache/forge` on the Deck and are left alone. `--build-only` makes a `Forge.tar.gz` to copy over by hand instead.

### Controls

| | Menus (Classic) | Match | Deck editor | Adventure world |
|---|---|---|---|---|
| D-pad | Jump between items | Select cards | Select cards | Move |
| A | Tap (hold for a long press) | Play / choose | Card menu | Deck |
| B | Back | Close zone | Back | |
| X | | | | Inventory |
| Y | Long press | Zoom card | Zoom card | Status |
| L1 / R1 | Previous / next tab, or scroll | Next player / next zone | List or images / next tab | |
| L2 / R2 | | OK / Cancel or End Turn | | Leave dungeon / bookmark |
| Select | | Game menus | Back | Map |
| Start | Menu | | | Menu |
| Left stick | Pointer | Pointer (Adventure: down selects the player) | Pointer (Classic) | Move |
| Right stick | Scroll | Scroll (Adventure: pointer) | Scroll, also sideways (Adventure: pointer) | Pointer |

While the pointer is showing, A taps and Y long presses what is under it. In matches, the deck editor and Adventure it goes away after a few seconds or when you press the D-pad, and the buttons go back to the ones above. The touchscreen and trackpad work everywhere too.

The list on the right of a match shows whose turn it is and the current phase. A dot marks the phases the game stops at, and tapping the list lets you change them. To hide it, turn off Always Show Phases in the settings.

The large preview of a selected card closes after 4 seconds, or when something new goes on the stack. Press the D-pad to see it again, or Y to keep the card open. Card Magnifier Seconds in the settings changes the time.

In the list view of the deck editor and the Quest spell shop, the D-pad also shows a large preview of the selected card. Touching the list closes it. Adventure shops do the same for the cards they sell. To turn it off, use Card Preview in Lists and Shops in the settings.

Selecting a text field opens the Steam keyboard. If it doesn't, press Steam + X.

## Installing Forge Android in Waydroid (Recommended Method)
Once you've installed Waydroid, you can follow the same steps you would in any Android device.

1. Open browser to https://github.com/Card-Forge/forge

1. Open Snapshots from the Link in the ReadMe Page

1. Download the Snapshot APK

1. Open the APK from the download notification in your Android OS.

1. Give permissions to allow the browser to run APK installers.

1. Once installed, Forge should request image storage and audio permissions.

1. Forge sends you to the Settings Page to provide permissions.

1. Run Forge from the Application Drawer (likely Forge is still running)

1. You can tap anywhere else on the screen and Forge will restart.

1. Once Forge restarts it will ask to update the Assets.

1. Congratulations you can play Forge on your SteamDeck.

### Running Forge Android in Steam GameMode

My understanding is that Waydroid running detached Android apps doesn't work at the moment, so the best way to run Forge is to start Waydroid itself from Steam Gamemode and then start the Forge App. To do this you will need to add Waydroid to Steam as a non-Steam Game, controller support should be natively supported this way, you should also enable touch screen pass-through in the Steam Controller configuration if you didn't already during install of Waydroid.

1. Add Waydroid as Non-steam game.

1. Configure/Enable controller support with touchscreen.

1. Start Waydroid from Steam GameMode.

1. Let the Waydroid Android OS boot.

1. Start Forge

## Forge Desktop (JAR or BZ2 File)

### Installing Forge Desktop Natively (Not Recommended)

Barring a flatpack (and packing Java with Forge), the correct way to install Forge Desktop natively (installer JAR or BZ2 archive) would be to install Java OpenJDK in the OS globally. **This is against Steam and Bazzite Dev recommendations**, however is doable; 

* For Bazzite: simply use `rpm-ostree install java-21-openjdk`

> You can then install forge as you would in any Linux OS, following the [user guide](user-guide).
> Again, this is against Bazzite devs recommendations, and they will likely belittle you and tell you you can't ask for support, if you tell them you did this like a normal Linux user would.

* For SteamOS: I believe you need to unlock the OS, install java from the package repo, then lock the OS again. 

> This Wiki will not provide instructions for this, if you feel you can do this you can probably look up guides to help you.

### Installing Forge in a Container/VM (Boxes or Other)

Another option is to install Forge in a Linux Container or VM, where you can download and install Java JDK into the container, also download and install Forge into the container then run Forge. This is not recommended as it can be confusing to a novice Linux user, adds system overhead, likely UI problems, and would be difficult to perform on a handheld device.

> This Wiki will not provide instructions for this, if you feel you can do this you can probably look up guides to help you.


