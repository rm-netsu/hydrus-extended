# Hydrus Extended — WTFPL

"""kvmeta icon rules: translate stored kvmeta values into icons.

A rule is a small JSON dict:

    {
        'match': 'source.is-low-quality=true',   # full hx.kvmeta: grammar
        'name' : 'low quality',                  # label in the manage dialog
        'svg'  : '<svg ...>...</svg>'            # the icon itself
    }

'match' uses the exact `hx.kvmeta:` predicate grammar from
hx.services.kvmeta.KVSearch (without the 'hx.kvmeta:' prefix), so
'source.is-low-quality=true', 'rating.score>=8' or just 'meta.flag' all
work. A file shows the icon when it has the key and the stored value
matches -- identical to an inclusive hx.kvmeta: search predicate.

Rules live in the framework db under the 'kvmeta_icon_rules_v1' global
flag, evaluated in list order. Icons draw on thumbnails in the same
place the rating rows draw (top-right, below the ratings), sized like
thumbnail rating icons.

The paint path must stay fast, so everything is cached:

* parsed rules -- one module cache, replaced by SetRules;
* per-hash kvmeta values -- a dict cache invalidated by the kvmeta
  change listener (registered once, first paint);
* rendered QPixmaps -- keyed by (svg text, size), cleared when large.
"""

import traceback

from hx import HXBootstrap
from hx.services.kvmeta import KVSearch

ICON_RULES_FLAG = 'kvmeta_icon_rules_v1'

# 4px between shapes, 1px inside the background box -- the thumbnail
# rating constants from ClientGUIMediaResultsPanelThumbnails
ICON_PAD = 4
ICON_MARGIN = 1


# --- built-in shapes offered in the editor ---

BUILTIN_SHAPES: dict[ str, str ] = {
    'star' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e6a817" d="M12 2l2.9 6.3 6.9.8-5.1 4.7 1.4 6.8L12 17.2 5.9 20.6l1.4-6.8L2.2 9.1l6.9-.8z"/></svg>',
    'heart' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#d23f3f" d="M12 21S3 14.6 3 8.9C3 5.6 5.6 3 8.6 3c1.6 0 3 .8 3.4 1.9C12.4 3.8 13.8 3 15.4 3 18.4 3 21 5.6 21 8.9 21 14.6 12 21 12 21z"/></svg>',
    'warning' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e07b00" d="M12 2L1 21h22L12 2zm0 5l7 12H5l7-12zm-1 4v4h2v-4h-2zm0 5v2h2v-2h-2z"/></svg>',
    'check' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#3aa845" d="M9 16.2L4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4L9 16.2z"/></svg>',
    'cross' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#c94f4f" d="M19 6.4L17.6 5 12 10.6 6.4 5 5 6.4 10.6 12 5 17.6 6.4 19 12 13.4 17.6 19 19 17.6 13.4 12 19 6.4z"/></svg>',
    'eye' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#7a8ba0" d="M12 5C6.5 5 2.1 8.9 1 12c1.1 3.1 5.5 7 11 7s9.9-3.9 11-7c-1.1-3.1-5.5-7-11-7zm0 11.5A4.5 4.5 0 1 1 12 7.5a4.5 4.5 0 0 1 0 9zm0-7a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/></svg>',
    'bolt' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e0b400" d="M13 2L4 14h6l-1 8 9-12h-6l1-8z"/></svg>',
    'flag' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#5f7fbf" d="M5 3v18h2v-7h11l-2.5-4L18 6H7V3H5z"/></svg>',
    'trash' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#8a8a8a" d="M9 3v1H4v2h16V4h-5V3H9zM6 8v13h12V8H6zm4 2h2v9h-2v-9zm4 0h2v9h-2v-9z"/></svg>',
    'question' : '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#9467bd" d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm.2 16.8c-.7 0-1.2-.5-1.2-1.2s.5-1.2 1.2-1.2 1.2.5 1.2 1.2-.5 1.2-1.2 1.2zm2.2-6.2l-1 .8c-.8.6-1 .9-1 1.9h-2.4c0-1.6.5-2.4 1.6-3.3l.8-.7c.4-.4.6-.8.6-1.3 0-.9-.7-1.6-1.8-1.6s-1.8.7-1.9 1.9H6.7c.1-2.6 1.9-4.2 4.5-4.2 2.7 0 4.4 1.5 4.4 3.7 0 1.2-.5 2-1.2 2.7z"/></svg>',
}


# --- rule storage ---

def _NormaliseRule( rule ) -> dict | None:
    """One storage rule -> clean dict, or None when it is junk."""

    if not isinstance( rule, dict ):

        return None

    match = rule.get( 'match' )
    svg = rule.get( 'svg' )
    name = rule.get( 'name' )

    if not isinstance( match, str ) or not isinstance( svg, str ):

        return None

    spec = ParseMatchText( match )

    if spec is None:

        return None

    if not svg.strip().startswith( '<svg' ):

        return None

    if not isinstance( name, str ) or not name.strip():

        name = match

    return { 'match': spec.ToCanonicalText()[ len( 'hx.kvmeta:' ) : ], 'name': name.strip(), 'svg': svg }


def ParseMatchText( match_text: str ):
    """A rule's match text -> a KVSearch spec (None when invalid)."""

    if not isinstance( match_text, str ):

        return None

    text = match_text.strip()

    if text.lower().startswith( 'hx.kvmeta:' ):

        text = text[ len( 'hx.kvmeta:' ) : ]

    return KVSearch.ParsePredicateText( 'hx.kvmeta:' + text )


def GetRules() -> list[ dict ]:
    """The stored rules (raw JSON dicts, normalised)."""

    try:

        manager = HXBootstrap.GetManager()

        if manager is None:

            return []

        import json

        raw = manager.ReadGlobalFlag( ICON_RULES_FLAG )

        if raw is None:

            return []

        rules = json.loads( raw )

        if not isinstance( rules, list ):

            return []

        normalised = [ n for n in ( _NormaliseRule( r ) for r in rules ) if n is not None ]

        return normalised

    except Exception:

        traceback.print_exc()

        return []


def SetRules( rules: list[ dict ] ) -> None:
    """Store rules (list of { match, name, svg }); updates the cache."""

    normalised = [ n for n in ( _NormaliseRule( r ) for r in rules ) if n is not None ]

    try:

        manager = HXBootstrap.GetManager()

        if manager is not None:

            import json

            manager.WriteGlobalFlag( ICON_RULES_FLAG, json.dumps( normalised, ensure_ascii = False ) )

    except Exception:

        traceback.print_exc()

    _parsed_rules_cache.clear()


# --- caches for the paint path ---

# parsed rules: [ (spec, name, svg) ]
_parsed_rules_cache: list = []
_parsed_rules_raw: str | None = None

# hash -> { key: KVValue } as of last fetch
_values_cache: dict[ bytes, dict ] = {}
_values_listener_registered = False

# ( svg text, size ) -> QPixmap
_pixmap_cache: dict[ tuple, object ] = {}


def _GetParsedRules() -> list:
    """Parse + cache the stored rules on first use."""

    global _parsed_rules_raw

    rules = GetRules()

    raw = repr( rules )

    if _parsed_rules_raw == raw and _parsed_rules_cache:

        return _parsed_rules_cache

    parsed = []

    for rule in rules:

        spec = ParseMatchText( rule[ 'match' ] )

        if spec is not None:

            parsed.append( ( spec, rule[ 'name' ], rule[ 'svg' ] ) )

    _parsed_rules_cache.clear()
    _parsed_rules_cache.extend( parsed )
    _parsed_rules_raw = raw

    return _parsed_rules_cache


def _GetValuesForHash( hash_bytes: bytes ) -> dict:
    """Stored kvmeta values for one hash, through the cache."""

    if hash_bytes in _values_cache:

        return _values_cache[ hash_bytes ]

    try:

        kvmeta = HXBootstrap.GetKVMeta()

        if kvmeta is None or not kvmeta.IsInitialised():

            return {}

        _RegisterValuesListener()

        values = kvmeta.GetAllForHash( hash_bytes )

    except Exception:

        return {}

    if len( _values_cache ) > 4096:

        _values_cache.clear()

    _values_cache[ hash_bytes ] = values

    return values


def _RegisterValuesListener() -> None:
    """Invalidate the value cache whenever kvmeta data changes."""

    global _values_listener_registered

    if _values_listener_registered:

        return

    _values_listener_registered = True

    def invalidate( hashes ):

        # None = unknown scope -> drop everything to be safe

        if hashes is None:

            _values_cache.clear()

        else:

            for hash_bytes in hashes:

                _values_cache.pop( hash_bytes, None )

    try:

        manager = HXBootstrap.GetManager()

        if manager is not None:

            manager.AddKVMetaListener( invalidate )

    except Exception:

        pass


def _GetPixmap( svg: str, size: int ):
    """Render an svg text to a QPixmap of (size, size)."""
    key = ( svg, size )

    if key in _pixmap_cache:

        return _pixmap_cache[ key ]

    try:

        from qtpy import QtCore as QC
        from qtpy import QtGui as QG
        from qtpy import QtSvg

        renderer = QtSvg.QSvgRenderer( svg.encode( 'utf-8' ) )

        if not renderer.isValid():

            return None

        pixmap = QG.QPixmap( size, size )

        pixmap.fill( QC.Qt.GlobalColor.transparent )

        pixmap_painter = QG.QPainter( pixmap )

        try:

            renderer.render( pixmap_painter )

        finally:

            pixmap_painter.end()

    except Exception:

        return None

    if len( _pixmap_cache ) > 256:

        _pixmap_cache.clear()

    _pixmap_cache[ key ] = pixmap

    return pixmap


def NormaliseRule( rule ) -> dict | None:
    """One rule dict -> a clean storage dict, or None when it is junk.

    Public so the manage dialog can validate rows before committing.
    """

    return _NormaliseRule( rule )


def RenderPixmap( svg: str, size: int ):
    """Render an svg text to a QPixmap (None when it does not parse).

    Public for the manage dialog's live preview; shares the paint cache.
    """

    return _GetPixmap( svg, size )


def GetBuiltInShapeNames() -> list[ str ]:
    """The stock shape names offered in the editor, in a stable order."""

    return list( BUILTIN_SHAPES.keys() )


def GetBuiltInShapeSVG( name: str ) -> str | None:
    """One stock shape's svg text (None when the name is unknown)."""

    return BUILTIN_SHAPES.get( name )


def TestClearCaches() -> None:
    """Test hook: forget every cache (including the one-shot listener
    registration, so a test's fake manager can register its own)."""

    global _parsed_rules_raw
    global _values_listener_registered

    _parsed_rules_cache.clear()
    _parsed_rules_raw = None
    _values_cache.clear()
    _pixmap_cache.clear()
    _values_listener_registered = False


# --- the paint entry point (called from HXHooks, thumbnails) ---

def DrawThumbnailIcons(
    painter,
    media,
    width: int,
    thumbnail_border: int,
    current_y: int,
    icon_size: int,
    draw_background: bool,
    background_colour,
) -> int:
    """Draw the matched icons as one top-right row; returns the new y."""

    rules = _GetParsedRules()

    if not rules:

        return current_y

    hash_bytes = media.GetHash()

    values = _GetValuesForHash( hash_bytes )

    if not values:

        return current_y

    matched = [
        ( name, svg )
        for ( spec, name, svg ) in rules
        if spec.key in values and spec.TestStoredValue( values[ spec.key ] )
    ]

    if not matched:

        return current_y

    pixmaps = []

    for ( name, svg ) in matched:

        pixmap = _GetPixmap( svg, icon_size )

        if pixmap is not None:

            pixmaps.append( pixmap )

    if not pixmaps:

        return current_y

    num = len( pixmaps )

    rect_width = ( icon_size * num ) + ( ICON_PAD * ( num - 1 ) ) + ( ICON_MARGIN * 2 )
    rect_height = icon_size + ICON_PAD + ( ICON_MARGIN * 2 )

    rect_x = width - thumbnail_border - rect_width
    rect_y = current_y

    if draw_background and background_colour is not None:

        painter.fillRect( rect_x, rect_y, rect_width, rect_height, background_colour )

    icon_x = rect_x + round( ICON_PAD / 2 ) + ICON_MARGIN - 1
    icon_y = rect_y + round( ICON_PAD / 2 )

    for pixmap in pixmaps:

        painter.drawPixmap( icon_x, icon_y, pixmap )

        icon_x += icon_size + ICON_PAD

    return rect_y + rect_height
