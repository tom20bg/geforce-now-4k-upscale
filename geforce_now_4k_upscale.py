#!/usr/bin/env python3

import argparse
import ctypes as C
import sys
import time
from ctypes.util import find_library
from dataclasses import dataclass
from typing import List, Optional, Sequence

ALL_PLANES = (1 << (C.sizeof(C.c_ulong) * 8)) - 1
Z_PIXMAP = 2
PICT_OP_SRC = 1
PICT_STANDARD_ARGB32 = 0
KEY_PRESS_MASK = 1 << 0
EXPOSURE_MASK = 1 << 1
STRUCTURE_NOTIFY_MASK = 1 << 17
KEY_PRESS = 2
EXPOSE = 12
DESTROY_NOTIFY = 17
CONFIGURE_NOTIFY = 22
CLIENT_MESSAGE = 33
COMPOSITE_REDIRECT_MANUAL = 1
XK_ESCAPE = 0xFF1B


@dataclass(frozen=True)
class WindowInfo:
    window_id: int
    title: str
    x: int
    y: int
    width: int
    height: int
    depth: int


class XKeyEvent(C.Structure):
    _fields_ = [
        ("type", C.c_int),
        ("serial", C.c_ulong),
        ("send_event", C.c_int),
        ("display", C.c_void_p),
        ("window", C.c_ulong),
        ("root", C.c_ulong),
        ("subwindow", C.c_ulong),
        ("time", C.c_ulong),
        ("x", C.c_int),
        ("y", C.c_int),
        ("x_root", C.c_int),
        ("y_root", C.c_int),
        ("state", C.c_uint),
        ("keycode", C.c_uint),
        ("same_screen", C.c_int),
    ]


class XConfigureEvent(C.Structure):
    _fields_ = [
        ("type", C.c_int),
        ("serial", C.c_ulong),
        ("send_event", C.c_int),
        ("display", C.c_void_p),
        ("event", C.c_ulong),
        ("window", C.c_ulong),
        ("x", C.c_int),
        ("y", C.c_int),
        ("width", C.c_int),
        ("height", C.c_int),
        ("border_width", C.c_int),
        ("above", C.c_ulong),
        ("override_redirect", C.c_int),
    ]


class XEvent(C.Union):
    _fields_ = [("type", C.c_int), ("pad", C.c_long * 24)]


class XErrorEvent(C.Structure):
    _fields_ = [
        ("type", C.c_int),
        ("display", C.c_void_p),
        ("resourceid", C.c_ulong),
        ("serial", C.c_ulong),
        ("error_code", C.c_ubyte),
        ("request_code", C.c_ubyte),
        ("minor_code", C.c_ubyte),
    ]


XErrorHandler = C.CFUNCTYPE(C.c_int, C.c_void_p, C.POINTER(XErrorEvent))


class XTransform(C.Structure):
    _fields_ = [("matrix", (C.c_int32 * 3) * 3)]


def fixed(value: float) -> int:
    return int(round(value * 65536))


def make_scale_transform(
    source_width: int, source_height: int, output_width: int, output_height: int
) -> XTransform:
    transform = XTransform()
    transform.matrix[0][0] = fixed(source_width / output_width)
    transform.matrix[1][1] = fixed(source_height / output_height)
    transform.matrix[2][2] = fixed(1.0)
    return transform


def normalize_title(value: str) -> str:
    return " ".join(value.casefold().split())


def title_matches(title: str, query: str) -> bool:
    normalized_query = normalize_title(query)
    return bool(normalized_query) and normalized_query in normalize_title(title)


def parse_window_id(value: str) -> int:
    try:
        window_id = int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("identifiant de fenêtre invalide") from exc
    if window_id <= 0:
        raise argparse.ArgumentTypeError("l’identifiant de fenêtre doit être positif")
    return window_id


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("entier invalide") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("la valeur doit être positive")
    return parsed


def positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("nombre invalide") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("la valeur doit être positive")
    return parsed


def is_supported_depth(depth: int, default_depth: int) -> bool:
    return depth in (default_depth, 32)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Capture une fenêtre X11 et l’affiche agrandie avec XRender."
    )
    parser.add_argument(
        "--title",
        default="geforce now",
        help="titre ou fragment de titre de la fenêtre source",
    )
    parser.add_argument(
        "--window-id",
        type=parse_window_id,
        help="identifiant X11 de la fenêtre source, décimal ou hexadécimal",
    )
    parser.add_argument("--output-width", type=positive_int, default=3840)
    parser.add_argument("--output-height", type=positive_int, default=2160)
    parser.add_argument("--fps", type=positive_float, default=30.0)
    parser.add_argument(
        "--filter",
        choices=("nearest", "bilinear"),
        default="bilinear",
        help="filtre de mise à l’échelle XRender",
    )
    parser.add_argument(
        "--list-windows",
        action="store_true",
        help="liste les fenêtres X11 avec leurs titres et identifiants",
    )
    parser.add_argument(
        "--no-composite",
        action="store_true",
        help="désactive la capture hors écran XComposite",
    )
    return parser


class X11App:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.display = None
        self.output_window = 0
        self.destination_picture = 0
        self.pixmap = 0
        self.source_picture = 0
        self.pixmap_owned = False
        self.gc = None
        self.image = None
        self.source_size = None
        self.xcomposite = None
        self.composite_available = False
        self.composite_redirected = False
        self.composite_subwindows_redirected = False
        self.redirected_window = None
        self.output_width = args.output_width
        self.output_height = args.output_height
        self._load_libraries()
        self._bind_functions()
        self._open_display()

    def _load_libraries(self) -> None:
        self.x11 = self._load_library(
            ("X11", ("libX11.so.6", "libX11.so")), "libX11", "libx11-6"
        )
        self.xrender = self._load_library(
            ("Xrender", ("libXrender.so.1", "libXrender.so")),
            "libXrender",
            "libxrender1",
        )
        self.xcomposite = self._load_optional_library(
            ("Xcomposite", ("libXcomposite.so.1", "libXcomposite.so"))
        )

    @staticmethod
    def _load_optional_library(specification):
        library_name, fallbacks = specification
        for candidate in [find_library(library_name), *fallbacks]:
            if not candidate:
                continue
            try:
                return C.CDLL(candidate)
            except OSError:
                pass
        return None

    @staticmethod
    def _load_library(specification, display_name: str, package_name: str):
        library_name, fallbacks = specification
        candidates = [find_library(library_name), *fallbacks]
        errors = []
        for candidate in candidates:
            if not candidate:
                continue
            try:
                return C.CDLL(candidate)
            except OSError as exc:
                errors.append(str(exc))
        detail = f" ({'; '.join(errors)})" if errors else ""
        raise RuntimeError(
            f"Impossible de charger {display_name}{detail}. "
            f"Installez le paquet {package_name} sous Linux Mint."
        )

    @staticmethod
    def _bind(library, name: str, result, arguments):
        function = getattr(library, name)
        function.restype = result
        function.argtypes = arguments
        return function

    def _bind_functions(self) -> None:
        x = self.x11
        self.XOpenDisplay = self._bind(x, "XOpenDisplay", C.c_void_p, [C.c_char_p])
        self.XCloseDisplay = self._bind(x, "XCloseDisplay", C.c_int, [C.c_void_p])
        self.XDefaultScreen = self._bind(x, "XDefaultScreen", C.c_int, [C.c_void_p])
        self.XDefaultRootWindow = self._bind(
            x, "XDefaultRootWindow", C.c_ulong, [C.c_void_p]
        )
        self.XDefaultVisual = self._bind(
            x, "XDefaultVisual", C.c_void_p, [C.c_void_p, C.c_int]
        )
        self.XDefaultDepth = self._bind(
            x, "XDefaultDepth", C.c_int, [C.c_void_p, C.c_int]
        )
        self.XQueryTree = self._bind(
            x,
            "XQueryTree",
            C.c_int,
            [
                C.c_void_p,
                C.c_ulong,
                C.POINTER(C.c_ulong),
                C.POINTER(C.c_ulong),
                C.POINTER(C.POINTER(C.c_ulong)),
                C.POINTER(C.c_uint),
            ],
        )
        self.XFetchName = self._bind(
            x, "XFetchName", C.c_int, [C.c_void_p, C.c_ulong, C.POINTER(C.c_void_p)]
        )
        self.XGetWindowProperty = self._bind(
            x,
            "XGetWindowProperty",
            C.c_int,
            [
                C.c_void_p,
                C.c_ulong,
                C.c_ulong,
                C.c_long,
                C.c_long,
                C.c_int,
                C.c_ulong,
                C.POINTER(C.c_ulong),
                C.POINTER(C.c_int),
                C.POINTER(C.c_ulong),
                C.POINTER(C.c_ulong),
                C.POINTER(C.c_void_p),
            ],
        )
        self.XInternAtom = self._bind(
            x, "XInternAtom", C.c_ulong, [C.c_void_p, C.c_char_p, C.c_int]
        )
        self.XGetGeometry = self._bind(
            x,
            "XGetGeometry",
            C.c_int,
            [
                C.c_void_p,
                C.c_ulong,
                C.POINTER(C.c_ulong),
                C.POINTER(C.c_int),
                C.POINTER(C.c_int),
                C.POINTER(C.c_uint),
                C.POINTER(C.c_uint),
                C.POINTER(C.c_uint),
                C.POINTER(C.c_uint),
            ],
        )
        self.XGetImage = self._bind(
            x,
            "XGetImage",
            C.c_void_p,
            [
                C.c_void_p,
                C.c_ulong,
                C.c_int,
                C.c_int,
                C.c_uint,
                C.c_uint,
                C.c_ulong,
                C.c_int,
            ],
        )
        self.XCreatePixmap = self._bind(
            x,
            "XCreatePixmap",
            C.c_ulong,
            [C.c_void_p, C.c_ulong, C.c_uint, C.c_uint, C.c_uint],
        )
        self.XCreateGC = self._bind(
            x,
            "XCreateGC",
            C.c_void_p,
            [C.c_void_p, C.c_ulong, C.c_ulong, C.c_void_p],
        )
        self.XPutImage = self._bind(
            x,
            "XPutImage",
            C.c_int,
            [
                C.c_void_p,
                C.c_ulong,
                C.c_void_p,
                C.c_void_p,
                C.c_int,
                C.c_int,
                C.c_int,
                C.c_int,
                C.c_uint,
                C.c_uint,
            ],
        )
        self.XDestroyImage = self._bind(x, "XDestroyImage", C.c_int, [C.c_void_p])
        self.XFreePixmap = self._bind(
            x, "XFreePixmap", C.c_int, [C.c_void_p, C.c_ulong]
        )
        self.XFreeGC = self._bind(x, "XFreeGC", C.c_int, [C.c_void_p, C.c_void_p])
        self.XCreateSimpleWindow = self._bind(
            x,
            "XCreateSimpleWindow",
            C.c_ulong,
            [
                C.c_void_p,
                C.c_ulong,
                C.c_int,
                C.c_int,
                C.c_uint,
                C.c_uint,
                C.c_uint,
                C.c_ulong,
                C.c_ulong,
            ],
        )
        self.XStoreName = self._bind(
            x, "XStoreName", C.c_int, [C.c_void_p, C.c_ulong, C.c_char_p]
        )
        self.XSelectInput = self._bind(
            x, "XSelectInput", C.c_int, [C.c_void_p, C.c_ulong, C.c_long]
        )
        self.XSetWMProtocols = self._bind(
            x,
            "XSetWMProtocols",
            C.c_int,
            [C.c_void_p, C.c_ulong, C.POINTER(C.c_ulong), C.c_int],
        )
        self.XMapWindow = self._bind(x, "XMapWindow", C.c_int, [C.c_void_p, C.c_ulong])
        self.XDestroyWindow = self._bind(
            x, "XDestroyWindow", C.c_int, [C.c_void_p, C.c_ulong]
        )
        self.XFlush = self._bind(x, "XFlush", C.c_int, [C.c_void_p])
        self.XSync = self._bind(x, "XSync", C.c_int, [C.c_void_p, C.c_int])
        self.XSetErrorHandler = self._bind(
            x, "XSetErrorHandler", C.c_void_p, [C.c_void_p]
        )
        self.XPending = self._bind(x, "XPending", C.c_int, [C.c_void_p])
        self.XNextEvent = self._bind(
            x, "XNextEvent", C.c_int, [C.c_void_p, C.POINTER(XEvent)]
        )
        self.XLookupKeysym = self._bind(
            x, "XLookupKeysym", C.c_ulong, [C.POINTER(XKeyEvent), C.c_int]
        )
        self.XFree = self._bind(x, "XFree", C.c_int, [C.c_void_p])

        r = self.xrender
        self.XRenderFindVisualFormat = self._bind(
            r, "XRenderFindVisualFormat", C.c_void_p, [C.c_void_p, C.c_void_p]
        )
        self.XRenderFindStandardFormat = self._bind(
            r, "XRenderFindStandardFormat", C.c_void_p, [C.c_void_p, C.c_int]
        )
        self.XRenderCreatePicture = self._bind(
            r,
            "XRenderCreatePicture",
            C.c_ulong,
            [C.c_void_p, C.c_ulong, C.c_void_p, C.c_ulong, C.c_void_p],
        )
        self.XRenderSetPictureFilter = self._bind(
            r,
            "XRenderSetPictureFilter",
            None,
            [C.c_void_p, C.c_ulong, C.c_char_p, C.c_void_p, C.c_int],
        )
        self.XRenderSetPictureTransform = self._bind(
            r,
            "XRenderSetPictureTransform",
            None,
            [C.c_void_p, C.c_ulong, C.POINTER(XTransform)],
        )
        self.XRenderComposite = self._bind(
            r,
            "XRenderComposite",
            None,
            [
                C.c_void_p,
                C.c_int,
                C.c_ulong,
                C.c_ulong,
                C.c_ulong,
                C.c_int,
                C.c_int,
                C.c_int,
                C.c_int,
                C.c_int,
                C.c_int,
                C.c_uint,
                C.c_uint,
            ],
        )
        self.XRenderFreePicture = self._bind(
            r, "XRenderFreePicture", None, [C.c_void_p, C.c_ulong]
        )

        if self.xcomposite is not None:
            c = self.xcomposite
            self.XCompositeQueryExtension = self._bind(
                c,
                "XCompositeQueryExtension",
                C.c_int,
                [
                    C.c_void_p,
                    C.POINTER(C.c_int),
                    C.POINTER(C.c_int),
                ],
            )
            self.XCompositeRedirectWindow = self._bind(
                c, "XCompositeRedirectWindow", None, [C.c_void_p, C.c_ulong, C.c_int]
            )
            self.XCompositeRedirectSubwindows = self._bind(
                c, "XCompositeRedirectSubwindows", None, [C.c_void_p, C.c_ulong, C.c_int]
            )
            self.XCompositeUnredirectWindow = self._bind(
                c, "XCompositeUnredirectWindow", None, [C.c_void_p, C.c_ulong, C.c_int]
            )
            self.XCompositeUnredirectSubwindows = self._bind(
                c, "XCompositeUnredirectSubwindows", None, [C.c_void_p, C.c_ulong, C.c_int]
            )
            self.XCompositeNameWindowPixmap = self._bind(
                c, "XCompositeNameWindowPixmap", C.c_ulong, [C.c_void_p, C.c_ulong]
            )

    def _open_display(self) -> None:
        self.display = self.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError(
                "Impossible d’ouvrir l’affichage X11. Vérifiez la variable DISPLAY."
            )
        self.screen = self.XDefaultScreen(self.display)
        self.root = self.XDefaultRootWindow(self.display)
        self.visual = self.XDefaultVisual(self.display, self.screen)
        self.default_depth = self.XDefaultDepth(self.display, self.screen)
        self.render_format = self.XRenderFindVisualFormat(self.display, self.visual)
        if not self.render_format:
            raise RuntimeError("Le format XRender de l’écran est introuvable.")
        self.wm_delete_window = self.XInternAtom(
            self.display, b"WM_DELETE_WINDOW", 0
        )
        self.net_wm_name = self.XInternAtom(self.display, b"_NET_WM_NAME", 0)
        if self.xcomposite is not None and not self.args.no_composite:
            event_base = C.c_int()
            error_base = C.c_int()
            self.composite_available = bool(
                self.XCompositeQueryExtension(
                    self.display, C.byref(event_base), C.byref(error_base)
                )
            )

    def window_title(self, window: int) -> str:
        prop = C.c_void_p()
        actual_type = C.c_ulong()
        actual_format = C.c_int()
        item_count = C.c_ulong()
        bytes_after = C.c_ulong()
        status = self.XGetWindowProperty(
            self.display,
            window,
            self.net_wm_name,
            0,
            1024,
            0,
            0,
            C.byref(actual_type),
            C.byref(actual_format),
            C.byref(item_count),
            C.byref(bytes_after),
            C.byref(prop),
        )
        if status == 0 and prop.value:
            try:
                if actual_format.value == 8:
                    return C.string_at(prop, item_count.value).decode(
                        "utf-8", "replace"
                    )
            finally:
                self.XFree(prop)

        name = C.c_void_p()
        if self.XFetchName(self.display, window, C.byref(name)) and name.value:
            try:
                return C.string_at(name).decode("utf-8", "replace")
            finally:
                self.XFree(name)
        return ""

    def get_geometry(self, window: int, title: str = "") -> Optional[WindowInfo]:
        root = C.c_ulong()
        x = C.c_int()
        y = C.c_int()
        width = C.c_uint()
        height = C.c_uint()
        border_width = C.c_uint()
        depth = C.c_uint()
        status = self.XGetGeometry(
            self.display,
            window,
            C.byref(root),
            C.byref(x),
            C.byref(y),
            C.byref(width),
            C.byref(height),
            C.byref(border_width),
            C.byref(depth),
        )
        if not status:
            return None
        return WindowInfo(
            window_id=window,
            title=title,
            x=x.value,
            y=y.value,
            width=width.value,
            height=height.value,
            depth=depth.value,
        )

    def list_windows(self) -> List[WindowInfo]:
        windows = []
        visited = set()

        def walk(parent: int) -> None:
            if parent in visited:
                return
            visited.add(parent)
            root = C.c_ulong()
            actual_parent = C.c_ulong()
            children = C.POINTER(C.c_ulong)()
            child_count = C.c_uint()
            status = self.XQueryTree(
                self.display,
                parent,
                C.byref(root),
                C.byref(actual_parent),
                C.byref(children),
                C.byref(child_count),
            )
            if not status:
                return
            try:
                for index in range(child_count.value):
                    child = children[index]
                    title = self.window_title(child)
                    if title:
                        info = self.get_geometry(child, title)
                        if info:
                            windows.append(info)
                    walk(child)
            finally:
                if children:
                    self.XFree(C.cast(children, C.c_void_p))

        walk(self.root)
        return windows

    def find_source(self) -> WindowInfo:
        if self.args.window_id is not None:
            title = self.window_title(self.args.window_id)
            info = self.get_geometry(self.args.window_id, title)
            if not info:
                raise RuntimeError("La fenêtre source demandée est introuvable.")
            return info

        matches = [
            info
            for info in self.list_windows()
            if title_matches(info.title, self.args.title)
        ]
        if not matches:
            raise RuntimeError(
                f"Aucune fenêtre ne correspond à « {self.args.title} ». "
                "Utilisez --list-windows."
            )
        matches.sort(key=lambda info: info.width * info.height, reverse=True)
        if len(matches) > 1:
            print(
                f"{len(matches)} fenêtres correspondent ; utilisation de la plus grande. "
                "Utilisez --window-id pour en choisir une autre.",
                file=sys.stderr,
            )
        return matches[0]

    def create_output_window(self) -> None:
        self.output_window = self.XCreateSimpleWindow(
            self.display,
            self.root,
            0,
            0,
            self.output_width,
            self.output_height,
            0,
            0,
            0,
        )
        if not self.output_window:
            raise RuntimeError("Impossible de créer la fenêtre de sortie.")
        self.XStoreName(self.display, self.output_window, b"Upscale X11")
        self.XSelectInput(
            self.display,
            self.output_window,
            KEY_PRESS_MASK | EXPOSURE_MASK | STRUCTURE_NOTIFY_MASK,
        )
        protocols = (C.c_ulong * 1)(self.wm_delete_window)
        self.XSetWMProtocols(self.display, self.output_window, protocols, 1)
        self.XMapWindow(self.display, self.output_window)
        self.destination_picture = self.XRenderCreatePicture(
            self.display, self.output_window, self.render_format, 0, None
        )
        if not self.destination_picture:
            raise RuntimeError("Impossible de créer la picture XRender de sortie.")

        root_info = self.get_geometry(self.root)
        if root_info and (
            self.output_width > root_info.width
            or self.output_height > root_info.height
        ):
            print(
                f"Attention : l’écran fait {root_info.width}x{root_info.height}, "
                f"mais la sortie demandée fait {self.output_width}x{self.output_height}. "
                "Utilisez un écran 4K ou réduisez --output-width/--output-height.",
                file=sys.stderr,
            )

    def release_source(self) -> None:
        if self.image:
            self.XDestroyImage(self.image)
            self.image = None
        if self.source_picture:
            self.XRenderFreePicture(self.display, self.source_picture)
            self.source_picture = 0
        if self.gc:
            self.XFreeGC(self.display, self.gc)
            self.gc = None
        if self.pixmap and self.pixmap_owned:
            self.XFreePixmap(self.display, self.pixmap)
        self.pixmap = 0
        self.pixmap_owned = False
        self.source_size = None

    def release_composite_redirect(self) -> None:
        if self.redirected_window is None:
            return
        window = self.redirected_window
        if self.composite_subwindows_redirected:
            self.XCompositeUnredirectSubwindows(
                self.display, window, COMPOSITE_REDIRECT_MANUAL
            )
            self.composite_subwindows_redirected = False
        if self.composite_redirected:
            self.XCompositeUnredirectWindow(
                self.display, window, COMPOSITE_REDIRECT_MANUAL
            )
            self.composite_redirected = False
        self.redirected_window = None

    def _composite_call(self, function, *args):
        self.XSync(self.display, 0)
        errors = []

        @XErrorHandler
        def handle_error(display, event):
            error = event.contents
            errors.append((error.error_code, error.request_code, error.minor_code))
            return 0

        previous = self.XSetErrorHandler(C.cast(handle_error, C.c_void_p))
        try:
            result = function(*args)
            self.XSync(self.display, 0)
        finally:
            self.XSetErrorHandler(previous)
        return result, errors

    @staticmethod
    def _xerror_detail(errors) -> str:
        return "; ".join(
            f"code {code}, requête {request}/{minor}"
            for code, request, minor in errors
        ) or "erreur inconnue"

    def _redirect_composite(self, window: int) -> list:
        _, window_errors = self._composite_call(
            self.XCompositeRedirectWindow,
            self.display,
            window,
            COMPOSITE_REDIRECT_MANUAL,
        )
        if window_errors:
            return window_errors
        self.composite_redirected = True
        self.redirected_window = window
        _, subwindow_errors = self._composite_call(
            self.XCompositeRedirectSubwindows,
            self.display,
            window,
            COMPOSITE_REDIRECT_MANUAL,
        )
        if not subwindow_errors:
            self.composite_subwindows_redirected = True
        return subwindow_errors

    def create_source_picture(self, size) -> None:
        if size[2] == 32:
            source_format = self.XRenderFindStandardFormat(
                self.display, PICT_STANDARD_ARGB32
            )
        else:
            source_format = self.render_format
        if not source_format:
            raise RuntimeError("Le format XRender de la source est introuvable.")
        self.source_picture = self.XRenderCreatePicture(
            self.display, self.pixmap, source_format, 0, None
        )
        if not self.source_picture:
            raise RuntimeError("Impossible de créer la picture XRender source.")
        self.XRenderSetPictureFilter(
            self.display,
            self.source_picture,
            self.args.filter.encode("ascii"),
            None,
            0,
        )
        self.source_size = size
        self.update_transform()

    def prepare_composite_source(self, info: WindowInfo) -> None:
        if self.redirected_window not in (None, info.window_id):
            self.release_composite_redirect()
        if not is_supported_depth(info.depth, self.default_depth):
            raise RuntimeError(
                f"La profondeur de couleur {info.depth} de la source n’est pas prise en charge."
            )
        size = (info.width, info.height, info.depth)
        errors = []
        if not self.composite_redirected:
            pixmap, errors = self._composite_call(
                self.XCompositeNameWindowPixmap, self.display, info.window_id
            )
            if not pixmap or errors:
                redirect_errors = self._redirect_composite(info.window_id)
                if redirect_errors:
                    pixmap, name_errors = self._composite_call(
                        self.XCompositeNameWindowPixmap,
                        self.display,
                        info.window_id,
                    )
                    errors = [*errors, *redirect_errors, *name_errors]
                    if pixmap and not name_errors:
                        errors = []
                else:
                    pixmap, errors = self._composite_call(
                        self.XCompositeNameWindowPixmap,
                        self.display,
                        info.window_id,
                    )
        else:
            pixmap, errors = self._composite_call(
                self.XCompositeNameWindowPixmap, self.display, info.window_id
            )
        if not pixmap or errors:
            raise RuntimeError(
                "XComposite ne fournit pas de pixmap pour la fenêtre source "
                f"({self._xerror_detail(errors)})."
            )
        if self.pixmap == pixmap and self.source_size == size and self.source_picture:
            return
        self.release_source()
        self.pixmap = pixmap
        self.pixmap_owned = False
        self.create_source_picture(size)

    def prepare_source(self, info: WindowInfo) -> None:
        if self.composite_available:
            self.prepare_composite_source(info)
            return
        size = (info.width, info.height, info.depth)
        if self.pixmap and self.source_size == size:
            return
        if not is_supported_depth(info.depth, self.default_depth):
            raise RuntimeError(
                f"La profondeur de couleur {info.depth} de la source n’est pas prise en charge."
            )
        self.release_source()
        self.pixmap = self.XCreatePixmap(
            self.display, info.window_id, info.width, info.height, info.depth
        )
        if not self.pixmap:
            raise RuntimeError("Impossible de créer le pixmap source.")
        self.pixmap_owned = True
        self.gc = self.XCreateGC(self.display, self.pixmap, 0, None)
        self.create_source_picture(size)

    def update_transform(self) -> None:
        if not self.source_picture or not self.source_size:
            return
        source_width, source_height, _ = self.source_size
        transform = make_scale_transform(
            source_width,
            source_height,
            self.output_width,
            self.output_height,
        )
        self.XRenderSetPictureTransform(
            self.display, self.source_picture, C.byref(transform)
        )

    def composite(self) -> None:
        if not self.source_picture or not self.destination_picture:
            return
        self.update_transform()
        self.XRenderComposite(
            self.display,
            PICT_OP_SRC,
            self.source_picture,
            0,
            self.destination_picture,
            0,
            0,
            0,
            0,
            0,
            0,
            self.output_width,
            self.output_height,
        )

    def render_frame(self, source_id: int) -> None:
        info = self.get_geometry(source_id)
        if not info:
            raise RuntimeError("La fenêtre source a disparu.")
        self.prepare_source(info)
        if self.composite_available:
            self.composite()
            self.XFlush(self.display)
            return
        image = self.XGetImage(
            self.display,
            source_id,
            0,
            0,
            info.width,
            info.height,
            ALL_PLANES,
            Z_PIXMAP,
        )
        if not image:
            raise RuntimeError("Impossible de capturer la fenêtre source.")
        previous_image = self.image
        self.image = image
        if previous_image:
            self.XDestroyImage(previous_image)
        self.XPutImage(
            self.display,
            self.pixmap,
            self.gc,
            image,
            0,
            0,
            0,
            0,
            info.width,
            info.height,
        )
        self.composite()
        self.XFlush(self.display)

    def handle_events(self) -> bool:
        while self.XPending(self.display):
            event = XEvent()
            self.XNextEvent(self.display, C.byref(event))
            if event.type == CLIENT_MESSAGE or event.type == DESTROY_NOTIFY:
                return False
            if event.type == KEY_PRESS:
                key_event = C.cast(C.byref(event), C.POINTER(XKeyEvent))
                if self.XLookupKeysym(key_event, 0) == XK_ESCAPE:
                    return False
            if event.type == CONFIGURE_NOTIFY:
                configure = C.cast(
                    C.byref(event), C.POINTER(XConfigureEvent)
                ).contents
                if configure.window == self.output_window:
                    self.output_width = max(1, configure.width)
                    self.output_height = max(1, configure.height)
                    self.composite()
                    self.XFlush(self.display)
            if event.type == EXPOSE:
                self.composite()
                self.XFlush(self.display)
        return True

    def run(self) -> None:
        source = self.find_source()
        print(
            f"Source : 0x{source.window_id:x} — {source.title} "
            f"({source.width}x{source.height})"
        )
        print(
            f"Sortie : {self.output_width}x{self.output_height} — Échap pour quitter."
        )
        if self.composite_available:
            print("Capture : XComposite hors écran.")
        else:
            print(
                "Capture : XGetImage. La sortie ne doit pas recouvrir la source ; "
                "utilisez XComposite si disponible.",
                file=sys.stderr,
            )
        self.prepare_source(source)
        self.create_output_window()
        frame_duration = 1.0 / self.args.fps
        next_frame = time.monotonic()
        while self.handle_events():
            self.render_frame(source.window_id)
            next_frame += frame_duration
            delay = next_frame - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_frame = time.monotonic()

    def close(self) -> None:
        if not self.display:
            return
        self.release_composite_redirect()
        self.XSync(self.display, 0)
        self.release_source()
        if self.destination_picture:
            self.XRenderFreePicture(self.display, self.destination_picture)
            self.destination_picture = 0
        if self.output_window:
            self.XDestroyWindow(self.display, self.output_window)
            self.output_window = 0
        self.XCloseDisplay(self.display)
        self.display = None


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    app = None
    try:
        app = X11App(args)
        if args.list_windows:
            windows = app.list_windows()
            if not windows:
                print("Aucune fenêtre avec un titre n’a été trouvée.")
            for info in windows:
                print(
                    f"0x{info.window_id:x}\t{info.width}x{info.height}"
                    f"+{info.x}+{info.y}\t{info.title}"
                )
        else:
            app.run()
        return 0
    except KeyboardInterrupt:
        return 0
    except (RuntimeError, OSError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    finally:
        if app is not None:
            app.close()


if __name__ == "__main__":
    sys.exit(main())
