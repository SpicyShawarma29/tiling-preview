# SPDX-License-Identifier: GPL-3.0-or-later
"""Tiling Preview: see a texture repeat in the UV Editor.

The repeated copies are Blender's own "Repeat Image" drawing, so colours always
match the normal view. Copies outside the chosen area are covered with the
editor's background colour, behind the UVs. Only the offset view draws the
texture itself (drawing.py), because Blender can't shift its repeated image.
"""
import bpy
from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    PointerProperty,
    StringProperty,
)
from bpy_extras.io_utils import ImportHelper

from . import drawing, maps, seams
from .drawing import can_tile
from .maps import TEXTURE_NODES

_draw_handles = []
_last_texture = {}  # UV Editor pointer -> (material uid, image uid) last followed


# ---------------------------------------------------------------- helpers

def is_uv_editor(area):
    return area is not None and area.type == 'IMAGE_EDITOR' and area.ui_type == 'UV'


def uv_spaces(window=None):
    windows = [window] if window else bpy.context.window_manager.windows
    for win in windows:
        for area in win.screen.areas:
            if is_uv_editor(area):
                yield area.spaces.active


def redraw_uv_editors():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'IMAGE_EDITOR':
                area.tag_redraw()


def active_texture(tree, depth=0):
    """Image of the texture node selected last in this tree, looking inside groups."""
    if tree is None or depth > 16:
        return None
    active = tree.nodes.active
    if active is not None:
        if active.type in TEXTURE_NODES and active.image:
            return active.image
        if active.type == 'GROUP':
            image = active_texture(active.node_tree, depth + 1)
            if image:
                return image
    # Another kind of node is selected: Blender still remembers the last texture.
    for node in tree.nodes:
        if node.type in TEXTURE_NODES and node.show_texture and node.image:
            return node.image
    return None


def window_texture(window):
    """(key, image) for the active object's material in this window."""
    obj = window.view_layer.objects.active
    material = obj.active_material if obj else None
    image = active_texture(material.node_tree) if material else None
    if image is None:
        return None, None
    return (material.session_uid, image.session_uid), image


# ---------------------------------------------------------- follow texture

def follow_space(space, key, image, force=False):
    """Show the selected texture in this editor. True if its image changed."""
    settings = bpy.context.window_manager.tiling_preview
    if settings.source == 'CUSTOM':
        # Editors opened after the custom image was chosen.
        custom = bpy.context.scene.tiling_preview_image
        if custom and space.image is None:
            space.image = custom
            space.use_image_pin = True
            return True
        return False

    if image is None or space.use_image_pin:
        return False  # A pinned editor catches up when it is unpinned.
    pointer = space.as_pointer()
    changed = force or key != _last_texture.get(pointer)
    _last_texture[pointer] = key
    # Keep an image picked by hand until another texture is selected.
    if space.image == image or not (changed or space.image is None):
        return False
    space.image = image
    # Blender pins the editor whenever its image is assigned.
    space.use_image_pin = False
    return True


def follow_textures(force=False):
    for window in bpy.context.window_manager.windows:
        key, image = window_texture(window)
        for area in window.screen.areas:
            if is_uv_editor(area) and follow_space(area.spaces.active, key, image, force):
                area.tag_redraw()


def check_seams(area, space, settings):
    """Re-read the image when it's due. Blender sends no event when an image is
    painted, edited or reloaded, but it redraws the editor, which calls this."""
    image = space.image
    if seams.wait_time(image, settings.seam_tolerance) > 0.0:
        return
    before = seams.cached(image, settings.seam_tolerance)
    if seams.check(image, settings.seam_tolerance) != before:
        for region in area.regions:
            if region.type == 'UI':
                region.tag_redraw()  # The result is listed in the sidebar.


@persistent
def on_load(_path):
    # Don't replace the images the file was saved with.
    _last_texture.clear()
    seams.forget()
    for window in bpy.context.window_manager.windows:
        key = window_texture(window)[0]
        for space in uv_spaces(window):
            _last_texture[space.as_pointer()] = key


# ---------------------------------------------------------------- drawing
# Everything is updated while drawing: clicking a texture node redraws the
# Shader Editor, and pinning, painting or changing a setting redraws the UV Editor.

def draw_shader_editor():
    context = bpy.context
    if context.space_data.tree_type != 'ShaderNodeTree':
        return
    key, image = window_texture(context.window)
    for area in context.window.screen.areas:
        if is_uv_editor(area) and follow_space(area.spaces.active, key, image):
            area.tag_redraw()


def draw_uv_editor():
    context = bpy.context
    area = context.area
    if not is_uv_editor(area):
        return
    space = context.space_data
    settings = context.window_manager.tiling_preview
    # Covers unpinning, newly opened editors and a newly selected object.
    if follow_space(space, *window_texture(context.window)):
        area.tag_redraw()  # This frame still shows the old image.
    if settings.check_seams and space.show_repeat and can_tile(space.image):
        check_seams(area, space, settings)
    drawing.draw(context, settings)


# --------------------------------------------------------------- settings

def update_direction(_self, context):
    # Choosing a direction also turns the preview on.
    if is_uv_editor(context.area):
        context.space_data.show_repeat = True
    redraw_uv_editors()


def update_view(_self, _context):
    redraw_uv_editors()


def update_check(_self, _context):
    # The editors check again as they redraw.
    seams.forget()
    redraw_uv_editors()


def show_custom_image(context):
    image = context.scene.tiling_preview_image
    if image is None:
        return
    for space in uv_spaces():
        space.image = image
        space.use_image_pin = True


def update_source(self, context):
    if self.source == 'CUSTOM':
        show_custom_image(context)
    else:
        for space in uv_spaces():
            space.use_image_pin = False
        follow_textures(force=True)
    redraw_uv_editors()


def update_custom_image(_self, context):
    if context.window_manager.tiling_preview.source == 'CUSTOM':
        show_custom_image(context)
        redraw_uv_editors()


class TilingPreviewSettings(bpy.types.PropertyGroup):
    direction: EnumProperty(
        name="Direction",
        description="Directions the texture repeats in",
        items=(
            ('ALL', "All", "Tile in all directions"),
            ('U', "U", "Tile only in U (horizontal)"),
            ('V', "V", "Tile only in V (vertical)"),
        ),
        default='ALL',
        update=update_direction,
    )
    source: EnumProperty(
        name="Texture",
        description="Which image the UV Editor shows",
        items=(
            ('SHADER', "Selected", "Follow the texture node selected in the Shader Editor"),
            ('CUSTOM', "Custom", "Show an image you choose"),
        ),
        default='SHADER',
        update=update_source,
    )
    count: EnumProperty(
        name="Tiles",
        description="How many copies to show in each tiled direction",
        items=(
            ('ENDLESS', "Endless", "Fill the whole view"),
            ('2', "2", "Show 2 copies"),
            ('3', "3", "Show 3 copies"),
            ('5', "5", "Show 5 copies"),
        ),
        default='ENDLESS',
        update=update_view,
    )
    use_offset: BoolProperty(
        name="Offset by Half",
        description="Shift the texture by half a tile to bring its seams to the middle. "
                    "The image itself is not changed",
        default=False,
        update=update_view,
    )
    show_borders: BoolProperty(
        name="Tile Borders",
        description="Draw a line where one copy of the texture meets the next",
        default=False,
        update=update_view,
    )
    border_color: FloatVectorProperty(
        name="Border Color",
        subtype='COLOR_GAMMA',
        size=3,
        min=0.0,
        max=1.0,
        default=(0.0, 0.9, 1.0),
        update=update_view,
    )
    check_seams: BoolProperty(
        name="Seam Check",
        description="Mark in red where opposite edges of the texture don't match",
        default=False,
        update=update_check,
    )
    seam_tolerance: FloatProperty(
        name="Tolerance",
        description="How different opposite edges may be. Lower values find fainter seams",
        min=0.0,
        max=1.0,
        default=0.04,
        step=1,
        precision=3,
        update=update_check,
    )


# -------------------------------------------------------------- operators

class TILINGPREVIEW_OT_toggle(bpy.types.Operator):
    bl_idname = "tiling_preview.toggle"
    bl_label = "Tiling Preview"
    bl_description = "Show the texture repeated in this UV Editor"

    @classmethod
    def poll(cls, context):
        return is_uv_editor(context.area)

    def execute(self, context):
        space = context.space_data
        space.show_repeat = not space.show_repeat
        context.area.tag_redraw()
        return {'FINISHED'}


class TILINGPREVIEW_OT_open_image(bpy.types.Operator, ImportHelper):
    bl_idname = "tiling_preview.open_image"
    bl_label = "Open Image"
    bl_description = "Open an image file to preview"
    bl_options = {'REGISTER', 'UNDO'}

    filter_glob: StringProperty(
        default=";".join("*" + ext for ext in sorted(bpy.path.extensions_image)),
        options={'HIDDEN'},
    )

    def execute(self, context):
        try:
            image = bpy.data.images.load(self.filepath, check_existing=True)
        except RuntimeError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        context.scene.tiling_preview_image = image
        return {'FINISHED'}


class TILINGPREVIEW_OT_fit(bpy.types.Operator):
    bl_idname = "tiling_preview.fit"
    bl_label = "Fit Tiles in View"
    bl_description = "Zoom and center the view on the tiles (3 copies when endless)"

    @classmethod
    def poll(cls, context):
        return (is_uv_editor(context.area) and can_tile(context.space_data.image)
                and min(context.space_data.image.size) > 0)

    def execute(self, context):
        space = context.space_data
        range_u, range_v = drawing.tile_area(context.window_manager.tiling_preview)
        u0, u1 = range_u or drawing.TILE_RANGE['3']
        v0, v1 = range_v or drawing.TILE_RANGE['3']
        space.show_repeat = True

        region = next(r for r in context.area.regions if r.type == 'WINDOW')
        # Keep the tiles clear of the sidebar when it floats over the image.
        sidebar = next((r.width for r in context.area.regions
                        if r.type == 'UI' and r.width > 1 and r.x < region.x + region.width), 0)
        free_width = max(region.width - sidebar, region.width // 3)

        width, height = space.image.size
        aspect = space.image.display_aspect
        width, height = width * aspect[0], height * aspect[1]
        zoom = 0.95 * min(free_width / ((u1 - u0) * width), region.height / ((v1 - v0) * height))
        center = region.view2d.region_to_view(region.width / 2, region.height / 2)
        with context.temp_override(region=region):
            bpy.ops.image.view_zoom_ratio(ratio=zoom)
            bpy.ops.image.view_pan(offset=(
                ((u0 + u1) / 2 - center[0]) * width + (region.width - free_width) / 2 / zoom,
                ((v0 + v1) / 2 - center[1]) * height,
            ))
        context.area.tag_redraw()
        return {'FINISHED'}


class TILINGPREVIEW_OT_refresh_seams(bpy.types.Operator):
    bl_idname = "tiling_preview.refresh_seams"
    bl_label = "Check Again"
    bl_description = "Check the seams again after changing the image"

    @classmethod
    def poll(cls, context):
        return is_uv_editor(context.area) and context.space_data.image is not None

    def execute(self, context):
        seams.forget(context.space_data.image)
        redraw_uv_editors()
        return {'FINISHED'}


class TILINGPREVIEW_OT_show_map(bpy.types.Operator):
    bl_idname = "tiling_preview.show_map"
    bl_label = "Show Map"
    bl_options = {'REGISTER', 'UNDO'}

    label: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def description(cls, _context, properties):
        return f"Show the {properties.label} texture and select its node"

    @classmethod
    def poll(cls, context):
        return is_uv_editor(context.area) and context.object is not None

    def execute(self, context):
        found = next((m for m in maps.find_maps(context.object.active_material)
                      if m[0] == self.label), None)
        if found is None:
            self.report({'WARNING'}, f"No {self.label} texture in this material")
            return {'CANCELLED'}
        _label, image, channel, node, path = found
        space = context.space_data
        pinned = space.use_image_pin

        # Select the node (and the groups around it), as if it had been clicked.
        for item in (*path, node):
            item.id_data.nodes.active = item
        space.image = image
        space.use_image_pin = pinned
        if channel:
            space.display_channels = channel
        elif space.display_channels in {'RED', 'GREEN', 'BLUE'}:
            space.display_channels = 'COLOR_ALPHA' if image.channels == 4 else 'COLOR'
        redraw_uv_editors()
        return {'FINISHED'}


# ---------------------------------------------------------------- sidebar

class TILINGPREVIEW_PT_sidebar(bpy.types.Panel):
    bl_label = "Tiling Preview"
    bl_space_type = 'IMAGE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "Tiling Preview"

    @classmethod
    def poll(cls, context):
        return is_uv_editor(context.area)

    def draw(self, context):
        layout = self.layout
        space = context.space_data
        settings = context.window_manager.tiling_preview
        image = space.image

        row = layout.row()
        row.scale_y = 1.4
        row.operator(
            "tiling_preview.toggle",
            text="Preview On" if space.show_repeat else "Preview Off",
            icon='HIDE_OFF' if space.show_repeat else 'HIDE_ON',
            depress=space.show_repeat,
        )

        col = layout.column(align=True)
        col.label(text="Tile Direction")
        col.row(align=True).prop(settings, "direction", expand=True)

        col = layout.column(align=True)
        col.label(text="Tiles")
        row = col.row(align=True)
        row.prop(settings, "count", expand=True)
        row.operator("tiling_preview.fit", text="", icon='FULLSCREEN_ENTER')

        col = layout.column(align=True)
        col.label(text="Texture")
        col.row(align=True).prop(settings, "source", expand=True)

        if settings.source == 'CUSTOM':
            layout.template_ID(
                context.scene, "tiling_preview_image", open="tiling_preview.open_image")
        else:
            row = layout.row(align=True)
            row.label(text=image.name if image else "No texture selected", icon='IMAGE_DATA')
            pinned = space.use_image_pin
            row.prop(space, "use_image_pin", text="Pin",
                     icon='PINNED' if pinned else 'UNPINNED', toggle=True)
            self.draw_maps(context, layout)

        if image and not can_tile(image):
            layout.label(text="UDIM images can't be tiled", icon='INFO')
            return

        col = layout.column()
        col.active = space.show_repeat
        col.label(text="Find Seams")
        col.prop(settings, "use_offset")
        row = col.row()
        row.prop(settings, "show_borders")
        if settings.show_borders:
            row.prop(settings, "border_color", text="")
        row = col.row()
        row.prop(settings, "check_seams")
        if settings.check_seams:
            row.operator("tiling_preview.refresh_seams", text="", icon='FILE_REFRESH')
            self.draw_seams(col, settings, image)

    def draw_maps(self, context, layout):
        space = context.space_data
        found = maps.find_maps(context.object.active_material) if context.object else []
        if not found:
            return
        col = layout.column(align=True)
        col.label(text="Material Maps")
        grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for label, image, channel, _node, _path in found:
            shown = space.display_channels
            same_channel = shown == channel if channel else shown not in {'RED', 'GREEN', 'BLUE'}
            grid.operator(
                "tiling_preview.show_map", text=label,
                depress=space.image == image and same_channel,
            ).label = label

    def draw_seams(self, layout, settings, image):
        layout.prop(settings, "seam_tolerance", slider=True)
        result = seams.cached(image, settings.seam_tolerance) if image else None
        if result is None:
            return
        if not result:
            layout.label(text="This image can't be checked", icon='INFO')
            return
        for axis, name in (('U', "Left / Right"), ('V', "Top / Bottom")):
            if settings.direction not in {'ALL', axis}:
                continue
            share = result[axis][0]
            if share:
                layout.label(text=f"{name}: {max(share, 0.01):.0%} off", icon='ERROR')
            else:
                layout.label(text=f"{name}: OK", icon='CHECKMARK')


# ----------------------------------------------------------- registration

CLASSES = (
    TilingPreviewSettings,
    TILINGPREVIEW_OT_toggle,
    TILINGPREVIEW_OT_open_image,
    TILINGPREVIEW_OT_fit,
    TILINGPREVIEW_OT_refresh_seams,
    TILINGPREVIEW_OT_show_map,
    TILINGPREVIEW_PT_sidebar,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.tiling_preview = PointerProperty(type=TilingPreviewSettings)
    bpy.types.Scene.tiling_preview_image = PointerProperty(
        name="Custom Image",
        description="Image shown in the UV Editor",
        type=bpy.types.Image,
        update=update_custom_image,
    )

    image_editor, node_editor = bpy.types.SpaceImageEditor, bpy.types.SpaceNodeEditor
    _draw_handles.append((image_editor, image_editor.draw_handler_add(
        draw_uv_editor, (), 'WINDOW', 'POST_VIEW')))
    _draw_handles.append((node_editor, node_editor.draw_handler_add(
        draw_shader_editor, (), 'WINDOW', 'POST_PIXEL')))

    bpy.app.handlers.load_post.append(on_load)


def unregister():
    bpy.app.handlers.load_post.remove(on_load)
    for space_type, handle in _draw_handles:
        space_type.draw_handler_remove(handle, 'WINDOW')
    _draw_handles.clear()
    _last_texture.clear()
    seams.forget()
    drawing.free()

    del bpy.types.Scene.tiling_preview_image
    del bpy.types.WindowManager.tiling_preview
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
