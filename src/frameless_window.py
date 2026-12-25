from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QCursor, QGuiApplication, QIcon, QMouseEvent
from PyQt6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

import gui_functions


class FramelessWindow(QMainWindow):
    RESIZE_MARGIN = 10  # px hit-zone along each edge/corner for resizing

    def __init__(self, content_widget: QWidget):
        super().__init__()
        self.title_bar = None  # For navbar dragging
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setObjectName("MainWindow")
        # The frameless window is the actual top-level window, so the
        # taskbar icon must be set here (previously only the child
        # content widget got one, via a cwd-relative path).
        self.setWindowIcon(QIcon(gui_functions.resource_path("icon.ico")))
        self.setMinimumSize(480, 360)
        self._old_pos = None
        self._resize_dir = None
        self._resize_start_geom = None
        self._resize_start_pos = None
        self._hover_shape = None  # cursor shape currently pushed via overrideCursor
        self._grabbed = False
        self.init_ui(content_widget)
        self.load_styles()
        # Remembered size/position across restarts -- stored centrally
        # in config.json via the content widget's AppConfig.
        self._app_config = getattr(content_widget, "config", None)
        self._close_to_tray_override = None
        self.force_quit = False
        from PyQt6.QtCore import QByteArray

        if self._app_config is not None and self._app_config.ui_window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(self._app_config.ui_window_geometry.encode()))
        else:
            self.resize(600, 565)

    @property
    def close_to_tray(self):
        """Live-read from config (toggle applies without restart);
        an explicit assignment (tests/legacy) overrides until cleared."""
        if self._close_to_tray_override is not None:
            return self._close_to_tray_override
        return bool(getattr(self._app_config, "minimize_to_tray", False))

    @close_to_tray.setter
    def close_to_tray(self, value):
        self._close_to_tray_override = bool(value)

    def save_geometry(self):
        if self._app_config is not None:
            self._app_config.ui_window_geometry = bytes(self.saveGeometry().toBase64()).decode()
            from config import save_config

            save_config(self._app_config)

    def closeEvent(self, event):
        self.save_geometry()
        if self.close_to_tray and not self.force_quit:
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)

    def load_styles(self):
        """Loads the app's CSS from gui_styles.qss (application-wide)."""
        qss_path = gui_functions.resource_path("gui_styles.qss")
        with open(qss_path, "r", encoding="utf-8") as f:
            qss = f.read()
        if app := QApplication.instance():
            app.setStyleSheet(qss)
        self.setStyleSheet(qss)

    def init_ui(self, content_widget):
        # Title bar
        title_bar = QFrame()
        self.title_bar = title_bar
        self.title_bar.installEventFilter(self)
        title_bar.setObjectName("TitleBar")
        title_bar.setFixedHeight(36)
        title_layout = QHBoxLayout()
        title_layout.setContentsMargins(8, 4, 8, 4)
        title_layout.setSpacing(4)

        # App title
        self.title = QLabel("Software Updater")
        self.title.setObjectName("Title")
        self.title.setStyleSheet("color: white;")

        # Minimize button
        self.btn_minimize = QPushButton("–")
        self.btn_minimize.clicked.connect(self.showMinimized)

        # Maximize button
        self.btn_maximize = QPushButton("⛶")
        self.btn_maximize.clicked.connect(self.toggle_maximize_restore)

        # Close button
        self.btn_close = QPushButton("✕")
        self.btn_close.clicked.connect(self.close)

        # Title layout setup
        title_layout.addWidget(self.title)
        title_layout.addStretch()
        title_layout.addWidget(self.btn_minimize)
        title_layout.addWidget(self.btn_maximize)
        title_layout.addWidget(self.btn_close)
        title_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        title_bar.setLayout(title_layout)

        # Main layout
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(1, 1, 1, 1)
        main_layout.addWidget(title_bar)
        content_widget.setObjectName("ContentArea")
        main_layout.addWidget(content_widget)

        central_widget = QWidget()
        central_widget.setLayout(main_layout)
        self.setCentralWidget(central_widget)
        # Filter at the *application* level: hover/press events over
        # child widgets (lists, text edits, scrollbars and splitter
        # handles created after this window) never reach this window's
        # mouseMoveEvent, but an app filter sees them all first.
        if app := QApplication.instance():
            app.installEventFilter(self)

    # --- edge/corner resizing (FramelessWindowHint removes native borders) ---
    def _resize_dir_at(self, global_pos: QPoint):
        if self.isMaximized():
            return None
        p = self.mapFromGlobal(global_pos)
        m, r = self.RESIZE_MARGIN, self.rect()
        top, bottom = p.y() < m, p.y() >= r.height() - m
        left, right = p.x() < m, p.x() >= r.width() - m
        if top and left:
            return "top-left"
        if top and right:
            return "top-right"
        if bottom and left:
            return "bottom-left"
        if bottom and right:
            return "bottom-right"
        if left:
            return "left"
        if right:
            return "right"
        if top:
            return "top"
        if bottom:
            return "bottom"
        return None

    _CURSORS = {
        "left": Qt.CursorShape.SizeHorCursor,
        "right": Qt.CursorShape.SizeHorCursor,
        "top": Qt.CursorShape.SizeVerCursor,
        "bottom": Qt.CursorShape.SizeVerCursor,
        "top-left": Qt.CursorShape.SizeFDiagCursor,
        "bottom-right": Qt.CursorShape.SizeFDiagCursor,
        "top-right": Qt.CursorShape.SizeBDiagCursor,
        "bottom-left": Qt.CursorShape.SizeBDiagCursor,
    }

    def _inside(self, global_pos: QPoint) -> bool:
        return self.geometry().contains(global_pos)

    def _set_hover_cursor(self, direction):
        """Push/pop an override cursor so the resize arrow shows over any child."""
        shape = self._CURSORS[direction] if direction else None
        if shape == self._hover_shape:
            return
        if self._hover_shape is not None:
            QGuiApplication.restoreOverrideCursor()
        if shape is not None:
            QGuiApplication.setOverrideCursor(QCursor(shape))
        self._hover_shape = shape

    def _start_resize(self, direction, global_pos):
        self._resize_dir = direction
        self._resize_start_geom = self.geometry()
        self._resize_start_pos = global_pos
        # Grab the mouse so move events keep arriving here even when the
        # cursor crosses scrollbars/splitter handles/other widgets --
        # previously those moves were swallowed and one axis of a
        # corner drag appeared dead.
        self.grabMouse()
        self._grabbed = True
        self._set_hover_cursor(direction)

    def _end_resize(self):
        self._resize_dir = None
        if self._grabbed:
            self.releaseMouse()
            self._grabbed = False
        self._set_hover_cursor(None)

    def _apply_resize(self, global_pos):
        g, s = self._resize_start_geom, self._resize_start_pos
        dx, dy = global_pos.x() - s.x(), global_pos.y() - s.y()
        x, y, w, h = g.x(), g.y(), g.width(), g.height()
        if "left" in self._resize_dir:
            x, w = x + dx, w - dx
        if "right" in self._resize_dir:
            w += dx
        if "top" in self._resize_dir:
            y, h = y + dy, h - dy
        if "bottom" in self._resize_dir:
            h += dy
        if w < self.minimumWidth():  # keep the anchored edge fixed
            x = x + (w - self.minimumWidth()) if "left" in self._resize_dir else x
            w = self.minimumWidth()
        if h < self.minimumHeight():
            y = y + (h - self.minimumHeight()) if "top" in self._resize_dir else y
            h = self.minimumHeight()
        self.setGeometry(x, y, w, h)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint()
            if d := self._resize_dir_at(pos):
                self._start_resize(d, pos)

    def mouseMoveEvent(self, event: QMouseEvent):
        # Hover cursor is handled by the app-level filter (child widgets
        # swallow plain hover moves); during a grabbed drag, moves are
        # delivered here as a fallback to the filter.
        if self._resize_dir:
            self._apply_resize(event.globalPosition().toPoint())

    def mouseReleaseEvent(self, event: QMouseEvent):
        self._old_pos = None
        self._end_resize()

    def toggle_maximize_restore(self):
        """Switches the minimize/maximize button between its states."""
        if self.isMaximized():
            self.showNormal()
            self.btn_maximize.setText("⛶")
        else:
            self.showMaximized()
            self.btn_maximize.setText("❐")

    def eventFilter(self, obj, event):
        """App-level: hover cursor + edge-resize claiming; title-bar dragging."""
        is_mouse = event.type() in (
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick,
        )
        watched = obj is self or (isinstance(obj, QWidget) and self.isAncestorOf(obj))
        if is_mouse and watched:
            pos = event.globalPosition().toPoint()
            if self._resize_dir:
                if event.type() == QEvent.Type.MouseMove:
                    self._apply_resize(pos)
                    return True
                if event.type() == QEvent.Type.MouseButtonRelease:
                    self._end_resize()
                    return True
            elif event.type() == QEvent.Type.MouseMove and not event.buttons():
                self._set_hover_cursor(self._resize_dir_at(pos) if self._inside(pos) else None)
            elif (
                event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
                and self._inside(pos)
                and (d := self._resize_dir_at(pos))
            ):
                self._start_resize(d, pos)
                return True  # claim it: don't let the widget under the edge take it
        if obj == self.title_bar and not self.isMaximized():
            if event.type() == QEvent.Type.MouseButtonDblClick:
                self.toggle_maximize_restore()
            elif event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._old_pos = event.globalPosition().toPoint()
            elif event.type() == QEvent.Type.MouseMove and self._old_pos:
                delta = event.globalPosition().toPoint() - self._old_pos
                self.move(self.pos() + delta)
                self._old_pos = event.globalPosition().toPoint()
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self._old_pos = None
        return super().eventFilter(obj, event)
