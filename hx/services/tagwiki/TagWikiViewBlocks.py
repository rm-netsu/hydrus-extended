# Hydrus Extended — WTFPL

"""View-side building blocks for the TagWiki page dialog (v0.3.0).

Pure stdlib: everything the view tab derives from the *main* tag system
(tag siblings = aliases, tag parents = implications, recent files with
the tag) is prepared here as small HTML fragments that the dialog appends
to the rendered markdown document; the wiki-link and embedded-thumbnail
markup that the page *body* itself may use is parsed here too. Keeping it
free of Qt/hydrus imports means the formatting and the link schemes are
unit-testable without a gui.

Link schemes used inside the view document (routed by the dialog):

    tagwiki:<percent-encoded tag>   open the wiki page of that tag
    hxfile:<index>                  open recent file #<index> in a new page
    hxembed:<embed index>           open body-embedded file #<index> in a new page
    hxsearch:all                    open a file search page for this tag
    http://... / https://...        open in the web browser

Body markup the dialog understands (parsed by PrepareBodyMarkdown):

    [[tag]] / [[tag|display text]]    a link to that tag's wiki page
    id:123                            an inline thumbnail of that file
    sha256:<64 hex chars>             ditto, by sha256 hash
    kvmeta:<key>:<value>              ditto, the newest file whose kvmeta
                                      <key> equals <value> (value runs to
                                      the next whitespace -- put it in
                                      "double quotes" if it contains
                                      spaces or trailing punctuation)

Tokens inside inline code (`...`) or fenced code blocks are left alone.

e621 wording:

    "The following tags are aliased to this tag:"   <- sibling chain members
    "This tag implicates:"                          <- tag parents (ancestors)
    "The following tags implicate this tag:"        <- tag children (descendants)
"""

import html as _html
import re
import urllib.parse

from hx.services.tagwiki import TagWikiTypes

MAX_TAGS_PER_BLOCK = 100
MAX_RECENT_FILES = 12

# safety cap on distinct file embeds in one page body; further tokens stay
# literal text (a body can legally hold far more, but nobody wants 500
# thumbnails fighting the layout)

MAX_EMBEDS_PER_PAGE = 64

HREF_SCHEME_TAGWIKI = 'tagwiki'
HREF_SCHEME_FILE = 'hxfile'
HREF_SCHEME_EMBED = 'hxembed'
HREF_SCHEME_SEARCH = 'hxsearch'

# the img src scheme of body embeds inside the rendered document
# (the dialog registers a document resource under this name once the
# thumbnail has been fetched, and pre-sizes the box to 96x96 so the
# layout never reflows when the pixmap arrives)

EMBED_IMAGE_SCHEME = 'hxembedimg'


class TagWikiViewBlockError( Exception ):

    pass


# --- href schemes ---

def EncodeTagHref( tag: str ) -> str:
    """'species:dog' -> 'tagwiki:species%3Adog' (safe inside rich text)."""

    if not isinstance( tag, str ) or not tag:

        raise TagWikiViewBlockError( 'Cannot build a wiki link without a tag.' )

    return f'{HREF_SCHEME_TAGWIKI}:' + urllib.parse.quote( tag, safe = '' )


def DecodeTagHref( href: str ) -> str:
    """Inverse of EncodeTagHref; returns '' for anything else."""

    prefix = f'{HREF_SCHEME_TAGWIKI}:'

    if not isinstance( href, str ) or not href.startswith( prefix ):

        return ''

    return urllib.parse.unquote( href[ len( prefix ) : ] )


def ParseFileHref( href: str ):
    """'hxfile:3' -> 3; anything else -> None."""

    prefix = f'{HREF_SCHEME_FILE}:'

    if not isinstance( href, str ) or not href.startswith( prefix ):

        return None

    try:

        return int( href[ len( prefix ) : ] )

    except ValueError:

        return None


def EncodeEmbedHref( index: int ) -> str:
    """'hxembed:3' -- clicking an embedded thumbnail opens its file."""

    return f'{HREF_SCHEME_EMBED}:{index}'


def ParseEmbedHref( href: str ):
    """'hxembed:3' -> 3; anything else -> None."""

    prefix = f'{HREF_SCHEME_EMBED}:'

    if not isinstance( href, str ) or not href.startswith( prefix ):

        return None

    try:

        return int( href[ len( prefix ) : ] )

    except ValueError:

        return None


def BuildEmbedImageName( index: int ) -> str:
    """The img src / document resource name of body embed #<index>."""

    return f'{EMBED_IMAGE_SCHEME}://{index}'


def ParseEmbedImageName( name: str ):
    """'hxembedimg://3' -> 3; anything else -> None."""

    prefix = f'{EMBED_IMAGE_SCHEME}://'

    if not isinstance( name, str ) or not name.startswith( prefix ):

        return None

    try:

        return int( name[ len( prefix ) : ] )

    except ValueError:

        return None


def IsSearchHref( href: str ) -> bool:

    return isinstance( href, str ) and href.startswith( f'{HREF_SCHEME_SEARCH}:' )


# --- formatting helpers ---

def SortTagsForDisplay( tags ) -> list:
    """Namespace-first, then case-insensitive subtag (stable for equals)."""

    def key( tag ):

        if ':' in tag:

            ( namespace, subtag ) = tag.split( ':', 1 )

        else:

            ( namespace, subtag ) = ( '', tag )

        return ( namespace.lower(), subtag.lower(), tag )

    return sorted( tags, key = key )


def _TagLinksHTML( tags ) -> str:
    """Comma-separated, escaped, wiki-linked tag list."""

    return ', '.join(
        f'<a href="{_html.escape( EncodeTagHref( tag ), quote = True )}">{_html.escape( tag )}</a>'
        for tag in SortTagsForDisplay( tags )
    )


def BuildTagRelationsBlocksHTML( tag, sibling_chain, ancestors, descendants ) -> str:
    """The three e621-style tag-system blocks as one HTML fragment.

    `sibling_chain` / `ancestors` / `descendants` come straight from the
    client db's 'tag_siblings_and_parents_lookup' read: the sibling chain
    is every tag that collapses onto the same ideal tag (the chain
    includes the tag itself -- it is removed here), ancestors are the
    parents this tag implies, descendants are the tags that imply this
    one. An empty block is simply skipped; the fragment is '' when the
    main tag system says nothing about the tag.
    """

    if not tag:

        return ''

    aliases = [ t for t in sibling_chain if t != tag ]

    lines = []

    if aliases:

        lines.append(
            '<p><b>The following tags are aliased to this tag:</b> {}</p>'.format( _TagLinksHTML( list( aliases )[ : MAX_TAGS_PER_BLOCK ] ) )
        )

    if ancestors:

        lines.append(
            '<p><b>This tag implicates:</b> {}</p>'.format( _TagLinksHTML( list( ancestors )[ : MAX_TAGS_PER_BLOCK ] ) )
        )

    if descendants:

        lines.append(
            '<p><b>The following tags implicate this tag:</b> {}</p>'.format( _TagLinksHTML( list( descendants )[ : MAX_TAGS_PER_BLOCK ] ) )
        )

    return ''.join( lines )


def BuildRecentFilesHTML( num_shown, has_more, thumb_name_builder, search_href = None ) -> str:
    """The 'recent posts' block: thumbnails + an open-a-search-page link.

    `thumb_name_builder( index )` returns the img src for file #index
    (the boxes are laid out up front, so still-loading thumbnails keep
    their space). `has_more` is True when the search was cut short by the
    limit (shown as 'N+'). `search_href` is the href of the 'show
    everything' link (hxsearch:all); pass None to omit it.
    """

    if num_shown <= 0:

        return '<p><b>recent files with this tag:</b> none found</p>'

    count_text = f'{num_shown}+' if has_more else str( num_shown )

    thumbs = ' '.join(
        f'<a href="{HREF_SCHEME_FILE}:{index}"><img src="{_html.escape( str( thumb_name_builder( index ) ), quote = True )}" width="96" height="96"/></a>'
        for index in range( num_shown )
    )

    link = ''

    if search_href is not None:

        link = ' &nbsp;<a href="{}">show them all in a new page</a>'.format( _html.escape( search_href, quote = True ) )

    return '<p><b>recent files with this tag ({count_text}, newest first):</b></p><p>{thumbs}</p>{link_block}'.format(
        count_text = count_text,
        thumbs = thumbs,
        link_block = f'<p>{link.strip()}</p>' if link else ''
    )


def BuildSearchHref() -> str:

    return f'{HREF_SCHEME_SEARCH}:all'


def BuildHeaderHTML( tag, domain_name, page ) -> str:
    """The title + meta lines the view tab shows above the body.

    `page` is a TagWikiTypes.TagWikiPage or None (no page in this domain
    yet). Everything is escaped; the title becomes the page heading.
    """

    title = tag

    if page is not None and page.title:

        title = page.title

    parts = [ f'<h1>{_html.escape( title )}</h1>' ]

    if page is not None and page.other_names:

        parts.append( '<p><i>other names: {}</i></p>'.format( _html.escape( ', '.join( page.other_names ) ) ) )

    parts.append( f'<p><i>tag domain: {_html.escape( domain_name )}</i></p>' )

    if page is not None:

        parts.append( '<p><i>created: {}, last modified: {}</i></p>'.format(
            _html.escape( TagWikiTypes.TimestampToPretty( page.created ) ),
            _html.escape( TagWikiTypes.TimestampToPretty( page.modified ) )
        ) )

    return ''.join( parts )


# --- page body preparation: wiki links + embedded thumbnails ---

class BodyEmbedRef:
    """One `id:` / `sha256:` / `kvmeta:` file-embed token in a page body.

    The dialog resolves the ref to a file hash asynchronously (the main
    db for id/sha256, the kvmeta ext-service for kvmeta lookups), then
    loads its thumbnail into the document under the resource name
    BuildEmbedImageName(index). The SAME token appearing twice in one
    body maps to one ref (and one lookup).
    """

    KIND_ID = 'id'
    KIND_SHA256 = 'sha256'
    KIND_KVMETA = 'kvmeta'

    __slots__ = ( 'index', 'kind', 'raw', 'file_id', 'hash_hex', 'kv_key', 'kv_value' )

    def __init__( self, index, kind, raw, file_id = None, hash_hex = None, kv_key = None, kv_value = None ):

        self.index = index
        self.kind = kind
        self.raw = raw
        self.file_id = file_id
        self.hash_hex = hash_hex
        self.kv_key = kv_key
        self.kv_value = kv_value

    def __repr__( self ):

        return f'<BodyEmbedRef {self.index}: {self.raw}>'

    def GetHashBytes( self ):
        """The 32-byte sha256 for a sha256: embed (validated at parse)."""

        if self.hash_hex is None:

            return None

        return bytes.fromhex( self.hash_hex )

    def GetImageMarkup( self ) -> str:
        """Markdown that renders as the (pre-sized) inline thumbnail."""

        return f'![{_EscapeMarkdownLinkText( self.raw )}]({BuildEmbedImageName( self.index )})'

    def GetPlaceholderMarkup( self, note = None ) -> str:
        """A small inline-code chip instead of a thumbnail.

        Used by the preview tab (embeds are not resolved there) and by
        the view tab when the ref did not resolve to a known file.
        """

        label = f'file: {self.raw}' if note is None else f'{note}: {self.raw}'

        # code spans cannot contain backticks; the label is display-only

        label = label.replace( '`', "'" )

        return f'`[{label}]`'


# the pieces of a kvmeta key: lowercase segments of [a-z0-9_-], 1-128
# chars each, joined by dots (mirrors KVTypes' key rules; the final
# validation still happens at lookup time)

_KV_KEY_PATTERN = r'[a-z0-9][a-z0-9_-]{0,127}(?:\.[a-z0-9][a-z0-9_-]{0,127})*'

# one pass over unprotected text. The wiki-link alternative is listed
# first so '[[kvmeta:k:v]]' reads as a link to the TAG 'kvmeta:k:v'
# (leftmost match wins); the lookbehinds stop 'uuid:123' / 'xsha256:...'
# / 'notkvmeta:...' / urls like 'https://x/kvmeta:k:v' from
# half-matching; the unquoted kvmeta value runs
# to the next whitespace and may not contain quotes or brackets.

_BODY_TOKEN_RE = re.compile(
    r'\[\[(?P<wikilink_inner>[^\[\]\n]+)\]\]'
    f'|(?P<embed_id>(?<![\\w:/])id:(?P<id_digits>[0-9]{{1,18}})(?![0-9]))'
    f'|(?P<embed_sha256>(?<![\\w:/])sha256:(?P<sha_hex>[0-9a-fA-F]{{64}})(?![0-9a-fA-F]))'
    f'|(?P<embed_kvmeta>(?<![\\w:/])kvmeta:(?P<kv_key>{_KV_KEY_PATTERN}):(?P<kv_value>"[^"\n]*"|\'[^\'\n]*\'|[^\\s\'"\\[\\]`]+))'
)

# fenced code blocks and inline code spans are never tokenised

_CODE_REGION_RE = re.compile(
    r'```.*?```'
    r'|~~~.*?~~~'
    r'|(?P<ticks>`+)[^`\n]*(?P=ticks)',
    re.DOTALL
)

# trailing sentence punctuation stripped from an UNQUOTED kvmeta value
# (GFM-autolink-style), so 'the original: kvmeta:art.src:x.' looks up
# 'x'; quote the value if the punctuation is really part of it

_VALUE_TRAILING_PUNCT = '.,;:!?'
_VALUE_CLOSERS = ( ')', ']', '}' )
_VALUE_OPENERS = { ')': '(', ']': '[', '}': '{' }


def _EscapeMarkdownLinkText( text: str ) -> str:

    return text.replace( '\\', '\\\\' ).replace( '[', '\\[' ).replace( ']', '\\]' )


def _TrimUnquotedValueTail( value: str ) -> str:
    """Strip sentence punctuation that follows an unquoted kvmeta value."""

    trimmed = value.rstrip( _VALUE_TRAILING_PUNCT )

    # unbalanced closing brackets are prose, not value: '...(see x)' etc.

    for closer in _VALUE_CLOSERS:

        while trimmed.endswith( closer ) and trimmed.count( _VALUE_OPENERS[ closer ] ) < trimmed.count( closer ):

            trimmed = trimmed[ : -1 ]

    return trimmed or value


def _SplitCodeProtectedSegments( text: str ) -> list:
    """[ ( is_code_protected, segment_text ), ... ] -- code regions pass
    through verbatim."""

    segments = []
    position = 0

    for match in _CODE_REGION_RE.finditer( text ):

        if match.start() > position:

            segments.append( ( False, text[ position : match.start() ] ) )

        segments.append( ( True, match.group( 0 ) ) )

        position = match.end()

    if position < len( text ):

        segments.append( ( False, text[ position : ] ) )

    if not segments:

        segments = [ ( False, text ) ]

    return segments


def _WikiLinkMarkdown( inner: str ):
    """'species:dog|dogs' -> '[dogs](tagwiki:species%3Adog)'; None when
    the inner text is not a valid tag (left as literal text)."""

    if '|' in inner:

        ( tag_text, display ) = inner.split( '|', 1 )

    else:

        ( tag_text, display ) = ( inner, inner )

    try:

        tag = TagWikiTypes.CleanAndValidateTag( tag_text )

    except TagWikiTypes.TagWikiError:

        return None

    display = display.strip() or tag

    return f'[{_EscapeMarkdownLinkText( display )}]({EncodeTagHref( tag )})'


def _UnquoteValue( value: str ) -> str:

    if len( value ) >= 2 and value[ 0 ] == value[ -1 ] and value[ 0 ] in ( '"', "'" ):

        return value[ 1 : -1 ]

    return value


def PrepareBodyMarkdown( body, embed_renderer = None ) -> tuple[ str, list ]:
    """Parse the wiki-link / file-embed markup in a page body.

    Returns ( prepared_markdown, embeds ):

      * '[[tag]]' / '[[tag|display]]' become ordinary markdown links to
        that tag's wiki page (tagwiki: scheme, routed by the dialog);
        invalid inner text stays literal;
      * 'id:123' / 'sha256:<hex>' / 'kvmeta:key:value' tokens become
        whatever `embed_renderer( BodyEmbedRef )` returns -- the default
        renders the pre-sized inline thumbnail markup; pass a chip
        renderer (BodyEmbedRef.GetPlaceholderMarkup) for the preview
        tab. The refs are returned in first-appearance order, deduped
        by their raw text, capped at MAX_EMBEDS_PER_PAGE (tokens beyond
        the cap stay literal);
      * inline code spans and fenced code blocks are copied verbatim.

    With no tokens present the prepared markdown is byte-identical to
    the input.
    """

    if body is None:

        body = ''

    embeds_by_raw: dict = {}
    embeds: list = []

    def render_embed_token( raw, kind, **kwargs ):

        ref = embeds_by_raw.get( raw )

        if ref is None:

            if len( embeds ) >= MAX_EMBEDS_PER_PAGE:

                return raw

            ref = BodyEmbedRef( index = len( embeds ), kind = kind, raw = raw, **kwargs )

            embeds_by_raw[ raw ] = ref

            embeds.append( ref )

        if embed_renderer is None:

            return ref.GetImageMarkup()

        return embed_renderer( ref )

    def replace_token( match ):

        if match.group( 'wikilink_inner' ) is not None:

            link_markdown = _WikiLinkMarkdown( match.group( 'wikilink_inner' ) )

            if link_markdown is not None:

                return link_markdown

            return match.group( 0 )

        if match.group( 'embed_id' ) is not None:

            return render_embed_token( match.group( 'embed_id' ), BodyEmbedRef.KIND_ID, file_id = int( match.group( 'id_digits' ) ) )

        if match.group( 'embed_sha256' ) is not None:

            return render_embed_token( match.group( 'embed_sha256' ), BodyEmbedRef.KIND_SHA256, hash_hex = match.group( 'sha_hex' ).lower() )

        if match.group( 'embed_kvmeta' ) is not None:

            raw = match.group( 'embed_kvmeta' )

            value_text = match.group( 'kv_value' )

            if value_text[ 0 ] not in ( '"', "'" ):

                value_text = _TrimUnquotedValueTail( value_text )

            return render_embed_token(
                raw,
                BodyEmbedRef.KIND_KVMETA,
                kv_key = match.group( 'kv_key' ),
                kv_value = _UnquoteValue( value_text )
            )

        return match.group( 0 )

    parts = []

    for ( is_code, segment ) in _SplitCodeProtectedSegments( body ):

        if is_code or not segment:

            parts.append( segment )

        else:

            parts.append( _BODY_TOKEN_RE.sub( replace_token, segment ) )

    return ( ''.join( parts ), embeds )
