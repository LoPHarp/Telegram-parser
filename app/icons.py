"""Line icons drawn in code, so no picture files are needed."""
from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from . import theme

_SHAPES = {
    "brand": '<path d="M9 19.5 5 21l.8-3.6H5a2.5 2.5 0 0 1-2.5-2.5v-9A2.5 2.5 0 0 1 5 3.4h13'
             'a2.5 2.5 0 0 1 2.5 2.5v4"/><circle cx="16" cy="15" r="4"/><path d="m19 18 3 3"/>',
    "home": '<path d="M3.5 11 12 3.5l8.5 7.5"/><path d="M5.5 9.5V20h4.2v-5.5h4.6V20h4.2V9.5"/>',
    "chats": '<path d="M5 4h9a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2H8.500l-3.500 3v-3a2 2 0 0 1-2-2V6'
             'a2 2 0 0 1 2-2Z"/><path d="M19 9a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2v2.500L16 18h-4"/>',
    "journal": '<rect x="4.500" y="3" width="15" height="18" rx="2.500"/>'
               '<path d="M8 8h1.500M8 12h1.500M8 16h1.500M12 8h4M12 12h4M12 16h4"/>',
    "words": '<path d="M4 18 9 6l5 12M5.800 14h6.400"/><circle cx="18" cy="15" r="3"/>'
             '<path d="M21 12v6"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.400 15a1.700 1.700 0 0 0 .3 1.800l.1.1'
                'a2 2 0 1 1-2.800 2.800l-.1-.1a1.700 1.700 0 0 0-2.900 1.200V21a2 2 0 0 1-4 0v-.1'
                'a1.700 1.700 0 0 0-2.900-1.200l-.1.1a2 2 0 1 1-2.800-2.800l.1-.1a1.700 1.700 0 0 0'
                '-1.200-2.900H3a2 2 0 0 1 0-4h.1a1.700 1.700 0 0 0 1.200-2.900l-.1-.1a2 2 0 1 1 2.800'
                '-2.800l.1.1a1.700 1.700 0 0 0 2.900-1.200V3a2 2 0 0 1 4 0v.1a1.700 1.700 0 0 0 2.900'
                ' 1.200l.1-.1a2 2 0 1 1 2.800 2.800l-.1.1a1.700 1.700 0 0 0 1.200 2.900h.1a2 2 0 0 1 0'
                ' 4h-.1a1.700 1.700 0 0 0-1.500 1Z"/>',
    "pause": '<rect x="6" y="4.500" width="3.600" height="15" rx="1.500"/>'
             '<rect x="14.400" y="4.500" width="3.600" height="15" rx="1.500"/>',
    "play": '<path d="M7.500 4.800v14.400a.8.8 0 0 0 1.200.7l11.300-7.200a.8.8 0 0 0 0-1.400L8.700 4.100'
            'a.8.8 0 0 0-1.200.7Z"/>',
    "search": '<circle cx="10.500" cy="10.500" r="6.500"/><path d="m15.500 15.500 5 5"/>',
    "back": '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    "next": '<path d="m9 5 7 7-7 7"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "check": '<path d="m4.500 12.500 5 5 10-11"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "card": '<path d="M4 6.500A2.500 2.500 0 0 1 6.500 4h11A2.500 2.500 0 0 1 20 6.500v8'
            'a2.500 2.500 0 0 1-2.500 2.500H10l-4.500 3.500V17A2.500 2.500 0 0 1 4 14.500Z"/>'
            '<path d="M8 8.500h8M8 12h5"/>',
    "blocks": '<rect x="6" y="2.500" width="12" height="5" rx="1.500"/>'
              '<rect x="6" y="16.500" width="12" height="5" rx="1.500"/><path d="M12 7.500v9"/>'
              '<path d="m9.500 13.500 2.500 3 2.500-3"/>',
    "filter": '<path d="M4 5h16l-6.200 7.500V19l-3.600-1.800v-4.700Z"/>',
    "chart": '<path d="M3.500 20.500h17"/><rect x="5" y="12" width="3.400" height="5.500" rx="1"/>'
             '<rect x="10.300" y="7.500" width="3.400" height="10" rx="1"/>'
             '<rect x="15.600" y="3.500" width="3.400" height="14" rx="1"/>',
    "globe": '<circle cx="12" cy="12" r="8.800"/><path d="M3.200 12h17.600"/>'
             '<path d="M12 3.200c5 5 5 12.600 0 17.600c-5-5-5-12.600 0-17.600Z"/>',
    "bot": '<rect x="4.500" y="8" width="15" height="11" rx="3"/><path d="M12 4.500V8"/>'
           '<circle cx="12" cy="4" r=".8"/><circle cx="9.300" cy="13.200" r="1.100"/>'
           '<circle cx="14.700" cy="13.200" r="1.100"/><path d="M2.500 12.500v3M21.500 12.500v3"/>',
}


def pixmap(name: str, size: int = 24, color: str = theme.TEXT, ratio: float = 2) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="1.6" stroke-linecap="round" '
           f'stroke-linejoin="round">{_SHAPES[name]}</svg>')
    picture = QPixmap(round(size * ratio), round(size * ratio))
    picture.fill(Qt.transparent)
    painter = QPainter(picture)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    picture.setDevicePixelRatio(ratio)
    return picture


def icon(name: str, color: str = theme.TEXT, size: int = 24) -> QIcon:
    return QIcon(pixmap(name, size, color))


def app_icon(dot: str | None = None) -> QIcon:
    """The program's icon; `dot` adds a coloured status dot for the tray."""
    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        picture = QPixmap(size, size)
        picture.fill(Qt.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.BG))
        painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
        inner = round(size * 0.74)
        offset = (size - inner) // 2
        painter.drawPixmap(offset, offset, pixmap("brand", inner, theme.BRONZE_HOVER, 1))
        if dot:
            radius = size * 0.36
            painter.setBrush(QColor(theme.BG))
            painter.drawEllipse(QRectF(size - radius, size - radius, radius, radius))
            painter.setBrush(QColor(dot))
            gap = radius * 0.14
            painter.drawEllipse(QRectF(size - radius + gap, size - radius + gap,
                                       radius - 2 * gap, radius - 2 * gap))
        painter.end()
        result.addPixmap(picture)
    return result
