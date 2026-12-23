"""What changes all the time in the picture, drawn over the viewer's scene: the toolpaths, the tool, the material left, what
is selected. The viewer rebuilds everything it draws when an object changes; here each item is on its own, so that the
tool can move and the selection light up at once.

"""

import numpy as np
from OpenGL import GL

VERTEX = """#version 330 core
layout(location = 0) in vec3 position;
layout(location = 1) in vec4 color;
uniform mat4 matrix;
out vec4 tint;
void main() { gl_Position = matrix * vec4(position, 1.0); tint = color; }
"""
FRAGMENT = """#version 330 core
in vec4 tint;
uniform float opacity;
out vec4 result;
void main() { result = vec4(tint.rgb, tint.a * opacity); }
"""
LINE_VERTEX = VERTEX.replace("out vec4 tint;", "out vec4 between;").replace("tint = color", "between = color")
LINE_GEOMETRY = """#version 330 core
layout(lines) in;
layout(triangle_strip, max_vertices = 4) out;
in vec4 between[];
uniform vec2 size;
uniform float width;
out vec4 tint;
void main() {
    vec4 a = gl_in[0].gl_Position, b = gl_in[1].gl_Position;
    float near = 1e-4;
    if (a.w < near && b.w < near) return;
    if (a.w < near) a = mix(b, a, (b.w - near) / (b.w - a.w));
    if (b.w < near) b = mix(a, b, (a.w - near) / (a.w - b.w));
    vec2 way = (b.xy / b.w - a.xy / a.w) * size;
    way = length(way) > 1e-6 ? normalize(way) : vec2(1.0, 0.0);
    vec2 side = vec2(-way.y, way.x) * width / size;
    vec2 on = way * 0.35 * width / size;
    tint = between[0];
    gl_Position = vec4(a.xy + (side - on) * a.w, a.zw); EmitVertex();
    gl_Position = vec4(a.xy + (-side - on) * a.w, a.zw); EmitVertex();
    tint = between[1];
    gl_Position = vec4(b.xy + (side + on) * b.w, b.zw); EmitVertex();
    gl_Position = vec4(b.xy + (-side + on) * b.w, b.zw); EmitVertex();
    EndPrimitive();
}
"""


def _program(*sources):
    program = GL.glCreateProgram()
    for kind, source in sources:
        shader = GL.glCreateShader(kind)
        GL.glShaderSource(shader, source)
        GL.glCompileShader(shader)
        if not GL.glGetShaderiv(shader, GL.GL_COMPILE_STATUS):
            raise RuntimeError(GL.glGetShaderInfoLog(shader))
        GL.glAttachShader(program, shader)
    GL.glLinkProgram(program)
    if not GL.glGetProgramiv(program, GL.GL_LINK_STATUS):
        raise RuntimeError(GL.glGetProgramInfoLog(program))
    return program


class Item(object):
    """Triangles, or lines (points two by two), with a colour at each point.

    `matrix` moves it; `opacity` below 1 lets what is behind shine through; `hidden` is how strongly lines are drawn where
    something is in front of them; `lift` brings it in front of a face it lies on; `ground` hides nothing, and is seen
    from above only."""

    def __init__(self, points, colors, triangles=None, width=1.5, matrix=None, opacity=1.0, hidden=0.0, lift=0.0, visible=True, ground=False):
        points = np.asarray(points, dtype=np.float32).reshape(-1, 3)
        colors = np.asarray(colors, dtype=np.float32)
        if colors.ndim == 1:
            colors = np.broadcast_to(colors, (len(points), len(colors)))
        if colors.shape[1] == 3:
            colors = np.column_stack([colors, np.ones(len(colors), dtype=np.float32)])
        self.data = np.column_stack([points, colors]).astype(np.float32)
        self.triangles = None if triangles is None else np.asarray(triangles, dtype=np.uint32)
        self.width, self.opacity, self.hidden, self.lift, self.visible, self.ground = width, opacity, hidden, lift, visible, ground
        self.matrix = np.eye(4) if matrix is None else np.asarray(matrix, dtype=float)
        self.count = len(self.data) if triangles is None else self.triangles.size
        self.names = None  # the buffers it is in, once drawn


class Overlay(object):
    """The items by name, in the order they are drawn."""

    def __init__(self, renderer):
        self.renderer, self.items, self.old = renderer, {}, []
        self.mesh = self.line = None
        paint = renderer.paint

        def painted(is_instance=False):
            if not is_instance:  # before the viewer's own, so that its texts come out on top
                self.draw()
            paint(is_instance)

        renderer.paint = painted

    def set(self, name, item):
        """Puts an item in place of the one of this name; None takes that away."""
        if name in self.items and self.items[name] is not item:
            self.old.append(self.items[name])
        if item is None or item.count == 0:
            self.items.pop(name, None)
        else:
            self.items[name] = item
        self.renderer.update()

    def clear(self, start=""):
        for name in [name for name in self.items if name.startswith(start)]:
            self.set(name, None)

    @property
    def matrix(self):
        """From the machine's coordinates to the picture's, -1 to 1."""
        camera = self.renderer.camera
        projection = np.array(camera.projection(self.renderer.width(), self.renderer.height()), dtype=float).reshape(4, 4)
        return projection.dot(np.array(camera.viewworld(), dtype=float).reshape(4, 4))

    # -- drawing, with the renderer's context current

    def _send(self, item):
        array = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(array)
        buffers = [GL.glGenBuffers(1)]
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, buffers[0])
        GL.glBufferData(GL.GL_ARRAY_BUFFER, item.data.nbytes, item.data, GL.GL_STATIC_DRAW)
        for place, size, start in ((0, 3, 0), (1, 4, 12)):
            GL.glEnableVertexAttribArray(place)
            GL.glVertexAttribPointer(place, size, GL.GL_FLOAT, GL.GL_FALSE, 28, GL.ctypes.c_void_p(start))
        if item.triangles is not None:
            buffers.append(GL.glGenBuffers(1))
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, buffers[1])
            GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, item.triangles.nbytes, item.triangles, GL.GL_STATIC_DRAW)
        item.names = array, buffers

    def draw(self):
        if self.mesh is None:
            self.mesh = _program((GL.GL_VERTEX_SHADER, VERTEX), (GL.GL_FRAGMENT_SHADER, FRAGMENT))
            self.line = _program((GL.GL_VERTEX_SHADER, LINE_VERTEX), (GL.GL_GEOMETRY_SHADER, LINE_GEOMETRY), (GL.GL_FRAGMENT_SHADER, FRAGMENT))
        for item in self.old:
            if item.names is not None and item not in self.items.values():
                GL.glDeleteVertexArrays(1, [item.names[0]])
                GL.glDeleteBuffers(len(item.names[1]), item.names[1])
                item.names = None
        self.old = []
        view = self.matrix
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)  # the window stays opaque
        GL.glDisable(GL.GL_CULL_FACE)
        shown = [item for item in self.items.values() if item.visible]
        # what light shines through comes last, else it would hide what is behind it
        for item in sorted(shown, key=lambda item: (not item.ground, item.opacity < 1.0)):
            if item.names is None:
                self._send(item)
            program = self.mesh if item.triangles is not None else self.line
            GL.glUseProgram(program)
            matrix = np.asarray(view.dot(item.matrix), dtype=np.float32)
            if item.lift:
                matrix = matrix.copy()
                matrix[2] -= np.float32(item.lift * 1e-5) * matrix[3]
            GL.glUniformMatrix4fv(GL.glGetUniformLocation(program, "matrix"), 1, GL.GL_TRUE, matrix)
            GL.glUniform1f(GL.glGetUniformLocation(program, "opacity"), item.opacity)
            GL.glBindVertexArray(item.names[0])
            if item.triangles is not None:
                GL.glDepthMask(GL.GL_TRUE if item.opacity >= 1.0 and not item.ground else GL.GL_FALSE)
                if item.ground:
                    GL.glEnable(GL.GL_CULL_FACE)
                elif item.opacity < 1.0:  # its far side is not seen through its near one
                    GL.glColorMask(GL.GL_FALSE, GL.GL_FALSE, GL.GL_FALSE, GL.GL_FALSE)
                    GL.glDepthMask(GL.GL_TRUE)
                    GL.glDrawElements(GL.GL_TRIANGLES, item.count, GL.GL_UNSIGNED_INT, None)
                    GL.glColorMask(GL.GL_TRUE, GL.GL_TRUE, GL.GL_TRUE, GL.GL_TRUE)
                    GL.glDepthMask(GL.GL_FALSE)
                    GL.glDepthFunc(GL.GL_LEQUAL)
                GL.glDrawElements(GL.GL_TRIANGLES, item.count, GL.GL_UNSIGNED_INT, None)
                GL.glDepthFunc(GL.GL_LESS)
                GL.glDisable(GL.GL_CULL_FACE)
                GL.glDepthMask(GL.GL_TRUE)
            else:
                GL.glUniform2f(GL.glGetUniformLocation(program, "size"), self.renderer.width(), self.renderer.height())
                GL.glUniform1f(GL.glGetUniformLocation(program, "width"), item.width)
                if item.hidden:
                    GL.glUniform1f(GL.glGetUniformLocation(program, "opacity"), item.opacity * item.hidden)
                    GL.glDepthFunc(GL.GL_GREATER)
                    GL.glDepthMask(GL.GL_FALSE)
                    GL.glDrawArrays(GL.GL_LINES, 0, item.count)
                    GL.glDepthMask(GL.GL_TRUE)
                    GL.glDepthFunc(GL.GL_LESS)
                    GL.glUniform1f(GL.glGetUniformLocation(program, "opacity"), item.opacity)
                GL.glDrawArrays(GL.GL_LINES, 0, item.count)
        GL.glBindVertexArray(0)
        GL.glUseProgram(0)
        GL.glEnable(GL.GL_CULL_FACE)
