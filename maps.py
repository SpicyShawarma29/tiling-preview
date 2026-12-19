# SPDX-License-Identifier: GPL-3.0-or-later
"""Find the texture behind each material input (Base Color, Roughness, Normal...)."""

TEXTURE_NODES = {'TEX_IMAGE', 'TEX_ENVIRONMENT'}
SEPARATE_NODES = {'SEPARATE_COLOR', 'SEPRGB'}
COMBINE_NODES = {'COMBINE_COLOR', 'COMBRGB'}
CHANNELS = {'Red': 'RED', 'Green': 'GREEN', 'Blue': 'BLUE', 'R': 'RED', 'G': 'GREEN', 'B': 'BLUE'}

INPUTS = (  # Principled BSDF input, button text
    ("Base Color", "Base Color"),
    ("Metallic", "Metallic"),
    ("Roughness", "Roughness"),
    ("Normal", "Normal"),
    ("Alpha", "Alpha"),
    ("Emission Color", "Emission"),
)


def _group_output(tree):
    outputs = [n for n in tree.nodes if n.type == 'GROUP_OUTPUT']
    return next((n for n in outputs if n.is_active_output), outputs[0] if outputs else None)


def _socket(sockets, identifier):
    return next((s for s in sockets if s.identifier == identifier), None)


def _trace(socket, path, match, seen):
    """First node upstream of an input for which match() is true.

    Returns (node, group path, channel). The path lists the group nodes entered.
    """
    if socket is None:
        return None
    for link in socket.links:
        if link.is_muted or not link.is_valid:
            continue
        node, output = link.from_node, link.from_socket
        visit = (tuple(g.as_pointer() for g in path), node.as_pointer(), output.identifier)
        if visit in seen:
            continue
        seen.add(visit)

        if match(node):
            return node, path, None
        found = None
        if node.type == 'GROUP':
            inner = _group_output(node.node_tree) if node.node_tree else None
            if inner:
                found = _trace(
                    _socket(inner.inputs, output.identifier), path + (node,), match, seen)
        elif node.type == 'GROUP_INPUT':
            if path:
                found = _trace(
                    _socket(path[-1].inputs, output.identifier), path[:-1], match, seen)
        else:
            # Masks and strengths come last, so a mix finds its colours first.
            inputs = sorted(
                (s for s in node.inputs if s.enabled),
                key=lambda s: s.name in {'Fac', 'Factor', 'Strength'})
            for item in inputs:
                found = _trace(item, path, match, seen)
                if found:
                    break
        if found:
            source, source_path, channel = found
            if node.type in SEPARATE_NODES:
                channel = channel or CHANNELS.get(output.name)
            elif node.type in COMBINE_NODES:
                channel = None  # channels put back together, such as a flipped normal
            return source, source_path, channel
    return None


def find_maps(material):
    """[(label, image, channel or None, texture node, group path)] for a material."""
    tree = material.node_tree if material else None
    output = tree.get_output_node('ALL') if tree else None
    if output is None:
        return []

    def is_texture(node):
        return node.type in TEXTURE_NODES and node.image is not None

    sockets = []
    shader = _trace(output.inputs.get("Surface"), (), lambda n: n.type == 'BSDF_PRINCIPLED', set())
    if shader:
        node, path, _channel = shader
        sockets = [(label, node.inputs.get(name), path) for name, label in INPUTS]
    sockets.append(("Height", output.inputs.get("Displacement"), ()))

    found_maps = []
    for label, socket, path in sockets:
        found = _trace(socket, path, is_texture, set())
        if found:
            node, node_path, channel = found
            found_maps.append((label, node.image, channel, node, node_path))
    return found_maps
