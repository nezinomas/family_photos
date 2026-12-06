"""The keys and values the site's links and forms put in a query string. A
template reads them as `keys` (context processor below), a script from data
attributes; the gallery's filter form names its fields the same (a test pins it).
"""

from django.http import HttpRequest

from .models import Place

ORDER = "tvarka"
NEWEST = "naujausios"
# one page of tiles, and with LOADED every page down to it
PAGE = "page"
LOADED = "iki"
DECADE = "decade"
UNDATED = "be-datos"
PERSON = "person"
PLACE = "place"
COLLECTION = "rinkinys"
SEARCH = "paieska"
WRITING = "uzrasas"
# the photo open in the full-screen viewer
VIEWER = "rodyti"
# the page a photo page leads back to
NEXT = "next"
# the photos just uploaded together, listed on the upload page to describe next
UPLOADED = "ikelta"

# no name is longer than a place's; a longer search is cut, not refused
SEARCH_LENGTH = Place._meta.get_field("name").max_length

KEYS = {
    "order": ORDER,
    "newest": NEWEST,
    "page": PAGE,
    "loaded": LOADED,
    "decade": DECADE,
    "undated": UNDATED,
    "person": PERSON,
    "place": PLACE,
    "collection": COLLECTION,
    "search": SEARCH,
    "writing": WRITING,
    "viewer": VIEWER,
    "next": NEXT,
    "uploaded": UPLOADED,
}


def keys(request: HttpRequest) -> dict:
    """Context processor: the query's keys for every template."""
    return {"keys": KEYS}
