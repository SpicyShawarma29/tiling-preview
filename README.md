# Tiling Preview

A Blender extension that shows textures tiling in the UV Editor.

![Tiling Preview in the UV Editor](images/screenshot.png)

See how your texture tiles without leaving the UV Editor. Open the **Tiling Preview** tab in the sidebar (N) and press **Preview** to turn it on or off.

### Tiling
- **Tile in All directions, U only, or V only**, like the 2D view in texture tools such as Substance Designer.
- **Tile count:** Endless, 2, 3 or 5 copies. The Fit button zooms the view so every copy fits.

### Choose the texture
- **Selected:** shows the texture node you select in the Shader Editor, and follows each new selection.
- **Pin:** keeps the current texture in view while you select other nodes.
- **Custom:** pick any image, or open one from disk.
- **Material Maps:** one-click buttons for the maps on the active material: Base Color, Metallic, Roughness, Normal, Alpha, Emission and Height. Textures inside node groups are found too, and maps packed into one image open on the right colour channel.

### Find seams
- **Offset by Half:** shifts the view by half a tile so the edges meet in the middle, where seams are easy to see. The image itself is not changed.
- **Tile Borders:** draws a line where one copy meets the next, in a colour you choose.
- **Seam Check:** compares opposite edges of the texture and marks in red where they don't match, with a Left/Right and Top/Bottom result in the sidebar. Use Tolerance to set how strict it is. It checks again as the editor redraws, so changes from painting or reloading show up. The refresh button next to it checks right away.

### Notes
- No shortcut is added. To get one, right-click the Preview button and choose Add to Quick Favorites, or add `tiling_preview.toggle` under Image in Preferences > Keymap.
- UDIM images can't be tiled.
- Requires Blender 5.0 or newer.

## Install

Install it from [extensions.blender.org](https://extensions.blender.org) inside Blender (Edit > Preferences > Get Extensions), or download the zip from the Releases page and drag it into Blender.

## Report a bug

Open an issue on this repository's **Issues** tab. Please include your Blender version, what you did, and what happened.

## License

GPL-3.0-or-later.
