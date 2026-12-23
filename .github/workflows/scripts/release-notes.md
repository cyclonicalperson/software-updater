## Which download should I choose?

| File                                                    | For whom                                                                                                                                                                                 |
| ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Software.Updater-{{TAG}}.exe`                          | **Most people - start here.** Portable single-file app for Windows 10 (1809+) / 11 with winget preinstalled (all normal Windows 11 and most Windows 10). Nothing to unzip - just run it. |
| `Software-Updater-{{TAG}}-Standard-win64.zip`           | Windows 10/11 with winget, as a folder install (or if you prefer keeping the app in its own folder). Unzip, then run `Software Updater\Software Updater.exe`.                            |
| `Software-Updater-{{TAG}}-Standard-Windows10-win64.zip` | Windows 10 specifically - same Standard folder build, compiled and tested on a Windows 10 runner.                                                                                        |
| `Software-Updater-{{TAG}}-Bundled-winget-win64.zip`     | Systems **without** winget: Windows LTSC, Windows Server, or Store-less/debloated installs. Includes a winget payload - unzip the folder and run the exe inside.                         |
| `SHA256SUMS.txt`                                        | SHA-256 checksums for verifying downloads.                                                                                                                                               |

> Unsigned builds may trigger a Windows SmartScreen warning on first launch - choose "More info -> Run anyway".
>
> When publishing this draft, add the custom release message below this header (generated notes follow it automatically).
