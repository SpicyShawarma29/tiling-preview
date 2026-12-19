# SPDX-License-Identifier: GPL-3.0-or-later
"""Drawing in the UV Editor: cover, offset texture, tile borders and seam marks."""
from math import ceil, floor

import gpu
from gpu_extras.batch import batch_for_shader

from . import seams

# The UV Editor draws UVs at depth <= 0.675 and the image at 0.75 or more.
# Drawing at 0.7 hides the image but leaves UV edges and points visible.
DRAW_DEPTH = 0.7
MAX_LINES = 400  # tile borders per direction; beyond this tiles are tiny
MAX_MARKS = 20000

TILE_RANGE = {'2': (0, 2), '3': (-1, 2), '5': (-2, 3)}
CHANNEL_INDEX = {'RED': 0, 'GREEN': 1, 'BLUE': 2, 'ALPHA': 3}

_offset_shader = None

FRAGMENT = """
void main()
{
  vec4 color;
  if (shift.w > 0.5) {
    /* Crisp pixels when zoomed in, like Blender. */
    ivec2 size = textureSize(image, 0);
    color = texelFetch(image, min(ivec2(fract(uv) * vec2(size)), size - 1), 0);
  }
  else {
    /* Gradients of the unwrapped position avoid a line where the texture repeats. */
    color = textureGrad(image, fract(uv), dFdx(uv), dFdy(uv));
  }
  int channel = int(checker_b.w);
  float checker_size = checker_a.w;
  if (shift.z > 0.5) {
    color.rgb *= color.a;
  }
  if (channel >= 0) {
    color.rgb = vec3(color[channel]);
  }
  else if (checker_size > 0.0) {
    vec2 cell = floor(gl_FragCoord.xy / checker_size);
    vec3 back = mod(cell.x + cell.y, 2.0) < 1.0 ? checker_a.rgb : checker_b.rgb;
    color.rgb += back * (1.0 - clamp(color.a, 0.0, 1.0));
  }
  frag = vec4(color.rgb, 1.0);
}
"""


def can_tile(image):
    # Blender does not repeat UDIM images.
    return image is not None and image.source != 'TILED'


def tile_area(settings):
    """((u0, u1), (v0, v1)) covered by tiles; None means endless."""
    tiles = TILE_RANGE.get(settings.count)
    return (
        tiles if settings.direction != 'V' else (0, 1),
        tiles if settings.direction != 'U' else (0, 1),
    )


def offset_amount(settings):
    if not settings.use_offset:
        return 0.0, 0.0
    # Only move along the directions that tile.
    return (0.5 if settings.direction != 'V' else 0.0,
            0.5 if settings.direction != 'U' else 0.0)


def _linear(color):
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in color[:3]]


def _get_offset_shader():
    global _offset_shader
    if _offset_shader is None:
        interface = gpu.types.GPUStageInterfaceInfo("tiling_preview_iface")
        interface.smooth('VEC2', "uv")
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant('MAT4', "matrix")
        # Packed to stay within the 128 bytes every graphics card supports.
        info.push_constant('VEC4', "checker_a")  # color, size in pixels
        info.push_constant('VEC4', "checker_b")  # color, channel to show or -1
        info.push_constant('VEC4', "shift")  # offset in U and V, premultiply, crisp pixels
        info.sampler(0, 'FLOAT_2D', "image")
        info.vertex_in(0, 'VEC3', "pos")
        info.vertex_out(interface)
        info.fragment_out(0, 'VEC4', "frag")
        info.vertex_source(
            "void main() { uv = pos.xy + shift.xy; gl_Position = matrix * vec4(pos, 1.0); }")
        info.fragment_source(FRAGMENT)
        _offset_shader = gpu.shader.create_from_info(info)
    return _offset_shader


def _quads(rects, z):
    coords = []
    for left, bottom, right, top in rects:
        if left < right and bottom < top:
            a, b = (left, bottom, z), (right, bottom, z)
            c, d = (right, top, z), (left, top, z)
            coords += (a, b, c, a, c, d)
    return coords


def _draw_cover(context, view, area, z):
    """Hide the copies outside the tiled area with the background colour."""
    x0, y0, x1, y1 = view
    left, bottom, right, top = area
    coords = _quads((
        (x0, y0, x1, min(bottom, y1)),
        (x0, max(top, y0), x1, y1),
        (x0, max(bottom, y0), min(left, x1), min(top, y1)),
        (max(right, x0), max(bottom, y0), x1, min(top, y1)),
    ), z)
    if not coords:
        return
    back = context.preferences.themes[0].image_editor.space.back
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'TRIS', {"pos": coords})
    shader.uniform_float("color", (back[0], back[1], back[2], 1.0))
    batch.draw(shader)


def _draw_offset(context, space, visible, shift, z):
    image = space.image
    try:
        texture = gpu.texture.from_image(image)
    except RuntimeError:
        return  # no pixels, such as a missing file
    if hasattr(texture, "filter_mode"):  # not in Blender 5.0
        texture.filter_mode(True)
    crisp = space.zoom[0] >= 1.0

    theme = context.preferences.themes[0].user_interface
    checker = theme.transparent_checker_size if space.display_channels == 'COLOR_ALPHA' else 0
    # The UV Editor does this for every alpha mode. Float images already are.
    premultiply = not image.is_float
    shader = _get_offset_shader()
    batch = batch_for_shader(shader, 'TRIS', {"pos": _quads((visible,), z)})
    shader.bind()
    shader.uniform_float(
        "matrix", gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix())
    shader.uniform_float("shift", (*shift, float(premultiply), float(crisp)))
    shader.uniform_float(
        "checker_a", (*_linear(theme.transparent_checker_primary), float(checker)))
    shader.uniform_float(
        "checker_b", (*_linear(theme.transparent_checker_secondary),
                      float(CHANNEL_INDEX.get(space.display_channels, -1))))
    shader.uniform_sampler("image", texture)
    batch.draw(shader)


def _draw_lines(region, coords, color, width):
    if not coords:
        return
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'LINES', {"pos": coords})
    shader.uniform_float("viewportSize", (region.width, region.height))
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _edges(low, high, shift):
    """Positions between low and high where one copy of the image meets the next."""
    first, last = ceil(low + shift - 1e-6), floor(high + shift + 1e-6)
    if last - first > MAX_LINES:
        return []
    return [i - shift for i in range(first, last + 1)]


def _border_coords(visible, shift, z):
    left, bottom, right, top = visible
    coords = []
    for x in _edges(left, right, shift[0]):
        coords += ((x, bottom, z), (x, top, z))
    for y in _edges(bottom, top, shift[1]):
        coords += ((left, y, z), (right, y, z))
    return coords


def _seam_coords(visible, shift, z, result, direction):
    left, bottom, right, top = visible
    coords = []

    def add(lines, runs, low, high, run_shift, make):
        copies = range(floor(low + run_shift), ceil(high + run_shift))
        if len(lines) * len(copies) * len(runs) * 2 > MAX_MARKS:
            return
        for line in lines:
            for copy in copies:
                for start, end in runs:
                    a = max(low, copy + start - run_shift)
                    b = min(high, copy + end - run_shift)
                    if a < b:
                        coords.extend((make(line, a), make(line, b)))

    if direction != 'V':
        add(_edges(left, right, shift[0]), result['U'][1], bottom, top, shift[1],
            lambda line, p: (line, p, z))
    if direction != 'U':
        add(_edges(bottom, top, shift[1]), result['V'][1], left, right, shift[0],
            lambda line, p: (p, line, z))
    return coords


def draw(context, settings):
    space, region = context.space_data, context.region
    if not space.show_repeat or not can_tile(space.image):
        return

    x0, y0 = region.view2d.region_to_view(-1, -1)
    x1, y1 = region.view2d.region_to_view(region.width + 1, region.height + 1)
    range_u, range_v = tile_area(settings)
    left, right = range_u or (x0, x1)
    bottom, top = range_v or (y0, y1)
    visible = (max(left, x0), max(bottom, y0), min(right, x1), min(top, y1))
    on_screen = visible[0] < visible[2] and visible[1] < visible[3]
    shift = offset_amount(settings)

    projection = gpu.matrix.get_projection_matrix()
    z = (DRAW_DEPTH * 2.0 - 1.0 - projection[2][3]) / projection[2][2]

    gpu.state.blend_set('NONE')
    gpu.state.depth_mask_set(False)
    gpu.state.depth_test_set('LESS_EQUAL')
    try:
        _draw_cover(context, (x0, y0, x1, y1), (left, bottom, right, top), z)
        if not on_screen:
            return
        if any(shift):
            _draw_offset(context, space, visible, shift, z)
        scale = context.preferences.system.ui_scale
        gpu.state.blend_set('ALPHA')
        if settings.show_borders:
            _draw_lines(region, _border_coords(visible, shift, z),
                        (*settings.border_color, 1.0), 1.5 * scale)
        if settings.check_seams:
            result = seams.cached(space.image, settings.seam_tolerance)
            if result:
                _draw_lines(region, _seam_coords(visible, shift, z, result, settings.direction),
                            (1.0, 0.05, 0.05, 1.0), 4.0 * scale)
    finally:
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')


def free():
    global _offset_shader
    _offset_shader = None
